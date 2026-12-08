"""Automated tests. Run with:  python -m unittest discover -s tests -v"""
import io
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd

from app import create_app
from models.forecasting import ForecastError, compute_metrics, run_forecast
from models.preprocessing import DataValidationError, load_and_clean, to_daily_series

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "data", "sample_sales.csv")


def write_csv(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    f.write(text)
    f.close()
    return f.name


class PreprocessingTests(unittest.TestCase):
    def test_sample_file_loads(self):
        df, rep = load_and_clean(SAMPLE)
        self.assertEqual(rep["rows_after_clean"], 300)

    def test_missing_required_column(self):
        with self.assertRaises(DataValidationError):
            load_and_clean(write_csv("Date,Amount\n2024-01-01,10\n"))

    def test_invalid_rows_removed(self):
        path = write_csv("Date,Sales\n2024-01-01,10\n2024-01-01,10\nbad,5\n2024-01-03,abc\n2024-01-04,-3\n2024-01-05,20\n")
        df, rep = load_and_clean(path)
        self.assertEqual(rep["duplicates_removed"], 1)
        self.assertEqual(rep["invalid_dates"], 1)
        self.assertEqual(rep["missing_or_invalid_sales"], 1)
        self.assertEqual(rep["negative_sales_removed"], 1)
        self.assertEqual(len(df), 2)

    def test_empty_file(self):
        with self.assertRaises(DataValidationError):
            load_and_clean(write_csv("Date,Sales\n"))

    def test_gap_filling(self):
        df, rep = load_and_clean(write_csv("Date,Sales\n2024-01-01,10\n2024-01-04,40\n"))
        daily = to_daily_series(df, rep)
        self.assertEqual(len(daily), 4)
        self.assertEqual(rep["calendar_gaps_filled"], 2)


class ForecastingTests(unittest.TestCase):
    def test_metrics(self):
        m = compute_metrics([100, 200], [110, 190])
        self.assertEqual(m["mae"], 10.0)
        self.assertEqual(m["rmse"], 10.0)
        self.assertIsNotNone(m["mape"])

    def test_mape_none_when_zero_actual(self):
        self.assertIsNone(compute_metrics([0, 10], [1, 9])["mape"])

    def test_too_small_dataset(self):
        daily = pd.DataFrame({"Date": pd.date_range("2024-01-01", periods=10), "Sales": range(10)})
        with self.assertRaises(ForecastError):
            run_forecast(daily, 7)

    def test_forecast_runs_and_is_chronological(self):
        df, rep = load_and_clean(SAMPLE)
        res = run_forecast(to_daily_series(df), 14)
        self.assertEqual(len(res["forecast"]["predicted"]), 14)
        self.assertEqual(res["train_days"] + res["test_days"], 300)
        self.assertGreater(res["forecast"]["dates"][0], res["test"]["dates"][-1])
        self.assertTrue(all(p >= 0 for p in res["forecast"]["predicted"]))


class WebAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = create_app({"TESTING": True,
                               "DATABASE": os.path.join(self.tmp, "test.db"),
                               "UPLOAD_FOLDER": os.path.join(self.tmp, "up")})
        self.client = self.app.test_client()

    def token(self, url="/register"):
        html = self.client.get(url).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def register(self, email="a@b.com", password="password123"):
        return self.client.post("/register", data={
            "csrf_token": self.token(), "full_name": "Test User",
            "email": email, "password": password}, follow_redirects=True)

    def login(self, email="a@b.com", password="password123"):
        return self.client.post("/login", data={
            "csrf_token": self.token("/login"), "email": email, "password": password},
            follow_redirects=True)

    def upload_sample(self):
        with open(SAMPLE, "rb") as f:
            return self.client.post("/upload", data={
                "csrf_token": self.token("/upload"), "file": (f, "sample_sales.csv")},
                content_type="multipart/form-data", follow_redirects=True)

    def test_pages_load(self):
        for url in ["/", "/login", "/register"]:
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_protected_pages_redirect(self):
        for url in ["/dashboard", "/upload", "/history"]:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_register_hashes_password(self):
        self.register()
        import sqlite3
        row = sqlite3.connect(self.app.config["DATABASE"]).execute(
            "SELECT password_hash FROM users").fetchone()
        self.assertNotIn("password123", row[0])

    def test_duplicate_email_and_short_password(self):
        self.register()
        self.assertIn("already registered", self.register().get_data(as_text=True))
        self.assertIn("at least 8", self.register("c@d.com", "short").get_data(as_text=True))

    def test_login_wrong_and_right(self):
        self.register()
        self.assertIn("Invalid email", self.login(password="wrongpass1").get_data(as_text=True))
        self.assertIn("Welcome", self.login().get_data(as_text=True))

    def test_csrf_rejected(self):
        resp = self.client.post("/login", data={"email": "a@b.com", "password": "x"})
        self.assertEqual(resp.status_code, 400)

    def test_upload_rejects_non_csv(self):
        self.register(); self.login()
        resp = self.client.post("/upload", data={
            "csrf_token": self.token("/upload"), "file": (io.BytesIO(b"x"), "a.txt")},
            content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("Only .csv", resp.get_data(as_text=True))

    def test_upload_rejects_bad_columns(self):
        self.register(); self.login()
        resp = self.client.post("/upload", data={
            "csrf_token": self.token("/upload"),
            "file": (io.BytesIO(b"Foo,Bar\n1,2\n"), "a.csv")},
            content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("Missing required column", resp.get_data(as_text=True))

    def test_full_workflow(self):
        self.register(); self.login()
        self.assertIn("Data quality report", self.upload_sample().get_data(as_text=True))
        self.assertIn("Total sales", self.client.get("/dashboard").get_data(as_text=True))
        resp = self.client.post("/forecast/1", data={
            "csrf_token": self.token("/forecast/1"), "horizon": "14"}, follow_redirects=True)
        page = resp.get_data(as_text=True)
        self.assertIn("MAE", page)
        self.assertIn("Forecast table", page)
        self.assertIn("Forecast history", self.client.get("/history").get_data(as_text=True))
        csv_resp = self.client.get("/forecast/download/1")
        self.assertEqual(csv_resp.mimetype, "text/csv")

    def test_invalid_horizon(self):
        self.register(); self.login(); self.upload_sample()
        resp = self.client.post("/forecast/1", data={
            "csrf_token": self.token("/forecast/1"), "horizon": "500"}, follow_redirects=True)
        self.assertIn("Horizon must be", resp.get_data(as_text=True))

    def test_user_cannot_see_other_users_data(self):
        self.register(); self.login(); self.upload_sample()
        self.client.post("/logout", data={"csrf_token": self.token("/login")})
        self.register("x@y.com"); self.login("x@y.com")
        self.assertEqual(self.client.get("/forecast/1").status_code, 404)

    def test_delete_dataset(self):
        self.register(); self.login(); self.upload_sample()
        self.client.post("/dataset/1/delete", data={"csrf_token": self.token("/upload")})
        self.assertEqual(self.client.get("/forecast/1").status_code, 404)


if __name__ == "__main__":
    unittest.main()
