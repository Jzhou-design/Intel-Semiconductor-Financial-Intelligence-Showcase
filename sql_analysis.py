from pathlib import Path
import sqlite3


# --------------------------------------------------
# 1. DATABASE CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

DB_PATH = BASE_DIR / "semiconductor_financials.db"


# --------------------------------------------------
# 2. METRIC MAPPING
# --------------------------------------------------

# Normalize metric names to make matching less sensitive
# to spaces, hyphens, underscores, and capitalization.

def normalize_metric_sql(column="metric"):

    return f"""
        LOWER(
            REPLACE(
                REPLACE(
                    REPLACE(
                        REPLACE(TRIM({column}), ' ', ''),
                        '-', ''
                    ),
                    '_', ''
                ),
                '/', ''
            )
        )
    """


METRIC_GROUPS = {

    "profitability": {

        "gross_margin": [
            "grossmargin"
        ],

        "operating_margin": [
            "operatingmargin"
        ],

        "net_margin": [
            "netmargin"
        ]

    },

    "credit_risk": {

        "current_ratio": [
            "currentratio"
        ],

        "cash_ratio": [
            "cashratio"
        ],

        "working_capital": [
            "workingcapital"
        ],

        "debt_to_equity": [
            "debttoequity"
        ],

        "debt_to_assets": [
            "debttoassets"
        ],

        "net_debt": [
            "netdebt"
        ]

    },

    "capital_allocation": {

        "free_cash_flow": [
            "freecashflow"
        ],

        "rd_intensity": [
            "r&dintensity",
            "rdintensity"
        ],

        "capex_intensity": [
            "capexintensity"
        ],

        "operating_cash_flow_conversion": [
            "operatingcashflowconversion",
            "ocfconversion"
        ]

    }

}


# --------------------------------------------------
# 3. GENERATE KPI VIEW
# --------------------------------------------------

def generate_kpi_view(view_name, metrics):

    metric_expression = normalize_metric_sql()

    columns = []

    for column_name, aliases in metrics.items():

        alias_list = ", ".join(
            f"'{alias}'" for alias in aliases
        )

        columns.append(

            f"""
            MAX(
                CASE
                    WHEN {metric_expression}
                    IN ({alias_list})
                    THEN value
                END
            ) AS {column_name}
            """

        )

    columns_sql = ",\n".join(columns)

    sql = f"""

    CREATE VIEW {view_name} AS

    SELECT

        company,
        filing_type,
        fiscal_year,
        period_basis,

        {columns_sql}

    FROM (

        SELECT

            k.company,
            k.filing_type,
            k.fiscal_year,
            k.metric,
            k.value,
            f.period_basis

        FROM kpi_export k

        LEFT JOIN financial_inputs f

            ON k.company = f.company
            AND k.filing_type = f.filing_type
            AND k.fiscal_year = f.fiscal_year

    )

    GROUP BY

        company,
        filing_type,
        fiscal_year,
        period_basis

    ORDER BY

        company,
        fiscal_year,
        filing_type

    """

    return sql


# --------------------------------------------------
# 4. CREATE PEER COMPARISON VIEW
# --------------------------------------------------

def generate_peer_comparison_view():

    all_metrics = {}

    for group in METRIC_GROUPS.values():

        all_metrics.update(group)

    metric_expression = normalize_metric_sql()

    columns = []

    for column_name, aliases in all_metrics.items():

        alias_list = ", ".join(
            f"'{alias}'" for alias in aliases
        )

        columns.append(

            f"""
            MAX(
                CASE
                    WHEN {metric_expression}
                    IN ({alias_list})
                    THEN value
                END
            ) AS {column_name}
            """

        )

    columns_sql = ",\n".join(columns)

    return f"""

    CREATE VIEW v_peer_comparison AS

    SELECT

        company,
        filing_type,
        fiscal_year,
        period_basis,

        {columns_sql}

    FROM (

        SELECT

            k.company,
            k.filing_type,
            k.fiscal_year,
            k.metric,
            k.value,
            f.period_basis

        FROM kpi_export k

        LEFT JOIN financial_inputs f

            ON k.company = f.company
            AND k.filing_type = f.filing_type
            AND k.fiscal_year = f.fiscal_year

    )

    GROUP BY

        company,
        filing_type,
        fiscal_year,
        period_basis

    ORDER BY

        fiscal_year,
        company,
        filing_type

    """


# --------------------------------------------------
# 5. VALIDATE DATABASE
# --------------------------------------------------

def validate_database(connection):

    required_tables = [
        "financial_inputs",
        "kpi_export"
    ]

    for table in required_tables:

        result = connection.execute(

            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            AND name = ?
            """,

            (table,)

        ).fetchone()

        if result is None:

            raise ValueError(
                f"Required database table not found: {table}"
            )

    input_count = connection.execute(
        "SELECT COUNT(*) FROM financial_inputs"
    ).fetchone()[0]

    kpi_count = connection.execute(
        "SELECT COUNT(*) FROM kpi_export"
    ).fetchone()[0]

    if input_count == 0 or kpi_count == 0:

        raise ValueError(
            "Database tables are empty. "
            "Run Script 04 before Script 05."
        )

    print("Database validation successful.")

    print(f"Financial input records: {input_count}")
    print(f"KPI records: {kpi_count}")


# --------------------------------------------------
# 6. CREATE SQL VIEWS
# --------------------------------------------------

def create_views():

    if not DB_PATH.exists():

        raise FileNotFoundError(
            "Database not found. Run Script 03 and Script 04 first."
        )

    with sqlite3.connect(DB_PATH) as connection:

        validate_database(connection)

        # Remove previous versions so the views
        # are refreshed whenever this script runs.

        views = [

            "v_profitability",
            "v_credit_risk",
            "v_capital_allocation",
            "v_peer_comparison"

        ]

        for view in views:

            connection.execute(
                f"DROP VIEW IF EXISTS {view}"
            )

        # Create profitability view

        connection.execute(

            generate_kpi_view(
                "v_profitability",
                METRIC_GROUPS["profitability"]
            )

        )

        # Create credit risk view

        connection.execute(

            generate_kpi_view(
                "v_credit_risk",
                METRIC_GROUPS["credit_risk"]
            )

        )

        # Create capital allocation view

        connection.execute(

            generate_kpi_view(
                "v_capital_allocation",
                METRIC_GROUPS["capital_allocation"]
            )

        )

        # Create peer comparison view

        connection.execute(
            generate_peer_comparison_view()
        )

        connection.commit()

        print("\nSQL views created successfully.")

        for view in views:

            count = connection.execute(
                f"SELECT COUNT(*) FROM {view}"
            ).fetchone()[0]

            print(f"{view}: {count} records")


# --------------------------------------------------
# 7. PREVIEW SQL VIEWS
# --------------------------------------------------

def preview_views():

    with sqlite3.connect(DB_PATH) as connection:

        views = [

            "v_profitability",
            "v_credit_risk",
            "v_capital_allocation",
            "v_peer_comparison"

        ]

        for view in views:

            print(f"\n{'=' * 60}")
            print(view.upper())
            print("=" * 60)

            results = connection.execute(
                f"SELECT * FROM {view} LIMIT 10"
            )

            columns = [
                description[0]
                for description in results.description
            ]

            print(" | ".join(columns))

            for row in results.fetchall():

                print(" | ".join(
                    str(value) if value is not None else "NULL"
                    for value in row
                ))


# --------------------------------------------------
# 8. RUN SCRIPT
# --------------------------------------------------

if __name__ == "__main__":

    create_views()

    preview_views()
