from __future__ import annotations

from enum import StrEnum
import unicodedata

import pandas as pd


class HealthEventColumn(StrEnum):
    """Canonical columns expected in sparse health-status event files."""

    ANIMAL_ID = "brinco"
    EVENT_DATETIME = "data_mudanca_status"
    STATUS = "status_saude"
    PREVIOUS_STATUS = "status_saude_anterior"
    NEXT_STATUS = "prox_status_saude"


class TimelineColumn(StrEnum):
    """Canonical columns produced in reconstructed status timelines."""

    ANIMAL_ID = "brinco"
    DATA_HORA = "data_hora"
    STATUS_VIGENTE = "status_vigente"
    STATUS_SAUDE = "status_saude"
    STATUS_INICIO_VIGENCIA = "status_inicio_vigencia"
    STATUS_FIM_VIGENCIA_INFERIDO = "status_fim_vigencia_inferido"
    PROXIMA_MUDANCA = "proxima_mudanca"
    EPISODE_NUMBER = "episode_number"


class IssueColumn(StrEnum):
    """Canonical issue-report columns."""

    ISSUE_TYPE = "issue_type"
    SEVERITY = "severity"
    ACTION = "action"
    ORIGINAL_ROW_NUMBER = "original_row_number"
    RAW_STATUS = "raw_status"
    NORMALIZED_STATUS = "normalized_status"


COLUMN_ALIASES: dict[str, str] = {
    "animal_id": HealthEventColumn.ANIMAL_ID,
    "id_animal": HealthEventColumn.ANIMAL_ID,
    "brinco": HealthEventColumn.ANIMAL_ID,
    "timestamp": TimelineColumn.DATA_HORA,
    "datetime": TimelineColumn.DATA_HORA,
    "data_hora": TimelineColumn.DATA_HORA,
    "data_mudanca_status": HealthEventColumn.EVENT_DATETIME,
    "mudanca_status": HealthEventColumn.EVENT_DATETIME,
    "status": HealthEventColumn.STATUS,
    "status_atual": HealthEventColumn.STATUS,
    "status_saude": HealthEventColumn.STATUS,
    "status_vigente": TimelineColumn.STATUS_VIGENTE,
    "status_anterior": HealthEventColumn.PREVIOUS_STATUS,
    "status_saude_anterior": HealthEventColumn.PREVIOUS_STATUS,
    "proximo_status": HealthEventColumn.NEXT_STATUS,
    "prox_status": HealthEventColumn.NEXT_STATUS,
    "prox_status_saude": HealthEventColumn.NEXT_STATUS,
}

REQUIRED_EVENT_COLUMNS: tuple[str, ...] = (
    HealthEventColumn.ANIMAL_ID,
    HealthEventColumn.EVENT_DATETIME,
    HealthEventColumn.STATUS,
)

RECOMMENDED_TIMELINE_COLUMNS: tuple[str, ...] = (
    TimelineColumn.ANIMAL_ID,
    TimelineColumn.DATA_HORA,
    TimelineColumn.STATUS_VIGENTE,
)


def normalize_col(name: str) -> str:
    """Normalize a column name to ASCII snake_case."""
    value = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    return (
        value.strip()
        .lower()
        .replace(" ", "_")
        .replace(".", "")
        .replace("/", "_")
        .replace("-", "_")
    )


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize DataFrame column names and apply known health-status aliases."""
    normalized = df.copy()
    normalized.columns = [normalize_col(column) for column in normalized.columns]
    rename_map = {
        column: COLUMN_ALIASES[column]
        for column in normalized.columns
        if column in COLUMN_ALIASES and COLUMN_ALIASES[column] not in normalized.columns
    }
    if rename_map:
        normalized = normalized.rename(columns=rename_map)
    return normalized


def require_columns(df: pd.DataFrame, required: tuple[str, ...], df_name: str) -> None:
    """Validate that required columns are available."""
    missing = [column for column in required if column not in df.columns]
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes em {df_name}: {missing}")
