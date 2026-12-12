-- ============================================================================
-- H&M Omnichannel Fashion Inventory Velocity & Cannibalization Warehouse
-- Target Platform: Google BigQuery (Standard SQL)
-- Architecture: Partitioned & Clustered Star Schema + Analytical Marts
-- ============================================================================

-- 1. Core Star Schema Tables -------------------------------------------------

CREATE OR REPLACE TABLE `hm_warehouse.dim_articles`
CLUSTER BY index_group_name, garment_group_name AS
SELECT
  CAST(article_id AS INT64) AS article_id,
  CAST(prod_name AS STRING) AS prod_name,
  CAST(product_type_name AS STRING) AS product_type_name,
  CAST(product_group_name AS STRING) AS product_group_name,
  CAST(garment_group_name AS STRING) AS garment_group_name,
  CAST(index_group_name AS STRING) AS index_group_name,
  CAST(colour_group_name AS STRING) AS colour_group_name,
  CAST(department_name AS STRING) AS department_name,
  CAST(section_name AS STRING) AS section_name
FROM `hm_staging.articles_raw`;

CREATE OR REPLACE TABLE `hm_warehouse.dim_customers`
CLUSTER BY postal_code, club_member_status AS
SELECT
  CAST(customer_id AS STRING) AS customer_id,
  CAST(FN AS INT64) AS fn_flag,
  CAST(Active AS INT64) AS active_flag,
  CAST(club_member_status AS STRING) AS club_member_status,
  CAST(fashion_news_frequency AS STRING) AS fashion_news_frequency,
  CAST(age AS INT64) AS age,
  CAST(postal_code AS STRING) AS postal_code
FROM `hm_staging.customers_raw`;

CREATE OR REPLACE TABLE `hm_warehouse.fct_transactions`
PARTITION BY DATE_TRUNC(t_dat, MONTH)
CLUSTER BY sales_channel_id, article_id AS
SELECT
  CAST(t_dat AS DATE) AS t_dat,
  CAST(customer_id AS STRING) AS customer_id,
  CAST(article_id AS INT64) AS article_id,
  CAST(price AS FLOAT64) AS price,
  CAST(sales_channel_id AS INT64) AS sales_channel_id,
  CASE
    WHEN CAST(sales_channel_id AS INT64) = 1 THEN 'Physical Store'
    ELSE 'Online'
  END AS channel_name
FROM `hm_staging.transactions_raw`
WHERE t_dat IS NOT NULL;


-- 2. Mart: 14-Day Postal-Code Online Promo Cannibalization -------------------

