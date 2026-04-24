from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator

ConflictPolicy = Literal["flag", "keep_first", "keep_last", "drop_all_conflicts"]


class DatasetConfig(BaseModel):
    """Central configuration for the reconstruction pipeline.

    The configuration stores input/output paths, column names, reconstruction
    parameters, conflict handling policies and export behavior.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    # Inputs
    saude_path: Path = Path("datasets/saude_1293.xlsx")
    sheet_name: Optional[str] = None

    # CSV input options
    csv_sep: str = ","
    csv_encoding: Optional[str] = None
    csv_decimal: str = "."
    csv_low_memory: bool = False

    # Output root
    output_dir: Path = Path("outputs")
    prefix: str = ""

    # Columns
    id_col: str = "brinco"
    datetime_col: str = "data_mudanca_status"
    status_col: str = "status_saude"
    previous_status_col: Optional[str] = "status_saude_anterior"
    next_status_col: Optional[str] = "prox_status_saude"
    output_datetime_col: str = "timestamp"

    # Temporal parameters
    start_datetime: str = "2025-01-01 00:00:00"
    end_datetime: str = "2025-12-31 23:00:00"
    datetime_freq: str = "h"
    inclusive: str = "both"

    # Reconstruction rules
    valid_statuses: Sequence[str] = Field(default=("Desafio", "Observacao", "Grave", "Normal"))
    status_aliases: dict[str, str] = Field(default_factory=dict)
    conflict_policy: ConflictPolicy = "flag"
    fail_on_conflicts: bool = False
    fail_on_errors: bool = False
    normalize_columns: bool = True
    normalize_datetimes: bool = False
    normalize_status_values: bool = True
    fill_before_first_event: bool = False
    unknown_status_label: str = "Desconhecido"
    no_infer_until_analysis_end: bool = False
    sort_additional_cols: Optional[list[str]] = None

    # Logging
    log_level: str = "INFO"
    log_file: Optional[Path] = None

    @field_validator("datetime_freq")
    @classmethod
    def normalize_frequency(cls, value: str) -> str:
        if not value or not str(value).strip():
            raise ValueError("datetime_freq cannot be empty.")
        return str(value).strip()

    @field_validator("inclusive")
    @classmethod
    def validate_inclusive(cls, value: str) -> str:
        allowed = {"both", "left", "right", "neither"}
        if value not in allowed:
            raise ValueError(f"inclusive must be one of {sorted(allowed)}")
        return value

    @property
    def output_prefix(self) -> str:
        return f"{self.prefix}_" if self.prefix else ""

    @property
    def dataset_output_dir(self) -> Path:
        return self.output_dir

    @property
    def report_output_dir(self) -> Path:
        return self.output_dir / "reports"

    @property
    def reconstruction_output_dir(self) -> Path:
        return self.output_dir / "reconstruction"

    @property
    def dataset_path(self) -> Path:
        """Official final reconstructed timeline in Parquet."""
        return self.output_dir / f"{self.output_prefix}timeline_final.parquet"

    @property
    def dataset_csv_path(self) -> Path:
        """Official final reconstructed timeline in CSV."""
        return self.reconstruction_output_dir / f"{self.output_prefix}timeline_final.csv"

    @property
    def validated_events_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}validated_events.csv"

    @property
    def episodes_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}episodes.csv"

    @property
    def timeline_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}timeline.csv"

    @property
    def issues_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}issues.csv"

    @property
    def transition_summary_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}transition_summary.csv"

    @property
    def status_duration_summary_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}status_duration_summary.csv"

    @property
    def individual_summary_path(self) -> Path:
        return self.reconstruction_output_dir / f"{self.output_prefix}individual_summary.csv"

    @property
    def run_summary_json_path(self) -> Path:
        return self.report_output_dir / f"{self.output_prefix}reconstruction_summary.json"

    @property
    def run_summary_md_path(self) -> Path:
        return self.report_output_dir / f"{self.output_prefix}reconstruction_summary.md"

    @property
    def infer_until_analysis_end(self) -> bool:
        return not self.no_infer_until_analysis_end

    def ensure_dirs(self) -> None:
        """Create all output directories used by the pipeline."""
        for path in (
            self.output_dir,
            self.dataset_output_dir,
            self.report_output_dir,
            self.reconstruction_output_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
