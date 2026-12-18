import sqlite3

DB_PATH = "semiconductor_financials.db"

with sqlite3.connect(DB_PATH) as conn:
    cursor = conn.cursor()

    print("\n=== DATABASE OBJECTS ===")

    objects = cursor.execute("""
        SELECT type, name
        FROM sqlite_master
        WHERE type IN ('table', 'view')
        ORDER BY type, name
    """).fetchall()

    for object_type, name in objects:
        print(f"\n{object_type.upper()}: {name}")

        columns = cursor.execute(
            f"PRAGMA table_info('{name}')"
        ).fetchall()

        for column in columns:
            print(f"  {column[1]} | {column[2]}")

        count = cursor.execute(
            f'SELECT COUNT(*) FROM "{name}"'
        ).fetchone()[0]

        print(f"  Records: {count}")

    print("\n=== PERIOD BASIS ===")

    try:
        results = cursor.execute("""
            SELECT period_basis, filing_type, COUNT(*)
            FROM financial_inputs
            GROUP BY period_basis, filing_type
            ORDER BY filing_type, period_basis
        """).fetchall()

        for row in results:
            print(row)
    except sqlite3.Error as error:
        print(error)

    print("\n=== KPI METRIC LABELS ===")

    try:
        results = cursor.execute("""
            SELECT DISTINCT metric
            FROM kpi_export
            ORDER BY metric
        """).fetchall()

        for row in results:
            print(row[0])
    except sqlite3.Error as error:
        print(error)
