# MCP tool reference

Tool calls are JSON objects. Examples below show the complete arguments for a minimal call. Replace symbolic IDs such as `DAILY_VERSION` or `RESULT_ID` with identifiers from your own run.

Examples using `household_power` or `beijing_air` assume you have uploaded the [example CSVs](../README.md#example-input-files). For household `daily_kwh`, use the daily resampling example below with the power mapping and the filled input from the [worked sequence](prompts.md#household-electricity-consumption). For daily Beijing examples, first resample the uploaded data using daily means. Pass the respective result's new version ID as `DAILY_VERSION`.

Most analytical tools return `dataset_id`, `version_id`, `result_id`, `result_type`, a compact `summary`, and result table row counts. Use `get_result` for metadata and paged table rows. Preprocessing returns `dataset_id`, `version_id`, `parent_version`, `rows`, `metadata`, and the operation that created the new version.

Common arguments:

- `dataset_id` identifies the registered source. An omitted `version_id` selects its original snapshot.
- `selection` has optional `start`, `end`, and `group` fields. Dates are inclusive; use `2016-12-31T23:00:00` to include Beijing's last hourly reading on that day. Use `{"group":{"station":"Aotizhongxin"}}` to select an independent series.
- `variable` selects a numeric target. `variables` selects a list, up to 24 via MCP. Tools that handle several groups label the resulting rows by group.
- `horizon`, `period`, `max_lag`, and `window` count observations. For daily data, a period of 7 is weekly. For hourly data, 24 is daily.
- `limit` and `offset` page data with a maximum of 100 rows per call. `get_feedback` has a smaller maximum of 20 entries.

## Data, results, and preprocessing

| Tool | Arguments and behavior | Returns | Example arguments |
| --- | --- | --- | --- |
| `list_datasets` | `limit=30`, `offset=0` | Registered datasets and original metadata | `{}` |
| `register_dataset` | Required `dataset_id`, `path`, `timestamp_column`. Optional `numerical`, `categorical`, `groups`, `units`, `sampling_frequency`, `description`, `csv_separator=","`, `timestamp_format`. | Original version ID and metadata | `{"dataset_id":"meters","path":"/absolute/imports/meters.csv","timestamp_column":"at","numerical":["draw"],"groups":["meter"],"units":{"draw":"kW"},"sampling_frequency":"15min"}` |
| `inspect_dataset` | `dataset_id`, optional `version_id`. | Schema, row and series counts, time coverage, group preview, units, cadence and recent transformation history | `{"dataset_id":"beijing_air"}` |
| `get_data` | `dataset_id`; optional `version_id`, `selection`, `variables`, `limit=25`, `offset=0`. Defaults to the first numeric variable with time and group columns. | Rows and matching count | `{"dataset_id":"beijing_air","variables":["PM2.5","wd"],"selection":{"group":{"station":"Aotizhongxin"}},"limit":5}` |
| `get_result` | `result_id`; optional `table`, `limit=25`, `offset=0`. Without a table, returns table names and schemas. | Summary, input parameters, table schemas and optional rows | `{"result_id":"RESULT_ID","table":"forecast","limit":7}` |
| `check_data_quality` | `dataset_id`; optional `variables` (all numeric by default), `selection`, `version_id`. Counts missing values, expected timestamps, extra duplicate rows and off-grid intervals per series. | `quality`, `missing_ranges`, `duplicate_timestamps` | `{"dataset_id":"household_power","variables":["Global_active_power"]}` |
| `get_statistics` | `dataset_id`; optional `variables`, `selection`, `version_id`. Returns mean, median, sample standard deviation and variance, extrema, quantiles, counts and Tukey whiskers. | `statistics`, `histogram` | `{"dataset_id":"beijing_air","variables":["PM2.5","TEMP"]}` |
| `filter_data` | `dataset_id`; optional `selection`, `filters`, `version_id`. Rules have `column`, `operator` (`eq`, `ne`, `gt`, `ge`, `lt`, `le`, `in`) and `value`. All rules must match. | Filtered version | `{"dataset_id":"beijing_air","selection":{"group":{"station":"Aotizhongxin"}},"filters":[{"column":"TEMP","operator":"gt","value":0}]}` |
| `resample` | `dataset_id`, `frequency`; optional `method="mean"`, `variables` (all numeric by default), `version_id`, `selection`, `power_to_energy`, `min_coverage=1.0`. Aggregators are `mean`, `sum`, `min`, `max`, `median`, `std`. Use a source-to-destination mapping on fixed-cadence kW data with `sum`. | Resampled version with updated units and cadence | `{"dataset_id":"household_power","frequency":"D","method":"sum","variables":["Global_active_power"],"power_to_energy":{"Global_active_power":"daily_kwh"}}` |
| `aggregate_by_time` | `dataset_id`, `component`; optional `method="mean"`, `variables`, `version_id`, `selection`. Components are `hour`, `day_of_week` (Monday=0), `day_of_month`, `month`, `quarter`, `year`. Same aggregators as resample. | Calendar-indexed version | `{"dataset_id":"beijing_air","component":"month","variables":["PM2.5"]}` |
| `handle_missing_values` | `dataset_id`, `method` (`interpolate`, `ffill`, `bfill`, `drop`); optional `variables`, `limit`, `version_id`. Fill limits count consecutive missing rows. Interpolation fills internal gaps in timestamp time. | Version with filled or dropped cells | `{"dataset_id":"household_power","method":"ffill","variables":["Global_active_power"],"limit":1}` |
| `handle_outliers` | `dataset_id`, `variable`, `method` (`mask`, `replace`, `clip`, `remove`); optional `lower`, `upper`, `replacement`, `feedback_id`, `version_id`. Use explicit bounds or a feedback ID from this exact version and variable. `clip` requires a bound; `replace` requires `replacement`. | Version with affected observations changed | `{"dataset_id":"household_power","variable":"daily_kwh","method":"mask","feedback_id":"FEEDBACK_ID","version_id":"DAILY_VERSION"}` |
| `smooth_series` | `dataset_id`, `method` (`moving_average`, `exponential`); optional `window=7`, `variables`, `version_id`. The latter uses window as EWM span. | Smoothed version | `{"dataset_id":"beijing_air","method":"moving_average","window":3,"variables":["PM2.5"],"version_id":"DAILY_VERSION"}` |
| `transform_series` | `dataset_id`, `method` (`difference`, `log`, `standardize`); optional `variables`, `periods=1`, `version_id`. Log requires positive inputs; standardization uses within-group population standard deviation. | Transformed version | `{"dataset_id":"beijing_air","method":"difference","periods":7,"variables":["PM2.5"],"version_id":"DAILY_VERSION"}` |

## Analytical tools

| Tool | Arguments and behavior | Stored tables | Example arguments |
| --- | --- | --- | --- |
| `explore_series` | `dataset_id`; optional `variables`, `selection`, `frequency`, `method="mean"`, `rolling_window`, `version_id`. Aggregation applies to this result. | `series`, `statistics` | `{"dataset_id":"beijing_air","variables":["PM2.5"],"frequency":"MS","rolling_window":3}` |
| `analyze_trend` | `dataset_id`, `variable`; optional `selection`, `version_id`. Slope in units per elapsed day with OLS diagnostics. | `series` | `{"dataset_id":"beijing_air","variable":"PM2.5","selection":{"group":{"station":"Aotizhongxin"}},"version_id":"DAILY_VERSION"}` |
| `rolling_statistics` | `dataset_id`, `variable`; optional `window=7`, `selection`, `version_id`. Trailing mean, median, standard deviation, min and max. | `series` | `{"dataset_id":"household_power","variable":"daily_kwh","window":7,"version_id":"DAILY_VERSION"}` |
| `decompose_series` | `dataset_id`, `variable`, `period`; optional `robust=true`, `selection`, `version_id`. Uses STL. | `series` | `{"dataset_id":"beijing_air","variable":"PM2.5","period":7,"selection":{"group":{"station":"Aotizhongxin"}},"version_id":"DAILY_VERSION"}` |
| `analyze_autocorrelation` | `dataset_id`, `variable`; optional `lags=24`, `selection`, `version_id`. ACF and Burg PACF. | `lags` | `{"dataset_id":"household_power","variable":"daily_kwh","lags":21,"version_id":"DAILY_VERSION"}` |
| `test_stationarity` | `dataset_id`, `variable`; optional `regression="c"` (`c` or `ct`), `selection`, `version_id`. ADF and KPSS results include the direction of their null hypotheses. | `tests` | `{"dataset_id":"household_power","variable":"daily_kwh","regression":"ct","version_id":"DAILY_VERSION"}` |
| `detect_seasonality` | `dataset_id`, `variable`; optional `max_period=168`, `selection`, `version_id`. Uses detrending, a periodogram, and ACF peaks. | `spectrum`, `lags` | `{"dataset_id":"household_power","variable":"daily_kwh","max_period":35,"version_id":"DAILY_VERSION"}` |
| `analyze_correlation` | `dataset_id`, `variables` (at least two); optional `method="pearson"` or `"spearman"`, `selection`, `version_id`. Pairwise complete records within one series. | `matrix` | `{"dataset_id":"beijing_air","variables":["PM2.5","TEMP","WSPM"],"method":"spearman","selection":{"group":{"station":"Aotizhongxin"}},"version_id":"DAILY_VERSION"}` |
| `analyze_lagged_correlation` | `dataset_id`, `variable`, `other_variable`; optional `max_lag=24`, `selection`, `version_id`. A positive lag means the first variable leads the second. | `lags` | `{"dataset_id":"beijing_air","variable":"WSPM","other_variable":"PM2.5","max_lag":7,"selection":{"group":{"station":"Aotizhongxin"}},"version_id":"DAILY_VERSION"}` |
| `temporal_heatmap` | `dataset_id`, `variable`; optional `selection`, `version_id`. Mean and valid count for each weekday and hour. | `heatmap` | `{"dataset_id":"household_power","variable":"Global_active_power","selection":{"start":"2010-08-01","end":"2010-08-16T23:00:00"}}` |
| `detect_changepoints` | `dataset_id`, `variable`, positive `penalty`; optional `cost="l2"` (`l1`, `l2`, `rbf`), `min_segment=8`, `jump=1`, `selection`, `version_id`. PELT reports each new segment's first timestamp. | `series`, `changes`, `segments` | `{"dataset_id":"household_power","variable":"daily_kwh","penalty":15,"cost":"l2","min_segment":14,"version_id":"DAILY_VERSION"}` |
| `detect_anomalies` | `dataset_id`, `variable`; optional `method="zscore"` (`zscore`, `iqr`, `rolling_zscore`, `stl`, `isolation_forest`), `threshold` (method default when omitted), `window=24`, `period=24`, `contamination=0.03`, `lags`, `windows`, `selection`, `version_id`. Isolation Forest uses lagged and rolling features. | `series`, `anomalies` with identifiers, values, reference, scores and thresholds | `{"dataset_id":"household_power","variable":"daily_kwh","method":"iqr","threshold":1.5,"version_id":"DAILY_VERSION"}` |

## Forecasts and validation

Models are `Naive`, `SeasonalNaive`, `AutoARIMA`, `AutoETS`, `AutoTheta`, and `LightGBM`. `level` is an integer confidence percentage, or JSON `null` to disable interval calculation. Defaults are a 7-observation horizon, period 7, and level 95. Future covariates require a registered source with matching timestamps and column names. A future source that has groups must use the training group keys. Backtesting with `folds=1` is a chronological holdout. More folds use expanding training prefixes with `step` origins apart, defaulting to the horizon.

| Tool | Arguments and behavior | Stored tables | Example arguments |
| --- | --- | --- | --- |
| `forecast_series` | `dataset_id`, `variable`; optional `model="Naive"`, `horizon`, `period`, `level`, `selection`, `version_id`. LightGBM also accepts `lags`, `windows`, `exogenous`, `future_dataset_id`, `future_version_id`. | `history`, `forecast` with timestamp, prediction and optional bounds | `{"dataset_id":"household_power","variable":"daily_kwh","model":"AutoETS","horizon":7,"period":7,"version_id":"DAILY_VERSION"}` |
| `compare_forecasts` | `dataset_id`, `variable`, `models`; optional `horizon`, `period`, `level`, `selection`, `version_id`, `lags`, `windows`. Fits every model on the same univariate range. | `history`, `forecast` with model labels | `{"dataset_id":"household_power","variable":"daily_kwh","models":["Naive","SeasonalNaive","AutoETS"],"version_id":"DAILY_VERSION"}` |
| `backtest_models` | `dataset_id`, `variable`, `models`; optional `horizon`, `period` (at least 2), `folds=3`, `step`, `level`, `selection`, `version_id`, `lags`, `windows`, `exogenous`, `known_future_exog=false`. Both baselines are included. Explicitly attest covariates for LightGBM when their validation values were known at each origin. | `history`, `predictions`, `metrics`, `fold_metrics`. Metrics include MAE, RMSE, sMAPE, MASE, bias, residual std, coverage and count. | `{"dataset_id":"household_power","variable":"daily_kwh","models":["AutoETS","LightGBM"],"horizon":7,"period":7,"folds":3,"version_id":"DAILY_VERSION"}` |

## Apps and feedback

| Tool | Arguments | Returns | Example arguments |
| --- | --- | --- | --- |
| `open_explorer` | `result_id` from `explore_series`. | Explorer resource association and summary | `{"result_id":"EXPLORATION_RESULT"}` |
| `open_statistics` | `result_id` from a descriptive, quality, statistical, or change-point analysis. | Dashboard resource association and summary | `{"result_id":"STL_RESULT"}` |
| `open_anomalies` | `result_id` from `detect_anomalies`. | Inspector resource association and summary | `{"result_id":"ANOMALY_RESULT"}` |
| `open_forecasting` | `result_id` from a forecast, forecast comparison, or backtest. | Forecasting resource association and summary | `{"result_id":"BACKTEST_RESULT"}` |
| `submit_feedback` | `result_id`, `kind`, optional `comment`. `time_range` requires `start` and `end`; `anomaly_classification` requires up to 100 `decisions` with `observation_id` and `classification`; `model_choice` requires `model`. Classes are `genuine_event`, `measurement_error`, and `unknown`. | Persisted feedback record and `feedback_id` | `{"result_id":"ANOMALY_RESULT","kind":"anomaly_classification","decisions":[{"observation_id":"A41","classification":"measurement_error"}],"comment":"Known meter reset"}` |
| `get_feedback` | `result_id` or `feedback_id`; optional `limit=10`. | Recent persisted decisions and timestamps | `{"feedback_id":"FEEDBACK_ID"}` |
| `app_payload` | App-only. `result_id`. | Bounded chart tables, dataset metadata and control options | `{"result_id":"EXPLORATION_RESULT"}` |
| `app_anomaly_context` | App-only. `result_id`, `observation_id`; optional `radius=12` (up to 50). | Exact neighboring observations around a flagged point | `{"result_id":"ANOMALY_RESULT","observation_id":"A41","radius":12}` |

## Imports

| Tool | Arguments | Usage |
| --- | --- | --- |
| `open_import` | Optional `source="file"` or `"open_meteo"`, `dataset_id`, and `weather` query. | Opens the Import Dataset widget with optional prefilled settings. |
| `search_weather_locations` | `name`, optional two-letter `country_code`. | Geocodes a city or postal code and returns up to eight results with coordinates and time zones. |
| `import_open_meteo` | `dataset_id` and `query` with locations, dates, frequency, variable IDs, and optional units and timezone. | Fetches and registers an ERA5 weather snapshot after the user requests the import. The widget also supports preview and explicit confirmation. |

The widget calls `start_file_upload`, `append_file_upload`, `preview_file_upload`, `import_uploaded_file`, `preview_open_meteo`, `import_weather_preview`, and `discard_import` through the app bridge. Those tools are visible only to the app. See [the README](../README.md#import-open-meteo-historical-weather) for form inputs, a JSON example, and limits.
