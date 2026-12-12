"""End-to-end orchestration pipeline for the H&M omnichannel warehouse."""

from __future__ import annotations

import json
from typing import Any, Dict

from hmkit.charts import generate_all_charts
from hmkit.data_loader import load_or_generate_raw_data
from hmkit.warehouse import build_duckdb_warehouse


def run_pipeline(force_regenerate: bool = False) -> Dict[str, Any]:
    """Load/generate raw data, compress to ZSTD Parquet, run DuckDB marts, and build charts."""
    bundle = load_or_generate_raw_data(force_regenerate=force_regenerate)
    snapshot = build_duckdb_warehouse(bundle)
    chart_paths = generate_all_charts()
    snapshot["charts"] = {k: str(v.name) for k, v in chart_paths.items()}
    return snapshot


def main() -> None:
    snapshot = run_pipeline()
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
