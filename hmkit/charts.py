"""Publication-quality Matplotlib charts for the H&M omnichannel warehouse."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import duckdb
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from hmkit.config import DB_PATH, IMAGES_DIR

# Prevent '$' in currency labels from triggering matplotlib mathtext parsing
plt.rcParams["text.parse_math"] = False
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Helvetica"]
plt.rcParams["axes.edgecolor"] = "#CBD5E1"
plt.rcParams["axes.linewidth"] = 0.8


def generate_all_charts(db_path: Path = DB_PATH, images_dir: Path = IMAGES_DIR) -> Dict[str, Path]:
    """Read DuckDB marts and generate all three verified PNG visual readouts."""
    images_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        bench_df = con.execute("SELECT * FROM mart_compression_benchmark").fetchdf()
        monthly_df = con.execute(
            "SELECT * FROM mart_monthly_omnichannel_trends ORDER BY sales_month, channel_name"
        ).fetchdf()
        promo_df = con.execute("SELECT * FROM mart_promo_cannibalization").fetchdf()
        sku_df = con.execute("SELECT * FROM mart_sku_velocity").fetchdf()
    finally:
        con.close()

    outputs = {
        "compression_and_trends": _plot_compression_and_trends(
            bench_df, monthly_df, images_dir / "zstd_compression_and_omnichannel_trends.png"
        ),
        "promo_cannibalization": _plot_promo_cannibalization(
            promo_df, images_dir / "postal_promo_cannibalization.png"
        ),
        "sku_velocity_decay": _plot_sku_velocity_decay(
            sku_df, images_dir / "sku_velocity_deadstock_decay.png"
        ),
    }
    return outputs


def _plot_compression_and_trends(
    bench_df: pd.DataFrame, monthly_df: pd.DataFrame, out_path: Path
) -> Path:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.5, 6.2), dpi=160)
    fig.patch.set_facecolor("#FFFFFF")

    # Left Panel: CSV vs ZSTD Parquet Footprint
    order = ["transactions", "customers", "articles", "TOTAL"]
    bdf = bench_df.set_index("table_name").reindex(order).reset_index()
    y = np.arange(len(bdf))
    height = 0.36

    ax1.barh(y + height / 2, bdf["csv_mb"], height=height, color="#94A3B8", label="Raw CSV (MB)")
    ax1.barh(
        y - height / 2,
        bdf["parquet_zstd_mb"],
        height=height,
        color="#0F172A",
        label="ZSTD Parquet (MB)",
    )

    max_mb = float(bdf["csv_mb"].max())
    for idx, row in bdf.iterrows():
        csv_v = float(row["csv_mb"])
        pq_v = float(row["parquet_zstd_mb"])
        sav = float(row["compression_savings_pct"])
        ratio = float(row["compression_ratio_x"])
        ax1.text(
            csv_v + max_mb * 0.015,
            idx + height / 2,
            f"{csv_v:.2f} MB",
            va="center",
            fontsize=9,
            color="#475569",
        )
        ax1.text(
            pq_v + max_mb * 0.015,
            idx - height / 2,
            f"{pq_v:.2f} MB (-{sav:.1f}%, {ratio:.1f}x)",
            va="center",
            fontsize=9,
            fontweight="bold",
            color="#0F172A",
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([t.upper() if t == "TOTAL" else t.title() for t in bdf["table_name"]], fontsize=10)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max_mb * 1.48)
    ax1.set_xlabel("Storage Footprint (MB)", fontsize=10, fontweight="bold")
    ax1.set_title("ZSTD Parquet Compression vs. Raw CSV", fontsize=12, fontweight="bold", pad=12)
    ax1.grid(axis="x", linestyle="--", alpha=0.35)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="center right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0")

    # Right Panel: 24-Month Omnichannel Unit Velocity
    mdf = monthly_df.copy()
    mdf["sales_month"] = pd.to_datetime(mdf["sales_month"])
    palette = {"Physical Store": "#0F172A", "Online": "#E11D48"}
    for chan in ["Physical Store", "Online"]:
        sub = mdf[mdf["channel_name"] == chan].sort_values("sales_month")
        ax2.plot(
            sub["sales_month"],
            sub["total_units"],
            marker="o",
            markersize=4.5,
            linewidth=2.3,
            color=palette[chan],
            label=chan,
        )

    ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))
    ax2.set_ylabel("Monthly Units Sold", fontsize=10, fontweight="bold")
    ax2.set_title("24-Month Omnichannel Velocity: Store vs. Online", fontsize=12, fontweight="bold", pad=12)
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper left", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0")

    fig.suptitle(
        "H&M Omnichannel Warehouse: ZSTD Parquet Storage Efficiency & 24-Month Channel Pulse",
        fontsize=13.5,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def _plot_promo_cannibalization(promo_df: pd.DataFrame, out_path: Path) -> Path:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.5, 6.2), dpi=160)
    fig.patch.set_facecolor("#FFFFFF")

    tier_colors = {
        "High Cannibalization": "#DC2626",
        "Moderate Cannibalization": "#F59E0B",
        "Neutral / Halo": "#10B981",
    }
    tier_order = ["High Cannibalization", "Moderate Cannibalization", "Neutral / Halo"]

    # Left Panel: Scatter of Online Lift % vs Store Change %
    for tier in tier_order:
        sub = promo_df[promo_df["cannibalization_tier"] == tier]
        if len(sub) == 0:
            continue
        ax1.scatter(
            sub["online_lift_pct"],
            sub["store_cannibalization_pct"],
            s=np.clip(sub["campaign_online_15d"] * 1.4, 35, 220),
            color=tier_colors[tier],
            alpha=0.80,
            edgecolors="#FFFFFF",
            linewidth=0.7,
            label=f"{tier} (n={len(sub)})",
        )

    ax1.axhline(0.0, color="#334155", linestyle="--", linewidth=1.1)
    ax1.axhline(-15.0, color="#DC2626", linestyle=":", linewidth=1.1)
    y_min, y_max = ax1.get_ylim()
    ax1.set_ylim(y_min, y_max + 15)
    x_min, x_max = ax1.get_xlim()
    ax1.text(
        x_max - (x_max - x_min) * 0.02,
        1.5,
        "Store Baseline (0%)",
        ha="right",
        va="bottom",
        fontsize=8.5,
        color="#334155",
    )
    ax1.text(
        x_max - (x_max - x_min) * 0.02,
        -16.5,
        "High Cannibalization (-15%)",
        ha="right",
        va="top",
        fontsize=8.5,
        color="#DC2626",
    )

    ax1.set_xlabel("Online Promo Lift vs. 28d Baseline (%)", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Physical Store Unit Change in [0, +14d] (%)", fontsize=10, fontweight="bold")
    ax1.set_title("Postal-Code Promo Lift vs. Store Displacement", fontsize=12, fontweight="bold", pad=12)
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=9)

    # Right Panel: Tier Breakdown (Avg Store Change % & Net Unit Delta)
    summary = (
        promo_df.groupby("cannibalization_tier", as_index=False)
        .agg(
            events=("postal_code", "count"),
            avg_online_lift=("online_lift_pct", "mean"),
            avg_store_change=("store_cannibalization_pct", "mean"),
            net_unit_delta=("net_omnichannel_unit_delta", "sum"),
        )
    )
    summary["order"] = summary["cannibalization_tier"].map({t: i for i, t in enumerate(tier_order)})
    summary = summary.sort_values("order").reset_index(drop=True)

    x = np.arange(len(summary))
    width = 0.36
    bars1 = ax2.bar(
        x - width / 2,
        summary["avg_online_lift"],
        width=width,
        color="#0F172A",
        label="Avg Online Lift (%)",
    )
    bars2 = ax2.bar(
        x + width / 2,
        summary["avg_store_change"],
        width=width,
        color=[tier_colors[t] for t in summary["cannibalization_tier"]],
        label="Avg Store Change (% by tier)",
    )
    ax2.axhline(0.0, color="#334155", linewidth=0.9)

    for b in bars1:
        h = b.get_height()
        ax2.text(
            b.get_x() + b.get_width() / 2,
            h + 3.0,
            f"+{h:.1f}%",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
            color="#0F172A",
        )
    for b in bars2:
        h = b.get_height()
        va = "bottom" if h >= 0 else "top"
        offset = 3.0 if h >= 0 else -3.0
        sign = "+" if h > 0 else ""
        ax2.text(
            b.get_x() + b.get_width() / 2,
            h + offset,
            f"{sign}{h:.1f}%",
            ha="center",
            va=va,
            fontsize=9,
            fontweight="bold",
            color="#1E293B",
        )

    y_lo, y_hi = ax2.get_ylim()
    ax2.set_ylim(y_lo - 18, y_hi + 22)
    ax2.set_xticks(x)
    ax2.set_xticklabels(
        [
            f"{row['cannibalization_tier']}\n(n={int(row['events'])}, Net: {row['net_unit_delta']:+,.0f} u)"
            for _, row in summary.iterrows()
        ],
        fontsize=9,
    )
    ax2.set_ylabel("Mean 14-Day Window Change vs. Baseline (%)", fontsize=10, fontweight="bold")
    ax2.set_title("Channel Elasticity & Net Unit Impact by Tier", fontsize=12, fontweight="bold", pad=12)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=9)

    fig.suptitle(
        "14-Day Postal-Code Online Promo Cannibalization ([0, +14] Campaign vs. [-28, -1] Baseline)",
        fontsize=13.5,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def _plot_sku_velocity_decay(sku_df: pd.DataFrame, out_path: Path) -> Path:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.5, 6.2), dpi=160)
    fig.patch.set_facecolor("#FFFFFF")

    class_order = ["Fast-Turn Core", "Seasonal Peak", "Long-Tail Markdown Candidates"]
    short_labels = ["Fast-Turn\nCore", "Seasonal\nPeak", "Long-Tail\nMarkdown"]
    class_colors = {
        "Fast-Turn Core": "#0F766E",
        "Seasonal Peak": "#2563EB",
        "Long-Tail Markdown Candidates": "#E11D48",
    }

    agg = (
        sku_df.groupby("velocity_class", as_index=False)
        .agg(
            sku_count=("article_id", "count"),
            markdown_exposure_usd=("markdown_exposure_usd", "sum"),
            avg_decay=("velocity_decay_pct", "mean"),
        )
        .set_index("velocity_class")
        .reindex(class_order)
        .reset_index()
    )

    x = np.arange(len(agg))
    width = 0.38
    ax1_twin = ax1.twinx()

    b1 = ax1.bar(
        x - width / 2,
        agg["sku_count"],
        width=width,
        color=[class_colors[c] for c in agg["velocity_class"]],
        alpha=0.90,
        label="SKU Count",
    )
    b2 = ax1_twin.bar(
        x + width / 2,
        agg["markdown_exposure_usd"] / 1000.0,
        width=width,
        color="#334155",
        alpha=0.75,
        label="Markdown Exposure ($K)",
    )

    for b, (_, row) in zip(b1, agg.iterrows()):
        h = b.get_height()
        ax1.text(
            b.get_x() + b.get_width() / 2,
            h + 25,
            f"{int(h):,}\nSKUs",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#0F172A",
        )
    for b, (_, row) in zip(b2, agg.iterrows()):
        h = b.get_height()
        ax1_twin.text(
            b.get_x() + b.get_width() / 2,
            h + max(agg["markdown_exposure_usd"] / 1000.0) * 0.02,
            f"${h:,.1f}K\n({row['avg_decay']:.0f}% decay)",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#334155",
        )

    ax1.set_ylim(0, float(agg["sku_count"].max()) * 1.32)
    ax1_twin.set_ylim(0, float((agg["markdown_exposure_usd"] / 1000.0).max()) * 1.32)
    ax1.set_xticks(x)
    ax1.set_xticklabels(short_labels, fontsize=10, fontweight="bold")
    ax1.set_ylabel("Active SKU Count", fontsize=10, fontweight="bold")
    ax1_twin.set_ylabel("Markdown Exposure ($ Thousands)", fontsize=10, fontweight="bold")
    ax1.set_title("SKU Classification & Markdown Exposure Sizing", fontsize=12, fontweight="bold", pad=12)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.spines["top"].set_visible(False)
    ax1_twin.spines["top"].set_visible(False)
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax1_twin.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper left", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8.5)

    # Right Panel: Peak 28d vs Recent 28d Velocity Scatter
    for cls in class_order:
        sub = sku_df[sku_df["velocity_class"] == cls]
        # Deterministic jitter on integer units for clean visual density without hiding points
        rng = np.random.default_rng(42)
        px = sub["peak_28d_units"].to_numpy() + rng.uniform(-0.22, 0.22, size=len(sub))
        ry = sub["recent_28d_units"].to_numpy() + rng.uniform(-0.18, 0.18, size=len(sub))
        ax2.scatter(
            px,
            ry,
            s=18,
            alpha=0.45,
            color=class_colors[cls],
            edgecolors="none",
            label=f"{cls} (n={len(sub):,})",
        )

    max_peak = float(np.percentile(sku_df["peak_28d_units"], 99.5))
    line_x = np.linspace(0, max_peak, 100)
    ax2.plot(line_x, line_x, linestyle="--", color="#334155", linewidth=1.2, label="100% Retention (Peak = Recent)")
    ax2.plot(line_x, 0.35 * line_x, linestyle=":", color="#DC2626", linewidth=1.3, label="Dead-Stock Threshold (35% of Peak)")

    ax2.set_xlim(0, max_peak * 1.05)
    ax2.set_ylim(-0.6, max(float(sku_df["recent_28d_units"].quantile(0.995)) * 1.15, max_peak * 0.72))
    ax2.set_xlabel("Peak Rolling 28-Day Unit Velocity", fontsize=10, fontweight="bold")
    ax2.set_ylabel("Recent 28-Day Unit Velocity", fontsize=10, fontweight="bold")
    ax2.set_title("Rolling 28-Day Sell-Through & Dead-Stock Decay", fontsize=12, fontweight="bold", pad=12)
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8.2)

    fig.suptitle(
        "SKU Sell-Through Velocity & Dead-Stock Decay Across 3,500 Active H&M SKUs",
        fontsize=13.5,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path
