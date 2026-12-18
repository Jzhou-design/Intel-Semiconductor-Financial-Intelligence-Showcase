from pathlib import Path
from datetime import datetime, timezone
import json
import math
import sqlite3
import sys

import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "semiconductor_financials.db"

# Z-score configuration
MIN_ZSCORE_SAMPLE = 5
MODERATE_ZSCORE = 2.0
SIGNIFICANT_ZSCORE = 3.0

# Isolation Forest configuration
MIN_IFOREST_SAMPLE = 20
N_ESTIMATORS = 200
RANDOM_STATE = 42

# Each model analyzes one financial category.
METRIC_GROUPS = {
    "Profitability": [
        "gross_margin",
        "operating_margin",
        "net_margin",
    ],
    "Credit Risk & Liquidity": [
        "current_ratio",
        "debt_to_equity",
        "debt_to_assets",
        "cash_ratio",
        "working_capital",
        "net_debt",
    ],
    "Capital Allocation": [
        "free_cash_flow",
        "rd_intensity",
        "capex_intensity",
        "operating_cash_flow_conversion",
    ],
}

METRIC_LABELS = {
    "gross_margin": "Gross Margin",
    "operating_margin": "Operating Margin",
    "net_margin": "Net Margin",
    "current_ratio": "Current Ratio",
    "debt_to_equity": "Debt-to-Equity",
    "debt_to_assets": "Debt-to-Assets",
    "cash_ratio": "Cash Ratio",
    "working_capital": "Working Capital",
    "net_debt": "Net Debt",
    "free_cash_flow": "Free Cash Flow",
    "rd_intensity": "R&D Intensity",
    "capex_intensity": "CapEx Intensity",
    "operating_cash_flow_conversion": "OCF Conversion",
}


# ============================================================
# 2. DATABASE CONNECTION AND VALIDATION
# ============================================================

def connect_database():
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found: {DB_PATH}"
        )

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    # SQLite does not guarantee a built-in SQRT function.
    # Register it so the SQL engine can calculate standard
    # deviations and Z-scores reliably.
    connection.create_function(
        "SQRT",
        1,
        lambda value: (
            math.sqrt(max(0.0, value))
            if value is not None
            else None
        ),
        deterministic=True,
    )

    return connection


