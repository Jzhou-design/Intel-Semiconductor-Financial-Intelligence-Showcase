
from pathlib import Path
import re
import pandas as pd


# ============================================================
# 1. PROJECT PATHS
# ============================================================

# Assumes this script is saved inside the project's python folder.
PROJECT_ROOT = Path(__file__).resolve().parent

RAW_DATA_DIR = PROJECT_ROOT / "raw_data"

OUTPUT_DIR = PROJECT_ROOT / "output_data" / "cleaned_workbooks"

# Automatically create output folders if they do not exist.
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# 2. FILINGS TO PROCESS
# ============================================================

FILINGS = [
    {
        "company": "intel",
        "form": "10-K",
        "filename": "2026-01-23_0000050863-26-000011_intc-20251227",
    },
    {
        "company": "intel",
        "form": "10-Q",
        "filename": "2026-07-24_0000050863-26-000157_intc-20260627",
    },
    {
        "company": "amd",
        "form": "10-K",
        "filename": "2026-02-04_0000002488-26-000018_amd-20251227",
    },
    {
        "company": "amd",
        "form": "10-Q",
        "filename": "2026-08-05_0000002488-26-000123_amd-20260627",
    },
    {
        "company": "nvidia",
        "form": "10-K",
        "filename": "2026-02-25_0001045810-26-000021_nvda-20260125",
    },
    {
        "company": "nvidia",
        "form": "10-Q",
        "filename": "2026-08-26_0001045810-26-000075_nvda-20260726",
    },
]


# ============================================================
# 3. COMPANY-SPECIFIC STATEMENT SEARCH PHRASES
# ============================================================

SEARCH_PHRASES = {
    "intel": {
        "Balance Sheet":
            "Total liabilities and stockholders' equity",

        "Income Statement":
            "Weighted average shares of common stock outstanding:",

        "Stockholders Equity":
            "Common Stock and Capital in Excess of Par Value",

        "Cash Flow Statement":
            "Cash and cash equivalents, beginning of period",
    },

    "amd": {
        "Balance Sheet":
            "Total liabilities and stockholders' equity",

        "Income Statement":
            "Income from continuing operations before income taxes and equity income",

        "Stockholders Equity":
            "Common stock repurchases for tax withholding on employee equity plans",

        "Cash Flow Statement":
            "Cash flows from operating activities:",
    },

    "nvidia": {
        "Balance Sheet":
            "Total liabilities and shareholders' equity",

        "Income Statement":
            "Weighted average shares used in per share computation:",

        "Stockholders Equity":
            "Fair value of partially vested equity awards assumed in connection with",

        "Cash Flow Statement":
            "Cash flows from operating activities:",
    },
}


# ============================================================
# 4. TEXT CLEANUP FUNCTIONS
# ============================================================

def normalize_text(value):
    """Normalize text while preserving financial values."""

    if pd.isna(value):
        return ""

    text = str(value)

    replacements = {
        "â€”": "—",
        "â€“": "–",
        "â€˜": "'",
        "â€™": "'",
        "â€œ": '"',
        "â€": '"',
        "\xa0": " ",
        "\u200b": "",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    text = re.sub(r"\s+", " ", text).strip()

    return text


def normalize_for_search(value):
    """Normalize text for phrase matching."""

    text = normalize_text(value)

    text = text.replace("’", "'")

    return text.casefold()


# ============================================================
# 5. LOCATE FILINGS
# ============================================================

def locate_filing(filing):

    folder = (
        RAW_DATA_DIR
        / filing["company"]
        / filing["form"]
    )

    if not folder.exists():
        raise FileNotFoundError(
            f"Missing filing folder: {folder}"
        )

    matches = []

    for extension in [".htm", ".html"]:
        matches.extend(
            folder.glob(filing["filename"] + extension)
        )

    if not matches:
        raise FileNotFoundError(
            f"Could not find filing:\n"
            f"{filing['filename']}\n"
            f"Expected inside: {folder}"
        )

    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple matching files found for {filing['filename']}"
        )

    return matches[0]


# ============================================================
# 6. FIND CANDIDATE FINANCIAL STATEMENT TABLES
# ============================================================

