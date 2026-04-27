from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd

from .columns import normalize_columns
from .config import DatasetConfig
from .io_utils import read_table, validate_columns
from .logging_utils import setup_logging
from .reconstruction import reconstruct_status_timeline
from .text_utils import normalize_col


def run_reconstruction_pipeline(cfg: DatasetConfig) -> dict[str, pd.DataFrame]:
    """Run the complete status timeline reconstruction pipeline.

    The pipeline reads the input table, optionally normalizes column names,
    validates the required schema, reconstructs status episodes and an expanded
    timeline, writes all artifacts, and produces JSON/Markdown execution
    reports.
    """
    cfg.ensure_dirs()
    logger = setup_logging(cfg.log_level, cfg.log_file)

    logger.info("Reading input file: %s", cfg.saude_path)
    df = read_table(
        cfg.saude_path,
        sheet_name=cfg.sheet_name,
        csv_sep=cfg.csv_sep,
        csv_encoding=cfg.csv_encoding,
        csv_decimal=cfg.csv_decimal,
        csv_low_memory=cfg.csv_low_memory,
    )

    logger.info("Input table loaded with %s rows and %s columns.", len(df), len(df.columns))
    if cfg.normalize_columns:
        original_columns = list(df.columns)
        df = normalize_columns(df)
        logger.info("Normalized column names. First columns before/after: %s -> %s", original_columns[:6], list(df.columns)[:6])

    required_cols = [cfg.id_col, cfg.datetime_col, cfg.status_col, cfg.previous_status_col, cfg.next_status_col]
    validate_columns(df, required_cols)

    result = reconstruct_status_timeline(
        df=df,
        id_col=cfg.id_col,
        datetime_col=cfg.datetime_col,
        status_col=cfg.status_col,
        previous_status_col=cfg.previous_status_col,
        next_status_col=cfg.next_status_col,
        valid_statuses=list(cfg.valid_statuses),
        status_aliases=cfg.status_aliases,
        analysis_start=cfg.start_datetime,
        analysis_end=cfg.end_datetime,
        freq=cfg.datetime_freq,
        inclusive=cfg.inclusive,
        conflict_policy=cfg.conflict_policy,
        infer_until_analysis_end=cfg.infer_until_analysis_end,
        fill_before_first_event=cfg.fill_before_first_event,
        unknown_status_label=cfg.unknown_status_label,
        normalize_datetimes=cfg.normalize_datetimes,
        normalize_status_values=cfg.normalize_status_values,
        output_datetime_col=cfg.output_datetime_col,
        sort_additional_cols=cfg.sort_additional_cols,
        logger=logger,
    )

    _enforce_failure_policies(cfg, result)
    _write_outputs(cfg, result, logger)

    summary = build_run_summary(cfg, result)
    _write_summary_files(cfg, summary)

    logger.info("Pipeline finished successfully.")
    return result


def _enforce_failure_policies(cfg: DatasetConfig, result: dict[str, pd.DataFrame]) -> None:
    issues = result["issues"]
    if issues.empty:
        return

    if cfg.fail_on_errors:
        errors = issues[issues["severity"] == "error"]
        if not errors.empty:
            raise RuntimeError(
                f"Pipeline stopped because --fail-on-errors was enabled and {len(errors)} error issue(s) were found."
            )

    if cfg.fail_on_conflicts:
        conflicts = issues[issues["issue_type"] == "same_timestamp_conflicting_status"]
        if not conflicts.empty:
            raise RuntimeError(
                f"Pipeline stopped because --fail-on-conflicts was enabled and {len(conflicts)} conflict issue(s) were found."
            )


def _write_outputs(cfg: DatasetConfig, result: dict[str, pd.DataFrame], logger) -> None:
    logger.info("Writing reconstruction artifacts to: %s", cfg.reconstruction_output_dir)
    result["validated_events"].to_csv(cfg.validated_events_path, index=False)
    result["episodes"].to_csv(cfg.episodes_path, index=False)
    result["timeline"].to_csv(cfg.timeline_path, index=False)
    result["issues"].to_csv(cfg.issues_path, index=False)
    result["transition_summary"].to_csv(cfg.transition_summary_path, index=False)
    result["status_duration_summary"].to_csv(cfg.status_duration_summary_path, index=False)
    result["individual_summary"].to_csv(cfg.individual_summary_path, index=False)

    logger.info("Writing official final timeline parquet: %s", cfg.dataset_path)
    try:
        result["timeline"].to_parquet(cfg.dataset_path, index=False)
    except ImportError as exc:
        logger.warning(
            "Could not write Parquet because neither pyarrow nor fastparquet is available. "
            "CSV outputs were still written. Install pyarrow to enable Parquet export. Error: %s",
            exc,
        )

    logger.info("Writing official final timeline csv: %s", cfg.dataset_csv_path)
    result["timeline"].to_csv(cfg.dataset_csv_path, index=False)


