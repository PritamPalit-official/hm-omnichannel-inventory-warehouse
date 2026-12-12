"""Automated pytest suite for the H&M omnichannel ZSTD Parquet warehouse."""

from __future__ import annotations

import json

import duckdb
import pandas as pd

from hmkit.config import (
    DB_PATH,
    EXPORT_DIR,
    IMAGES_DIR,
    N_CUSTOMERS,
    N_POSTAL_CODES,
    N_SKUS,
    N_TRANSACTIONS,
    PARQUET_FILES,
    SNAPSHOT_PATH,
    SQL_DIR,
)
from hmkit.pipeline import run_pipeline


def _ensure_built() -> dict:
    if not SNAPSHOT_PATH.exists() or not DB_PATH.exists():
        return run_pipeline()
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def test_raw_and_zstd_parquet_compression():
    snapshot = _ensure_built()
    assert snapshot["dataset"]["total_transactions"] == N_TRANSACTIONS
    assert snapshot["dataset"]["active_skus"] == N_SKUS
    assert snapshot["dataset"]["postal_code_hubs"] == N_POSTAL_CODES
    assert snapshot["dataset"]["active_months"] == 24

    for name, pq_path in PARQUET_FILES.items():
        assert pq_path.exists(), f"Missing ZSTD Parquet file for {name}: {pq_path}"
        assert pq_path.stat().st_size > 0

    comp = snapshot["compression_benchmark"]
    assert comp["overall_csv_bytes"] > comp["overall_parquet_zstd_bytes"]
    assert comp["overall_savings_pct"] > 40.0


def test_duckdb_out_of_core_star_schema():
    _ensure_built()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        tx_cnt = con.execute("SELECT COUNT(*) FROM fct_transactions").fetchone()[0]
        art_cnt = con.execute("SELECT COUNT(*) FROM dim_articles").fetchone()[0]
        cust_cnt = con.execute("SELECT COUNT(*) FROM dim_customers").fetchone()[0]
        channels = {
            r[0]
            for r in con.execute("SELECT DISTINCT sales_channel_id FROM fct_transactions").fetchall()
        }
    finally:
        con.close()

    assert tx_cnt == N_TRANSACTIONS
    assert art_cnt == N_SKUS
    assert cust_cnt == N_CUSTOMERS
    assert channels == {1, 2}


def test_promo_cannibalization_mart():
    snapshot = _ensure_built()
    promo = pd.read_csv(EXPORT_DIR / "mart_promo_cannibalization.csv")
    assert len(promo) >= 30
    assert {"High Cannibalization", "Moderate Cannibalization", "Neutral / Halo"}.issubset(
        set(promo["cannibalization_tier"].unique())
    )
    # Promo launches must show strong online lift and measurable store cannibalization in treated hubs
    assert promo["online_lift_pct"].mean() > 50.0
    assert snapshot["promo_cannibalization"]["high_cannibalization_events"] >= 10
    assert (promo["cannibalization_ratio"] >= 0.0).all()


def test_sku_velocity_and_markdown_exposure():
    snapshot = _ensure_built()
    sku_df = pd.read_csv(EXPORT_DIR / "mart_sku_velocity.csv")
    assert len(sku_df) == N_SKUS
    expected_classes = {
        "Fast-Turn Core",
        "Seasonal Peak",
        "Long-Tail Markdown Candidates",
    }
    assert set(sku_df["velocity_class"].unique()) == expected_classes

    cls_counts = sku_df["velocity_class"].value_counts().to_dict()
    for cls_name in expected_classes:
        assert cls_counts[cls_name] >= 300, f"Unexpectedly low SKU count for {cls_name}"

    # Long-Tail Markdown Candidates must carry the largest share of markdown exposure
    exposure_by_cls = sku_df.groupby("velocity_class")["markdown_exposure_usd"].sum()
    assert exposure_by_cls["Long-Tail Markdown Candidates"] > exposure_by_cls["Fast-Turn Core"]
    assert exposure_by_cls["Long-Tail Markdown Candidates"] > exposure_by_cls["Seasonal Peak"]
    assert snapshot["sku_velocity"]["total_markdown_exposure_usd"] > 0


def test_sql_and_visual_artifacts_present():
    _ensure_built()
    bq_sql = (SQL_DIR / "bigquery_hm_warehouse.sql").read_text(encoding="utf-8")
    duck_sql = (SQL_DIR / "duckdb_hm_parquet.sql").read_text(encoding="utf-8")
    warehouse_py = (SQL_DIR.parent / "hmkit" / "warehouse.py").read_text(encoding="utf-8")

    assert "PARTITION BY DATE_TRUNC(t_dat, MONTH)" in bq_sql
    assert "CLUSTER BY sales_channel_id, article_id" in bq_sql
    assert "FIRST_VALUE" in bq_sql and "FIRST_VALUE" in duck_sql
    assert "COMPRESSION ZSTD" in warehouse_py

    for img_name in [
        "zstd_compression_and_omnichannel_trends.png",
        "postal_promo_cannibalization.png",
        "sku_velocity_deadstock_decay.png",
    ]:
        p = IMAGES_DIR / img_name
        assert p.exists() and p.stat().st_size > 10_000