def find_candidate_tables(html_path, company):

    print(f"\nReading filing: {html_path.name}")

    tables = pd.read_html(
        html_path,
        flavor="lxml",
        displayed_only=False
    )

    candidates = []

    phrases = SEARCH_PHRASES[company]

    for table_id, table in enumerate(tables):

        table_text = " ".join(
            normalize_text(value)
            for value in table.to_numpy().flatten()
        )

        searchable_text = normalize_for_search(table_text)

        for statement, phrase in phrases.items():

            if normalize_for_search(phrase) in searchable_text:

                candidates.append({
                    "table_id": table_id,
                    "statement": statement,
                    "matched_phrase": phrase,
                    "rows": len(table),
                    "columns": len(table.columns),
                })

    return tables, candidates


# ============================================================
# 7. CLEAN EXTRACTED TABLES
# ============================================================

def clean_table(table):

    table = table.copy()

    # Normalize all cell text.
    table = table.apply(
        lambda column: column.map(normalize_text)
    )

    # Convert empty strings to missing values.
    table = table.replace("", pd.NA)

    # Remove completely empty rows.
    table = table.dropna(axis=0, how="all")

    # Remove completely empty columns.
    table = table.dropna(axis=1, how="all")

    # Remove columns containing only dollar signs and blanks.
    columns_to_remove = []

    for column in table.columns:

        values = table[column].dropna().astype(str).str.strip()

        if len(values) == 0:
            columns_to_remove.append(column)
            continue

        if values.map(lambda x: bool(re.fullmatch(r"\$+", x))).all():
            columns_to_remove.append(column)

    table = table.drop(columns=columns_to_remove)

    # Remove repeated header rows.
    if len(table) > 1:

        first_row = [
            normalize_for_search(value)
            for value in table.iloc[0].tolist()
        ]

        rows_to_keep = []

        for index, row in table.iterrows():

            current_row = [
                normalize_for_search(value)
                for value in row.tolist()
            ]

            # Keep the first row, but remove later rows
            # that exactly repeat the first row.
            if index == table.index[0] or current_row != first_row:
                rows_to_keep.append(index)

        table = table.loc[rows_to_keep]

    # Remove redundant text/account-label columns.
    table = remove_redundant_label_columns(table)

    # Reset row numbering.
    table = table.reset_index(drop=True)

    return table


def remove_redundant_label_columns(table):
    """
    Remove highly similar text columns that appear to duplicate
    account labels. Avoid comparing numeric financial columns.
    """

    table = table.copy()

    text_columns = []

    for column in table.columns:

        values = table[column].dropna().astype(str).str.strip()

        if len(values) == 0:
            continue

        text_like_count = values.map(
            lambda value: not bool(
                re.fullmatch(
                    r"[\$€£]?[\(\)\-\d,\.%]+",
                    value.replace(" ", "")
                )
            )
        ).sum()

        if text_like_count / len(values) >= 0.70:
            text_columns.append(column)

    columns_to_remove = set()

    for i, col_a in enumerate(text_columns):

        if col_a in columns_to_remove:
            continue

        values_a = (
            table[col_a]
            .fillna("")
            .astype(str)
            .map(normalize_for_search)
        )

        for col_b in text_columns[i + 1:]:

            if col_b in columns_to_remove:
                continue

            values_b = (
                table[col_b]
                .fillna("")
                .astype(str)
                .map(normalize_for_search)
            )

            if len(values_a) != len(values_b):
                continue

            nonempty_a = values_a.ne("")
            nonempty_b = values_b.ne("")

            comparable = nonempty_a | nonempty_b

            if comparable.sum() == 0:
                continue

            matches = (
                values_a[comparable] == values_b[comparable]
            ).mean()

            if matches >= 0.95:

                count_a = nonempty_a.sum()
                count_b = nonempty_b.sum()

                # Keep the column with more populated labels.
                if count_a >= count_b:
                    columns_to_remove.add(col_b)
                else:
                    columns_to_remove.add(col_a)
                    break

    return table.drop(columns=list(columns_to_remove))


# ============================================================
# 8. PROCESS ONE FILING
# ============================================================