def build_run_summary(cfg: DatasetConfig, result: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Build a compact execution summary for JSON/Markdown reports."""
    issues = result["issues"]
    timeline = result["timeline"]
    errors = issues[issues["severity"] == "error"] if not issues.empty else issues
    warnings = issues[issues["severity"] == "warning"] if not issues.empty else issues

    issue_counts = (
        issues.groupby(["severity", "issue_type"]).size().reset_index(name="n").to_dict(orient="records")
        if not issues.empty else []
    )

    if not timeline.empty:
        min_time = str(timeline[cfg.output_datetime_col].min())
        max_time = str(timeline[cfg.output_datetime_col].max())
        n_individuals = int(timeline[cfg.id_col].nunique(dropna=True))
    else:
        min_time = None
        max_time = None
        n_individuals = 0

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "input_file": str(cfg.saude_path),
        "output_dir": str(cfg.output_dir),
        "configuration": {
            "id_col": cfg.id_col,
            "datetime_col": cfg.datetime_col,
            "status_col": cfg.status_col,
            "previous_status_col": cfg.previous_status_col,
            "next_status_col": cfg.next_status_col,
            "output_datetime_col": cfg.output_datetime_col,
            "analysis_start": cfg.start_datetime,
            "analysis_end": cfg.end_datetime,
            "datetime_freq": cfg.datetime_freq,
            "inclusive": cfg.inclusive,
            "valid_statuses": list(cfg.valid_statuses),
            "conflict_policy": cfg.conflict_policy,
            "fill_before_first_event": cfg.fill_before_first_event,
            "infer_until_analysis_end": cfg.infer_until_analysis_end,
            "normalize_columns": cfg.normalize_columns,
            "normalize_datetimes": cfg.normalize_datetimes,
            "normalize_status_values": cfg.normalize_status_values,
        },
        "outputs": {
            "timeline_final_parquet": str(cfg.dataset_path),
            "timeline_final_csv": str(cfg.dataset_csv_path),
            "validated_events": str(cfg.validated_events_path),
            "episodes": str(cfg.episodes_path),
            "timeline": str(cfg.timeline_path),
            "issues": str(cfg.issues_path),
            "transition_summary": str(cfg.transition_summary_path),
            "status_duration_summary": str(cfg.status_duration_summary_path),
            "individual_summary": str(cfg.individual_summary_path),
        },
        "row_counts": {name: int(len(frame)) for name, frame in result.items()},
        "timeline_range": {"start": min_time, "end": max_time, "n_individuals": n_individuals},
        "issue_summary": {
            "n_total": int(len(issues)),
            "n_errors": int(len(errors)),
            "n_warnings": int(len(warnings)),
            "by_type": issue_counts,
        },
    }


def _write_summary_files(cfg: DatasetConfig, summary: dict[str, Any]) -> None:
    cfg.run_summary_json_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg.run_summary_json_path.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    md = _summary_to_markdown(summary)
    cfg.run_summary_md_path.write_text(md, encoding="utf-8")


def _summary_to_markdown(summary: dict[str, Any]) -> str:
    outputs = summary["outputs"]
    rows = summary["row_counts"]
    issue = summary["issue_summary"]
    cfg = summary["configuration"]

    lines = [
        "# Status Timeline Reconstruction Report",
        "",
        "## Finalidade",
        "",
        "Este relatório documenta a reconstrução da linha do tempo de status de saúde a partir de eventos esparsos de mudança de status.",
        "",
        "A regra metodológica usada é: o status registrado em um evento passa a valer no timestamp do evento e permanece vigente até imediatamente antes da próxima mudança registrada para o mesmo indivíduo.",
        "",
        "## Configuração principal",
        "",
        f"- Arquivo de entrada: `{summary['input_file']}`",
        f"- Diretório de saída: `{summary['output_dir']}`",
        f"- Identificador do indivíduo: `{cfg['id_col']}`",
        f"- Coluna temporal de entrada: `{cfg['datetime_col']}`",
        f"- Coluna de status: `{cfg['status_col']}`",
        f"- Coluna temporal na timeline final: `{cfg['output_datetime_col']}`",
        f"- Janela de análise: `{cfg['analysis_start']}` até `{cfg['analysis_end']}`",
        f"- Frequência: `{cfg['datetime_freq']}`",
        f"- Status válidos: `{', '.join(cfg['valid_statuses'])}`",
        f"- Política de conflito: `{cfg['conflict_policy']}`",
        f"- Preenche antes do primeiro evento: `{cfg['fill_before_first_event']}`",
        f"- Infere último status até o fim da análise: `{cfg['infer_until_analysis_end']}`",
        "",
        "## Arquivos gerados",
        "",
    ]

    for name, path in outputs.items():
        lines.append(f"- `{name}`: `{path}`")

    lines.extend([
        "",
        "## Contagem de linhas",
        "",
    ])
    for name, count in rows.items():
        lines.append(f"- `{name}`: {count}")

    lines.extend([
        "",
        "## Problemas encontrados",
        "",
        f"- Total de issues: {issue['n_total']}",
        f"- Erros: {issue['n_errors']}",
        f"- Avisos: {issue['n_warnings']}",
        "",
        "### Issues por tipo",
        "",
    ])

    if issue["by_type"]:
        for item in issue["by_type"]:
            lines.append(f"- `{item['severity']}` / `{item['issue_type']}`: {item['n']}")
    else:
        lines.append("Nenhuma issue registrada.")

    lines.extend([
        "",
        "## Interpretação importante",
        "",
        "A timeline final é uma inferência determinística de vigência de status. Ela não significa que o animal foi observado independentemente em todos os horários gerados. O valor em cada horário representa o último status conhecido, propagado até a próxima mudança registrada.",
        "",
    ])
    return "\n".join(lines)
