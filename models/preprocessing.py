"""Data loading, validation and cleaning for uploaded sales CSV files.

Required columns : Date, Sales
Optional columns : Product, Category, Region, Quantity, Customer_ID
"""
import pandas as pd

REQUIRED_COLUMNS = ["Date", "Sales"]
OPTIONAL_COLUMNS = ["Product", "Category", "Region", "Quantity", "Customer_ID"]


class DataValidationError(Exception):
    """Raised when the uploaded file cannot be used. The message is safe to show to users."""


def _normalise_columns(df):
    """Match column names ignoring case and spaces, e.g. ' date ' -> 'Date'."""
    wanted = {c.lower(): c for c in REQUIRED_COLUMNS + OPTIONAL_COLUMNS}
    rename = {}
    for col in df.columns:
        key = str(col).strip().lower().replace(" ", "_")
        if key in wanted:
            rename[col] = wanted[key]
    return df.rename(columns=rename)


def load_and_clean(path):
    """Read a CSV and return (clean_rows, quality_report).

    clean_rows is a transaction-level DataFrame (one row per record, valid only).
    quality_report is a dictionary describing every cleaning step.
    """
    try:
        raw = pd.read_csv(path)
    except Exception:
        raise DataValidationError("The file could not be read as a CSV. Please check the format.")

    if raw.empty:
        raise DataValidationError("The CSV file is empty.")

    df = _normalise_columns(raw)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataValidationError(
            "Missing required column(s): " + ", ".join(missing) + ". Required: Date, Sales."
        )

    report = {"rows_uploaded": int(len(df))}

    # Rule 1: remove exact duplicate rows
    before = len(df)
    df = df.drop_duplicates()
    report["duplicates_removed"] = int(before - len(df))

    # Rule 2: parse dates; unparseable dates are invalid
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    report["invalid_dates"] = int(df["Date"].isna().sum())

    # Rule 3: parse sales as numbers; text such as 'abc' is invalid
    df["Sales"] = pd.to_numeric(df["Sales"], errors="coerce")
    report["missing_or_invalid_sales"] = int(df["Sales"].isna().sum())

    df = df.dropna(subset=["Date", "Sales"])

    # Rule 4: negative sales are treated as invalid for forecasting
    negative = int((df["Sales"] < 0).sum())
    report["negative_sales_removed"] = negative
    df = df[df["Sales"] >= 0]

    if df.empty:
        raise DataValidationError("No valid rows remain after cleaning. Check Date and Sales values.")

    df = df.sort_values("Date").reset_index(drop=True)
    report["rows_after_clean"] = int(len(df))
    report["date_start"] = df["Date"].min().strftime("%Y-%m-%d")
    report["date_end"] = df["Date"].max().strftime("%Y-%m-%d")
    report["optional_columns_found"] = [c for c in OPTIONAL_COLUMNS if c in df.columns]
    return df, report


def to_daily_series(df, report=None):
    """Sum sales per calendar day and fill gaps in the calendar.

    Days with no record are filled by time interpolation (documented rule).
    Returns a DataFrame with columns Date and Sales.
    """
    daily = df.groupby(df["Date"].dt.normalize())["Sales"].sum()
    full_index = pd.date_range(daily.index.min(), daily.index.max(), freq="D")
    gaps = int(len(full_index) - len(daily))
    daily = daily.reindex(full_index)
    daily = daily.interpolate(method="time").bfill().ffill()
    if report is not None:
        report["calendar_gaps_filled"] = gaps
        report["daily_points"] = int(len(daily))
    out = daily.reset_index()
    out.columns = ["Date", "Sales"]
    return out


def build_analytics(df):
    """Create summary numbers and breakdown tables for the dashboard."""
    daily = to_daily_series(df)
    summary = {
        "total_sales": round(float(df["Sales"].sum()), 2),
        "average_daily_sales": round(float(daily["Sales"].mean()), 2),
        "best_day": daily.loc[daily["Sales"].idxmax(), "Date"].strftime("%Y-%m-%d"),
        "best_day_sales": round(float(daily["Sales"].max()), 2),
        "days": int(len(daily)),
    }
    breakdowns = {}
    for col in ["Product", "Category", "Region"]:
        if col in df.columns:
            grouped = (
                df.groupby(col)["Sales"].sum().sort_values(ascending=False).head(10).round(2)
            )
            breakdowns[col] = {"labels": [str(i) for i in grouped.index],
                               "values": [float(v) for v in grouped.values]}
    monthly = df.groupby(df["Date"].dt.to_period("M"))["Sales"].sum().round(2)
    breakdowns["Monthly"] = {"labels": [str(p) for p in monthly.index],
                             "values": [float(v) for v in monthly.values]}
    return summary, breakdowns, daily
