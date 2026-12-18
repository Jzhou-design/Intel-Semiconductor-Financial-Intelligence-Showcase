from pathlib import Path
import sqlite3
import sys
import math
import pandas as pd


# --------------------------------------------------
# 1. FILE CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

WORKBOOK_PATH = BASE_DIR / "Calculated Financial Ratios.xlsx"

DB_PATH = BASE_DIR / "semiconductor_financials.db"


# --------------------------------------------------
# 2. COLUMN MAPPING
# --------------------------------------------------

INPUT_COLUMNS = {

    "Company": "company",
    "Filing Type": "filing_type",
    "Fiscal Year": "fiscal_year",
    "Period Basis": "period_basis",

    "Revenue": "revenue",
    "Gross Profit": "gross_profit",
    "Operating Income": "operating_income",
    "Net Income": "net_income",

    "Cash": "cash",
    "Current Assets": "current_assets",
    "Current Liabilities": "current_liabilities",
    "Total Assets": "total_assets",

    "Total Debt": "total_debt",
    "Equity": "equity",

    "Operating Cash Flow": "operating_cash_flow",
    "CapEx": "capital_expenditures",
    "R&D Expense": "rd_expense"
}


KPI_COLUMNS = {

    "Company": "company",
    "Filing Type": "filing_type",
    "Fiscal Year": "fiscal_year",
    "Metric": "metric",
    "Value": "value"

}


NUMERIC_INPUTS = [

    "revenue",
    "gross_profit",
    "operating_income",
    "net_income",
    "cash",
    "current_assets",
    "current_liabilities",
    "total_assets",
    "total_debt",
    "equity",
    "operating_cash_flow",
    "capital_expenditures",
    "rd_expense"

]


# --------------------------------------------------
# 3. DATA CLEANING FUNCTIONS
# --------------------------------------------------

def clean_columns(df):

    df.columns = [
        str(column).strip()
        for column in df.columns
    ]

    return df


def clean_text(value):

    if pd.isna(value):
        return None

    value = str(value).strip()

    return value if value else None


def clean_company(value):

    value = clean_text(value)

    if value is None:
        return None

    companies = {

        "INTEL": "Intel",
        "INTC": "Intel",

        "AMD": "AMD",
        "ADVANCED MICRO DEVICES": "AMD",

        "NVIDIA": "NVIDIA",
        "NVDA": "NVIDIA"

    }

    return companies.get(value.upper(), value)


def clean_filing_type(value):

    value = clean_text(value)

    if value is None:
        return None

    normalized = value.upper().replace("-", "").replace(" ", "")

    if normalized == "10K":
        return "10-K"

    if normalized == "10Q":
        return "10-Q"

    return value


def clean_number(value):

    if pd.isna(value) or value == "":
        return None

    if isinstance(value, str):

        value = value.strip()

        value = value.replace(",", "")
        value = value.replace("$", "")
        value = value.replace("%", "")

        if value in ("", "-", "—", "–", "N/A", "NA", "None"):
            return None

    try:

        number = float(value)

    except (TypeError, ValueError):

        raise ValueError(
            f"Invalid numeric value: {value}"
        )

    if not math.isfinite(number):
        return None

    return number


def clean_fiscal_year(value):

    if pd.isna(value) or value == "":
        return None

    year = int(float(value))

    if year < 1900 or year > 2200:
        raise ValueError(f"Invalid fiscal year: {year}")

    return year


def validate_columns(df, required, sheet_name):

    missing = [
        column for column in required
        if column not in df.columns
    ]

    if missing:

        raise ValueError(
            f"{sheet_name} is missing columns: {missing}\n"
            f"Available columns: {list(df.columns)}"
        )


# --------------------------------------------------
# 4. PREPARE FINANCIAL INPUTS
# --------------------------------------------------

def prepare_inputs(df):

    df = clean_columns(df)

    validate_columns(
        df,
        INPUT_COLUMNS,
        "Inputs"
    )

    df = df[list(INPUT_COLUMNS)].copy()

    df = df.dropna(how="all")

    df = df.rename(columns=INPUT_COLUMNS)

    rows = []

    for _, row in df.iterrows():

        company = clean_company(row["company"])

        filing_type = clean_filing_type(
            row["filing_type"]
        )

        fiscal_year = clean_fiscal_year(
            row["fiscal_year"]
        )

        if company is None and filing_type is None and fiscal_year is None:
            continue

        if company is None or filing_type is None or fiscal_year is None:

            raise ValueError(
                "Missing Company, Filing Type, or Fiscal Year in Inputs."
            )

        numeric_values = [

            clean_number(row[column])

            for column in NUMERIC_INPUTS

        ]

        rows.append((

            company,
            filing_type,
            fiscal_year,
            clean_text(row["period_basis"]),
            *numeric_values

        ))

    keys = [
        (row[0], row[1], row[2])
        for row in rows
    ]

    if len(keys) != len(set(keys)):

        raise ValueError(
            "Duplicate financial input records detected."
        )

    return rows


# --------------------------------------------------
# 5. PREPARE KPI EXPORT
# --------------------------------------------------

