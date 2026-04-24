from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional, Sequence
import logging

import numpy as np
import pandas as pd

from .text_utils import merge_status_aliases, normalize_status_key

ConflictPolicy = Literal["flag", "keep_first", "keep_last", "drop_all_conflicts"]


@dataclass(frozen=True)
class ReconstructionConfig:
    """Configuration for reconstructing status timelines from event data.

    Parameters
    ----------
    id_col : str
        Column containing the individual identifier.
    datetime_col : str
        Column containing the event timestamp.
    status_col : str
        Column containing the current status after the event.
    previous_status_col : str, optional
        Optional column with the declared previous status.
    next_status_col : str, optional
        Optional column with the declared next status.
    valid_statuses : sequence of str, optional
        Canonical statuses accepted by the pipeline.
    status_aliases : mapping, optional
        Mapping of raw/alternative status labels to canonical statuses.
    analysis_start, analysis_end : any, optional
        Reconstruction window. Values are converted with ``pd.Timestamp``.
    freq : str, default="D"
        Frequency used to expand episodes into a regular timeline.
    inclusive : {"both", "left", "right", "neither"}, default="both"
        Inclusiveness for the final closed interval.
    conflict_policy : {"flag", "keep_first", "keep_last", "drop_all_conflicts"}
        Policy for same-individual, same-timestamp, conflicting statuses.
    infer_until_analysis_end : bool, default=True
        If True, the last known status remains valid until ``analysis_end``.
    fill_before_first_event : bool, default=False
        If True, fills the interval before the first event with
        ``unknown_status_label``.
    output_datetime_col : str, default="timestamp"
        Name of the datetime column in the expanded timeline.
    """

    id_col: str
    datetime_col: str
    status_col: str
    previous_status_col: Optional[str] = None
    next_status_col: Optional[str] = None
    valid_statuses: Optional[Sequence[str]] = None
    status_aliases: Mapping[str, str] = field(default_factory=dict)
    analysis_start: Optional[Any] = None
    analysis_end: Optional[Any] = None
    freq: str = "D"
    inclusive: str = "both"
    conflict_policy: ConflictPolicy = "flag"
    infer_until_analysis_end: bool = True
    fill_before_first_event: bool = False
    unknown_status_label: str = "Desconhecido"
    normalize_datetimes: bool = False
    normalize_status_values: bool = True
    output_datetime_col: str = "timestamp"
    sort_additional_cols: Optional[Sequence[str]] = None


