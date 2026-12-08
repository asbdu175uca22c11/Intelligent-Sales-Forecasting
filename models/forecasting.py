"""Forecasting module: feature engineering, model training, evaluation and prediction.

Model used:
  * XGBoost (XGBRegressor) when the xgboost package is installed.
  * Otherwise scikit-learn GradientBoostingRegressor (a similar tree-boosting model).
The name of the model that was really used is returned with every result.
"""
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

try:  # XGBoost is optional so the app still runs if it cannot be installed
    from xgboost import XGBRegressor
    XGBOOST_AVAILABLE = True
except Exception:  # ImportError or a broken native library
    XGBOOST_AVAILABLE = False
    from sklearn.ensemble import GradientBoostingRegressor

LAGS = [1, 7, 14]
ROLL_WINDOW = 7
MIN_HISTORY = 14   # need 14 past days to build lag_14


class ForecastError(Exception):
    """Raised when forecasting is not possible. Message is safe for users."""


def make_model():
    if XGBOOST_AVAILABLE:
        return "XGBoost (XGBRegressor)", XGBRegressor(
            n_estimators=200, max_depth=3, learning_rate=0.05,
            subsample=0.9, random_state=42, objective="reg:squarederror")
    return "GradientBoostingRegressor (scikit-learn fallback)", GradientBoostingRegressor(
        n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.9, random_state=42)


def _row_features(date, history, t_index):
    """Features for one day using ONLY values before that day (no future leakage)."""
    values = list(history)
    feats = {f"lag_{k}": values[-k] for k in LAGS}
    feats["roll_mean_7"] = float(np.mean(values[-ROLL_WINDOW:]))
    feats["day_of_week"] = date.dayofweek
    feats["day_of_month"] = date.day
    feats["month"] = date.month
    feats["t_index"] = t_index
    return feats


def build_training_frame(daily):
    """Turn the daily series into a table of features (X) and target (y)."""
    sales = daily["Sales"].tolist()
    dates = list(pd.to_datetime(daily["Date"]))
    rows, targets, row_dates = [], [], []
    for i in range(MIN_HISTORY, len(sales)):
        rows.append(_row_features(dates[i], sales[:i], i))
        targets.append(sales[i])
        row_dates.append(dates[i])
    X = pd.DataFrame(rows)
    return X, pd.Series(targets), row_dates


def recursive_forecast(model, history, start_date, steps, start_index):
    """Predict day by day; each prediction is added to history for the next day."""
    hist = list(history)
    preds, dates = [], []
    for s in range(steps):
        d = start_date + pd.Timedelta(days=s)
        feats = pd.DataFrame([_row_features(d, hist, start_index + s)])
        p = float(max(model.predict(feats)[0], 0.0))
        preds.append(p)
        dates.append(d)
        hist.append(p)
    return dates, preds


def compute_metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    mae = float(np.mean(np.abs(actual - predicted)))
    rmse = float(np.sqrt(np.mean((actual - predicted) ** 2)))
    # MAPE divides by actual values, so it is undefined when any actual value is 0.
    mape = None
    if np.all(actual != 0):
        mape = float(np.mean(np.abs((actual - predicted) / actual)) * 100)
    return {"mae": round(mae, 2), "rmse": round(rmse, 2),
            "mape": None if mape is None else round(mape, 2)}


def run_forecast(daily, horizon_days, min_rows=30):
    """Full workflow: split chronologically, evaluate, retrain, forecast."""
    if len(daily) < min_rows:
        raise ForecastError(
            f"At least {min_rows} days of data are needed; this dataset has {len(daily)}.")
    if daily["Sales"].nunique() < 2:
        raise ForecastError("Sales values do not change, so a forecast would not be meaningful.")

    daily = daily.sort_values("Date").reset_index(drop=True)
    sales = daily["Sales"].tolist()
    dates = list(pd.to_datetime(daily["Date"]))

    # Chronological split: last 20% (at least 7 days) is the test period.
    n = len(daily)
    test_size = max(7, int(round(n * 0.2)))
    split = n - test_size
    if split - MIN_HISTORY < 10:
        raise ForecastError("Not enough history left for training after the test split.")

    X_all, y_all, _ = build_training_frame(daily.iloc[:split])
    name, model = make_model()
    model.fit(X_all, y_all)

    # Evaluate on the unseen test period using true multi-step (recursive) prediction.
    test_dates, test_pred = recursive_forecast(
        model, sales[:split], dates[split], test_size, split)
    actual = sales[split:]
    metrics = compute_metrics(actual, test_pred)

    # Baseline: seasonal naive (same weekday last week, taken from known data only).
    base_pred = []
    hist = list(sales[:split])
    for a in actual:
        base_pred.append(hist[-7])
        hist.append(a)
    baseline = compute_metrics(actual, base_pred)

    # Retrain on ALL data, then forecast the future.
    X_full, y_full, _ = build_training_frame(daily)
    name, final_model = make_model()
    final_model.fit(X_full, y_full)
    future_start = dates[-1] + pd.Timedelta(days=1)
    f_dates, f_pred = recursive_forecast(final_model, sales, future_start, horizon_days, n)

    return {
        "model_name": name,
        "metrics": metrics,
        "baseline": baseline,
        "test": {"dates": [d.strftime("%Y-%m-%d") for d in test_dates],
                 "actual": [round(a, 2) for a in actual],
                 "predicted": [round(p, 2) for p in test_pred]},
        "forecast": {"dates": [d.strftime("%Y-%m-%d") for d in f_dates],
                     "predicted": [round(p, 2) for p in f_pred]},
        "train_days": split, "test_days": test_size,
    }


def segment_customers(df, k=3):
    """Optional K-Means segmentation. Needs Customer_ID and enough customers."""
    if "Customer_ID" not in df.columns:
        raise ForecastError("Customer segmentation needs a Customer_ID column.")
    data = df.dropna(subset=["Customer_ID"])
    ref = data["Date"].max()
    rfm = data.groupby("Customer_ID").agg(
        recency=("Date", lambda s: (ref - s.max()).days),
        frequency=("Date", "count"),
        monetary=("Sales", "sum"))
    if len(rfm) < max(10, k * 3):
        raise ForecastError("Not enough distinct customers for segmentation (need at least 10).")
    scaled = StandardScaler().fit_transform(rfm)
    labels = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(scaled)
    rfm["segment"] = labels
    summary = rfm.groupby("segment").agg(
        customers=("monetary", "count"), avg_recency=("recency", "mean"),
        avg_frequency=("frequency", "mean"), avg_monetary=("monetary", "mean")).round(2)
    return summary.reset_index().to_dict(orient="records")
