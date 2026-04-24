#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import DatasetConfig
from .pipeline import build_run_summary, run_reconstruction_pipeline
from .text_utils import parse_alias_map


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface parser."""
    parser = argparse.ArgumentParser(
        description="Reconstruct status timelines from sparse status-change events."
    )

    parser.add_argument("--input", type=Path, default=None, help="Input file path: .xlsx, .xls, .csv or .parquet.")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory.")
    parser.add_argument("--sheet-name", default=None, help="Excel sheet name.")

    parser.add_argument("--csv-sep", default=None, help="CSV separator. Default: comma.")
    parser.add_argument("--csv-encoding", default=None, help="CSV encoding, e.g. utf-8 or latin1.")
    parser.add_argument("--csv-decimal", default=None, help="CSV decimal separator. Default: dot.")
    parser.add_argument("--csv-low-memory", action="store_true", help="Use pandas low_memory=True for CSV input.")

    parser.add_argument("--id-col", default=None, help="Individual ID column.")
    parser.add_argument("--datetime-col", default=None, help="Event datetime column.")
    parser.add_argument("--status-col", default=None, help="Current status column.")
    parser.add_argument("--previous-status-col", default=None, help="Previous status column.")
    parser.add_argument("--next-status-col", default=None, help="Next status column.")
    parser.add_argument("--output-datetime-col", default=None, help="Datetime column name in the final timeline, e.g. data_hora.")

    parser.add_argument("--analysis-start", default=None, help="Reconstruction start datetime.")
    parser.add_argument("--analysis-end", default=None, help="Reconstruction end datetime.")
    parser.add_argument("--freq", default=None, help="Temporal resolution, e.g. D, h, 30min.")
    parser.add_argument("--inclusive", choices=["both", "left", "right", "neither"], default=None, help="Inclusiveness for final closed intervals.")

    parser.add_argument(
        "--valid-status",
        action="append",
        dest="valid_statuses",
        default=None,
        help="Repeat to provide multiple valid canonical statuses.",
    )
    parser.add_argument(
        "--status-alias",
        action="append",
        dest="status_aliases",
        default=None,
        help="Status alias in raw=canonical form. Example: observação=Observacao. Can be repeated.",
    )

    parser.add_argument(
        "--conflict-policy",
        choices=["flag", "keep_first", "keep_last", "drop_all_conflicts"],
        default=None,
        help="Policy for same-individual, same-timestamp conflicting statuses.",
    )
    parser.add_argument("--fail-on-conflicts", action="store_true", help="Stop execution if same-timestamp conflicting statuses are found.")
    parser.add_argument("--fail-on-errors", action="store_true", help="Stop execution if any error-level issue is found.")

    parser.add_argument("--normalize-columns", action="store_true", help="Normalize input column names.")
    parser.add_argument("--no-normalize-columns", action="store_true", help="Do not normalize input column names.")
    parser.add_argument("--normalize-datetimes", action="store_true", help="Normalize event datetimes to midnight.")
    parser.add_argument("--no-normalize-status-values", action="store_true", help="Disable status value normalization/alias mapping.")
    parser.add_argument("--fill-before-first-event", action="store_true", help="Fill before first event with unknown status.")
    parser.add_argument("--unknown-status-label", default=None, help="Label used before first event when filling is enabled.")
    parser.add_argument("--no-infer-until-analysis-end", action="store_true", help="Do not extend last status until analysis end.")
    parser.add_argument("--sort-additional-col", action="append", dest="sort_additional_cols", default=None, help="Extra tie-breaker sorting column. Can be repeated.")
    parser.add_argument("--prefix", default=None, help="Prefix for output file names.")

    parser.add_argument("--log-level", default=None, choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], help="Logging level.")
    parser.add_argument("--log-file", type=Path, default=None, help="Optional log file path.")

    return parser


def config_from_args(args: argparse.Namespace) -> DatasetConfig:
    """Create DatasetConfig from parsed CLI args."""
    default_cfg = DatasetConfig()
    update: dict = {}

    mapping = {
        "input": "saude_path",
        "output_dir": "output_dir",
        "sheet_name": "sheet_name",
        "csv_sep": "csv_sep",
        "csv_encoding": "csv_encoding",
        "csv_decimal": "csv_decimal",
        "id_col": "id_col",
        "datetime_col": "datetime_col",
        "status_col": "status_col",
        "previous_status_col": "previous_status_col",
        "next_status_col": "next_status_col",
        "output_datetime_col": "output_datetime_col",
        "analysis_start": "start_datetime",
        "analysis_end": "end_datetime",
        "freq": "datetime_freq",
        "inclusive": "inclusive",
        "valid_statuses": "valid_statuses",
        "conflict_policy": "conflict_policy",
        "unknown_status_label": "unknown_status_label",
        "sort_additional_cols": "sort_additional_cols",
        "prefix": "prefix",
        "log_level": "log_level",
        "log_file": "log_file",
    }

    for arg_name, cfg_name in mapping.items():
        value = getattr(args, arg_name)
        if value is not None:
            update[cfg_name] = value

    if args.csv_low_memory:
        update["csv_low_memory"] = True
    if args.fail_on_conflicts:
        update["fail_on_conflicts"] = True
    if args.fail_on_errors:
        update["fail_on_errors"] = True
    if args.normalize_columns:
        update["normalize_columns"] = True
    if args.no_normalize_columns:
        update["normalize_columns"] = False
    if args.normalize_datetimes:
        update["normalize_datetimes"] = True
    if args.no_normalize_status_values:
        update["normalize_status_values"] = False
    if args.fill_before_first_event:
        update["fill_before_first_event"] = True
    if args.no_infer_until_analysis_end:
        update["no_infer_until_analysis_end"] = True
    if args.status_aliases is not None:
        update["status_aliases"] = parse_alias_map(args.status_aliases)

    return default_cfg.model_copy(update=update)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    cfg = config_from_args(args)
    result = run_reconstruction_pipeline(cfg)
    summary = build_run_summary(cfg, result)

    print("[INFO] Reconstruction finished successfully.")
    print(f"[INFO] Input file: {cfg.saude_path}")
    print(f"[INFO] Output directory: {cfg.output_dir}")
    print(f"[INFO] Final parquet dataset: {cfg.dataset_path}")
    print(f"[INFO] Final csv dataset: {cfg.dataset_csv_path}")
    print(json.dumps(summary["row_counts"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
