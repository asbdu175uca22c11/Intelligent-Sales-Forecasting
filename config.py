"""Configuration for the Intelligent Sales Forecasting application.

Secrets are read from environment variables, never hard-coded.
"""
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    # Set SECRET_KEY in your terminal before running (see README.md).
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-change-me"
    DATABASE = os.environ.get("DATABASE_PATH") or os.path.join(BASE_DIR, "instance", "sales.db")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024   # 5 MB upload limit
    ALLOWED_EXTENSIONS = {"csv"}
    MIN_ROWS_FOR_FORECAST = 30             # minimum cleaned daily rows
    MAX_FORECAST_DAYS = 90
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
