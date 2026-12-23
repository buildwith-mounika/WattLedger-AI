# WattLedger
Intelligent energy prediction and fault detection in smart buildings. A local Streamlit application with XGBoost, MySQL storage, and residual-based Bollinger Bands.

## Start on Windows
1. Extract the entire ZIP to a writable folder, for example E:\WattLedger. Install 64-bit Python 3.10–3.12.
2. Double-click SETUP.bat. Internet access is needed to install Python packages. No PowerShell activation is needed.
3. For the project MySQL backend, run CONFIGURE_MYSQL.bat. Choose 1 for installed MySQL (the supplied account needs permission to create and use the wattledger database), or 2 for the included Docker Compose service (start Docker Desktop first). The Docker port is 3307. Credentials are kept locally in database.url and, for Docker, .env. Keep those files private.
4. Double-click RUN.bat and open http://127.0.0.1:8501. Leave the terminal running. Ctrl+C stops the application.
5. Sign in as admin / admin or operator / operator123. These are local demonstration credentials. To choose different initial passwords, set WATT_ADMIN_PASSWORD and WATT_OPERATOR_PASSWORD before the first launch on a fresh database.
6. For an immediate preview without a MySQL server, skip step 3. The app then uses local SQLite. Switching storage opens a separate database and initializes the same starter data. It does not migrate accounts or imported records. A configured MySQL connection failure is shown explicitly.

Other supported launch: from this directory use a virtual environment, pip install -r requirements.txt, optionally python configure_mysql.py, then python -m streamlit run app.py. An existing database can also be selected via WATT_DATABASE_URL (SQLAlchemy mysql+pymysql URL); this overrides database.url.

## Try the complete workflow
- Overview opens with the real, bundled UCI hourly data, an XGBoost model trained on first use, held-out historical comparisons and one forecast for the next dataset interval. All interval labels are building-local. Historical dataset dates are intentional.
- Admin → Data studio → Download original UCI dataset opens the official ZIP. Fetch and import from UCI downloads, validates and writes new hours to the selected UCI meter. Download bundled hourly CSV works offline. Repeat imports preserve existing readings.
- Admin → Model settings shows the held-out MAE and previous-day baseline, sets future band parameters, and trains a new active run. Forecasts → Generate next-hour forecast creates one forecast after the latest meter interval. Repeated clicks preserve that forecast.
- For the preloaded meter, Data studio → upload data/test_next_high.csv → Import validated hours. This is a **synthetic test input** for the pending interval on 27 May 2016 at 18:00. Try it on a fresh demo database. Its 4.5 kWh exceeds the initial expected range and creates a high-usage alert.
- Sign in as operator. Open Investigations, choose Issued, open the alert, enter an inspection finding, and mark it Closed. Open Reports, select dates including the interval, and download the CSV.
- Historical Backtest investigations are simulated monitoring of held-out real observations. Issued records are forecasts saved before the corresponding observation was imported. Generation is on demand. New imports reconcile matching issued forecasts. Supply each interval after its forecast has been saved to reproduce a continuous monitoring workflow.
- To use your own building, create it in Data studio, select it in the sidebar, then upload an hourly CSV. Train in Model settings, issue a forecast, and use Access control to assign an operator. Operators only see their assigned building.
- Admins can reset operator passwords, change assignments or disable access. Evidence and investigation notes are saved with the reviewer.

## Input and schema
CSV headers: timestamp,kwh,temp_c,occupancy. The last two are optional. Use one row per hourly interval start, YYYY-MM-DD HH:00:00, a consistent local clock with unique hour labels, and nonnegative interval kWh. Convert cumulative meters before import. For daylight-saving transitions use a consistent fixed-offset clock before stripping offsets. Unknown sensor values remain missing. Invalid or duplicate rows are reported. Corrected readings require separate data management; uploads keep existing intervals immutable.
Database tables: buildings, accounts, observations, model_runs, forecasts. Weather and occupancy are aligned with energy observations. Forecast rows hold model reference, interval limits, origin, actual, signal and investigation history's current status, note and reviewer. Reports include readings without forecasts as well as pending forecasts.
Model features: hour, weekday, 1/2/24/168-hour lags, prior rolling mean, previous temperature and occupancy. Weather and occupancy inputs use the preceding interval. Missing optional predictors are handled by XGBoost. At least 150 eligible hours are needed after requiring current, prior-hour and prior-day readings. Chronological evaluation takes the last 20%. The tested model is activated without refitting on the holdout. MAE is in kWh; lower is better.
Bollinger limits: compute residual = observed − forecast, then use the previous N scored residuals for that run (default 48). Lower and upper limits are prediction + residual mean ± k standard deviations (default k=2), floored at zero. Initial residuals warm up the window. Settings apply to new forecasts. Outliers indicate unusual usage; equipment diagnosis requires investigation.
Backtest rows belong to a specific model run. The dashboard shows the latest run and original issued records, preferring issued records when an interval overlaps. Older runs and their observations remain in the database.

## Dataset and attribution
Luis Candanedo (2017), Appliances Energy Prediction. UCI Machine Learning Repository. DOI: https://doi.org/10.24432/C5VC8G. Source: https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction. Original ZIP: https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip. License: CC BY 4.0, https://creativecommons.org/licenses/by/4.0/.
Bundled adaptation: 19,735 ten-minute source records, appliance Wh summed to kWh and outdoor temperature averaged across six readings per complete hour. The final partial hour was omitted. 3,289 hourly rows. This meter covers appliance usage in one Belgian residence. Measured occupancy, equipment-specific faults and whole-building totals are unavailable. A custom meter can supply its own total and occupancy.

## Dashboard preview and verification
Open WattLedger_Preview.html for an interactive, offline view of the preloaded results. Its chart range and alert filter work without installation. The Streamlit app provides login, uploads, model training, saving reviews and reports.
In the reference run the chronological holdout contained 653 hours. XGBoost MAE was 0.1724 kWh; the previous-day baseline MAE was 0.2572 kWh. These results are specific to this dataset and split. Live UCI fetching, MySQL 8.4 database initialization, training, forecast storage and ingestion of the test reading were checked. The browser workflow covered an Admin upload, Operator investigation closure and CSV report export.
