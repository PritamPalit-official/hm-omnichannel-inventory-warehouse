"""Data loading and deterministic H&M omnichannel dataset generator."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from hmkit.config import (
    END_DATE,
    N_CUSTOMERS,
    N_POSTAL_CODES,
    N_SKUS,
    N_TRANSACTIONS,
    RAW_DIR,
    RAW_FILES,
    SEED,
    START_DATE,
)

INDEX_GROUPS = [
    ("Ladieswear", 0.42),
    ("Menswear", 0.22),
    ("Divided", 0.16),
    ("Baby/Children", 0.12),
    ("Sport", 0.08),
]

GARMENT_SPECS = [
    ("Jersey Basic", "T-shirt", "Garment Upper body", 14.99, "Core"),
    ("Jersey Fancy", "Top", "Garment Upper body", 24.99, "Core"),
    ("Under-, Nightwear", "Bra", "Underwear", 19.99, "Core"),
    ("Socks and Tights", "Socks", "Socks & Tights", 9.99, "Core"),
    ("Trousers", "Trousers", "Garment Lower body", 39.99, "Core"),
    ("Shirts", "Shirt", "Garment Upper body", 34.99, "Core"),
    ("Knitwear", "Sweater", "Garment Upper body", 44.99, "Winter"),
    ("Outerwear", "Jacket", "Garment Upper body", 79.99, "Winter"),
    ("Dresses Ladies", "Dress", "Garment Full body", 49.99, "Summer"),
    ("Shorts", "Shorts", "Garment Lower body", 27.99, "Summer"),
    ("Swimwear", "Swimsuit", "Swimwear", 29.99, "Summer"),
    ("Skirts", "Skirt", "Garment Lower body", 32.99, "Summer"),
    ("Blouses", "Blouse", "Garment Upper body", 34.99, "Trend"),
    ("Accessories", "Bag", "Accessories", 22.99, "Trend"),
    ("Shoes", "Sneakers", "Shoes", 54.99, "Trend"),
]

COLOUR_GROUPS = [
    "Black",
    "White",
    "Dark Blue",
    "Beige",
    "Grey",
    "Light Pink",
    "Green",
    "Red",
    "Dark Red",
    "Light Blue",
    "Yellow",
    "Off White",
]

SECTIONS = [
    "Womens Everyday Basics",
    "Womens Trend",
    "Menswear Basics",
    "Divided Projects",
    "H&M+ Curve",
    "Kids Essentials",
    "H&M Move Sport",
]

SYNTHETIC_MARKER = RAW_DIR / ".synthetic_seed_42.marker"


@dataclass(frozen=True)
class RawDatasetBundle:
    """Loaded raw H&M tables and metadata about their provenance."""

    articles: pd.DataFrame
    customers: pd.DataFrame
    transactions: pd.DataFrame
    source_mode: str


def raw_csvs_present() -> bool:
    """Return True if all three H&M CSV files exist in data/raw/."""
    return all(path.exists() and path.stat().st_size > 0 for path in RAW_FILES.values())


def _generate_articles(rng: np.random.Generator) -> Tuple[pd.DataFrame, np.ndarray, np.ndarray, np.ndarray]:
    """Generate 3,500 active H&M SKUs with realistic hierarchy and velocity archetypes."""
    article_ids = np.arange(700_001_001, 700_001_001 + N_SKUS, dtype=np.int64)

    idx_names = [x[0] for x in INDEX_GROUPS]
    idx_probs = [x[1] for x in INDEX_GROUPS]
    index_group = rng.choice(idx_names, size=N_SKUS, p=idx_probs)

    garment_idx = rng.integers(0, len(GARMENT_SPECS), size=N_SKUS)
    garment_group = np.array([GARMENT_SPECS[i][0] for i in garment_idx])
    product_type = np.array([GARMENT_SPECS[i][1] for i in garment_idx])
    product_group = np.array([GARMENT_SPECS[i][2] for i in garment_idx])
    base_price = np.array([GARMENT_SPECS[i][3] for i in garment_idx], dtype=np.float64)
    season_affinity = np.array([GARMENT_SPECS[i][4] for i in garment_idx])

    # Add realistic price variation within garment group
    price_jitter = rng.uniform(0.82, 1.24, size=N_SKUS)
    sku_prices = np.round(base_price * price_jitter, 2)

    colour_group = rng.choice(COLOUR_GROUPS, size=N_SKUS)
    section_name = rng.choice(SECTIONS, size=N_SKUS)
    prod_name = np.array([f"{product_type[i]} {colour_group[i]} #{i + 1:04d}" for i in range(N_SKUS)])
    department_name = np.array([f"{index_group[i]} - {garment_group[i]}" for i in range(N_SKUS)])

    # Assign latent velocity archetype:
    # 0 = Fast-Turn Core (~32%), 1 = Seasonal Peak (~28%), 2 = Long-Tail Markdown (~40%)
    archetypes = np.empty(N_SKUS, dtype=np.int32)
    for i in range(N_SKUS):
        if season_affinity[i] == "Core":
            archetypes[i] = rng.choice([0, 1, 2], p=[0.62, 0.14, 0.24])
        elif season_affinity[i] in ("Summer", "Winter"):
            archetypes[i] = rng.choice([0, 1, 2], p=[0.16, 0.56, 0.28])
        else:
            archetypes[i] = rng.choice([0, 1, 2], p=[0.14, 0.18, 0.68])

    articles_df = pd.DataFrame(
        {
            "article_id": article_ids,
            "prod_name": prod_name,
            "product_type_name": product_type,
            "product_group_name": product_group,
            "garment_group_name": garment_group,
            "index_group_name": index_group,
            "colour_group_name": colour_group,
            "department_name": department_name,
            "section_name": section_name,
        }
    )
    return articles_df, archetypes, season_affinity, sku_prices


def _generate_customers(rng: np.random.Generator) -> Tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Generate 18,000 customers across 450 postal_code hubs."""
    postal_hubs = np.array([f"{10000 + h * 17:05d}" for h in range(N_POSTAL_CODES)])
    # Hub tiers: 90 Metro (high density), 150 Suburban, 210 Regional
    hub_weights = np.concatenate(
        [
            np.full(90, 4.8),
            np.full(150, 1.8),
            np.full(N_POSTAL_CODES - 240, 0.65),
        ]
    )
    hub_weights = hub_weights / hub_weights.sum()

    cust_hub_idx = rng.choice(N_POSTAL_CODES, size=N_CUSTOMERS, p=hub_weights)
    cust_postal = postal_hubs[cust_hub_idx]

    customer_ids = np.array(
        [f"{((i + 1) * 2654435761 + 424242) & 0xFFFFFFFFFFFFFFFF:016x}" for i in range(N_CUSTOMERS)]
    )
    fn_flag = rng.choice([0, 1], size=N_CUSTOMERS, p=[0.42, 0.58])
    active_flag = rng.choice([0, 1], size=N_CUSTOMERS, p=[0.24, 0.76])
    club_status = rng.choice(
        ["ACTIVE", "PRE-CREATE", "LEFT CLUB"], size=N_CUSTOMERS, p=[0.82, 0.14, 0.04]
    )
    news_freq = rng.choice(
        ["Regularly", "NONE", "Monthly"], size=N_CUSTOMERS, p=[0.56, 0.38, 0.06]
    )
    ages = rng.integers(18, 73, size=N_CUSTOMERS)

    customers_df = pd.DataFrame(
        {
            "customer_id": customer_ids,
            "FN": fn_flag,
            "Active": active_flag,
            "club_member_status": club_status,
            "fashion_news_frequency": news_freq,
            "age": ages,
            "postal_code": cust_postal,
        }
    )
    return customers_df, postal_hubs, cust_hub_idx