class StatusTimelineReconstructor:
    """Reconstruct longitudinal status timelines from status-change events.

    The reconstructor implements a deterministic state persistence model:
    a status recorded in an event becomes valid at that event timestamp and
    remains valid until immediately before the next event for the same
    individual. If no next event exists, the final status can be inferred until
    the configured analysis end.

    The output separates observed facts, inferred episodes, expanded timeline
    and data quality issues.
    """

    def __init__(self, config: ReconstructionConfig, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("status_timeline_reconstructor")

    def reconstruct(self, df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        """Run the full reconstruction workflow.

        Parameters
        ----------
        df : pandas.DataFrame
            Input event table.

        Returns
        -------
        dict[str, pandas.DataFrame]
            Dictionary with validated events, episodes, timeline, issues and
            summary tables.
        """
        self.logger.info("Starting status timeline reconstruction.")
        self.logger.info("Input rows received: %s", len(df))

        self._validate_frequency()
        events = self._prepare_events(df)
        self.logger.info("Prepared events table with %s rows.", len(events))

        issues = self._collect_base_issues(events)
        if issues.empty:
            self.logger.info("No base issues detected in initial validation.")
        else:
            self.logger.info("Base validation found %s issue(s).", len(issues))

        events_resolved, conflict_issues = self._resolve_same_timestamp_conflicts(events)
        issues = _concat_issue_frames(issues, conflict_issues, columns=self._issue_columns())
        self.logger.info("Same-timestamp conflict step generated %s issue(s).", len(conflict_issues))

        events_validated, consistency_issues = self._validate_sequence_consistency(events_resolved)
        issues = _concat_issue_frames(issues, consistency_issues, columns=self._issue_columns())
        self.logger.info("Sequence consistency step generated %s issue(s).", len(consistency_issues))

        critical_issue_types = {"invalid_datetime", "missing_individual_id", "missing_status", "invalid_status"}
        reconstructable_events = events_validated[
            events_validated[self.config.datetime_col].notna()
            & events_validated[self.config.id_col].notna()
            & events_validated[self.config.status_col].notna()
        ].copy()

        if self.config.valid_statuses is not None:
            reconstructable_events = reconstructable_events[
                reconstructable_events[self.config.status_col].isin(list(self.config.valid_statuses))
            ].copy()

        dropped_for_reconstruction = len(events_validated) - len(reconstructable_events)
        if dropped_for_reconstruction:
            self.logger.warning(
                "Dropped %s event(s) from reconstruction because of non-reconstructable critical issues.",
                dropped_for_reconstruction,
            )

        episodes = self._build_episodes(reconstructable_events)
        self.logger.info("Built %s episode(s) from validated events.", len(episodes))

        timeline = self._expand_timeline(episodes)
        self.logger.info("Expanded timeline contains %s row(s).", len(timeline))

        transition_summary = self._build_transition_summary(reconstructable_events)
        status_duration_summary = self._build_status_duration_summary(episodes)
        individual_summary = self._build_individual_summary(reconstructable_events, episodes, timeline)

        sorted_issues = issues.sort_values(
            by=["severity", "issue_type", "individual_id", "event_datetime"],
            na_position="last",
        ).reset_index(drop=True)

        self.logger.info("Reconstruction finished with %s total issue record(s).", len(sorted_issues))

        return {
            "validated_events": events_validated,
            "episodes": episodes,
            "timeline": timeline,
            "issues": sorted_issues,
            "transition_summary": transition_summary,
            "status_duration_summary": status_duration_summary,
            "individual_summary": individual_summary,
        }

    def _validate_frequency(self) -> None:
        try:
            pd.date_range(start="2025-01-01", periods=2, freq=self.config.freq)
        except Exception as exc:  # pragma: no cover - pandas raises several possible exception types
            raise ValueError(f"Invalid frequency {self.config.freq!r}: {exc}") from exc

    def _prepare_events(self, df: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        required_cols = [cfg.id_col, cfg.datetime_col, cfg.status_col]
        missing = [c for c in required_cols if c not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns: {missing}")

        events = df.copy()
        events["original_row_number"] = np.arange(2, len(events) + 2)  # Excel-friendly row numbers
        events["original_input_order"] = np.arange(1, len(events) + 1)

        events[cfg.datetime_col] = pd.to_datetime(events[cfg.datetime_col], errors="coerce")
        if cfg.normalize_datetimes:
            events[cfg.datetime_col] = events[cfg.datetime_col].dt.normalize()

        if cfg.normalize_status_values:
            events = self._normalize_status_values(events)

        sort_cols = [cfg.id_col, cfg.datetime_col]
        if cfg.sort_additional_cols:
            sort_cols.extend([c for c in cfg.sort_additional_cols if c in events.columns])
        sort_cols.append("original_input_order")

        events = events.sort_values(sort_cols, kind="mergesort", na_position="last").reset_index(drop=True)
        events["event_row_id"] = np.arange(1, len(events) + 1)
        events["was_reordered_from_input"] = events["original_input_order"] != events["event_row_id"]

        return events

    def _normalize_status_values(self, events: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        if cfg.valid_statuses is None:
            return events

        aliases = merge_status_aliases(list(cfg.valid_statuses), cfg.status_aliases)
        status_columns = [cfg.status_col]
        if cfg.previous_status_col and cfg.previous_status_col in events.columns:
            status_columns.append(cfg.previous_status_col)
        if cfg.next_status_col and cfg.next_status_col in events.columns:
            status_columns.append(cfg.next_status_col)

        for col in status_columns:
            raw_col = f"raw_{col}"
            key_col = f"normalized_key_{col}"
            events[raw_col] = events[col]
            events[key_col] = events[col].where(events[col].isna(), events[col].map(normalize_status_key))
            mapped = events[key_col].map(aliases)
            events[col] = mapped.where(mapped.notna(), events[col])

        return events

    def _collect_base_issues(self, events: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        issues: list[dict[str, Any]] = []

        for row in events[events[cfg.datetime_col].isna()].itertuples(index=False):
            issues.append(self._issue_record(row, "invalid_datetime", "error", "Event has invalid or missing datetime."))

        for row in events[events[cfg.id_col].isna()].itertuples(index=False):
            issues.append(self._issue_record(row, "missing_individual_id", "error", "Event has missing individual identifier."))

        for row in events[events[cfg.status_col].isna()].itertuples(index=False):
            issues.append(self._issue_record(row, "missing_status", "error", "Event has missing current status."))

        if cfg.valid_statuses is not None:
            valid = list(cfg.valid_statuses)
            invalid_status = events[events[cfg.status_col].notna() & ~events[cfg.status_col].isin(valid)]
            for row in invalid_status.itertuples(index=False):
                raw_status = getattr(row, f"raw_{cfg.status_col}", getattr(row, cfg.status_col))
                issues.append(
                    self._issue_record(
                        row,
                        "invalid_status",
                        "error",
                        f"Status {raw_status!r} could not be mapped to valid_statuses={valid}.",
                    )
                )

        duplicated_mask = events.duplicated(subset=[c for c in events.columns if c != "event_row_id"], keep=False)
        for row in events[duplicated_mask].itertuples(index=False):
            issues.append(self._issue_record(row, "exact_duplicate", "warning", "Exact duplicated event row."))

        for row in events[events["was_reordered_from_input"]].itertuples(index=False):
            issues.append(
                self._issue_record(
                    row,
                    "input_not_chronologically_sorted",
                    "info",
                    "Input event row was reordered chronologically during preparation.",
                )
            )

        return pd.DataFrame(issues, columns=self._issue_columns())

    def _resolve_same_timestamp_conflicts(self, events: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        cfg = self.config
        issues: list[dict[str, Any]] = []
        key_cols = [cfg.id_col, cfg.datetime_col]
        grouped = events.groupby(key_cols, dropna=False, sort=False)
        kept_frames: list[pd.DataFrame] = []

        for _, grp in grouped:
            if len(grp) == 1:
                kept_frames.append(grp)
                continue

            unique_statuses = grp[cfg.status_col].nunique(dropna=False)
            if unique_statuses == 1:
                for row in grp.itertuples(index=False):
                    issues.append(
                        self._issue_record(
                            row,
                            "same_timestamp_duplicate_status",
                            "warning",
                            "Multiple events for same individual and timestamp with the same status; first row kept.",
                            action_taken="keep_first_duplicate_status",
                        )
                    )
                kept_frames.append(grp.iloc[[0]].copy())
                continue

            for row in grp.itertuples(index=False):
                issues.append(
                    self._issue_record(
                        row,
                        "same_timestamp_conflicting_status",
                        "error",
                        "Multiple events for same individual and timestamp with different statuses.",
                        action_taken=cfg.conflict_policy,
                    )
                )

            if cfg.conflict_policy == "flag":
                kept_frames.append(grp)
            elif cfg.conflict_policy == "keep_first":
                kept_frames.append(grp.iloc[[0]].copy())
            elif cfg.conflict_policy == "keep_last":
                kept_frames.append(grp.iloc[[-1]].copy())
            elif cfg.conflict_policy == "drop_all_conflicts":
                continue
            else:
                raise ValueError(f"Unsupported conflict_policy: {cfg.conflict_policy}")

        resolved = pd.concat(kept_frames, ignore_index=True) if kept_frames else events.iloc[0:0].copy()
        sort_cols = [cfg.id_col, cfg.datetime_col]
        if cfg.sort_additional_cols:
            sort_cols.extend([c for c in cfg.sort_additional_cols if c in resolved.columns])
        sort_cols.append("original_input_order")
        resolved = resolved.sort_values(sort_cols, kind="mergesort", na_position="last").reset_index(drop=True)
        return resolved, pd.DataFrame(issues, columns=self._issue_columns())

    def _validate_sequence_consistency(self, events: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        cfg = self.config
        issues: list[dict[str, Any]] = []
        validated = events.copy()

        validated["observed_previous_status"] = validated.groupby(cfg.id_col, dropna=False)[cfg.status_col].shift(1)
        validated["observed_next_status"] = validated.groupby(cfg.id_col, dropna=False)[cfg.status_col].shift(-1)
        validated["next_event_datetime"] = validated.groupby(cfg.id_col, dropna=False)[cfg.datetime_col].shift(-1)

        if cfg.previous_status_col and cfg.previous_status_col in validated.columns:
            mismatch_prev = validated[
                validated[cfg.previous_status_col].notna()
                & validated["observed_previous_status"].notna()
                & (validated[cfg.previous_status_col] != validated["observed_previous_status"])
            ]
            for row in mismatch_prev.itertuples(index=False):
                issues.append(
                    self._issue_record(
                        row,
                        "previous_status_mismatch",
                        "warning",
                        f"Declared previous status {getattr(row, cfg.previous_status_col)!r} differs from observed previous status {row.observed_previous_status!r}.",
                    )
                )

        if cfg.next_status_col and cfg.next_status_col in validated.columns:
            mismatch_next = validated[
                validated[cfg.next_status_col].notna()
                & validated["observed_next_status"].notna()
                & (validated[cfg.next_status_col] != validated["observed_next_status"])
            ]
            for row in mismatch_next.itertuples(index=False):
                issues.append(
                    self._issue_record(
                        row,
                        "next_status_mismatch",
                        "warning",
                        f"Declared next status {getattr(row, cfg.next_status_col)!r} differs from observed next status {row.observed_next_status!r}.",
                    )
                )

        same_status = validated[
            validated["observed_previous_status"].notna()
            & (validated[cfg.status_col] == validated["observed_previous_status"])
        ]
        for row in same_status.itertuples(index=False):
            issues.append(
                self._issue_record(
                    row,
                    "repeated_status_without_change",
                    "info",
                    "Consecutive event repeats the same status for the same individual.",
                )
            )

        return validated, pd.DataFrame(issues, columns=self._issue_columns())

    def _build_episodes(self, events: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        if events.empty:
            return pd.DataFrame(columns=self._episode_columns())

        analysis_start = self._resolve_analysis_start(events)
        analysis_end = self._resolve_analysis_end(events)
        if analysis_start > analysis_end:
            raise ValueError("analysis_start must be <= analysis_end.")

        episodes = events.copy()
        episodes["status_start"] = episodes[cfg.datetime_col]
        episodes["next_event_datetime"] = episodes.groupby(cfg.id_col, dropna=False)[cfg.datetime_col].shift(-1)
        episodes["status_end"] = episodes["next_event_datetime"]
        if cfg.infer_until_analysis_end:
            episodes["status_end"] = episodes["status_end"].fillna(analysis_end)

        episodes["interval_closed_right"] = episodes["next_event_datetime"].isna() & cfg.infer_until_analysis_end

        # Explicit interval intersection with the analysis window.
        episodes = episodes[
            episodes["status_start"].notna()
            & episodes["status_end"].notna()
            & (episodes["status_start"] <= analysis_end)
            & (episodes["status_end"] >= analysis_start)
        ].copy()

        episodes["status_start_clipped"] = episodes["status_start"].where(
            episodes["status_start"] > analysis_start, analysis_start
        )
        episodes["status_end_clipped"] = episodes["status_end"].where(
            episodes["status_end"] < analysis_end, analysis_end
        )

        episodes = episodes[episodes["status_start_clipped"] <= episodes["status_end_clipped"]].copy()
        episodes["duration_timedelta"] = episodes["status_end_clipped"] - episodes["status_start_clipped"]
        episodes["duration_seconds"] = episodes["duration_timedelta"].dt.total_seconds()
        episodes["duration_hours"] = episodes["duration_seconds"] / 3600.0
        episodes["duration_days"] = episodes["duration_seconds"] / 86400.0
        episodes["episode_number"] = episodes.groupby(cfg.id_col, dropna=False).cumcount() + 1

        cols = self._episode_columns()
        extra_cols = [c for c in cols if c in episodes.columns]
        return episodes[extra_cols].reset_index(drop=True)

    def _expand_timeline(self, episodes: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        if episodes.empty:
            return pd.DataFrame(columns=self._timeline_columns())

        analysis_start = self._resolve_analysis_start(episodes)
        analysis_end = self._resolve_analysis_end(episodes)
        frames: list[pd.DataFrame] = []

        for row in episodes.itertuples(index=False):
            start = row.status_start_clipped
            end = row.status_end_clipped
            if pd.isna(start) or pd.isna(end):
                continue

            if getattr(row, "interval_closed_right"):
                date_index = pd.date_range(start=start, end=end, freq=cfg.freq, inclusive=cfg.inclusive)
            else:
                date_index = pd.date_range(start=start, end=end, freq=cfg.freq, inclusive="left")

            if len(date_index) == 0:
                continue

            frames.append(
                pd.DataFrame(
                    {
                        cfg.id_col: getattr(row, cfg.id_col),
                        cfg.output_datetime_col: date_index,
                        "status_vigente": getattr(row, cfg.status_col),
                        "status_inicio_vigencia": row.status_start,
                        "status_fim_vigencia_inferido": row.status_end,
                        "status_inicio_vigencia_clipped": row.status_start_clipped,
                        "status_fim_vigencia_clipped": row.status_end_clipped,
                        "proxima_mudanca": row.next_event_datetime,
                        "episode_number": row.episode_number,
                        "event_row_id_origem": row.event_row_id,
                        "original_row_number_origem": row.original_row_number,
                    }
                )
            )

        timeline = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=self._timeline_columns())

        if cfg.fill_before_first_event:
            timeline = self._add_unknown_before_first_event(timeline, episodes, analysis_start, analysis_end)

        if not timeline.empty:
            timeline = timeline.sort_values([cfg.id_col, cfg.output_datetime_col]).reset_index(drop=True)
            timeline["step_number_in_episode"] = timeline.groupby([cfg.id_col, "episode_number"], dropna=False).cumcount() + 1

        return timeline

    def _add_unknown_before_first_event(
        self,
        timeline: pd.DataFrame,
        episodes: pd.DataFrame,
        analysis_start: pd.Timestamp,
        analysis_end: pd.Timestamp,
    ) -> pd.DataFrame:
        cfg = self.config
        unknown_frames: list[pd.DataFrame] = []
        first_events = episodes.groupby(cfg.id_col, dropna=False)["status_start_clipped"].min().reset_index()

        for row in first_events.itertuples(index=False):
            first_start = row.status_start_clipped
            if pd.isna(first_start) or first_start <= analysis_start:
                continue
            rng = pd.date_range(start=analysis_start, end=first_start, freq=cfg.freq, inclusive="left")
            if len(rng) == 0:
                continue
            unknown_frames.append(
                pd.DataFrame(
                    {
                        cfg.id_col: getattr(row, cfg.id_col),
                        cfg.output_datetime_col: rng,
                        "status_vigente": cfg.unknown_status_label,
                        "status_inicio_vigencia": pd.NaT,
                        "status_fim_vigencia_inferido": first_start,
                        "status_inicio_vigencia_clipped": analysis_start,
                        "status_fim_vigencia_clipped": first_start,
                        "proxima_mudanca": first_start,
                        "episode_number": 0,
                        "event_row_id_origem": pd.NA,
                        "original_row_number_origem": pd.NA,
                    }
                )
            )

        if not unknown_frames:
            return timeline
        return pd.concat([pd.concat(unknown_frames, ignore_index=True), timeline], ignore_index=True)

    def _build_transition_summary(self, events: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        if events.empty:
            return pd.DataFrame(columns=["status_origem", "status_destino", "n_transicoes"])

        transitions = events.copy()
        transitions["status_origem"] = transitions.groupby(cfg.id_col, dropna=False)[cfg.status_col].shift(1)
        transitions["status_destino"] = transitions[cfg.status_col]
        transitions = transitions[transitions["status_origem"].notna()].copy()
        if transitions.empty:
            return pd.DataFrame(columns=["status_origem", "status_destino", "n_transicoes"])

        return (
            transitions.groupby(["status_origem", "status_destino"])
            .size()
            .reset_index(name="n_transicoes")
            .sort_values("n_transicoes", ascending=False)
            .reset_index(drop=True)
        )

    def _build_status_duration_summary(self, episodes: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        columns = [
            "status", "n_episodios", "duracao_media_segundos", "duracao_mediana_segundos",
            "duracao_min_segundos", "duracao_max_segundos", "duracao_media_horas",
            "duracao_mediana_horas", "duracao_media_dias", "duracao_mediana_dias",
        ]
        if episodes.empty:
            return pd.DataFrame(columns=columns)

        summary = (
            episodes.groupby(cfg.status_col)["duration_seconds"]
            .agg(
                n_episodios="count",
                duracao_media_segundos="mean",
                duracao_mediana_segundos="median",
                duracao_min_segundos="min",
                duracao_max_segundos="max",
            )
            .reset_index()
            .rename(columns={cfg.status_col: "status"})
        )
        summary["duracao_media_horas"] = summary["duracao_media_segundos"] / 3600.0
        summary["duracao_mediana_horas"] = summary["duracao_mediana_segundos"] / 3600.0
        summary["duracao_media_dias"] = summary["duracao_media_segundos"] / 86400.0
        summary["duracao_mediana_dias"] = summary["duracao_mediana_segundos"] / 86400.0
        return summary.sort_values(["n_episodios", "status"], ascending=[False, True]).reset_index(drop=True)

    def _build_individual_summary(self, events: pd.DataFrame, episodes: pd.DataFrame, timeline: pd.DataFrame) -> pd.DataFrame:
        cfg = self.config
        if events.empty:
            return pd.DataFrame(
                columns=[
                    cfg.id_col, "n_eventos", "n_episodios", "n_transicoes",
                    "primeiro_evento", "ultimo_evento", "status_mais_frequente",
                    "maior_periodo_sem_mudanca_segundos", "maior_periodo_sem_mudanca_horas",
                    "instabilidade_eventos_por_dia_observado",
                ]
            )

        events_summary = (
            events.groupby(cfg.id_col, dropna=False)
            .agg(n_eventos=(cfg.id_col, "size"), primeiro_evento=(cfg.datetime_col, "min"), ultimo_evento=(cfg.datetime_col, "max"))
            .reset_index()
        )

        if episodes.empty:
            episodes_summary = pd.DataFrame(columns=[cfg.id_col, "n_episodios", "maior_periodo_sem_mudanca_segundos"])
        else:
            episodes_summary = (
                episodes.groupby(cfg.id_col, dropna=False)
                .agg(n_episodios=("episode_number", "max"), maior_periodo_sem_mudanca_segundos=("duration_seconds", "max"))
                .reset_index()
            )

        transitions = events.copy()
        transitions["status_prev"] = transitions.groupby(cfg.id_col, dropna=False)[cfg.status_col].shift(1)
        transitions["is_transition"] = transitions["status_prev"].notna()
        transitions_summary = transitions.groupby(cfg.id_col, dropna=False)["is_transition"].sum().reset_index(name="n_transicoes")

        if not timeline.empty:
            mode_status = (
                timeline.groupby(cfg.id_col, dropna=False)["status_vigente"]
                .agg(lambda s: s.mode().iloc[0] if not s.mode().empty else pd.NA)
                .reset_index(name="status_mais_frequente")
            )
        else:
            mode_status = pd.DataFrame(columns=[cfg.id_col, "status_mais_frequente"])

        summary = events_summary.merge(episodes_summary, on=cfg.id_col, how="left")
        summary = summary.merge(transitions_summary, on=cfg.id_col, how="left")
        summary = summary.merge(mode_status, on=cfg.id_col, how="left")
        summary["n_episodios"] = summary["n_episodios"].fillna(0).astype(int)
        summary["n_transicoes"] = summary["n_transicoes"].fillna(0).astype(int)
        summary["maior_periodo_sem_mudanca_horas"] = summary["maior_periodo_sem_mudanca_segundos"] / 3600.0

        span_seconds = (summary["ultimo_evento"] - summary["primeiro_evento"]).dt.total_seconds().replace(0, np.nan)
        summary["instabilidade_eventos_por_dia_observado"] = summary["n_transicoes"] / (span_seconds / 86400.0)
        return summary.sort_values(cfg.id_col).reset_index(drop=True)

    def _resolve_analysis_start(self, df: pd.DataFrame) -> pd.Timestamp:
        if self.config.analysis_start is not None:
            return pd.Timestamp(self.config.analysis_start)
        return pd.Timestamp(df[self.config.datetime_col].min())

    def _resolve_analysis_end(self, df: pd.DataFrame) -> pd.Timestamp:
        if self.config.analysis_end is not None:
            return pd.Timestamp(self.config.analysis_end)
        return pd.Timestamp(df[self.config.datetime_col].max())

    def _issue_record(
        self,
        row: Any,
        issue_type: str,
        severity: str,
        description: str,
        action_taken: str | None = None,
    ) -> dict[str, Any]:
        cfg = self.config
        raw_status = getattr(row, f"raw_{cfg.status_col}", getattr(row, cfg.status_col, pd.NA))
        return {
            "event_row_id": getattr(row, "event_row_id", pd.NA),
            "original_row_number": getattr(row, "original_row_number", pd.NA),
            "original_input_order": getattr(row, "original_input_order", pd.NA),
            "individual_id": getattr(row, cfg.id_col, pd.NA),
            "event_datetime": getattr(row, cfg.datetime_col, pd.NaT),
            "raw_status": raw_status,
            "event_status": getattr(row, cfg.status_col, pd.NA),
            "issue_type": issue_type,
            "severity": severity,
            "description": description,
            "action_taken": action_taken or "reported",
        }

    @staticmethod
    def _issue_columns() -> list[str]:
        return [
            "event_row_id", "original_row_number", "original_input_order", "individual_id",
            "event_datetime", "raw_status", "event_status", "issue_type", "severity",
            "description", "action_taken",
        ]

    def _episode_columns(self) -> list[str]:
        cfg = self.config
        cols = [
            "event_row_id", "original_row_number", "original_input_order", cfg.id_col,
            cfg.datetime_col, cfg.status_col, "observed_previous_status", "observed_next_status",
            "status_start", "next_event_datetime", "status_end", "status_start_clipped",
            "status_end_clipped", "interval_closed_right", "duration_timedelta", "duration_seconds",
            "duration_hours", "duration_days", "episode_number",
        ]
        if cfg.previous_status_col:
            cols.append(cfg.previous_status_col)
        if cfg.next_status_col:
            cols.append(cfg.next_status_col)
        return cols

    def _timeline_columns(self) -> list[str]:
        cfg = self.config
        return [
            cfg.id_col, cfg.output_datetime_col, "status_vigente", "status_inicio_vigencia",
            "status_fim_vigencia_inferido", "status_inicio_vigencia_clipped",
            "status_fim_vigencia_clipped", "proxima_mudanca", "episode_number",
            "event_row_id_origem", "original_row_number_origem", "step_number_in_episode",
        ]


def _concat_issue_frames(*frames: pd.DataFrame, columns: list[str] | None = None) -> pd.DataFrame:
    valid_frames = [frame for frame in frames if frame is not None and not frame.empty]
    if not valid_frames:
        return pd.DataFrame(columns=columns)
    return pd.concat(valid_frames, ignore_index=True)


def reconstruct_status_timeline(
    df: pd.DataFrame,
    *,
    id_col: str,
    datetime_col: str,
    status_col: str,
    previous_status_col: Optional[str] = None,
    next_status_col: Optional[str] = None,
    valid_statuses: Optional[Sequence[str]] = None,
    status_aliases: Mapping[str, str] | None = None,
    analysis_start: Optional[Any] = None,
    analysis_end: Optional[Any] = None,
    freq: str = "D",
    inclusive: str = "both",
    conflict_policy: ConflictPolicy = "flag",
    infer_until_analysis_end: bool = True,
    fill_before_first_event: bool = False,
    unknown_status_label: str = "Desconhecido",
    normalize_datetimes: bool = False,
    normalize_status_values: bool = True,
    output_datetime_col: str = "timestamp",
    sort_additional_cols: Optional[Sequence[str]] = None,
    logger: logging.Logger | None = None,
) -> dict[str, pd.DataFrame]:
    """Functional wrapper around :class:`StatusTimelineReconstructor`."""
    config = ReconstructionConfig(
        id_col=id_col,
        datetime_col=datetime_col,
        status_col=status_col,
        previous_status_col=previous_status_col,
        next_status_col=next_status_col,
        valid_statuses=valid_statuses,
        status_aliases=status_aliases or {},
        analysis_start=analysis_start,
        analysis_end=analysis_end,
        freq=freq,
        inclusive=inclusive,
        conflict_policy=conflict_policy,
        infer_until_analysis_end=infer_until_analysis_end,
        fill_before_first_event=fill_before_first_event,
        unknown_status_label=unknown_status_label,
        normalize_datetimes=normalize_datetimes,
        normalize_status_values=normalize_status_values,
        output_datetime_col=output_datetime_col,
        sort_additional_cols=sort_additional_cols,
    )
    return StatusTimelineReconstructor(config, logger=logger).reconstruct(df)
