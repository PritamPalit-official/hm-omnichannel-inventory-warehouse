# Tableau Public Specification: H&M Omnichannel Inventory Velocity & Cannibalization Warehouse

## 1. Data Sources (Connect via CSV Exports in `data/export/` or Parquet via DuckDB ODBC)

| Tableau Data Source | File | Grain | Primary Key / Join |
| :--- | :--- | :--- | :--- |
| **SKU Velocity Mart** | `data/export/mart_sku_velocity.csv` | 1 row per `article_id` (3,500 SKUs) | `article_id` |
| **Promo Cannibalization Mart** | `data/export/mart_promo_cannibalization.csv` | 1 row per `(postal_code, promo_start_date)` | `postal_code` |
| **Postal Hub Summary** | `data/export/mart_postal_hub_summary.csv` | 1 row per `postal_code` (450 hubs) | `postal_code` |
| **Garment Channel Summary** | `data/export/mart_garment_channel_summary.csv` | `index_group_name` x `garment_group_name` x `channel_name` | Composite |
| **Monthly Omnichannel Trends** | `data/export/mart_monthly_omnichannel_trends.csv` | `sales_month` x `channel_name` (24 months) | Composite |
| **ZSTD Compression Benchmark** | `data/export/mart_compression_benchmark.csv` | 1 row per table + `TOTAL` | `table_name` |

## 2. Recommended Tableau Calculated Fields

```tableau
// 1. Cannibalization Severity Flag
IF [Store Cannibalization Pct] <= -15 THEN "High Cannibalization"
ELSEIF [Store Cannibalization Pct] <= -3 THEN "Moderate Cannibalization"
ELSE "Neutral / Halo"
END

// 2. Net Omnichannel Efficiency Ratio
IF [Online Unit Lift 15d] > 0
THEN [Net Omnichannel Unit Delta] / [Online Unit Lift 15d]
ELSE 0
END

// 3. Markdown Risk Share of SKU Revenue
[Markdown Exposure Usd] / NULLIF([Total Revenue Usd], 0)

// 4. Compression Savings Label
STR(ROUND([Compression Savings Pct], 1)) + "% Saved (" + STR(ROUND([Compression Ratio X], 1)) + "x)"
```

## 3. Workbook Architecture (4 Dashboards)

### Sheet 1: Executive Omnichannel Pulse & ZSTD Storage Efficiency
- **KPI Banner**: Total Transactions, Store vs Online Channel Split, ZSTD Parquet Compression Savings %, Total Revenue.
- **Visual A**: Dual-line monthly trajectory (`sales_month` on Columns, `total_units` & `total_revenue_usd` on Rows, Color = `channel_name` — Physical Store `#0F172A` vs Online `#E11D48`).
- **Visual B**: Stacked/grouped horizontal bar of `csv_mb` vs `parquet_zstd_mb` from `mart_compression_benchmark.csv` with `compression_savings_pct` callout labels.

### Sheet 2: 14-Day Postal-Code Online Promo Cannibalization Monitor
- **Scatter Plot**: `online_lift_pct` (X-axis) vs `store_cannibalization_pct` (Y-axis), Detail = `postal_code` + `promo_start_date`, Color = `cannibalization_tier`, Size = `campaign_total_revenue_usd`.
- **Reference Lines**: `Y = 0%` (Zero Store Impact), `Y = -15%` (High Cannibalization Threshold).
- **Hub Ranking Table**: Top 25 `postal_code` hubs sorted by `avg_cannibalization_ratio` and `total_net_unit_delta`, filterable by `promo_events >= 1`.

### Sheet 3: SKU Sell-Through & Dead-Stock Decay Matrix
- **Velocity Class Summary**: Horizontal bar + treemap comparing `Fast-Turn Core`, `Seasonal Peak`, and `Long-Tail Markdown Candidates` across SKU count, total units, and `markdown_exposure_usd`.
- **Dead-Stock Decay Scatter**: `peak_28d_units` (X-axis) vs `recent_28d_units` (Y-axis), Color = `velocity_class`, Size = `markdown_exposure_usd`, Tooltip = `prod_name`, `garment_group_name`, `first_sale_date`, `days_since_last_sale`, `velocity_decay_pct`.

### Sheet 4: Garment Group Markdown Exposure & Channel Mix
- **Heatmap / Matrix**: `garment_group_name` (Rows) x `index_group_name` (Columns), Color = `SUM(markdown_exposure_usd)`, Label = `COUNTD(article_id)` and `AVG(velocity_decay_pct)`.
- **Channel Mix Bars**: 100% stacked bar from `mart_garment_channel_summary.csv` comparing Physical Store vs Online share by garment group.

## 4. Publishing Checklist for Tableau Public
1. Run `python -m hmkit.pipeline` to refresh all CSV exports in `data/export/`.
2. Connect Tableau Desktop / Tableau Public Desktop to `data/export/` CSVs using **Extract** mode.
3. Configure global dashboard filters for `index_group_name`, `garment_group_name`, `velocity_class`, and `cannibalization_tier`.
4. Set number formatting: USD (`$#,##0`), Percentages (`0.0%`), Ratios (`0.00`).
5. Publish to Tableau Public with `Show Sheets as Tabs` enabled.