def _generate_transactions(
    rng: np.random.Generator,
    articles_df: pd.DataFrame,
    archetypes: np.ndarray,
    season_affinity: np.ndarray,
    sku_prices: np.ndarray,
    customers_df: pd.DataFrame,
    postal_hubs: np.ndarray,
    cust_hub_idx: np.ndarray,
) -> pd.DataFrame:
    """Generate exactly 300,000 omnichannel transactions with promo cannibalization and SKU decay."""
    dates = pd.date_range(START_DATE, END_DATE, freq="D")
    n_days = len(dates)
    day_of_year = dates.dayofyear.to_numpy()

    # Build day-by-SKU demand weights (n_days x N_SKUS) cleanly
    # 1. Core SKUs: steady throughout 24 months with mild retail seasonality (Q4 holiday lift)
    # 2. Seasonal Peak SKUs: concentrated in Summer (DOY ~165-235) or Winter (DOY ~310-365, 1-35)
    # 3. Long-Tail Markdown SKUs: launched in first 450 days, high burst for 28d then steep decay
    sku_launch_day = np.zeros(N_SKUS, dtype=np.int32)
    is_long_tail = archetypes == 2
    sku_launch_day[is_long_tail] = rng.integers(0, 420, size=int(is_long_tail.sum()))

    is_seasonal = archetypes == 1
    sku_launch_day[is_seasonal] = rng.integers(0, 60, size=int(is_seasonal.sum()))

    # Determine Summer vs Winter orientation for Seasonal SKUs
    is_summer_sku = (season_affinity == "Summer") | (
        (season_affinity == "Trend") & (rng.random(N_SKUS) < 0.5)
    )

    # Monthly seasonality multiplier for core retail demand
    retail_macro = 1.0 + 0.18 * np.cos(2 * np.pi * (day_of_year - 335) / 365.0)
    summer_curve = np.exp(-0.5 * ((day_of_year - 195) / 34.0) ** 2) + 0.05
    # Wrap-around winter curve peaking around Dec 15 (DOY 349)
    dist_winter = np.minimum(np.abs(day_of_year - 349), 365 - np.abs(day_of_year - 349))
    winter_curve = np.exp(-0.5 * (dist_winter / 36.0) ** 2) + 0.05

    # Precompute SKU daily probability matrix in blocks to keep memory small
    day_grid = np.arange(n_days, dtype=np.float32)[:, None]  # (731, 1)
    sku_weights = np.zeros((n_days, N_SKUS), dtype=np.float32)

    core_mask = archetypes == 0
    core_base = rng.uniform(0.85, 1.45, size=int(core_mask.sum())).astype(np.float32)
    sku_weights[:, core_mask] = retail_macro[:, None] * core_base[None, :]

    seas_summer_mask = is_seasonal & is_summer_sku
    seas_winter_mask = is_seasonal & (~is_summer_sku)
    sku_weights[:, seas_summer_mask] = summer_curve[:, None] * rng.uniform(
        0.9, 1.5, size=int(seas_summer_mask.sum())
    ).astype(np.float32)
    sku_weights[:, seas_winter_mask] = winter_curve[:, None] * rng.uniform(
        0.9, 1.5, size=int(seas_winter_mask.sum())
    ).astype(np.float32)

    # Long-tail dead-stock decay: 28-day launch burst followed by exponential half-life (~22 days)
    lt_indices = np.where(is_long_tail)[0]
    for idx in lt_indices:
        ld = sku_launch_day[idx]
        age = day_grid[:, 0] - ld
        w = np.where(
            age < 0,
            0.0,
            np.where(age <= 27, 1.35, 1.15 * np.exp(-(age - 27) / 22.0)),
        )
        # Truncate tail after 140 days to simulate true dead-stock stall
        w = np.where(age > 150, 0.015, w)
        sku_weights[:, idx] = w * rng.uniform(0.45, 0.95)

    # Zero out before launch for seasonal
    for idx in np.where(is_seasonal)[0]:
        sku_weights[: sku_launch_day[idx], idx] = 0.0

    # Overall SKU share allocation: Core ~52%, Seasonal ~29%, Long-Tail ~19%
    arch_target = {0: 156_000, 1: 87_000, 2: 57_000}

    # Pre-group customers by postal hub for O(1) lookup
    hub_customer_lists = [np.where(cust_hub_idx == h)[0] for h in range(N_POSTAL_CODES)]

    # Build hub-level daily store & online demand rates + localized online promo events
    hub_base_store = np.concatenate(
        [
            rng.uniform(2.1, 3.6, size=90),     # Metro hubs
            rng.uniform(0.65, 1.25, size=150),  # Suburban hubs
            rng.uniform(0.18, 0.45, size=N_POSTAL_CODES - 240),  # Regional hubs
        ]
    )
    hub_base_online = np.concatenate(
        [
            rng.uniform(1.6, 2.9, size=90),
            rng.uniform(0.55, 1.05, size=150),
            rng.uniform(0.15, 0.38, size=N_POSTAL_CODES - 240),
        ]
    )

    store_rate = np.outer(retail_macro, hub_base_store)  # (731, 450)
    online_rate = np.outer(retail_macro, hub_base_online)  # (731, 450)
    promo_discount_mask = np.zeros((n_days, N_POSTAL_CODES), dtype=np.float32)

    # Schedule ~110 clean, non-overlapping localized online promo events in top 140 hubs
    candidate_hubs = rng.choice(np.arange(140), size=95, replace=False)
    for hub in candidate_hubs:
        # 1 or 2 campaigns separated by at least 75 days, staying inside [35, n_days - 20]
        start_d1 = int(rng.integers(35, 320))
        camp_starts = [start_d1]
        if rng.random() < 0.35:
            start_d2 = int(rng.integers(start_d1 + 85, n_days - 22))
            camp_starts.append(start_d2)

        is_cannibalized = rng.random() < 0.68
        store_mult = rng.uniform(0.58, 0.78) if is_cannibalized else rng.uniform(0.97, 1.08)

        for sd in camp_starts:
            # Launch day spike + sustained [1..14] online surge
            online_rate[sd, hub] *= rng.uniform(3.4, 4.6)
            online_rate[sd + 1 : sd + 15, hub] *= rng.uniform(2.0, 2.7)
            store_rate[sd : sd + 15, hub] *= store_mult
            promo_discount_mask[sd : sd + 15, hub] = rng.uniform(0.14, 0.24)

    # Normalize total transactions across (day, hub, channel) to hit exactly N_TRANSACTIONS = 300,000
    combined_rates = np.concatenate([store_rate.ravel(), online_rate.ravel()])
    probs = combined_rates / combined_rates.sum()
    counts = rng.multinomial(N_TRANSACTIONS, probs)
    half = n_days * N_POSTAL_CODES
    store_counts = counts[:half].reshape(n_days, N_POSTAL_CODES)
    online_counts = counts[half:].reshape(n_days, N_POSTAL_CODES)

    # Expand (day, hub, channel) counts into flat arrays
    s_days, s_hubs = np.nonzero(store_counts)
    s_reps = store_counts[s_days, s_hubs]
    o_days, o_hubs = np.nonzero(online_counts)
    o_reps = online_counts[o_days, o_hubs]

    tx_day_s = np.repeat(s_days, s_reps)
    tx_hub_s = np.repeat(s_hubs, s_reps)
    tx_chan_s = np.ones(len(tx_day_s), dtype=np.int8)

    tx_day_o = np.repeat(o_days, o_reps)
    tx_hub_o = np.repeat(o_hubs, o_reps)
    tx_chan_o = np.full(len(tx_day_o), 2, dtype=np.int8)

    tx_day = np.concatenate([tx_day_s, tx_day_o])
    tx_hub = np.concatenate([tx_hub_s, tx_hub_o])
    tx_chan = np.concatenate([tx_chan_s, tx_chan_o])

    # Assign customers from the matching postal hub
    tx_cust_idx = np.empty(N_TRANSACTIONS, dtype=np.int32)
    for h in range(N_POSTAL_CODES):
        mask = tx_hub == h
        n_h = int(mask.sum())
        if n_h > 0:
            cands = hub_customer_lists[h]
            tx_cust_idx[mask] = cands[rng.integers(0, len(cands), size=n_h)]

    # Assign SKUs per day respecting day-level SKU weights + guaranteeing every SKU has >= 1 sale
    # Scale archetype column sums to match target shares
    for arch_id, target_n in arch_target.items():
        cols = np.where(archetypes == arch_id)[0]
        col_sum = sku_weights[:, cols].sum()
        if col_sum > 0:
            sku_weights[:, cols] *= target_n / col_sum

    tx_sku_idx = np.empty(N_TRANSACTIONS, dtype=np.int32)
    day_sort = np.argsort(tx_day, kind="mergesort")
    day_bounds = np.searchsorted(tx_day[day_sort], np.arange(n_days + 1))

    for d in range(n_days):
        lo, hi = day_bounds[d], day_bounds[d + 1]
        n_d = hi - lo
        if n_d == 0:
            continue
        w = sku_weights[d].astype(np.float64)
        w_sum = w.sum()
        p = w / w_sum if w_sum > 0 else np.full(N_SKUS, 1.0 / N_SKUS)
        tx_sku_idx[day_sort[lo:hi]] = rng.choice(N_SKUS, size=n_d, p=p)

    # Guarantee every one of the 3,500 SKUs appears at least once
    seen_skus = np.zeros(N_SKUS, dtype=bool)
    seen_skus[tx_sku_idx] = True
    missing_skus = np.where(~seen_skus)[0]
    if len(missing_skus) > 0:
        # Replace a few duplicate picks from high-count Core SKUs with missing SKUs
        replace_positions = rng.choice(N_TRANSACTIONS, size=len(missing_skus), replace=False)
        tx_sku_idx[replace_positions] = missing_skus

    # Compute realized transaction prices (with online promo discounts + mild noise)
    base_tx_prices = sku_prices[tx_sku_idx]
    is_online_promo = (tx_chan == 2) & (promo_discount_mask[tx_day, tx_hub] > 0)
    discount_rate = np.where(is_online_promo, promo_discount_mask[tx_day, tx_hub], 0.0)
    # Small organic markdown variation (0-5% off)
    organic_noise = rng.uniform(0.95, 1.02, size=N_TRANSACTIONS)
    realized_price = np.round(base_tx_prices * (1.0 - discount_rate) * organic_noise, 2)

    date_strings = dates.strftime("%Y-%m-%d").to_numpy()
    cust_ids = customers_df["customer_id"].to_numpy()
    art_ids = articles_df["article_id"].to_numpy()

    tx_df = pd.DataFrame(
        {
            "t_dat": date_strings[tx_day],
            "customer_id": cust_ids[tx_cust_idx],
            "article_id": art_ids[tx_sku_idx],
            "price": realized_price,
            "sales_channel_id": tx_chan,
        }
    )

    # Chronological deterministic sort
    tx_df = tx_df.sort_values(["t_dat", "sales_channel_id", "article_id"], kind="mergesort").reset_index(
        drop=True
    )
    return tx_df


