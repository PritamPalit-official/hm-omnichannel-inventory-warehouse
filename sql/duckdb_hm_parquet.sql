-- ============================================================================
-- H&M Omnichannel Fashion Inventory Velocity & Cannibalization Warehouse
-- Target Platform: DuckDB (Out-of-Core ZSTD Parquet Execution)
-- ============================================================================

-- 1. Out-of-Core Star Schema Views over ZSTD-Compressed Parquet -------------

CREATE OR REPLACE VIEW fct_transactions AS
SELECT
    CAST(t_dat AS DATE) AS t_dat,
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(article_id AS BIGINT) AS article_id,
    CAST(price AS DOUBLE) AS price,
    CAST(sales_channel_id AS INTEGER) AS sales_channel_id,
    CASE
        WHEN CAST(sales_channel_id AS INTEGER) = 1 THEN 'Physical Store'
        ELSE 'Online'
    END AS channel_name
FROM read_parquet('{{PARQUET_DIR}}/transactions.parquet');

CREATE OR REPLACE VIEW dim_articles AS
SELECT
    CAST(article_id AS BIGINT) AS article_id,
    CAST(prod_name AS VARCHAR) AS prod_name,
    CAST(product_type_name AS VARCHAR) AS product_type_name,
    CAST(product_group_name AS VARCHAR) AS product_group_name,
    CAST(garment_group_name AS VARCHAR) AS garment_group_name,
    CAST(index_group_name AS VARCHAR) AS index_group_name,
    CAST(colour_group_name AS VARCHAR) AS colour_group_name,
    CAST(department_name AS VARCHAR) AS department_name,
    CAST(section_name AS VARCHAR) AS section_name
FROM read_parquet('{{PARQUET_DIR}}/articles.parquet');

CREATE OR REPLACE VIEW dim_customers AS
SELECT
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(FN AS INTEGER) AS fn_flag,
    CAST(Active AS INTEGER) AS active_flag,
    CAST(club_member_status AS VARCHAR) AS club_member_status,
    CAST(fashion_news_frequency AS VARCHAR) AS fashion_news_frequency,
    CAST(age AS INTEGER) AS age,
    CAST(postal_code AS VARCHAR) AS postal_code
FROM read_parquet('{{PARQUET_DIR}}/customers.parquet');


-- 2. Mart: 14-Day Postal-Code Online Promo Cannibalization -------------------

