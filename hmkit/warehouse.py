"""DuckDB ZSTD Parquet compression, star schema execution, and mart export engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import duckdb
import pandas as pd

from hmkit.config import (
    DB_PATH,
    EXPORT_DIR,
    PARQUET_DIR,
    PARQUET_FILES,
    RAW_FILES,
    SNAPSHOT_PATH,
    SQL_DIR,
)
from hmkit.data_loader import RawDatasetBundle

EXPORT_TABLES = [
    "mart_compression_benchmark",
    "mart_promo_cannibalization",
    "mart_sku_velocity",
    "mart_garment_channel_summary",
    "mart_monthly_omnichannel_trends",
    "mart_postal_hub_summary",
]


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix()


def convert_csv_to_zstd_parquet(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Convert raw H&M CSVs into ZSTD-compressed Parquet files and benchmark savings."""
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    rows = []

    table_specs = [
        (
            "transactions",
            RAW_FILES["transactions"],
            PARQUET_FILES["transactions"],
            "SELECT CAST(t_dat AS DATE) AS t_dat, CAST(customer_id AS VARCHAR) AS customer_id, "
            "CAST(article_id AS BIGINT) AS article_id, CAST(price AS DOUBLE) AS price, "
            "CAST(sales_channel_id AS INTEGER) AS sales_channel_id",
            "ORDER BY t_dat, sales_channel_id, article_id",
        ),
        (
            "articles",
            RAW_FILES["articles"],
            PARQUET_FILES["articles"],
            "SELECT CAST(article_id AS BIGINT) AS article_id, prod_name, product_type_name, "
            "product_group_name, garment_group_name, index_group_name, colour_group_name, "
            "department_name, section_name",
            "ORDER BY article_id",
        ),
        (
            "customers",
            RAW_FILES["customers"],
            PARQUET_FILES["customers"],
            "SELECT CAST(customer_id AS VARCHAR) AS customer_id, CAST(FN AS INTEGER) AS FN, "
            "CAST(Active AS INTEGER) AS Active, club_member_status, fashion_news_frequency, "
            "CAST(age AS INTEGER) AS age, CAST(postal_code AS VARCHAR) AS postal_code",
            "ORDER BY postal_code, customer_id",
        ),
    ]

    for name, csv_path, pq_path, select_sql, order_sql in table_specs:
        con.execute(
            f"""
            COPY (
                {select_sql}
                FROM read_csv_auto('{_sql_path(csv_path)}', header=True)
                {order_sql}
            ) TO '{_sql_path(pq_path)}'
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000);
            """
        )
        row_count = int(
            con.execute(f"SELECT COUNT(*) FROM read_parquet('{_sql_path(pq_path)}')").fetchall()[0][0]
        )
        csv_bytes = csv_path.stat().st_size
        pq_bytes = pq_path.stat().st_size
        savings_pct = round((1.0 - (pq_bytes / csv_bytes)) * 100.0, 2) if csv_bytes > 0 else 0.0
        ratio = round(csv_bytes / pq_bytes, 2) if pq_bytes > 0 else 0.0
        rows.append(
            {
                "table_name": name,
                "row_count": row_count,
                "csv_bytes": csv_bytes,
                "parquet_zstd_bytes": pq_bytes,
                "csv_mb": round(csv_bytes / (1024 * 1024), 3),
                "parquet_zstd_mb": round(pq_bytes / (1024 * 1024), 3),
                "compression_savings_pct": savings_pct,
                "compression_ratio_x": ratio,
            }
        )

    bench_df = pd.DataFrame(rows)
    total_csv = int(bench_df["csv_bytes"].sum())
    total_pq = int(bench_df["parquet_zstd_bytes"].sum())
    total_rows = int(bench_df["row_count"].sum())
    total_row = pd.DataFrame(
        [
            {
                "table_name": "TOTAL",
                "row_count": total_rows,
                "csv_bytes": total_csv,
                "parquet_zstd_bytes": total_pq,
                "csv_mb": round(total_csv / (1024 * 1024), 3),
                "parquet_zstd_mb": round(total_pq / (1024 * 1024), 3),
                "compression_savings_pct": round((1.0 - (total_pq / total_csv)) * 100.0, 2),
                "compression_ratio_x": round(total_csv / total_pq, 2),
            }
        ]
    )
    bench_df = pd.concat([bench_df, total_row], ignore_index=True)

    con.register("_bench_df", bench_df)
    con.execute("CREATE OR REPLACE TABLE mart_compression_benchmark AS SELECT * FROM _bench_df;")
    con.unregister("_bench_df")
    return bench_df


