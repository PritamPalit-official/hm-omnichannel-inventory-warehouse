"""Streamlit Inventory Velocity & Omnichannel Cannibalization UI for H&M."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from hmkit.config import EXPORT_DIR, ROOT_DIR, SNAPSHOT_PATH, SQL_DIR
from hmkit.pipeline import run_pipeline

st.set_page_config(
    page_title="H&M Omnichannel Inventory & Cannibalization Warehouse",
    page_icon="👗",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def load_warehouse_artifacts():
    if not SNAPSHOT_PATH.exists() or not (EXPORT_DIR / "mart_sku_velocity.csv").exists():
        run_pipeline()
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    bench_df = pd.read_csv(EXPORT_DIR / "mart_compression_benchmark.csv")
    promo_df = pd.read_csv(EXPORT_DIR / "mart_promo_cannibalization.csv")
    sku_df = pd.read_csv(EXPORT_DIR / "mart_sku_velocity.csv")
    garment_df = pd.read_csv(EXPORT_DIR / "mart_garment_channel_summary.csv")
    monthly_df = pd.read_csv(EXPORT_DIR / "mart_monthly_omnichannel_trends.csv")
    hub_df = pd.read_csv(EXPORT_DIR / "mart_postal_hub_summary.csv")
    return snapshot, bench_df, promo_df, sku_df, garment_df, monthly_df, hub_df


snapshot, bench_df, promo_df, sku_df, garment_df, monthly_df, hub_df = load_warehouse_artifacts()

ds = snapshot["dataset"]
comp = snapshot["compression_benchmark"]
promo_snap = snapshot["promo_cannibalization"]
vel_snap = snapshot["sku_velocity"]

st.title("H&M Omnichannel Fashion Inventory Velocity & Cannibalization Warehouse")
st.caption(
    f"ZSTD-Compressed Parquet + DuckDB Out-of-Core Star Schema | "
    f"{ds['min_date']} to {ds['max_date']} ({ds['active_months']} months) | "
    f"Source: `{snapshot['source_mode']}`"
)

# Top KPI strip
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Omnichannel Transactions", f"{ds['total_transactions']:,}", f"{ds['online_share_pct']:.1f}% Online")
c2.metric("Active SKUs & Hubs", f"{ds['active_skus']:,} SKUs", f"{ds['postal_code_hubs']} postal hubs")
c3.metric(
    "ZSTD Parquet Savings",
    f"{comp['overall_savings_pct']:.1f}%",
    f"{comp['overall_csv_mb']:.2f} MB → {comp['overall_parquet_zstd_mb']:.2f} MB",
)
c4.metric(
    "14d Promo Store Impact",
    f"{promo_snap['avg_store_change_pct']:+.1f}%",
    f"{promo_snap['promo_events']} localized promo events",
)
c5.metric(
    "Total Markdown Exposure",
    f"${vel_snap['total_markdown_exposure_usd']:,.0f}",
    f"{vel_snap['total_at_risk_inventory_units']:,} at-risk units",
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "1. ZSTD Storage & Channel Pulse",
        "2. 14-Day Promo Cannibalization",
        "3. SKU Velocity & Markdown Exposure",
        "4. Warehouse SQL & Tableau Spec",
    ]
)

with tab1:
    left, right = st.columns(2)
    with left:
        st.subheader("CSV vs. ZSTD Parquet Compression Benchmark")
        fig_comp = go.Figure()
        fig_comp.add_trace(
            go.Bar(
                name="Raw CSV (MB)",
                x=bench_df["table_name"],
                y=bench_df["csv_mb"],
                marker_color="#94A3B8",
            )
        )
        fig_comp.add_trace(
            go.Bar(
                name="ZSTD Parquet (MB)",
                x=bench_df["table_name"],
                y=bench_df["parquet_zstd_mb"],
                marker_color="#0F172A",
            )
        )
        fig_comp.update_layout(barmode="group", height=380, yaxis_title="Size (MB)")
        st.plotly_chart(fig_comp, use_container_width=True)
        st.dataframe(bench_df, use_container_width=True, hide_index=True)

    with right:
        st.subheader("24-Month Physical Store vs. Online Velocity")
        fig_m = px.line(
            monthly_df,
            x="sales_month",
            y="total_units",
            color="channel_name",
            markers=True,
            color_discrete_map={"Physical Store": "#0F172A", "Online": "#E11D48"},
            height=380,
        )
        fig_m.update_layout(xaxis_title="Month", yaxis_title="Units Sold")
        st.plotly_chart(fig_m, use_container_width=True)

        garment_agg = (
            garment_df.groupby(["garment_group_name", "channel_name"], as_index=False)["total_revenue_usd"]
            .sum()
            .sort_values("total_revenue_usd", ascending=False)
        )
        fig_g = px.bar(
            garment_agg,
            x="garment_group_name",
            y="total_revenue_usd",
            color="channel_name",
            barmode="stack",
            color_discrete_map={"Physical Store": "#0F172A", "Online": "#E11D48"},
            height=330,
            title="Revenue by Garment Group & Channel",
        )
        fig_g.update_layout(xaxis_title="", yaxis_title="Revenue ($)")
        st.plotly_chart(fig_g, use_container_width=True)

with tab2:
    st.subheader("14-Day Postal-Code Online Promo Cannibalization ([0, +14] vs. [-28, -1] Baseline)")
    f1, f2 = st.columns([2, 1])
    with f1:
        selected_tiers = st.multiselect(
            "Filter Cannibalization Tier",
            options=["High Cannibalization", "Moderate Cannibalization", "Neutral / Halo"],
            default=["High Cannibalization", "Moderate Cannibalization", "Neutral / Halo"],
        )
    with f2:
        min_lift = st.slider("Min Online Promo Lift (%)", min_value=0, max_value=300, value=25, step=10)

    filtered_promo = promo_df[
        (promo_df["cannibalization_tier"].isin(selected_tiers))
        & (promo_df["online_lift_pct"] >= min_lift)
    ]

    p_col1, p_col2, p_col3, p_col4 = st.columns(4)
    p_col1.metric("Filtered Promo Events", f"{len(filtered_promo):,}")
    p_col2.metric(
        "Mean Online Lift",
        f"{filtered_promo['online_lift_pct'].mean():+.1f}%" if len(filtered_promo) else "0.0%",
    )
    p_col3.metric(
        "Mean Store Change",
        f"{filtered_promo['store_cannibalization_pct'].mean():+.1f}%" if len(filtered_promo) else "0.0%",
    )
    p_col4.metric(
        "Net Unit Delta (15d)",
        f"{filtered_promo['net_omnichannel_unit_delta'].sum():+,.0f}" if len(filtered_promo) else "0",
    )

    fig_p = px.scatter(
        filtered_promo,
        x="online_lift_pct",
        y="store_cannibalization_pct",
        color="cannibalization_tier",
        size="campaign_online_15d",
        hover_data=[
            "postal_code",
            "promo_start_date",
            "cannibalization_ratio",
            "net_omnichannel_unit_delta",
        ],
        color_discrete_map={
            "High Cannibalization": "#DC2626",
            "Moderate Cannibalization": "#F59E0B",
            "Neutral / Halo": "#10B981",
        },
        height=430,
    )
    fig_p.add_hline(y=0, line_dash="dash", line_color="#334155")
    fig_p.add_hline(y=-15, line_dash="dot", line_color="#DC2626")
    fig_p.update_layout(
        xaxis_title="Online Promo Lift (%)",
        yaxis_title="Physical Store Unit Change (%)",
    )
    st.plotly_chart(fig_p, use_container_width=True)

    st.markdown("**Promo Events & Postal Hub Cannibalization Detail**")
    st.dataframe(
        filtered_promo.sort_values("store_cannibalization_pct").head(50),
        use_container_width=True,
        hide_index=True,
    )

with tab3:
    st.subheader("SKU Sell-Through & Rolling 28-Day Dead-Stock Decay")
    s1, s2, s3 = st.columns(3)
    with s1:
        sel_classes = st.multiselect(
            "Velocity Class",
            options=["Fast-Turn Core", "Seasonal Peak", "Long-Tail Markdown Candidates"],
            default=["Fast-Turn Core", "Seasonal Peak", "Long-Tail Markdown Candidates"],
        )
    with s2:
        sel_index = st.multiselect(
            "Index Group",
            options=sorted(sku_df["index_group_name"].unique().tolist()),
            default=sorted(sku_df["index_group_name"].unique().tolist()),
        )
    with s3:
        sel_garment = st.multiselect(
            "Garment Group",
            options=sorted(sku_df["garment_group_name"].unique().tolist()),
            default=sorted(sku_df["garment_group_name"].unique().tolist()),
        )

    f_sku = sku_df[
        (sku_df["velocity_class"].isin(sel_classes))
        & (sku_df["index_group_name"].isin(sel_index))
        & (sku_df["garment_group_name"].isin(sel_garment))
    ]

    k1, k2, k3 = st.columns(3)
    k1.metric("Filtered SKUs", f"{len(f_sku):,}")
    k2.metric("Mean Velocity Decay", f"{f_sku['velocity_decay_pct'].mean():.1f}%" if len(f_sku) else "0.0%")
    k3.metric(
        "Filtered Markdown Exposure",
        f"${f_sku['markdown_exposure_usd'].sum():,.2f}" if len(f_sku) else "$0.00",
    )

    fig_s = px.scatter(
        f_sku,
        x="peak_28d_units",
        y="recent_28d_units",
        color="velocity_class",
        size="markdown_exposure_usd",
        hover_data=[
            "article_id",
            "prod_name",
            "garment_group_name",
            "first_sale_date",
            "days_since_last_sale",
            "velocity_decay_pct",
        ],
        color_discrete_map={
            "Fast-Turn Core": "#0F766E",
            "Seasonal Peak": "#2563EB",
            "Long-Tail Markdown Candidates": "#E11D48",
        },
        height=440,
    )
    fig_s.update_layout(
        xaxis_title="Peak Rolling 28-Day Velocity (Units)",
        yaxis_title="Recent 28-Day Velocity (Units)",
    )
    st.plotly_chart(fig_s, use_container_width=True)

    st.markdown("**Top Markdown Exposure Candidates**")
    st.dataframe(
        f_sku.sort_values("markdown_exposure_usd", ascending=False).head(50),
        use_container_width=True,
        hide_index=True,
    )

with tab4:
    st.subheader("Warehouse DDL & Analytical SQL")
    sql_choice = st.radio(
        "Select SQL Artifact",
        ["DuckDB ZSTD Parquet SQL", "BigQuery Partitioned & Clustered DDL"],
        horizontal=True,
    )
    if sql_choice == "DuckDB ZSTD Parquet SQL":
        st.code((SQL_DIR / "duckdb_hm_parquet.sql").read_text(encoding="utf-8"), language="sql")
    else:
        st.code((SQL_DIR / "bigquery_hm_warehouse.sql").read_text(encoding="utf-8"), language="sql")
