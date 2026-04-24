from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd


def read_table(
    path: Path,
    *,
    sheet_name: Optional[str] = None,
    csv_sep: str = ",",
    csv_encoding: Optional[str] = None,
    csv_decimal: str = ".",
    csv_low_memory: bool = False,
) -> pd.DataFrame:
    """Read an input table based on its extension.

    Supported formats are Excel, CSV and Parquet.
    """
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()

    if suffix in {".xlsx", ".xls"}:
        selected_sheet = 0 if sheet_name is None else sheet_name
        return pd.read_excel(path, sheet_name=selected_sheet)

    if suffix == ".csv":
        return pd.read_csv(
            path,
            sep=csv_sep,
            encoding=csv_encoding,
            decimal=csv_decimal,
            low_memory=csv_low_memory,
        )

    if suffix == ".parquet":
        return pd.read_parquet(path)

    raise ValueError(
        f"Unsupported input format: {suffix}. Use .xlsx, .xls, .csv or .parquet."
    )


def validate_columns(df: pd.DataFrame, required_columns: list[str]) -> None:
    """Validate that all required columns exist in a DataFrame."""
    missing = [col for col in required_columns if col and col not in df.columns]
    if missing:
        raise ValueError(
            f"Missing required columns in input data: {missing}\n"
            f"Available columns: {list(df.columns)}"
        )


def save_dataframe(df: pd.DataFrame, path: Path) -> None:
    """Save a DataFrame using CSV or Parquet based on file extension."""
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        df.to_parquet(path, index=False)
    elif suffix == ".csv":
        df.to_csv(path, index=False)
    else:
        raise ValueError(f"Unsupported output format: {suffix}")