def validate_database(connection):
    required_objects = [
        "financial_inputs",
        "kpi_export",
        "v_peer_comparison",
    ]

    for object_name in required_objects:
        result = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE name = ?
            """,
            (object_name,),
        ).fetchone()

        if result is None:
            raise RuntimeError(
                f"Required database object is missing: "
                f"{object_name}"
            )

    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(v_peer_comparison)"
        ).fetchall()
    }

    required_columns = {
        "company",
        "filing_type",
        "fiscal_year",
        "period_basis",
        *METRIC_LABELS.keys(),
    }

    missing = required_columns - columns

    if missing:
        raise RuntimeError(
            "Missing columns in v_peer_comparison: "
            + ", ".join(sorted(missing))
        )

    record_count = connection.execute(
        "SELECT COUNT(*) FROM v_peer_comparison"
    ).fetchone()[0]

    if record_count == 0:
        raise RuntimeError(
            "v_peer_comparison contains no records."
        )

    return record_count


# ============================================================
# 3. CREATE DATABASE OBJECTS
# ============================================================

def create_database_objects(connection):

    # Central feature view.
    # This does not modify the existing financial views.

    connection.execute(
        """
        DROP VIEW IF EXISTS v_anomaly_features
        """
    )

    connection.execute(
        """
        CREATE VIEW v_anomaly_features AS
        SELECT
            company,
            filing_type,
            fiscal_year,
            period_basis,
            gross_margin,
            operating_margin,
            net_margin,
            current_ratio,
            debt_to_equity,
            debt_to_assets,
            cash_ratio,
            working_capital,
            net_debt,
            free_cash_flow,
            rd_intensity,
            capex_intensity,
            operating_cash_flow_conversion
        FROM v_peer_comparison
        """
    )

    # Z-score results.

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS zscore_results (
            result_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            company TEXT NOT NULL,
            filing_type TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            period_basis TEXT NOT NULL,
            category TEXT NOT NULL,
            metric TEXT NOT NULL,
            metric_value REAL,
            sample_size INTEGER,
            group_mean REAL,
            group_stddev REAL,
            z_score REAL,
            classification TEXT NOT NULL,
            direction TEXT,
            is_flagged INTEGER NOT NULL
        )
        """
    )

    # Isolation Forest results.

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS isolation_forest_results (
            result_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            company TEXT NOT NULL,
            filing_type TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            period_basis TEXT NOT NULL,
            category TEXT NOT NULL,
            features_used TEXT,
            feature_count INTEGER,
            training_sample_size INTEGER,
            anomaly_score REAL,
            prediction INTEGER,
            classification TEXT NOT NULL,
            is_flagged INTEGER NOT NULL,
            model_status TEXT NOT NULL
        )
        """
    )

    # Manual review records.

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS anomaly_review (
            review_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            method TEXT NOT NULL,
            company TEXT NOT NULL,
            filing_type TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            period_basis TEXT NOT NULL,
            category TEXT NOT NULL,
            metric TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'Pending',
            review_notes TEXT,
            reviewed_at TEXT
        )
        """
    )

    # Execution history.

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS anomaly_run_log (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            source_rows INTEGER DEFAULT 0,
            zscore_rows INTEGER DEFAULT 0,
            isolation_forest_rows INTEGER DEFAULT 0,
            notes TEXT
        )
        """
    )

    # Indexes.

    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_zscore_company_metric
        ON zscore_results (
            company,
            metric,
            fiscal_year
        )
        """
    )

    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_iforest_company_category
        ON isolation_forest_results (
            company,
            category,
            fiscal_year
        )
        """
    )

    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_review_status
        ON anomaly_review (review_status)
        """
    )

    connection.commit()


# ============================================================
# 4. SQL-BASED Z-SCORE ANALYSIS
# ============================================================

def build_metric_union():

    statements = []

    for category, metrics in METRIC_GROUPS.items():

        for metric in metrics:

            label = METRIC_LABELS[metric]

            statements.append(
                f"""
                SELECT
                    company,
                    filing_type,
                    fiscal_year,
                    period_basis,
                    '{category}' AS category,
                    '{label}' AS metric,
                    {metric} AS value
                FROM v_anomaly_features
                WHERE {metric} IS NOT NULL
                """
            )

    return "\nUNION ALL\n".join(statements)


