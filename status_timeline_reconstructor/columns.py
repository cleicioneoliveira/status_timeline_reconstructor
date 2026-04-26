from __future__ import annotations

import unicodedata
from enum import StrEnum

import pandas as pd


class HealthEventColumn(StrEnum):
    """Canonical columns expected in the sparse health-event input file."""

    ANIMAL_ID = "brinco"
    EVENT_DATETIME = "data_mudanca_status"
    STATUS = "status_saude"
    PREVIOUS_STATUS = "status_saude_anterior"
    NEXT_STATUS = "prox_status_saude"


class TimelineColumn(StrEnum):
    """Canonical columns produced in the reconstructed health timeline."""

    ANIMAL_ID = "brinco"
    DATETIME = "data_hora"
    STATUS_SAUDE = "status_saude"
    STATUS_VIGENTE = "status_vigente"
    STATUS_START = "status_inicio_vigencia"
    STATUS_END_INFERRED = "status_fim_vigencia_inferido"
    NEXT_CHANGE = "proxima_mudanca"
    EPISODE_NUMBER = "episode_number"
    EVENT_ROW_ID = "event_row_id_origem"
    ORIGINAL_ROW_NUMBER = "original_row_number_origem"
    STEP_NUMBER = "step_number_in_episode"


INPUT_COLUMN_ALIASES: dict[str, str] = {
    "animal_id": HealthEventColumn.ANIMAL_ID,
    "id_animal": HealthEventColumn.ANIMAL_ID,
    "identificador": HealthEventColumn.ANIMAL_ID,
    "data_status": HealthEventColumn.EVENT_DATETIME,
    "data_mudanca": HealthEventColumn.EVENT_DATETIME,
    "data_mudanca_status_saude": HealthEventColumn.EVENT_DATETIME,
    "status": HealthEventColumn.STATUS,
    "status_vigente": HealthEventColumn.STATUS,
    "status_anterior": HealthEventColumn.PREVIOUS_STATUS,
    "previous_status": HealthEventColumn.PREVIOUS_STATUS,
    "proximo_status": HealthEventColumn.NEXT_STATUS,
    "prox_status": HealthEventColumn.NEXT_STATUS,
    "next_status": HealthEventColumn.NEXT_STATUS,
}

OUTPUT_COLUMN_ALIASES: dict[str, str] = {
    "timestamp": TimelineColumn.DATETIME,
    "datetime": TimelineColumn.DATETIME,
    "data": TimelineColumn.DATETIME,
    "status_vigente": TimelineColumn.STATUS_SAUDE,
}

REQUIRED_EVENT_COLUMNS: tuple[str, ...] = (
    HealthEventColumn.ANIMAL_ID,
    HealthEventColumn.EVENT_DATETIME,
    HealthEventColumn.STATUS,
)

FINAL_TIMELINE_REQUIRED_COLUMNS: tuple[str, ...] = (
    TimelineColumn.ANIMAL_ID,
    TimelineColumn.DATETIME,
)


def normalize_col(name: str) -> str:
    """Normalize a column name to an ASCII snake-like representation."""
    value = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    return (
        value.strip()
        .lower()
        .replace(" ", "_")
        .replace(".", "")
        .replace("/", "_")
        .replace("-", "_")
    )


def canonicalize_input_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return input events with known aliases renamed to canonical names."""
    renamed = {
        column: INPUT_COLUMN_ALIASES.get(normalize_col(column), normalize_col(column))
        for column in df.columns
    }
    return df.rename(columns=renamed)


def canonicalize_timeline_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return reconstructed timeline with downstream-compatible names."""
    renamed = {
        column: OUTPUT_COLUMN_ALIASES.get(normalize_col(column), normalize_col(column))
        for column in df.columns
    }
    return df.rename(columns=renamed)


def require_columns(df: pd.DataFrame, required: tuple[str, ...], df_name: str) -> None:
    """Validate that all required columns are available."""
    missing = [str(column) for column in required if str(column) not in df.columns]
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes em {df_name}: {missing}")