CREATE OR REPLACE TABLE `hm_warehouse.mart_promo_cannibalization`
CLUSTER BY cannibalization_tier, postal_code AS
WITH date_bounds AS (
  SELECT MIN(t_dat) AS min_date, MAX(t_dat) AS max_date
  FROM `hm_warehouse.fct_transactions`
),
hubs AS (
  SELECT DISTINCT postal_code
  FROM `hm_warehouse.dim_customers`
),
cal AS (
  SELECT d AS cal_date
  FROM date_bounds, UNNEST(GENERATE_DATE_ARRAY(min_date, max_date)) AS d
),
daily_hub_sales AS (
  SELECT
    c.postal_code,
    t.t_dat AS cal_date,
    COUNTIF(t.sales_channel_id = 1) AS store_units,
    COUNTIF(t.sales_channel_id = 2) AS online_units,
    SUM(IF(t.sales_channel_id = 1, t.price, 0.0)) AS store_rev,
    SUM(IF(t.sales_channel_id = 2, t.price, 0.0)) AS online_rev
  FROM `hm_warehouse.fct_transactions` t
  JOIN `hm_warehouse.dim_customers` c USING (customer_id)
  GROUP BY 1, 2
),
dense_hub_daily AS (
  SELECT
    h.postal_code,
    cal.cal_date,
    COALESCE(d.store_units, 0) AS store_units,
    COALESCE(d.online_units, 0) AS online_units,
    COALESCE(d.store_rev, 0.0) AS store_rev,
    COALESCE(d.online_rev, 0.0) AS online_rev
  FROM hubs h
  CROSS JOIN cal
  LEFT JOIN daily_hub_sales d
    ON h.postal_code = d.postal_code AND cal.cal_date = d.cal_date
),
windowed AS (
  SELECT
    postal_code,
    cal_date,
    store_units,
    online_units,
    AVG(online_units) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING
    ) AS baseline_online_daily,
    AVG(store_units) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING
    ) AS baseline_store_daily,
    SUM(online_units) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN CURRENT ROW AND 14 FOLLOWING
    ) AS campaign_online_15d,
    SUM(store_units) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN CURRENT ROW AND 14 FOLLOWING
    ) AS campaign_store_15d,
    SUM(online_rev) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN CURRENT ROW AND 14 FOLLOWING
    ) AS campaign_online_rev_15d,
    SUM(store_rev) OVER (
      PARTITION BY postal_code ORDER BY cal_date
      ROWS BETWEEN CURRENT ROW AND 14 FOLLOWING
    ) AS campaign_store_rev_15d
  FROM dense_hub_daily
),
candidate_spikes AS (
  SELECT
    w.*,
    LAG(w.cal_date) OVER (PARTITION BY w.postal_code ORDER BY w.cal_date) AS prev_spike_date
  FROM windowed w, date_bounds b
  WHERE w.cal_date >= DATE_ADD(b.min_date, INTERVAL 28 DAY)
    AND w.cal_date <= DATE_SUB(b.max_date, INTERVAL 14 DAY)
    AND w.baseline_online_daily >= 0.50
    AND w.baseline_store_daily >= 0.60
    AND w.online_units >= GREATEST(6.0, 2.5 * w.baseline_online_daily)
    AND (w.campaign_online_15d / 15.0) >= 1.45 * w.baseline_online_daily
),
promo_islands AS (
  SELECT
    *,
    SUM(
      CASE
        WHEN prev_spike_date IS NULL OR DATE_DIFF(cal_date, prev_spike_date, DAY) > 21 THEN 1
        ELSE 0
      END
    ) OVER (PARTITION BY postal_code ORDER BY cal_date) AS campaign_seq
  FROM candidate_spikes
),
promo_launches AS (
  SELECT * EXCEPT(rn)
  FROM (
    SELECT
      *,
      ROW_NUMBER() OVER (PARTITION BY postal_code, campaign_seq ORDER BY cal_date) AS rn
    FROM promo_islands
  )
  WHERE rn = 1
)
SELECT
  postal_code,
  cal_date AS promo_start_date,
  DATE_ADD(cal_date, INTERVAL 14 DAY) AS promo_end_date,
  ROUND(baseline_online_daily, 3) AS baseline_online_daily,
  ROUND(baseline_store_daily, 3) AS baseline_store_daily,
  ROUND(campaign_online_15d / 15.0, 3) AS campaign_online_daily,
  ROUND(campaign_store_15d / 15.0, 3) AS campaign_store_daily,
  campaign_online_15d,
  campaign_store_15d,
  ROUND(campaign_online_15d - baseline_online_daily * 15.0, 2) AS online_unit_lift_15d,
  ROUND(campaign_store_15d - baseline_store_daily * 15.0, 2) AS store_unit_delta_15d,
  ROUND(((campaign_online_15d / 15.0) - baseline_online_daily) / NULLIF(baseline_online_daily, 0) * 100.0, 2) AS online_lift_pct,
  ROUND(((campaign_store_15d / 15.0) - baseline_store_daily) / NULLIF(baseline_store_daily, 0) * 100.0, 2) AS store_cannibalization_pct,
  ROUND(
    CASE
      WHEN (campaign_store_15d - baseline_store_daily * 15.0) < 0
       AND (campaign_online_15d - baseline_online_daily * 15.0) > 0
      THEN -(campaign_store_15d - baseline_store_daily * 15.0) / (campaign_online_15d - baseline_online_daily * 15.0)
      ELSE 0.0
    END,
    4
  ) AS cannibalization_ratio,
  ROUND(
    (campaign_online_15d - baseline_online_daily * 15.0) +
    (campaign_store_15d - baseline_store_daily * 15.0),
    2
  ) AS net_omnichannel_unit_delta,
  ROUND(campaign_online_rev_15d + campaign_store_rev_15d, 2) AS campaign_total_revenue_usd,
  CASE
    WHEN ((campaign_store_15d / 15.0) - baseline_store_daily) / NULLIF(baseline_store_daily, 0) * 100.0 <= -15.0
      THEN 'High Cannibalization'
    WHEN ((campaign_store_15d / 15.0) - baseline_store_daily) / NULLIF(baseline_store_daily, 0) * 100.0 <= -3.0
      THEN 'Moderate Cannibalization'
    ELSE 'Neutral / Halo'
  END AS cannibalization_tier
FROM promo_launches
ORDER BY promo_start_date, postal_code;


-- 3. Mart: SKU Sell-Through & Dead-Stock Decay -------------------------------