def build_duckdb_warehouse(bundle: RawDatasetBundle) -> Dict[str, Any]:
    """Build ZSTD Parquet files, execute DuckDB SQL marts, export CSVs, and capture snapshot."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)

    if DB_PATH.exists():
        DB_PATH.unlink()

    con = duckdb.connect(str(DB_PATH))
    try:
        bench_df = convert_csv_to_zstd_parquet(con)

        sql_path = SQL_DIR / "duckdb_hm_parquet.sql"
        sql_script = sql_path.read_text(encoding="utf-8").replace(
            "{{PARQUET_DIR}}", _sql_path(PARQUET_DIR)
        )
        con.execute(sql_script)

        # Export all analytical marts to CSV for Tableau Public and Streamlit
        for table_name in EXPORT_TABLES:
            out_csv = EXPORT_DIR / f"{table_name}.csv"
            con.execute(
                f"COPY {table_name} TO '{_sql_path(out_csv)}' (HEADER, DELIMITER ',');"
            )

        snapshot = _compute_snapshot(con, bench_df, bundle.source_mode)
    finally:
        con.close()

    SNAPSHOT_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return snapshot


def _compute_snapshot(
    con: duckdb.DuckDBPyConnection,
    bench_df: pd.DataFrame,
    source_mode: str,
) -> Dict[str, Any]:
    """Query DuckDB marts and Parquet views to build a verified metrics snapshot."""
    tx_stats = con.execute(
        """
        SELECT
            COUNT(*) AS total_transactions,
            COUNT(DISTINCT article_id) AS active_skus,
            COUNT(DISTINCT customer_id) AS active_customers,
            COUNT(*) FILTER (WHERE sales_channel_id = 1) AS store_transactions,
            COUNT(*) FILTER (WHERE sales_channel_id = 2) AS online_transactions,
            ROUND(SUM(price), 2) AS total_revenue_usd,
            ROUND(AVG(price), 2) AS avg_unit_price_usd,
            CAST(MIN(t_dat) AS VARCHAR) AS min_date,
            CAST(MAX(t_dat) AS VARCHAR) AS max_date,
            COUNT(DISTINCT DATE_TRUNC('month', t_dat)) AS active_months
        FROM fct_transactions
        """
    ).fetchall()[0]

    hub_count = int(
        con.execute("SELECT COUNT(DISTINCT postal_code) FROM dim_customers").fetchall()[0][0]
    )

    promo_stats = con.execute(
        """
        SELECT
            COUNT(*) AS promo_events,
            COUNT(DISTINCT postal_code) AS promo_hubs,
            ROUND(AVG(online_lift_pct), 2) AS avg_online_lift_pct,
            ROUND(AVG(store_cannibalization_pct), 2) AS avg_store_change_pct,
            ROUND(AVG(cannibalization_ratio), 4) AS avg_cannibalization_ratio,
            ROUND(SUM(online_unit_lift_15d), 2) AS total_online_unit_lift_15d,
            ROUND(SUM(store_unit_delta_15d), 2) AS total_store_unit_delta_15d,
            ROUND(SUM(net_omnichannel_unit_delta), 2) AS total_net_omnichannel_unit_delta,
            COUNT(*) FILTER (WHERE cannibalization_tier = 'High Cannibalization') AS high_cannibalization_events,
            COUNT(*) FILTER (WHERE cannibalization_tier = 'Moderate Cannibalization') AS moderate_cannibalization_events,
            COUNT(*) FILTER (WHERE cannibalization_tier = 'Neutral / Halo') AS neutral_halo_events
        FROM mart_promo_cannibalization
        """
    ).fetchall()[0]

    cann_only_stats = con.execute(
        """
        SELECT
            COUNT(*) AS cannibalized_events,
            ROUND(AVG(store_cannibalization_pct), 2) AS avg_store_drop_pct,
            ROUND(AVG(cannibalization_ratio), 4) AS avg_cannibalization_ratio
        FROM mart_promo_cannibalization
        WHERE store_cannibalization_pct < -3.0
        """
    ).fetchall()[0]

    vel_rows = con.execute(
        """
        SELECT
            velocity_class,
            COUNT(*) AS sku_count,
            SUM(total_units) AS total_units,
            ROUND(SUM(total_revenue_usd), 2) AS total_revenue_usd,
            ROUND(AVG(velocity_decay_pct), 2) AS avg_velocity_decay_pct,
            ROUND(AVG(peak_28d_units), 2) AS avg_peak_28d_units,
            ROUND(AVG(recent_28d_units), 2) AS avg_recent_28d_units,
            SUM(at_risk_inventory_units) AS at_risk_inventory_units,
            ROUND(SUM(markdown_exposure_usd), 2) AS markdown_exposure_usd
        FROM mart_sku_velocity
        GROUP BY 1
        ORDER BY sku_count DESC
        """
    ).fetchall()

    velocity_breakdown = {}
    total_markdown_exposure = 0.0
    total_at_risk_units = 0
    for row in vel_rows:
        cls_name = row[0]
        total_at_risk_units += int(row[7])
        total_markdown_exposure += float(row[8])
        velocity_breakdown[cls_name] = {
            "sku_count": int(row[1]),
            "total_units": int(row[2]),
            "total_revenue_usd": float(row[3]),
            "avg_velocity_decay_pct": float(row[4]),
            "avg_peak_28d_units": float(row[5]),
            "avg_recent_28d_units": float(row[6]),
            "at_risk_inventory_units": int(row[7]),
            "markdown_exposure_usd": float(row[8]),
        }

    top_garment = con.execute(
        """
        SELECT
            garment_group_name,
            SUM(total_units) AS units,
            ROUND(SUM(total_revenue_usd), 2) AS rev
        FROM mart_garment_channel_summary
        GROUP BY 1
        ORDER BY rev DESC
        LIMIT 5
        """
    ).fetchall()

    bench_records = bench_df.to_dict(orient="records")
    total_bench = [r for r in bench_records if r["table_name"] == "TOTAL"][0]

    total_tx = int(tx_stats[0])
    store_tx = int(tx_stats[3])
    online_tx = int(tx_stats[4])

    return {
        "source_mode": source_mode,
        "dataset": {
            "total_transactions": total_tx,
            "active_skus": int(tx_stats[1]),
            "active_customers": int(tx_stats[2]),
            "postal_code_hubs": hub_count,
            "store_transactions": store_tx,
            "online_transactions": online_tx,
            "store_share_pct": round(store_tx * 100.0 / total_tx, 2),
            "online_share_pct": round(online_tx * 100.0 / total_tx, 2),
            "total_revenue_usd": float(tx_stats[5]),
            "avg_unit_price_usd": float(tx_stats[6]),
            "min_date": tx_stats[7],
            "max_date": tx_stats[8],
            "active_months": int(tx_stats[9]),
        },
        "compression_benchmark": {
            "overall_csv_bytes": int(total_bench["csv_bytes"]),
            "overall_parquet_zstd_bytes": int(total_bench["parquet_zstd_bytes"]),
            "overall_csv_mb": float(total_bench["csv_mb"]),
            "overall_parquet_zstd_mb": float(total_bench["parquet_zstd_mb"]),
            "overall_savings_pct": float(total_bench["compression_savings_pct"]),
            "overall_compression_ratio_x": float(total_bench["compression_ratio_x"]),
            "tables": bench_records,
        },
        "promo_cannibalization": {
            "promo_events": int(promo_stats[0]),
            "promo_hubs": int(promo_stats[1]),
            "avg_online_lift_pct": float(promo_stats[2] or 0.0),
            "avg_store_change_pct": float(promo_stats[3] or 0.0),
            "avg_cannibalization_ratio": float(promo_stats[4] or 0.0),
            "total_online_unit_lift_15d": float(promo_stats[5] or 0.0),
            "total_store_unit_delta_15d": float(promo_stats[6] or 0.0),
            "total_net_omnichannel_unit_delta": float(promo_stats[7] or 0.0),
            "high_cannibalization_events": int(promo_stats[8]),
            "moderate_cannibalization_events": int(promo_stats[9]),
            "neutral_halo_events": int(promo_stats[10]),
            "cannibalized_events_count": int(cann_only_stats[0]),
            "cannibalized_avg_store_drop_pct": float(cann_only_stats[1] or 0.0),
            "cannibalized_avg_ratio": float(cann_only_stats[2] or 0.0),
        },
        "sku_velocity": {
            "total_skus_classified": sum(v["sku_count"] for v in velocity_breakdown.values()),
            "total_at_risk_inventory_units": total_at_risk_units,
            "total_markdown_exposure_usd": round(total_markdown_exposure, 2),
            "classes": velocity_breakdown,
        },
        "top_garment_groups": [
            {"garment_group_name": r[0], "total_units": int(r[1]), "total_revenue_usd": float(r[2])}
            for r in top_garment
        ],
    }