def process_filing(filing):

    company = filing["company"]
    form = filing["form"]

    print("\n" + "=" * 65)
    print(f"PROCESSING: {company.upper()} {form}")
    print("=" * 65)

    html_path = locate_filing(filing)

    tables, candidates = find_candidate_tables(
        html_path,
        company
    )

    print(f"Total HTML tables found: {len(tables)}")
    print(f"Candidate statement matches: {len(candidates)}")

    # Create workbook output.
    output_filename = f"{company.upper()}_{form}_Extracted.xlsx"

    output_path = OUTPUT_DIR / output_filename

    inventory = []

    selected_tables = {}

    for statement in SEARCH_PHRASES[company]:

        statement_candidates = [
            candidate
            for candidate in candidates
            if candidate["statement"] == statement
        ]

        for candidate in statement_candidates:

            inventory.append({
                "Statement": candidate["statement"],
                "Table ID": candidate["table_id"],
                "Matched Phrase": candidate["matched_phrase"],
                "Rows": candidate["rows"],
                "Columns": candidate["columns"],
                "Selected": False,
            })

        if statement_candidates:

            # Select the first matching table in filing order.
            selected = statement_candidates[0]

            selected_id = selected["table_id"]

            selected_tables[statement] = clean_table(
                tables[selected_id]
            )

            # Mark selected table in inventory.
            for item in inventory:

                if (
                    item["Statement"] == statement
                    and item["Table ID"] == selected_id
                ):
                    item["Selected"] = True

            print(
                f"{statement}: selected table {selected_id}"
            )

        else:

            print(f"WARNING: No match found for {statement}")

            selected_tables[statement] = pd.DataFrame({
                "MANUAL REVIEW REQUIRED": [
                    "No matching table was found automatically.",
                    "Check the original SEC filing."
                ]
            })

    inventory_df = pd.DataFrame(inventory)

    if inventory_df.empty:
        inventory_df = pd.DataFrame(columns=[
            "Statement",
            "Table ID",
            "Matched Phrase",
            "Rows",
            "Columns",
            "Selected",
        ])

    source_info = pd.DataFrame({
        "Field": [
            "Company",
            "Filing Type",
            "Source Filename",
            "Source Path",
            "Project Folder",
        ],
        "Value": [
            company.upper(),
            form,
            html_path.name,
            str(html_path),
            str(PROJECT_ROOT),
        ],
    })

    # Write workbook.
    with pd.ExcelWriter(
        output_path,
        engine="openpyxl"
    ) as writer:

        for statement, table in selected_tables.items():

            table.to_excel(
                writer,
                sheet_name=statement[:31],
                index=False
            )

        inventory_df.to_excel(
            writer,
            sheet_name="Table Inventory",
            index=False
        )

        source_info.to_excel(
            writer,
            sheet_name="Source Information",
            index=False
        )

    print(f"\nWorkbook saved successfully:")
    print(output_path)

    return output_path


# ============================================================
# 9. MAIN EXECUTION
# ============================================================

def main():

    print("\nSEMICONDUCTOR FINANCIAL STATEMENT EXTRACTION")
    print("=" * 65)

    print(f"Project root: {PROJECT_ROOT}")
    print(f"Raw data folder: {RAW_DATA_DIR}")
    print(f"Raw data folder exists: {RAW_DATA_DIR.exists()}")
    print(f"Output folder: {OUTPUT_DIR}")

    if not RAW_DATA_DIR.exists():

        raise FileNotFoundError(
            "The raw_data folder was not found. "
            "Make sure raw_data is inside the project folder."
        )

    successful = []
    failed = []

    for filing in FILINGS:

        try:

            output_path = process_filing(filing)

            successful.append(output_path)

        except Exception as error:

            failed.append({
                "company": filing["company"],
                "form": filing["form"],
                "error": str(error),
            })

            print("\nERROR:")
            print(error)

    # Final report.
    print("\n" + "=" * 65)
    print("EXTRACTION SUMMARY")
    print("=" * 65)

    print(f"Successful filings: {len(successful)}")
    print(f"Failed filings: {len(failed)}")

    for path in successful:
        print(f"CREATED: {path}")

    for item in failed:
        print(
            f"FAILED: {item['company'].upper()} "
            f"{item['form']} - {item['error']}"
        )

    print("\nOutput folder:")
    print(OUTPUT_DIR)

    print("\nExtraction process completed.")


if __name__ == "__main__":
    main()