CREATE OR REPLACE TABLE `hm_warehouse.mart_sku_velocity`
CLUSTER BY velocity_class, garment_group_name AS
WITH warehouse_bounds AS (
  SELECT MAX(t_dat) AS max_warehouse_date
  FROM `hm_warehouse.fct_transactions`
),
sku_daily AS (
  SELECT
    article_id,
    t_dat,
    UNIX_DATE(t_dat) AS unix_day,
    COUNT(*) AS daily_units,
    SUM(price) AS daily_rev,
    COUNTIF(sales_channel_id = 1) AS daily_store_units,
    COUNTIF(sales_channel_id = 2) AS daily_online_units
  FROM `hm_warehouse.fct_transactions`
  GROUP BY 1, 2, 3
),
sku_rolling AS (
  SELECT
    d.*,
    FIRST_VALUE(d.t_dat) OVER (PARTITION BY d.article_id ORDER BY d.t_dat) AS first_sale_date,
    SUM(d.daily_units) OVER (
      PARTITION BY d.article_id
      ORDER BY d.unix_day
      RANGE BETWEEN 27 PRECEDING AND CURRENT ROW
    ) AS rolling_28d_units
  FROM sku_daily d
),
sku_agg AS (
  SELECT
    r.article_id,
    r.first_sale_date,
    MAX(r.t_dat) AS last_sale_date,
    COUNT(DISTINCT DATE_TRUNC(r.t_dat, MONTH)) AS active_months,
    SUM(r.daily_units) AS total_units,
    ROUND(SUM(r.daily_rev), 2) AS total_revenue_usd,
    ROUND(AVG(r.daily_rev / NULLIF(r.daily_units, 0)), 2) AS avg_unit_price_usd,
    SUM(r.daily_store_units) AS store_units,
    SUM(r.daily_online_units) AS online_units,
    SUM(IF(r.t_dat <= DATE_ADD(r.first_sale_date, INTERVAL 27 DAY), r.daily_units, 0)) AS launch_28d_units,
    MAX(r.rolling_28d_units) AS peak_28d_units,
    SUM(IF(r.t_dat >= DATE_SUB(b.max_warehouse_date, INTERVAL 27 DAY), r.daily_units, 0)) AS recent_28d_units,
    SUM(IF(
      r.t_dat >= DATE_SUB(b.max_warehouse_date, INTERVAL 55 DAY)
      AND r.t_dat < DATE_SUB(b.max_warehouse_date, INTERVAL 27 DAY),
      r.daily_units,
      0
    )) AS prior_28d_units,
    DATE_DIFF(b.max_warehouse_date, MAX(r.t_dat), DAY) AS days_since_last_sale
  FROM sku_rolling r
  CROSS JOIN warehouse_bounds b
  GROUP BY r.article_id, r.first_sale_date, b.max_warehouse_date
),
scored AS (
  SELECT
    a.article_id,
    art.prod_name,
    art.garment_group_name,
    art.index_group_name,
    art.colour_group_name,
    a.first_sale_date,
    a.last_sale_date,
    a.active_months,
    a.total_units,
    a.store_units,
    a.online_units,
    ROUND(a.online_units / NULLIF(a.total_units, 0) * 100.0, 2) AS online_share_pct,
    a.total_revenue_usd,
    a.avg_unit_price_usd,
    a.launch_28d_units,
    a.peak_28d_units,
    a.recent_28d_units,
    a.prior_28d_units,
    a.days_since_last_sale,
    ROUND((1.0 - a.recent_28d_units / NULLIF(a.peak_28d_units, 0)) * 100.0, 2) AS velocity_decay_pct,
    ROUND(a.peak_28d_units / NULLIF(a.total_units / 24.0, 0), 2) AS peak_to_mean_28d_ratio,
    CASE
      WHEN a.active_months >= 16
       AND a.total_units >= 70
       AND a.days_since_last_sale <= 45
       AND (a.peak_28d_units / NULLIF(a.total_units / 24.0, 0)) < 3.0
        THEN 'Fast-Turn Core'
      WHEN a.total_units >= 45
       AND a.peak_28d_units >= 12
       AND (a.peak_28d_units / NULLIF(a.total_units / 24.0, 0)) >= 2.1
       AND (
         a.recent_28d_units >= 4
         OR (DATE_DIFF(a.last_sale_date, a.first_sale_date, DAY) >= 365 AND a.active_months >= 10)
       )
        THEN 'Seasonal Peak'
      ELSE 'Long-Tail Markdown Candidates'
    END AS velocity_class
  FROM sku_agg a
  JOIN `hm_warehouse.dim_articles` art USING (article_id)
)
SELECT
  *,
  CASE
    WHEN velocity_class = 'Long-Tail Markdown Candidates' THEN
      CAST(GREATEST(ROUND(GREATEST(launch_28d_units, peak_28d_units) * 1.45 - recent_28d_units * 2.5, 0), 5) AS INT64)
    WHEN velocity_class = 'Seasonal Peak' THEN
      CAST(GREATEST(ROUND(peak_28d_units * 0.55 - recent_28d_units * 1.2, 0), 0) AS INT64)
    ELSE
      CAST(ROUND(recent_28d_units * 0.10, 0) AS INT64)
  END AS at_risk_inventory_units,
  ROUND(
    CASE
      WHEN velocity_class = 'Long-Tail Markdown Candidates' THEN
        GREATEST(ROUND(GREATEST(launch_28d_units, peak_28d_units) * 1.45 - recent_28d_units * 2.5, 0), 5) * avg_unit_price_usd * 0.45
      WHEN velocity_class = 'Seasonal Peak' THEN
        GREATEST(ROUND(peak_28d_units * 0.55 - recent_28d_units * 1.2, 0), 0) * avg_unit_price_usd * 0.30
      ELSE
        ROUND(recent_28d_units * 0.10, 0) * avg_unit_price_usd * 0.15
    END,
    2
  ) AS markdown_exposure_usd
FROM scored;