CREATE OR REPLACE TABLE mart_promo_cannibalization AS
WITH date_bounds AS (
    SELECT MIN(t_dat) AS min_date, MAX(t_dat) AS max_date
    FROM fct_transactions
),
hubs AS (
    SELECT DISTINCT postal_code
    FROM dim_customers
),
cal AS (
    SELECT CAST(gs AS DATE) AS cal_date
    FROM date_bounds,
         generate_series(min_date, max_date, INTERVAL 1 DAY) AS t(gs)
),
daily_hub_sales AS (
    SELECT
        c.postal_code,
        t.t_dat AS cal_date,
        COUNT(*) FILTER (WHERE t.sales_channel_id = 1) AS store_units,
        COUNT(*) FILTER (WHERE t.sales_channel_id = 2) AS online_units,
        COALESCE(SUM(t.price) FILTER (WHERE t.sales_channel_id = 1), 0.0) AS store_rev,
        COALESCE(SUM(t.price) FILTER (WHERE t.sales_channel_id = 2), 0.0) AS online_rev
    FROM fct_transactions t
    JOIN dim_customers c ON t.customer_id = c.customer_id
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
    WHERE w.cal_date >= b.min_date + INTERVAL 28 DAY
      AND w.cal_date <= b.max_date - INTERVAL 14 DAY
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
                WHEN prev_spike_date IS NULL OR DATEDIFF('day', prev_spike_date, cal_date) > 21 THEN 1
                ELSE 0
            END
        ) OVER (PARTITION BY postal_code ORDER BY cal_date) AS campaign_seq
    FROM candidate_spikes
),
promo_launches AS (
    SELECT * EXCLUDE (rn)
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
    CAST(cal_date + INTERVAL 14 DAY AS DATE) AS promo_end_date,
    ROUND(baseline_online_daily, 3) AS baseline_online_daily,
    ROUND(baseline_store_daily, 3) AS baseline_store_daily,
    ROUND(campaign_online_15d / 15.0, 3) AS campaign_online_daily,
    ROUND(campaign_store_15d / 15.0, 3) AS campaign_store_daily,
    CAST(campaign_online_15d AS BIGINT) AS campaign_online_15d,
    CAST(campaign_store_15d AS BIGINT) AS campaign_store_15d,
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

CREATE OR REPLACE TABLE mart_sku_velocity AS
WITH warehouse_bounds AS (
    SELECT MAX(t_dat) AS max_warehouse_date
    FROM fct_transactions
),
sku_daily AS (
    SELECT
        article_id,
        t_dat,
        COUNT(*) AS daily_units,
        SUM(price) AS daily_rev,
        COUNT(*) FILTER (WHERE sales_channel_id = 1) AS daily_store_units,
        COUNT(*) FILTER (WHERE sales_channel_id = 2) AS daily_online_units
    FROM fct_transactions
    GROUP BY 1, 2
),
sku_rolling AS (
    SELECT
        d.*,
        FIRST_VALUE(d.t_dat) OVER (PARTITION BY d.article_id ORDER BY d.t_dat) AS first_sale_date,
        SUM(d.daily_units) OVER (
            PARTITION BY d.article_id
            ORDER BY d.t_dat
            RANGE BETWEEN INTERVAL 27 DAY PRECEDING AND CURRENT ROW
        ) AS rolling_28d_units
    FROM sku_daily d
),
sku_agg AS (
    SELECT
        r.article_id,
        r.first_sale_date,
        MAX(r.t_dat) AS last_sale_date,
        COUNT(DISTINCT DATE_TRUNC('month', r.t_dat)) AS active_months,
        SUM(r.daily_units) AS total_units,
        ROUND(SUM(r.daily_rev), 2) AS total_revenue_usd,
        ROUND(SUM(r.daily_rev) / NULLIF(SUM(r.daily_units), 0), 2) AS avg_unit_price_usd,
        SUM(r.daily_store_units) AS store_units,
        SUM(r.daily_online_units) AS online_units,
        SUM(CASE WHEN r.t_dat <= r.first_sale_date + INTERVAL 27 DAY THEN r.daily_units ELSE 0 END) AS launch_28d_units,
        MAX(r.rolling_28d_units) AS peak_28d_units,
        SUM(CASE WHEN r.t_dat >= b.max_warehouse_date - INTERVAL 27 DAY THEN r.daily_units ELSE 0 END) AS recent_28d_units,
        SUM(CASE
            WHEN r.t_dat >= b.max_warehouse_date - INTERVAL 55 DAY
             AND r.t_dat < b.max_warehouse_date - INTERVAL 27 DAY
            THEN r.daily_units ELSE 0
        END) AS prior_28d_units,
        DATEDIFF('day', MAX(r.t_dat), b.max_warehouse_date) AS days_since_last_sale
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
        ROUND(a.online_units * 100.0 / NULLIF(a.total_units, 0), 2) AS online_share_pct,
        a.total_revenue_usd,
        a.avg_unit_price_usd,
        a.launch_28d_units,
        a.peak_28d_units,
        a.recent_28d_units,
        a.prior_28d_units,
        a.days_since_last_sale,
        ROUND((1.0 - a.recent_28d_units * 1.0 / NULLIF(a.peak_28d_units, 0)) * 100.0, 2) AS velocity_decay_pct,
        ROUND(a.peak_28d_units * 1.0 / NULLIF(a.total_units / 24.0, 0), 2) AS peak_to_mean_28d_ratio,
        CASE
            WHEN a.active_months >= 16
             AND a.total_units >= 70
             AND a.days_since_last_sale <= 45
             AND (a.peak_28d_units * 1.0 / NULLIF(a.total_units / 24.0, 0)) < 3.0
                THEN 'Fast-Turn Core'
            WHEN a.total_units >= 45
             AND a.peak_28d_units >= 12
             AND (a.peak_28d_units * 1.0 / NULLIF(a.total_units / 24.0, 0)) >= 2.1
             AND (
                 a.recent_28d_units >= 4
                 OR (DATEDIFF('day', a.first_sale_date, a.last_sale_date) >= 365 AND a.active_months >= 10)
             )
                THEN 'Seasonal Peak'
            ELSE 'Long-Tail Markdown Candidates'
        END AS velocity_class
    FROM sku_agg a
    JOIN dim_articles art ON a.article_id = art.article_id
)
SELECT
    *,
    CASE
        WHEN velocity_class = 'Long-Tail Markdown Candidates' THEN
            CAST(GREATEST(ROUND(GREATEST(launch_28d_units, peak_28d_units) * 1.45 - recent_28d_units * 2.5, 0), 5) AS BIGINT)
        WHEN velocity_class = 'Seasonal Peak' THEN
            CAST(GREATEST(ROUND(peak_28d_units * 0.55 - recent_28d_units * 1.2, 0), 0) AS BIGINT)
        ELSE
            CAST(ROUND(recent_28d_units * 0.10, 0) AS BIGINT)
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
FROM scored
ORDER BY markdown_exposure_usd DESC, total_units DESC;


-- 4. Mart: Garment Group x Index Group x Channel Summary --------------------

CREATE OR REPLACE TABLE mart_garment_channel_summary AS
SELECT
    a.index_group_name,
    a.garment_group_name,
    t.channel_name,
    COUNT(*) AS total_units,
    COUNT(DISTINCT t.article_id) AS active_skus,
    COUNT(DISTINCT t.customer_id) AS unique_customers,
    ROUND(SUM(t.price), 2) AS total_revenue_usd,
    ROUND(AVG(t.price), 2) AS avg_unit_price_usd
FROM fct_transactions t
JOIN dim_articles a ON t.article_id = a.article_id
GROUP BY 1, 2, 3
ORDER BY total_revenue_usd DESC;


-- 5. Mart: Monthly Omnichannel Velocity Trends -------------------------------

CREATE OR REPLACE TABLE mart_monthly_omnichannel_trends AS
SELECT
    CAST(DATE_TRUNC('month', t_dat) AS DATE) AS sales_month,
    channel_name,
    COUNT(*) AS total_units,
    COUNT(DISTINCT article_id) AS active_skus,
    COUNT(DISTINCT customer_id) AS unique_customers,
    ROUND(SUM(price), 2) AS total_revenue_usd,
    ROUND(AVG(price), 2) AS avg_unit_price_usd
FROM fct_transactions
GROUP BY 1, 2
ORDER BY sales_month, channel_name;


-- 6. Mart: Postal-Code Hub Omnichannel & Cannibalization Summary -------------

CREATE OR REPLACE TABLE mart_postal_hub_summary AS
WITH hub_tx AS (
    SELECT
        c.postal_code,
        COUNT(*) AS total_units,
        COUNT(*) FILTER (WHERE t.sales_channel_id = 1) AS store_units,
        COUNT(*) FILTER (WHERE t.sales_channel_id = 2) AS online_units,
        ROUND(SUM(t.price), 2) AS total_revenue_usd,
        COUNT(DISTINCT t.customer_id) AS active_customers
    FROM fct_transactions t
    JOIN dim_customers c ON t.customer_id = c.customer_id
    GROUP BY 1
),
hub_promos AS (
    SELECT
        postal_code,
        COUNT(*) AS promo_events,
        ROUND(AVG(online_lift_pct), 2) AS avg_online_lift_pct,
        ROUND(AVG(store_cannibalization_pct), 2) AS avg_store_cannibalization_pct,
        ROUND(AVG(cannibalization_ratio), 4) AS avg_cannibalization_ratio,
        ROUND(SUM(net_omnichannel_unit_delta), 2) AS total_net_unit_delta
    FROM mart_promo_cannibalization
    GROUP BY 1
)
SELECT
    h.postal_code,
    h.active_customers,
    h.total_units,
    h.store_units,
    h.online_units,
    ROUND(h.online_units * 100.0 / NULLIF(h.total_units, 0), 2) AS online_mix_pct,
    h.total_revenue_usd,
    COALESCE(p.promo_events, 0) AS promo_events,
    p.avg_online_lift_pct,
    p.avg_store_cannibalization_pct,
    p.avg_cannibalization_ratio,
    p.total_net_unit_delta
FROM hub_tx h
LEFT JOIN hub_promos p ON h.postal_code = p.postal_code
ORDER BY h.total_units DESC;
