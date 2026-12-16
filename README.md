# Omnichannel Fashion Inventory Velocity & Cannibalization Warehouse (H&M)

[![CI](https://github.com/PritamPalit-official/hm-omnichannel-inventory-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/PritamPalit-official/hm-omnichannel-inventory-warehouse/actions/workflows/ci.yml)

**Live Streamlit App:** [https://pritampalit-official-hm-omnichannel-inventory-wareho-app-m9sa3r.streamlit.app/](https://pritampalit-official-hm-omnichannel-inventory-wareho-app-m9sa3r.streamlit.app/)

End-to-end **ZSTD-compressed Parquet + DuckDB & BigQuery warehouse** quantifying **14-day postal-code online promo cannibalization** and **rolling 28-day SKU sell-through & dead-stock markdown exposure** across **300,000 omnichannel H&M fashion transactions**, **3,500 active SKUs**, and **18,000 customers across 450 postal-code hubs** (`24` months: `2023-01-01` to `2024-12-31`).

---

## Executive Readout (`assets/readout_snapshot.json`)

| Domain | Verified Metric | Value |
| :--- | :--- | :--- |
| **Omnichannel Scale** | Transactions (`sales_channel_id = 1` Store / `2` Online) | **300,000** (`163,714` Store `54.57%` / `136,286` Online `45.43%`) |
| **Merchandise & Hubs** | Active SKUs / Customers / Postal Hubs | **3,500 SKUs** / **18,000 customers** / **450 postal hubs** |
| **Gross Merchandising Value** | 24-Month Total Revenue & Avg Unit Price | **\$10,234,385.35** (**\$34.11** avg unit price) |
| **ZSTD Parquet Compression** | Raw CSV (`14.61 MB`) → ZSTD Parquet (`2.292 MB`) | **84.31% storage saved** (**6.37x** compression ratio) |
| **14d Promo Cannibalization** | Localized Online Promo Events (`[0, +14]` vs `[-28, -1]` baseline) | **57 events** across **42 hubs** (`+116.16%` avg online lift, `-10.19%` avg store change) |
| **Cannibalized Hubs (`<-3%`)** | Events with Physical Store Displacement | **36 events** (`-24.99%` avg store drop, **0.3182** cannibalization ratio) |
| **Markdown Exposure Sizing** | Total Warehouse At-Risk Inventory & Exposure | **46,610 units** / **\$730,238.24** (`90.4%` concentrated in Long-Tail SKUs) |

---

## 1. ZSTD Parquet Compression & Star Schema

Raw CSV files (`data/raw/transactions_train.csv`, `articles.csv`, `customers.csv` — auto-loaded from Kaggle H&M exports if placed in `data/raw/`, or deterministically generated at `seed=42`) are converted by DuckDB into **ZSTD-compressed Parquet files** (`data/parquet/*.parquet`) and queried out-of-core via `fct_transactions`, `dim_articles`, and `dim_customers`:

| Table | Rows | Raw CSV (MB) | ZSTD Parquet (MB) | Savings % | Ratio |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `transactions` | 300,000 | 13.405 | 2.105 | **84.30%** | 6.37x |
| `articles` | 3,500 | 0.405 | 0.035 | **91.24%** | 11.41x |
| `customers` | 18,000 | 0.801 | 0.152 | **80.96%** | 5.25x |
| **TOTAL** | **321,500** | **14.610** | **2.292** | **84.31%** | **6.37x** |

BigQuery DDL in [`sql/bigquery_hm_warehouse.sql`](sql/bigquery_hm_warehouse.sql) mirrors the warehouse with `PARTITION BY DATE_TRUNC(t_dat, MONTH) CLUSTER BY sales_channel_id, article_id`.

![ZSTD Compression and Omnichannel Trends](images/zstd_compression_and_omnichannel_trends.png)

---

## 2. 14-Day Postal-Code Online Promo Cannibalization

Using a dense `(postal_code, cal_date)` daily grid in [`sql/duckdb_hm_parquet.sql`](sql/duckdb_hm_parquet.sql), sustained localized online promo launches (`sales_channel_id = 2`) are compared across their **`[0, +14]` day campaign window** against each hub's **`[-28, -1]` day baseline**:

- **High Cannibalization (`<= -15%` store change):** **25 events** (`+127.8%` avg online lift, `-32.0%` avg store drop, `+358` net units)
- **Moderate Cannibalization (`-15%` to `-3%`):** **11 events** (`+112.7%` avg online lift, `-9.1%` avg store drop, `+166` net units)
- **Neutral / Halo (`> -3%`):** **21 events** (`+104.1%` avg online lift, `+15.2%` avg store lift, `+408` net units)
- **Overall Promo Portfolio:** **+1,091.29** incremental online units vs **-158.43** displaced physical store units (**+932.89** net omnichannel unit gain).

![Postal Promo Cannibalization](images/postal_promo_cannibalization.png)

---

## 3. SKU Sell-Through & Rolling 28-Day Dead-Stock Decay

Using `FIRST_VALUE(t_dat)` launch anchoring and `RANGE BETWEEN INTERVAL 27 DAY PRECEDING AND CURRENT ROW` rolling 28-day unit velocity windows, all **3,500 active SKUs** are segmented into three inventory regimes:

| Velocity Class | SKUs | Total Units | Revenue (\$) | Avg Velocity Decay | At-Risk Units | Markdown Exposure (\$) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Fast-Turn Core** | 1,146 | 160,310 | \$4,742,386.88 | 54.39% | 796 | \$3,523.54 |
| **Seasonal Peak** | 1,051 | 78,578 | \$3,158,190.38 | 64.46% | 6,127 | \$66,365.41 |
| **Long-Tail Markdown Candidates** | 1,303 | 61,112 | \$2,333,808.09 | **92.92%** | **39,687** | **\$660,349.29** |
| **Total** | **3,500** | **300,000** | **\$10,234,385.35** | — | **46,610** | **\$730,238.24** |

![SKU Velocity and Dead-Stock Decay](images/sku_velocity_deadstock_decay.png)

---

## 4. Repository Structure & Quickstart

```text
hm-omnichannel-inventory-warehouse/
├── .github/workflows/ci.yml              # Automated pipeline + pytest CI
├── app.py                                # Streamlit Inventory & Cannibalization UI
├── assets/readout_snapshot.json          # Verified metrics snapshot
├── data/
│   ├── raw/                              # Auto-loaded Kaggle CSVs or seed=42 generated CSVs
│   ├── parquet/                          # ZSTD-compressed Parquet files
│   └── export/                           # Tableau-ready CSV marts
├── hmkit/
│   ├── config.py                         # Warehouse constants & paths
│   ├── data_loader.py                    # Kaggle CSV loader + deterministic 300k generator
│   ├── warehouse.py                      # ZSTD Parquet builder & DuckDB mart exporter
│   ├── charts.py                         # Visual readouts (text.parse_math=False)
│   └── pipeline.py                       # End-to-end CLI entrypoint
├── images/                               # Verified visual charts
├── sql/
│   ├── bigquery_hm_warehouse.sql         # BigQuery partitioned/clustered DDL & marts
│   └── duckdb_hm_parquet.sql             # DuckDB out-of-core Parquet views & marts
├── tableau/hm_tableau_spec.md            # Tableau Public workbook & calculated fields spec
├── tests/test_hm_warehouse.py            # Automated warehouse & mart tests (5/5 passing)
├── pytest.ini
└── requirements.txt
```

### Run Locally

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 1. Build ZSTD Parquet files, DuckDB marts, CSV exports, and PNG charts
python -m hmkit.pipeline

# 2. Run automated pytest verification (5/5 passing)
pytest -v

# 3. Launch the interactive Streamlit cockpit
streamlit run app.py
```

See [`tableau/hm_tableau_spec.md`](tableau/hm_tableau_spec.md) for Tableau Public dashboard wiring and calculated field definitions.
