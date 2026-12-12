# Example conversations

Ask Claude **“Open Import Dataset.”** In **Local file**, select an example CSV, preview it, apply the [column mappings](../README.md#example-input-files), and click **Import file**. Keep the dataset ID suggested from the filename. Use **Analyze in chat** or send a prompt below. Use the version ID from each preprocessing step and the result ID from each analysis.

## Household electricity consumption

Upload [household_power.csv](inputs/household_power.csv) as `household_power`.

> Inspect the uploaded household power readings and show me the typical weekday and weekend patterns. Convert hourly power into daily energy, inspect unusually high days, and compare seven-day forecasts using chronological backtests.

1. Check the timestamps and the missing measurements in `Global_active_power`. Plot a weekday-by-hour heatmap on the uploaded version.
2. If a one-hour forward fill is acceptable for the isolated blanks, call `handle_missing_values` with `method="ffill"` and `limit=1`. Resample that version to `frequency="D"` with `method="sum"`, `power_to_energy={"Global_active_power":"daily_kwh"}`, and `min_coverage=1.0`. One hourly mean of 2 kW contributes 2 kWh. Compare coverage with the version before filling.
3. Open the Explorer on daily kWh with a seven-day rolling mean. Plot the day-of-week profile to compare weekday and weekend demand. Open the Anomaly Inspector for the IQR flags and review the surrounding data.
4. On the filled daily version, compare AutoETS, AutoARIMA, and LightGBM with Naive and SeasonalNaive using horizon 7, period 7, and three folds. Open the Forecasting app to inspect MAE and MASE. Forecast seven daily values after August 16, 2010 with the model you select.

## Beijing air quality

Upload [beijing_air.csv](inputs/beijing_air.csv) as `beijing_air`. Select `station` as the group column so the widget keeps readings from the two monitoring sites separate.

> Compare PM2.5 at Aotizhongxin and Changping in the uploaded dataset. Explore how it varies with wind and temperature at Aotizhongxin, then forecast seven days of daily PM2.5 for that station.

1. Check missing values per station. Open the Explorer on weekly means of `PM2.5` and compare the two series.
2. Build a daily mean version for `PM2.5`, `TEMP`, `WSPM`, and `DEWP`. Check the number of valid hourly readings underlying each daily mean.
3. Use `selection.group={"station":"Aotizhongxin"}`. Open the Statistical Analysis Dashboard for Spearman correlations and report pair counts. Run lagged correlation with `WSPM` first and `PM2.5` second. Positive lags place wind speed before pollution.
4. Review IQR flags in context. On a complete daily PM2.5 window for Aotizhongxin, compare AutoETS with the naive and seasonal naive baselines using horizon 7, period 7, and three folds. Open the Forecasting app and run a seven-day forecast with the selected model.

## Short prompts

- “Inspect the Beijing sample's groups and hourly coverage. Return five Aotizhongxin readings for PM2.5 and wind direction.”
- “Plot weekday-by-hour household active power from August 1 through August 16, 2010. Explain cells with low counts.”
- “For daily household energy, open the 21-lag ACF and PACF in the Statistical Analysis Dashboard, then run ADF and KPSS.”
- “Open the Explorer on PM2.5 and temperature for Aotizhongxin. Use the range I select to compute a new correlation.”
- “Find the anomaly review I submitted. Mask confirmed measurement errors in a new dataset version and tell me its ID.”
