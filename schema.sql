PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    plan          TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'premium','admin')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS datasets (
    dataset_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    original_filename TEXT NOT NULL,
    stored_filename   TEXT NOT NULL,
    rows_uploaded     INTEGER NOT NULL,
    rows_after_clean  INTEGER NOT NULL,
    quality_report    TEXT NOT NULL,
    uploaded_at       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS forecasts (
    forecast_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id    INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    model_name    TEXT NOT NULL,
    horizon_days  INTEGER NOT NULL,
    mae           REAL,
    rmse          REAL,
    mape          REAL,
    baseline_mae  REAL,
    baseline_rmse REAL,
    details       TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (dataset_id) REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS forecast_results (
    result_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    forecast_id     INTEGER NOT NULL,
    forecast_date   TEXT NOT NULL,
    predicted_sales REAL NOT NULL,
    FOREIGN KEY (forecast_id) REFERENCES forecasts(forecast_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_datasets_user ON datasets(user_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_user ON forecasts(user_id);
CREATE INDEX IF NOT EXISTS idx_results_forecast ON forecast_results(forecast_id);


CREATE TABLE IF NOT EXISTS daily_usage (
    user_id    INTEGER NOT NULL,
    usage_date TEXT NOT NULL,
    usage_type TEXT NOT NULL CHECK (usage_type IN ('upload', 'forecast')),
    usage_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, usage_date, usage_type),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