def load_or_generate_raw_data(force_regenerate: bool = False) -> RawDatasetBundle:
    """Auto-load Kaggle H&M CSVs from data/raw/ if present; else generate 300k deterministic rows."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    if raw_csvs_present() and not force_regenerate:
        source_mode = "synthetic_seed_42" if SYNTHETIC_MARKER.exists() else "kaggle_csv"
        articles = pd.read_csv(RAW_FILES["articles"], dtype={"article_id": "int64"})
        customers = pd.read_csv(
            RAW_FILES["customers"],
            dtype={"customer_id": "string", "postal_code": "string"},
        )
        transactions = pd.read_csv(
            RAW_FILES["transactions"],
            dtype={
                "t_dat": "string",
                "customer_id": "string",
                "article_id": "int64",
                "price": "float64",
                "sales_channel_id": "int64",
            },
        )
        # Ensure required H&M columns have clean defaults if real Kaggle CSV has nulls
        for col in ["garment_group_name", "index_group_name", "colour_group_name"]:
            if col in articles.columns:
                articles[col] = articles[col].fillna("Unknown")
        if "postal_code" in customers.columns:
            customers["postal_code"] = customers["postal_code"].fillna("00000")
        return RawDatasetBundle(
            articles=articles,
            customers=customers,
            transactions=transactions,
            source_mode=source_mode,
        )

    rng = np.random.default_rng(SEED)
    articles_df, archetypes, season_affinity, sku_prices = _generate_articles(rng)
    customers_df, postal_hubs, cust_hub_idx = _generate_customers(rng)
    tx_df = _generate_transactions(
        rng=rng,
        articles_df=articles_df,
        archetypes=archetypes,
        season_affinity=season_affinity,
        sku_prices=sku_prices,
        customers_df=customers_df,
        postal_hubs=postal_hubs,
        cust_hub_idx=cust_hub_idx,
    )

    articles_df.to_csv(RAW_FILES["articles"], index=False)
    customers_df.to_csv(RAW_FILES["customers"], index=False)
    tx_df.to_csv(RAW_FILES["transactions"], index=False)
    SYNTHETIC_MARKER.write_text("seed=42\n", encoding="utf-8")

    return RawDatasetBundle(
        articles=articles_df,
        customers=customers_df,
        transactions=tx_df,
        source_mode="synthetic_seed_42",
    )
