# Intelligent Sales Forecasting and Business Analytics System

MCA academic project - Pugazhanthi. T, Department of Computer Applications,
Dhanalakshmi Srinivasan Engineering College.

A Flask web application: register/login, upload a sales CSV, validate and clean it,
view analytics charts, forecast future sales with a gradient-boosted tree model,
view metrics (MAE, RMSE, MAPE) against a baseline, see history, download the forecast as CSV.

## Technology (what is really used)
Python 3.10+, Flask, Pandas, NumPy, scikit-learn, XGBoost (optional - falls back to
scikit-learn GradientBoostingRegressor), SQLite (built into Python), Bootstrap 5 and Chart.js (loaded from CDN, internet needed in the browser).

## Key Features

- User registration and secure login.
- Admin dashboard and user management.
- Upload sales data using CSV files.
- Automatic sales data validation and cleaning.
- Interactive sales analytics and visualizations.
- Future sales forecasting using XGBoost or GradientBoostingRegressor.
- Model evaluation using MAE, RMSE and MAPE.
- Comparison of actual and predicted sales.
- Forecast history tracking.
- Download forecast reports as CSV.
- Free and Premium membership management.

## Setup on Windows (step by step)
1. Install Python from https://www.python.org/downloads/ - tick **"Add python.exe to PATH"**.
2. Install Visual Studio Code from https://code.visualstudio.com/ and open this folder (File > Open Folder).
3. Open the VS Code terminal (Terminal > New Terminal) and run:
   ```
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
   If `pip install xgboost` fails, edit requirements.txt and delete the xgboost line; the app still works.
4. Set a secret key (do NOT write it inside the code). In the same terminal:
   ```
   set SECRET_KEY=type-any-long-random-text-here
   ```
5. Start the app:
   ```
   python app.py
   ```
6. Open http://127.0.0.1:5000 in Chrome or Edge.
7. Click Register, create an account, Login, choose Upload, select `data/sample_sales.csv`,
   then open the Dashboard and click "Generate forecast".
8. Stop the app with Ctrl + C in the terminal. Restart with `python app.py` (activate the venv first).

The database file (instance/sales.db) is created automatically from schema.sql on first run.

## Run the automated tests
```
python -m unittest discover -s tests -v
```

## CSV format
Required: `Date`, `Sales`. Optional: `Product`, `Category`, `Region`, `Quantity`, `Customer_ID`.
Dates such as 2024-01-31. Sales must be numeric and not negative. At least 30 days of data are needed to forecast.
`data/sample_sales.csv` is **synthetic sample data**, not real business records.

## Troubleshooting
- `'python' is not recognized` - reinstall Python and tick "Add to PATH".
- `ModuleNotFoundError` - activate the venv (`venv\Scripts\activate`) and run `pip install -r requirements.txt`.
- Charts are blank - the browser needs internet access to load Chart.js/Bootstrap from the CDN.
- "Invalid form token" - reload the page and submit again.
- Port 5000 in use - close the other program or edit the last line of app.py to `run(port=5001)`.


## Free and Premium membership (new)
- Free accounts are limited to 5 successful CSV uploads and 5 successful forecast generations per India calendar day (Asia/Kolkata).
- Premium accounts bypass both daily limits. The plans page displays the proposed prices: ₹150/month or ₹1,050/year.
- Payment processing is not integrated. The Upgrade button is intentionally disabled; do not enable public self-upgrade without a verified payment gateway.
- Existing databases are migrated automatically to add the `users.plan` column and `daily_usage` table. Existing users default to `free`; existing datasets and forecasts are preserved.

### Enable Premium for local testing (administrator only)
Stop the Flask app, then run this command from the project folder (replace the email with the registered test account):

```bash
python -c "import sqlite3; db=sqlite3.connect('instance/sales.db'); db.execute('UPDATE users SET plan=? WHERE email=?', ('premium','your-test-email@example.com')); db.commit(); db.close()"
```

To return the account to Free, replace `premium` with `free`. Never expose this database update as a public web route.


## Project Screenshots

The following screenshots demonstrate the main features of the Intelligent Sales Forecasting and Business Analytics System.


### 1. Home Page
![Home Page](screenshots/Home.png)

### 2. Login Page
![Login Page](screenshots/Login.png)

### 3. Admin Dashboard
![Admin Dashboard](screenshots/Admin%20Dashboard.png)

### 4. User Management
![User Management](screenshots/User%20Management.png)

### 5. Upload Sales Data
![Upload Sales Data](screenshots/Upload%20Sales%20Data.png)

### 6. Sales Data Page
![Sales Data Page](screenshots/Sales%20Data%20Page.png)

### 7. Sales Forecasting
![Sales Forecasting](screenshots/Sales%20Forecasting.png)

### 8. Actual Sales Graph
![Actual Sales Graph](screenshots/Actual%20graph.png)

### 9. Actual vs Predicted Graph
![Actual vs Predicted Graph](screenshots/Actual%20vs%20Predicted%20Graph.png)

### 10. Forecast History
![Forecast History](screenshots/Forecast%20History.png)

### 11. Download Report
![Download Report](screenshots/Download.png)
