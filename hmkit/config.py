"""Central configuration and schema constants for the H&M omnichannel warehouse."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
PARQUET_DIR = DATA_DIR / "parquet"
EXPORT_DIR = DATA_DIR / "export"
SQL_DIR = ROOT_DIR / "sql"
IMAGES_DIR = ROOT_DIR / "images"
ASSETS_DIR = ROOT_DIR / "assets"
TABLEAU_DIR = ROOT_DIR / "tableau"
DB_PATH = DATA_DIR / "hm_warehouse.duckdb"
SNAPSHOT_PATH = ASSETS_DIR / "readout_snapshot.json"

# Deterministic synthetic dataset parameters (used when Kaggle H&M CSVs are absent)
SEED = 42
N_TRANSACTIONS = 300_000
N_SKUS = 3_500
N_CUSTOMERS = 18_000
N_POSTAL_CODES = 450
N_MONTHS = 24
START_DATE = "2023-01-01"
END_DATE = "2024-12-31"

# Required Kaggle H&M raw filenames
RAW_FILES = {
    "transactions": RAW_DIR / "transactions_train.csv",
    "articles": RAW_DIR / "articles.csv",
    "customers": RAW_DIR / "customers.csv",
}

PARQUET_FILES = {
    "transactions": PARQUET_DIR / "transactions.parquet",
    "articles": PARQUET_DIR / "articles.parquet",
    "customers": PARQUET_DIR / "customers.parquet",
}

CHANNEL_LABELS = {
    1: "Physical Store",
    2: "Online",
}

VELOCITY_CLASSES = (
    "Fast-Turn Core",
    "Seasonal Peak",
    "Long-Tail Markdown Candidates",
)