def run_zscore_analysis(connection, run_id):

    metric_union = build_metric_union()

    sql = f"""
    WITH metric_observations AS (

        {metric_union}

    ),

    stats_base AS (

        SELECT
            company,
            filing_type,
            period_basis,
            category,
            metric,
            COUNT(*) AS sample_size,
            SUM(value) AS sum_value,
            SUM(value * value) AS sum_squares,
            AVG(value) AS group_mean

        FROM metric_observations

        GROUP BY
            company,
            filing_type,
            period_basis,
            category,
            metric

    ),

    stats AS (

        SELECT
            *,
            CASE
                WHEN sample_size > 1 THEN
                    SQRT(
                        MAX(
                            0.0,
                            (
                                sum_squares
                                -
                                (
                                    sum_value * sum_value
                                    / sample_size
                                )
                            )
                            / (sample_size - 1)
                        )
                    )
                ELSE NULL
            END AS group_stddev

        FROM stats_base

    ),

    scored AS (

        SELECT
            m.*,
            s.sample_size,
            s.group_mean,
            s.group_stddev,

            CASE
                WHEN s.sample_size >= ?
                     AND s.group_stddev > 0
                THEN
                    (
                        m.value - s.group_mean
                    ) / s.group_stddev
                ELSE NULL
            END AS z_score

        FROM metric_observations m

        JOIN stats s
            ON m.company = s.company
            AND m.filing_type = s.filing_type
            AND m.period_basis = s.period_basis
            AND m.category = s.category
            AND m.metric = s.metric

    )

    INSERT INTO zscore_results (
        run_id,
        company,
        filing_type,
        fiscal_year,
        period_basis,
        category,
        metric,
        metric_value,
        sample_size,
        group_mean,
        group_stddev,
        z_score,
        classification,
        direction,
        is_flagged
    )

    SELECT
        ?,
        company,
        filing_type,
        fiscal_year,
        period_basis,
        category,
        metric,
        value,
        sample_size,
        group_mean,
        group_stddev,
        z_score,

        CASE
            WHEN sample_size < ? THEN
                'INSUFFICIENT_SAMPLE'

            WHEN group_stddev IS NULL
                 OR group_stddev = 0 THEN
                'ZERO_VARIANCE'

            WHEN ABS(z_score) >= 3.0 THEN
                'SIGNIFICANT'

            WHEN ABS(z_score) >= 2.0 THEN
                'MODERATE'

            ELSE
                'NORMAL'
        END,

        CASE
            WHEN z_score >= 2.0 THEN 'HIGH'
            WHEN z_score <= -2.0 THEN 'LOW'
            ELSE 'NONE'
        END,

        CASE
            WHEN z_score IS NOT NULL
                 AND ABS(z_score) >= 2.0
            THEN 1
            ELSE 0
        END

    FROM scored
    """

    connection.execute(
        sql,
        (
            MIN_ZSCORE_SAMPLE,
            run_id,
            MIN_ZSCORE_SAMPLE,
        ),
    )

    connection.commit()

    count = connection.execute(
        """
        SELECT COUNT(*)
        FROM zscore_results
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()[0]

    return count


# ============================================================
# 5. ISOLATION FOREST ANALYSIS
# ============================================================

def run_isolation_forest(connection, run_id):

    data = pd.read_sql_query(
        """
        SELECT *
        FROM v_anomaly_features
        ORDER BY
            company,
            filing_type,
            fiscal_year
        """,
        connection,
    )

    results = []

    grouping_columns = [
        "company",
        "filing_type",
        "period_basis",
    ]

    for category, metrics in METRIC_GROUPS.items():

        print(
            f"\nAnalyzing Isolation Forest category: "
            f"{category}"
        )

        for group_key, group in data.groupby(
            grouping_columns,
            dropna=False,
        ):

            company, filing_type, period_basis = group_key

            available_features = [
                metric
                for metric in metrics
                if metric in group.columns
                and group[metric].notna().any()
            ]

            # No usable financial features.

            if not available_features:

                for _, row in group.iterrows():

                    results.append(
                        make_iforest_record(
                            run_id,
                            row,
                            category,
                            [],
                            None,
                            None,
                            None,
                            "NO_FEATURE_DATA",
                        )
                    )

                continue

            # Remove rows with no values across the
            # available features.

            eligible = group.dropna(
                subset=available_features,
                how="all",
            ).copy()

            sample_size = len(eligible)

            # Insufficient observations:
            # preserve the records but do not fit a model.

            if sample_size < MIN_IFOREST_SAMPLE:

                for _, row in group.iterrows():

                    results.append(
                        make_iforest_record(
                            run_id,
                            row,
                            category,
                            available_features,
                            len(available_features),
                            sample_size,
                            None,
                            "INSUFFICIENT_SAMPLE",
                        )
                    )

                continue

            # Median imputation allows the model to
            # accommodate individual missing metric values.

            try:

                imputer = SimpleImputer(
                    strategy="median"
                )

                X = imputer.fit_transform(
                    eligible[available_features]
                )

                model = IsolationForest(
                    n_estimators=N_ESTIMATORS,
                    contamination="auto",
                    random_state=RANDOM_STATE,
                    max_samples=min(256, sample_size),
                    n_jobs=-1,
                )

                predictions = model.fit_predict(X)

                # Lower decision_function values indicate
                # more unusual observations.
                # Negating makes higher scores more unusual.

                anomaly_scores = -model.decision_function(X)

                eligible_indices = set(eligible.index)

                prediction_map = dict(
                    zip(eligible.index, predictions)
                )

                score_map = dict(
                    zip(eligible.index, anomaly_scores)
                )

                for index, row in group.iterrows():

                    if index not in eligible_indices:

                        results.append(
                            make_iforest_record(
                                run_id,
                                row,
                                category,
                                available_features,
                                len(available_features),
                                sample_size,
                                None,
                                "INCOMPLETE_FEATURES",
                            )
                        )

                        continue

                    prediction = int(
                        prediction_map[index]
                    )

                    score = float(
                        score_map[index]
                    )

                    flagged = prediction == -1

                    results.append(
                        make_iforest_record(
                            run_id,
                            row,
                            category,
                            available_features,
                            len(available_features),
                            sample_size,
                            score,
                            "MODEL_FITTED",
                            prediction=prediction,
                            flagged=flagged,
                        )
                    )

            except Exception as error:

                print(
                    f"Model error for {company}, "
                    f"{filing_type}, {category}: {error}"
                )

                for _, row in group.iterrows():

                    results.append(
                        make_iforest_record(
                            run_id,
                            row,
                            category,
                            available_features,
                            len(available_features),
                            sample_size,
                            None,
                            "MODEL_ERROR",
                        )
                    )

    connection.executemany(
        """
        INSERT INTO isolation_forest_results (
            run_id,
            company,
            filing_type,
            fiscal_year,
            period_basis,
            category,
            features_used,
            feature_count,
            training_sample_size,
            anomaly_score,
            prediction,
            classification,
            is_flagged,
            model_status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        results,
    )

    connection.commit()

    return len(results)


def make_iforest_record(
    run_id,
    row,
    category,
    features,
    feature_count,
    sample_size,
    score,
    status,
    prediction=None,
    flagged=False,
):

    if status == "MODEL_FITTED":
        classification = (
            "ANOMALY" if flagged else "NORMAL"
        )
    else:
        classification = status

    return (
        run_id,
        row["company"],
        row["filing_type"],
        int(row["fiscal_year"]),
        row["period_basis"],
        category,
        json.dumps(features),
        feature_count,
        sample_size,
        score,
        prediction,
        classification,
        int(flagged),
        status,
    )


# ============================================================
# 6. CREATE MANUAL REVIEW RECORDS
# ============================================================

def create_review_records(connection, run_id):

    # Z-score flags.

    connection.execute(
        """
        INSERT INTO anomaly_review (
            run_id,
            method,
            company,
            filing_type,
            fiscal_year,
            period_basis,
            category,
            metric
        )

        SELECT
            run_id,
            'Z-SCORE',
            company,
            filing_type,
            fiscal_year,
            period_basis,
            category,
            metric

        FROM zscore_results

        WHERE run_id = ?
          AND is_flagged = 1
        """,
        (run_id,),
    )

    # Isolation Forest flags.

    connection.execute(
        """
        INSERT INTO anomaly_review (
            run_id,
            method,
            company,
            filing_type,
            fiscal_year,
            period_basis,
            category,
            metric
        )

        SELECT
            run_id,
            'ISOLATION_FOREST',
            company,
            filing_type,
            fiscal_year,
            period_basis,
            category,
            'MULTIVARIATE'

        FROM isolation_forest_results

        WHERE run_id = ?
          AND is_flagged = 1
        """,
        (run_id,),
    )

    connection.commit()


# ============================================================
# 7. EXECUTION SUMMARY
# ============================================================

def print_summary(connection, run_id):

    print("\n" + "=" * 60)
    print("ANOMALY DETECTION SUMMARY")
    print("=" * 60)

    zscore_summary = connection.execute(
        """
        SELECT
            classification,
            COUNT(*) AS records

        FROM zscore_results

        WHERE run_id = ?

        GROUP BY classification

        ORDER BY classification
        """,
        (run_id,),
    ).fetchall()

    print("\nZ-SCORE RESULTS")

    for row in zscore_summary:
        print(
            f"{row['classification']}: "
            f"{row['records']}"
        )

    iforest_summary = connection.execute(
        """
        SELECT
            category,
            model_status,
            classification,
            COUNT(*) AS records

        FROM isolation_forest_results

        WHERE run_id = ?

        GROUP BY
            category,
            model_status,
            classification

        ORDER BY category, model_status
        """,
        (run_id,),
    ).fetchall()

    print("\nISOLATION FOREST RESULTS")

    for row in iforest_summary:
        print(
            f"{row['category']} | "
            f"{row['model_status']} | "
            f"{row['classification']}: "
            f"{row['records']}"
        )

    flagged_count = connection.execute(
        """
        SELECT COUNT(*)
        FROM anomaly_review
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()[0]

    print(
        f"\nObservations requiring manual review: "
        f"{flagged_count}"
    )

    print("\nResults are stored in SQLite.")
    print("Run ID:", run_id)
    print("=" * 60)


# ============================================================
# 8. MAIN EXECUTION
# ============================================================

def main():

    connection = None
    run_id = None

    try:

        print("Starting anomaly detection...")

        connection = connect_database()

        source_rows = validate_database(connection)

        create_database_objects(connection)

        started_at = datetime.now(
            timezone.utc
        ).isoformat()

        cursor = connection.execute(
            """
            INSERT INTO anomaly_run_log (
                started_at,
                status,
                source_rows,
                notes
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                started_at,
                "RUNNING",
                source_rows,
                (
                    "SQL Z-score and three-category "
                    "Isolation Forest analysis."
                ),
            ),
        )

        run_id = cursor.lastrowid
        connection.commit()

        print("Database validated.")
        print("Source observations:", source_rows)
        print("Run ID:", run_id)

        # Run SQL Z-score analysis.

        zscore_count = run_zscore_analysis(
            connection,
            run_id,
        )

        print(
            "\nZ-score records generated:",
            zscore_count,
        )

        # Run the three Isolation Forest categories.

        iforest_count = run_isolation_forest(
            connection,
            run_id,
        )

        print(
            "\nIsolation Forest records generated:",
            iforest_count,
        )

        # Create manual review records.

        create_review_records(
            connection,
            run_id,
        )

        # Complete execution history.

        completed_at = datetime.now(
            timezone.utc
        ).isoformat()

        connection.execute(
            """
            UPDATE anomaly_run_log

            SET
                completed_at = ?,
                status = 'SUCCESS',
                zscore_rows = ?,
                isolation_forest_rows = ?,
                notes = ?

            WHERE run_id = ?
            """,
            (
                completed_at,
                zscore_count,
                iforest_count,
                (
                    "Execution completed. Results retained "
                    "in SQLite for historical analysis."
                ),
                run_id,
            ),
        )

        connection.commit()

        print_summary(
            connection,
            run_id,
        )

        print("\nScript 06 completed successfully.")

    except Exception as error:

        if connection is not None:

            connection.rollback()

            if run_id is not None:

                connection.execute(
                    """
                    UPDATE anomaly_run_log

                    SET
                        completed_at = ?,
                        status = 'FAILED',
                        notes = ?

                    WHERE run_id = ?
                    """,
                    (
                        datetime.now(
                            timezone.utc
                        ).isoformat(),
                        str(error),
                        run_id,
                    ),
                )

                connection.commit()

        print("\nERROR:", error)
        sys.exit(1)

    finally:

        if connection is not None:
            connection.close()


if __name__ == "__main__":
    main()