def prepare_kpis(df):

    df = clean_columns(df)

    validate_columns(
        df,
        KPI_COLUMNS,
        "KPI Export"
    )

    df = df[list(KPI_COLUMNS)].copy()

    df = df.dropna(how="all")

    df = df.rename(columns=KPI_COLUMNS)

    rows = []

    for _, row in df.iterrows():

        company = clean_company(row["company"])

        filing_type = clean_filing_type(
            row["filing_type"]
        )

        fiscal_year = clean_fiscal_year(
            row["fiscal_year"]
        )

        metric = clean_text(row["metric"])

        if (
            company is None
            and filing_type is None
            and fiscal_year is None
            and metric is None
        ):
            continue

        if (
            company is None
            or filing_type is None
            or fiscal_year is None
            or metric is None
        ):

            raise ValueError(
                "Missing required fields in KPI Export."
            )

        value = clean_number(row["value"])

        rows.append((

            company,
            filing_type,
            fiscal_year,
            metric,
            value

        ))

    keys = [
        (row[0], row[1], row[2], row[3])
        for row in rows
    ]

    if len(keys) != len(set(keys)):

        raise ValueError(
            "Duplicate KPI records detected."
        )

    return rows


# --------------------------------------------------
# 6. LOAD DATA INTO SQLITE
# --------------------------------------------------

def load_data():

    if not WORKBOOK_PATH.exists():

        raise FileNotFoundError(
            f"Workbook not found: {WORKBOOK_PATH}"
        )

    if not DB_PATH.exists():

        raise FileNotFoundError(
            "Database not found. Run 03_create_database.py first."
        )

    excel_file = pd.ExcelFile(
        WORKBOOK_PATH,
        engine="openpyxl"
    )

    required_sheets = {
        "Inputs",
        "KPI Export"
    }

    missing_sheets = required_sheets - set(
        excel_file.sheet_names
    )

    if missing_sheets:

        raise ValueError(
            f"Missing workbook sheets: {missing_sheets}"
        )

    # Read workbook data

    inputs_df = pd.read_excel(
        excel_file,
        sheet_name="Inputs"
    )

    kpi_df = pd.read_excel(
        excel_file,
        sheet_name="KPI Export"
    )

    # Clean and validate data

    input_rows = prepare_inputs(inputs_df)

    kpi_rows = prepare_kpis(kpi_df)

    if not input_rows:
        raise ValueError("No financial input records found.")

    if not kpi_rows:
        raise ValueError("No KPI records found.")

    # Connect to database

    with sqlite3.connect(DB_PATH) as connection:

        try:

            connection.execute("BEGIN")

            # Refresh existing records

            connection.execute(
                "DELETE FROM financial_inputs"
            )

            connection.execute(
                "DELETE FROM kpi_export"
            )

            # Insert financial inputs

            connection.executemany(

                """
                INSERT INTO financial_inputs (

                    company,
                    filing_type,
                    fiscal_year,
                    period_basis,

                    revenue,
                    gross_profit,
                    operating_income,
                    net_income,

                    cash,
                    current_assets,
                    current_liabilities,
                    total_assets,

                    total_debt,
                    equity,

                    operating_cash_flow,
                    capital_expenditures,
                    rd_expense

                )

                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,

                input_rows

            )

            # Insert calculated KPIs

            connection.executemany(

                """
                INSERT INTO kpi_export (

                    company,
                    filing_type,
                    fiscal_year,
                    metric,
                    value

                )

                VALUES (?, ?, ?, ?, ?)
                """,

                kpi_rows

            )

            # Record successful load

            connection.execute(

                """
                INSERT INTO load_log (
                    source_file,
                    input_rows,
                    kpi_rows
                )

                VALUES (?, ?, ?)
                """,

                (
                    WORKBOOK_PATH.name,
                    len(input_rows),
                    len(kpi_rows)
                )

            )

            connection.commit()

        except Exception:

            connection.rollback()

            raise

    print("\nData successfully loaded.")

    print(f"Financial input records: {len(input_rows)}")
    print(f"KPI records: {len(kpi_rows)}")

    # --------------------------------------------------
    # 7. VALIDATE IMPORTED RECORDS
    # --------------------------------------------------

    with sqlite3.connect(DB_PATH) as connection:

        print("\nFinancial Inputs:")

        results = pd.read_sql_query(

            """
            SELECT
                company,
                filing_type,
                COUNT(*) AS records

            FROM financial_inputs

            GROUP BY company, filing_type

            ORDER BY company, filing_type

            """,

            connection

        )

        print(results.to_string(index=False))

        print("\nKPI Export:")

        results = pd.read_sql_query(

            """
            SELECT
                company,
                filing_type,
                COUNT(*) AS records

            FROM kpi_export

            GROUP BY company, filing_type

            ORDER BY company, filing_type

            """,

            connection

        )

        print(results.to_string(index=False))


# --------------------------------------------------
# 8. RUN SCRIPT
# --------------------------------------------------

if __name__ == "__main__":

    if len(sys.argv) > 1:

        WORKBOOK_PATH = Path(
            sys.argv[1]
        ).expanduser().resolve()

    load_data()
