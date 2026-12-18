from pathlib import Path
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "semiconductor_financials.db"


def create_database() -> None:
    """Create the database schema. Existing data is preserved."""
    schema = """
    PRAGMA foreign_keys = ON;

    CREATE TABLE IF NOT EXISTS financial_inputs (
        company TEXT NOT NULL,
        filing_type TEXT NOT NULL,
        fiscal_year INTEGER NOT NULL,
        period_basis TEXT,
        revenue REAL,
        gross_profit REAL,
        operating_income REAL,
        net_income REAL,
        cash REAL,
        current_assets REAL,
        current_liabilities REAL,
        total_assets REAL,
        total_debt REAL,
        equity REAL,
        operating_cash_flow REAL,
        capital_expenditures REAL,
        rd_expense REAL,
        PRIMARY KEY (company, filing_type, fiscal_year)
    );

    CREATE TABLE IF NOT EXISTS kpi_export (
        company TEXT NOT NULL,
        filing_type TEXT NOT NULL,
        fiscal_year INTEGER NOT NULL,
        metric TEXT NOT NULL,
        value REAL,
        PRIMARY KEY (company, filing_type, fiscal_year, metric)
    );

    CREATE TABLE IF NOT EXISTS load_log (
        load_id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_file TEXT NOT NULL,
        loaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        input_rows INTEGER NOT NULL,
        kpi_rows INTEGER NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_inputs_company_year
        ON financial_inputs (company, fiscal_year);

    CREATE INDEX IF NOT EXISTS idx_kpi_metric_company_year
        ON kpi_export (metric, company, fiscal_year);

    CREATE INDEX IF NOT EXISTS idx_kpi_company_filing
        ON kpi_export (company, filing_type);
    """

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DB_PATH) as connection:
        connection.executescript(schema)

    print(f"Database created/verified: {DB_PATH}")
    print("Tables: financial_inputs, kpi_export, load_log")


if __name__ == "__main__":
    create_database()
