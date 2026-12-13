"""Typed MCP entry points for the local registry and analytical functions."""
from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import Field

from server import feedback
from server.analytics import anomalies, changepoints, evaluation, exploration, forecasting, preprocessing, statistics
from server.registry import Registry
from server.schemas import (
    Aggregation, AnomalyMethod, Decision, Identifier, Model, Names, Selection, ValueFilter, bounds, records,
)

Response = dict[str, Any]
Limit = Annotated[int, Field(ge=1, le=100)]
Window = Annotated[int, Field(ge=2, le=10000)]
Lag = Annotated[int, Field(ge=1, le=1000)]
Features = Annotated[list[Lag], Field(min_length=1, max_length=24)]
Models = Annotated[list[Model], Field(min_length=1, max_length=6)]
Horizon = Annotated[int, Field(ge=1, le=1000)]
Period = Annotated[int, Field(ge=1, le=1000)]
Level = Annotated[int, Field(ge=1, le=99)]
Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Finite = Annotated[float, Field(allow_inf_nan=False)]

APP_KINDS = {
    "explorer": {"exploration"},
    "statistics": {"descriptive", "trend", "rolling", "stl", "autocorrelation", "stationarity",
                   "seasonality", "correlation", "lagged_correlation", "temporal_heatmap", "changepoints", "quality"},
    "anomalies": {"anomalies"},
    "forecasting": {"forecast", "forecast_comparison", "backtest"},
}


def selected(selection: Selection | None) -> dict:
    return {"selection": selection.model_dump(exclude_none=True) if selection else {}}


class Toolbox:
    def __init__(self, registry: Registry):
        self.registry = registry

    def _dataset(
        self, dataset_id: str, version_id: str | None, selection: Selection | None = None,
    ) -> tuple[dict, pd.DataFrame]:
        version = self.registry.version(dataset_id, version_id)
        frame = exploration.select(pd.read_parquet(version["path"]), version["metadata"], selection)
        if frame.empty:
            raise ValueError("No observations match the requested dataset selection.")
        return version, frame

    def _variable(self, dataset_id, version_id, selection, variable, **checks):
        version, frame = self._dataset(dataset_id, version_id, selection)
        values, frequency = exploration.numeric_series(frame, version["metadata"], variable, **checks)
        return version, frame, values, frequency

    def _analysis(self, version: dict, kind: str, output: tuple[dict, dict], parameters: dict) -> Response:
        return self.registry.save_result(version, kind, output[0], parameters, output[1])

    def _version(self, parent: dict, frame: pd.DataFrame, metadata: dict, name: str, **parameters) -> Response:
        return self.registry.save_version(parent, frame, metadata, {"name": name, **parameters})

    def list_datasets(self, limit: Limit = 30, offset: Annotated[int, Field(ge=0)] = 0) -> Response:
        """List registered datasets and their original metadata."""
        return {"datasets": self.registry.datasets(limit, offset), "limit": limit, "offset": offset}

    def register_dataset(
        self, dataset_id: Identifier, path: str, timestamp_column: str, numerical: Names | None = None,
        categorical: list[str] | None = None, groups: Annotated[list[str], Field(max_length=8)] | None = None,
        units: dict[str, str] | None = None, sampling_frequency: str | None = None,
        description: Annotated[str, Field(max_length=2000)] = "",
        csv_separator: Annotated[str, Field(min_length=1, max_length=1)] = ",",
        timestamp_format: str | None = None,
    ) -> Response:
        """Snapshot a permitted local CSV or Parquet file with group, unit, and cadence metadata."""
        return self.registry.register(dataset_id, path, timestamp_column, numerical, categorical, groups, units,
                                      sampling_frequency, description, csv_separator, timestamp_format)

    def inspect_dataset(self, dataset_id: Identifier, version_id: Identifier | None = None) -> Response:
        """Inspect the schema, time coverage, units, and independent series count; preview recent versions."""
        version, frame = self._dataset(dataset_id, version_id)
        metadata = version["metadata"]
        history = self.registry.history(dataset_id)
        return {"dataset_id": dataset_id, "version_id": version["version_id"], **metadata,
                **exploration.inspect(frame, metadata), "version_count": len(history), "versions": history[-20:],
                "group_preview": records(frame[metadata["groups"]].drop_duplicates().head(20)) if metadata["groups"] else []}

    def get_data(
        self, dataset_id: Identifier, version_id: Identifier | None = None, selection: Selection | None = None,
        variables: Names | None = None, limit: Limit = 25, offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Response:
        """Read a small page of observations for a variable, time and group selection."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        metadata = version["metadata"]
        fields = list(dict.fromkeys([metadata["timestamp_column"], *metadata["groups"],
                                    *(variables or metadata["numerical"][:1])]))
        if set(fields) - set(frame):
            raise ValueError("Select existing observation columns.")
        return {"dataset_id": dataset_id, "version_id": version["version_id"], "matching_rows": len(frame),
                "offset": offset, "rows": records(frame.iloc[offset:offset + limit][fields])}

    def get_result(
        self, result_id: Identifier, table: str | None = None, limit: Limit = 25,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Response:
        """Retrieve stored analysis metadata and optionally a bounded page of a named table."""
        result = self.registry.result(result_id)
        outputs = result.pop("tables")
        result["tables"] = {name: {key: value for key, value in info.items() if key != "path"}
                            for name, info in outputs.items()}
        if table:
            if table not in outputs:
                raise ValueError(f"Unknown table {table!r}. Available tables: {list(outputs)}.")
            result.update({"table": table, "offset": offset, "rows": records(
                pd.read_parquet(outputs[table]["path"]).iloc[offset:offset + limit])})
        return result

    def get_statistics(
        self, dataset_id: Identifier, variables: Names | None = None, selection: Selection | None = None,
        version_id: Identifier | None = None,
    ) -> Response:
        """Calculate descriptive statistics, quartiles, distribution bins, and missing counts by group."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        variables = exploration.columns(version["metadata"], variables)
        table, distribution = exploration.describe(frame, version["metadata"], variables)
        return self._analysis(version, "descriptive", (
            {"summary_rows": len(table), "statistics_preview": records(table.head(8))},
            {"statistics": table, "histogram": distribution},
        ), {"variables": variables, **selected(selection)})

    def check_data_quality(
        self, dataset_id: Identifier, variables: Names | None = None, selection: Selection | None = None,
        version_id: Identifier | None = None,
    ) -> Response:
        """Find group-specific cadence, irregular intervals, duplicate times, missing timestamps and values."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        variables = exploration.columns(version["metadata"], variables or version["metadata"]["numerical"])
        tables = exploration.quality(frame, version["metadata"], variables)
        return self._analysis(version, "quality", (exploration.summarize_quality(tables["quality"]), tables),
                              {"variables": variables, **selected(selection)})

    def filter_data(
        self, dataset_id: Identifier, selection: Selection | None = None,
        filters: Annotated[list[ValueFilter], Field(max_length=20)] | None = None,
        version_id: Identifier | None = None,
    ) -> Response:
        """Save a version filtered by time, independent series, and categorical or numeric predicates."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        rules = filters or []
        # Value-dependent conditioning can select the training set based on the observed target.
        return self._version(version, exploration.filter_values(frame, rules), version["metadata"], "filter_data",
                             filters=[rule.model_dump() for rule in rules], uses_future=bool(rules), **selected(selection))

    def resample(
        self, dataset_id: Identifier, frequency: str, method: Aggregation = "mean", variables: Names | None = None,
        version_id: Identifier | None = None, selection: Selection | None = None,
        power_to_energy: dict[str, str] | None = None,
        min_coverage: Annotated[float, Field(gt=0, le=1)] = 1.0,
    ) -> Response:
        """Resample each group independently; integrate selected fixed-cadence kW samples into kWh."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        variables = exploration.columns(version["metadata"], variables or version["metadata"]["numerical"])
        result, metadata = preprocessing.resample_frame(frame, version["metadata"], variables, frequency,
                                                         method, power_to_energy, min_coverage)
        return self._version(version, result, metadata, "resample", frequency=metadata["frequency"], method=method,
                             variables=variables, power_to_energy=power_to_energy, min_coverage=min_coverage,
                             **selected(selection))

    def aggregate_by_time(
        self, dataset_id: Identifier, component: Literal["hour", "day_of_week", "day_of_month", "month", "quarter", "year"],
        method: Aggregation = "mean", variables: Names | None = None, version_id: Identifier | None = None,
        selection: Selection | None = None,
    ) -> Response:
        """Create a calendar-indexed version with one aggregate per component and independent group."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        variables = exploration.columns(version["metadata"], variables)
        data, metadata = preprocessing.calendar_frame(frame, version["metadata"], variables, component, method)
        return self._version(version, data, metadata, "aggregate_by_time", component=component, method=method,
                             variables=variables, **selected(selection))

    def handle_missing_values(
        self, dataset_id: Identifier, method: Literal["interpolate", "ffill", "bfill", "drop"],
        variables: Names | None = None, limit: Lag | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Create a version with selected missing values filled within each group or dropped."""
        version, frame = self._dataset(dataset_id, version_id)
        variables = exploration.columns(version["metadata"], variables)
        data = preprocessing.missing_frame(frame, version["metadata"], variables, method, limit)
        return self._version(version, data, version["metadata"], "handle_missing_values",
                             method=method, variables=variables, limit=limit, uses_future=method in {"interpolate", "bfill"})

    def handle_outliers(
        self, dataset_id: Identifier, variable: str, method: Literal["mask", "replace", "clip", "remove"],
        lower: Finite | None = None, upper: Finite | None = None, replacement: Finite | None = None,
        feedback_id: Identifier | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Edit observations using explicit bounds or confirmed measurement-error feedback for the exact version."""
        version, frame = self._dataset(dataset_id, version_id)
        exploration.columns(version["metadata"], [variable])
        confirmed = None
        if feedback_id:
            if lower is not None or upper is not None:
                raise ValueError("Supply either explicit bounds or feedback, rather than both.")
            entries = self.get_feedback(feedback_id=feedback_id)["feedback"]
            if not entries or entries[0]["kind"] != "anomaly_classification":
                raise ValueError("Use a feedback identifier containing anomaly classifications.")
            entry = entries[0]
            result = self.registry.result(entry["result_id"])
            if result["version_id"] != version["version_id"] or result["parameters"]["variable"] != variable:
                raise ValueError("Feedback must correspond to this exact dataset version and variable.")
            ids = {decision["observation_id"] for decision in entry["decisions"]
                   if decision["classification"] == "measurement_error"}
            if not ids:
                raise ValueError("Feedback contains no confirmed measurement errors.")
            confirmed = pd.read_parquet(result["tables"]["anomalies"]["path"])
            keys = version["metadata"]["groups"]
            fields = {"timestamp": version["metadata"]["timestamp_column"], **{f"group:{key}": key for key in keys}}
            confirmed = confirmed.loc[confirmed["observation_id"].isin(ids), list(fields)].rename(columns=fields)
        data = preprocessing.edit_outliers(frame, version["metadata"], variable, method, lower, upper,
                                           replacement, confirmed)
        return self._version(version, data, version["metadata"], "handle_outliers", variable=variable,
                             method=method, lower=lower, upper=upper, replacement=replacement, feedback_id=feedback_id,
                             uses_future=bool(feedback_id))

    def smooth_series(
        self, dataset_id: Identifier, method: Literal["moving_average", "exponential"], window: Window = 7,
        variables: Names | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Apply a trailing moving average or exponential smoothing independently by group."""
        version, frame = self._dataset(dataset_id, version_id)
        variables = exploration.columns(version["metadata"], variables)
        data = preprocessing.smooth_frame(frame, version["metadata"], variables, method, window)
        return self._version(version, data, version["metadata"], "smooth_series", method=method,
                             window=window, variables=variables)

    def transform_series(
        self, dataset_id: Identifier, method: Literal["difference", "log", "standardize"], variables: Names | None = None,
        periods: Lag = 1, version_id: Identifier | None = None,
    ) -> Response:
        """Create a differenced, natural-log, or within-group standardized version."""
        version, frame = self._dataset(dataset_id, version_id)
        variables = exploration.columns(version["metadata"], variables)
        data, metadata = preprocessing.transform_frame(frame, version["metadata"], variables, method, periods)
        return self._version(version, data, metadata, "transform_series", method=method, periods=periods,
                             variables=variables, uses_future=method == "standardize")

    def explore_series(
        self, dataset_id: Identifier, variables: Names | None = None, selection: Selection | None = None,
        frequency: str | None = None, method: Aggregation = "mean", rolling_window: Window | None = None,
        version_id: Identifier | None = None,
    ) -> Response:
        """Store an Explorer result with grouped observations, optional aggregation and rolling overlays."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        metadata = version["metadata"]
        variables = exploration.columns(metadata, variables)
        if frequency:
            frame, metadata = preprocessing.resample_frame(frame, metadata, variables, frequency, method)
        stats, _ = exploration.describe(frame, metadata, variables)
        series_tables = []
        time = metadata["timestamp_column"]
        groups = list(exploration.groups(frame, metadata["groups"]))
        if len(variables) * len(groups) > 48:
            raise ValueError("Select at most 48 group/variable combinations for the Explorer.")
        for group, part in groups:
            label = ", ".join(f"{key}={value if value is not None else '(missing)'}" for key, value in group.items())
            for variable in variables:
                table = part[[time, variable]].rename(columns={time: "timestamp", variable: "value"}).copy()
                if rolling_window:
                    table["rolling"] = table["value"].rolling(rolling_window, min_periods=rolling_window).mean()
                series_tables.append(table.assign(series_label=f"{variable} · {label}" if label else variable,
                                                  variable=variable, unit=metadata["units"].get(variable, "")))
        return self._analysis(version, "exploration", (
            {"rows": len(frame), "series_count": len(series_tables), "time_kind": metadata["time_kind"]},
            {"series": pd.concat(series_tables, ignore_index=True), "statistics": stats},
        ), {"variables": variables, "frequency": frequency, "method": method,
            "rolling_window": rolling_window, **selected(selection)})

    def analyze_trend(self, dataset_id: Identifier, variable: str, selection: Selection | None = None,
                      version_id: Identifier | None = None) -> Response:
        """Estimate a linear trend as change in units per elapsed day."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, complete=False)
        return self._analysis(version, "trend", statistics.trend(values), {"variable": variable, **selected(selection)})

    def rolling_statistics(self, dataset_id: Identifier, variable: str, window: Window = 7,
                           selection: Selection | None = None, version_id: Identifier | None = None) -> Response:
        """Return trailing mean, median, standard deviation, minimum, and maximum."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True, complete=False)
        return self._analysis(version, "rolling", statistics.rolling(values, window),
                              {"variable": variable, "window": window, **selected(selection)})

    def decompose_series(self, dataset_id: Identifier, variable: str, period: Period, robust: bool = True,
                         selection: Selection | None = None, version_id: Identifier | None = None) -> Response:
        """Decompose a complete, regular series using STL, with period expressed in observations."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True)
        return self._analysis(version, "stl", statistics.decompose(values, period, robust),
                              {"variable": variable, "period": period, "robust": robust, **selected(selection)})

    def analyze_autocorrelation(self, dataset_id: Identifier, variable: str, lags: Lag = 24,
                                selection: Selection | None = None, version_id: Identifier | None = None) -> Response:
        """Compute ACF and Burg PACF for a complete, regular series."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True)
        return self._analysis(version, "autocorrelation", statistics.autocorrelation(values, lags),
                              {"variable": variable, "lags": lags, **selected(selection)})

    def test_stationarity(self, dataset_id: Identifier, variable: str, regression: Literal["c", "ct"] = "c",
                          selection: Selection | None = None, version_id: Identifier | None = None) -> Response:
        """Run ADF and KPSS on a regular series with a constant or constant-plus-trend term."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True)
        return self._analysis(version, "stationarity", statistics.stationarity(values, regression),
                              {"variable": variable, "regression": regression, **selected(selection)})

    def detect_seasonality(self, dataset_id: Identifier, variable: str, max_period: Period = 168,
                           selection: Selection | None = None, version_id: Identifier | None = None) -> Response:
        """Rank detrended periodogram peaks and positive autocorrelation peaks."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True, minimum=8)
        return self._analysis(version, "seasonality", statistics.seasonality(values, max_period),
                              {"variable": variable, "max_period": max_period, **selected(selection)})

    def analyze_correlation(
        self, dataset_id: Identifier, variables: Names, method: Literal["pearson", "spearman"] = "pearson",
        selection: Selection | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Estimate pairwise correlations using aligned rows in one group and report pair counts."""
        version, frame = self._dataset(dataset_id, version_id, selection)
        metadata = version["metadata"]
        exploration.one_series(frame, metadata)
        if metadata["time_kind"] == "timestamp":
            exploration.timestamp_index(frame, metadata)
        variables = exploration.columns(metadata, variables)
        if len(variables) < 2:
            raise ValueError("Correlation requires at least two variables.")
        return self._analysis(version, "correlation", statistics.correlation(frame, variables, method),
                              {"variables": variables, "method": method, **selected(selection)})

    def analyze_lagged_correlation(
        self, dataset_id: Identifier, variable: str, other_variable: str, max_lag: Lag = 24,
        selection: Selection | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Compute pairwise Pearson cross-correlation with positive lags meaning the first variable leads."""
        version, frame, x, _ = self._variable(dataset_id, version_id, selection, variable, regular=True, complete=False)
        y, _ = exploration.numeric_series(frame, version["metadata"], other_variable, complete=False)
        return self._analysis(version, "lagged_correlation", statistics.lagged(x, y, max_lag),
                              {"variable": variable, "other_variable": other_variable, "max_lag": max_lag,
                               **selected(selection)})

    def temporal_heatmap(self, dataset_id: Identifier, variable: str, selection: Selection | None = None,
                         version_id: Identifier | None = None) -> Response:
        """Build a weekday-by-hour heatmap with means and valid counts for one series."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, complete=False)
        return self._analysis(version, "temporal_heatmap", statistics.heatmap(values),
                              {"variable": variable, **selected(selection)})

    def detect_changepoints(
        self, dataset_id: Identifier, variable: str, penalty: Annotated[float, Field(gt=0, allow_inf_nan=False)],
        cost: Literal["l1", "l2", "rbf"] = "l2", min_segment: Window = 8, jump: Lag = 1,
        selection: Selection | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Run Ruptures PELT on a complete, regular group and store change timestamps and segment statistics."""
        version, _, values, _ = self._variable(dataset_id, version_id, selection, variable, regular=True)
        return self._analysis(version, "changepoints", changepoints.pelt(values, cost, penalty, min_segment, jump),
                              {"variable": variable, "cost": cost, "penalty": penalty, "min_segment": min_segment,
                               "jump": jump, **selected(selection)})

    def detect_anomalies(
        self, dataset_id: Identifier, variable: str, method: AnomalyMethod = "zscore",
        threshold: Nonnegative | None = None, window: Window = 24, period: Period = 24,
        contamination: Annotated[float, Field(gt=0, le=.5)] = .03,
        lags: Features | None = None, windows: Features | None = None,
        selection: Selection | None = None, version_id: Identifier | None = None,
    ) -> Response:
        """Score anomalies, assigning observation IDs only to points exceeding the method-specific threshold."""
        version, frame, values, cadence = self._variable(
            dataset_id, version_id, selection, variable, regular=method in {"rolling_zscore", "stl", "isolation_forest"},
        )
        summary, table = anomalies.detect(values, method, threshold, window, period, contamination, lags, windows)
        summary.update({"variable": variable, "frequency": cadence})
        keys = version["metadata"]["groups"]
        group = records(frame[keys].head(1))[0] if keys else {}
        for key, value in group.items():
            table[f"group:{key}"] = value
        # The stored chart columns are canonical even when source names differ.
        table = table.assign(dataset_id=dataset_id, variable=variable)
        return self._analysis(version, "anomalies", (summary, {
            "series": table, "anomalies": table.loc[table.is_anomaly],
        }), {"variable": variable, "method": method, "threshold": threshold, "window": window, "period": period,
             "contamination": contamination, "lags": lags, "windows": windows, **selected(selection)})

    def _exogenous(
        self, version: dict, frame: pd.DataFrame, index: pd.DatetimeIndex, names: list[str] | None,
        dataset_id: str | None, version_id: str | None, dates: pd.DatetimeIndex,
    ) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
        if not names:
            if dataset_id or version_id:
                raise ValueError("Provide numeric explanatory column names when specifying a future dataset.")
            return None, None
        metadata = version["metadata"]
        names = exploration.columns(metadata, names)
        if not dataset_id:
            raise ValueError("Register a dataset containing known-future covariates and provide its dataset ID.")
        historic = frame.set_index(metadata["timestamp_column"])[names].reindex(index)
        future_version, future = self._dataset(dataset_id, version_id)
        future_metadata = future_version["metadata"]
        exploration.columns(future_metadata, names)
        if future_metadata["groups"]:
            if set(future_metadata["groups"]) != set(metadata["groups"]):
                raise ValueError("Future data with groups must use the same grouping columns.")
            keys = metadata["groups"]
            labels = records(frame[keys].head(1))[0]
            future = exploration.select(future, future_metadata, Selection(group=labels))
        future_dt = exploration.timestamp_index(future, future_metadata)
        future_values = future[names].set_axis(future_dt).reindex(dates)
        return historic, future_values

    def forecast_series(
        self, dataset_id: Identifier, variable: str, model: Model = "Naive", horizon: Horizon = 7,
        period: Period = 7, level: Level | None = 95, selection: Selection | None = None,
        lags: Features | None = None, windows: Features | None = None, exogenous: Names | None = None,
        future_dataset_id: Identifier | None = None, future_version_id: Identifier | None = None,
        version_id: Identifier | None = None,
    ) -> Response:
        """Fit one model and forecast the next horizon. LightGBM can use aligned known-future data."""
        version, frame, values, cadence = self._variable(dataset_id, version_id, selection, variable, regular=True)
        if exogenous and variable in exogenous:
            raise ValueError("The forecast target cannot be used as a known-future explanatory variable.")
        if (exogenous or lags or windows) and model != "LightGBM":
            raise ValueError("Lag, rolling and known-future features are specific to LightGBM.")
        dates = forecasting.future_index(values.index[-1], cadence, horizon)
        past, future = self._exogenous(version, frame, values.index, exogenous,
                                        future_dataset_id, future_version_id, dates)
        summary, predicted = forecasting.forecast(values, cadence, model, horizon, period, level,
                                                  lags, windows, past, future)
        return self._analysis(version, "forecast", ({"variable": variable, **summary}, {
            "history": statistics.time_frame(values), "forecast": predicted,
        }), {"variable": variable, "model": model, "horizon": horizon, "period": period, "level": level,
             "lags": lags, "windows": windows, "exogenous": exogenous, "future_dataset_id": future_dataset_id,
             "future_version_id": future_version_id, **selected(selection)})

    def compare_forecasts(
        self, dataset_id: Identifier, variable: str, models: Models, horizon: Horizon = 7, period: Period = 7,
        level: Level | None = 95, selection: Selection | None = None, version_id: Identifier | None = None,
        lags: Features | None = None, windows: Features | None = None,
    ) -> Response:
        """Fit multiple models against the same target, training range and future timestamps."""
        version, _, values, cadence = self._variable(dataset_id, version_id, selection, variable, regular=True)
        models = list(dict.fromkeys(models))
        model_summaries, tables = [], []
        for model in models:
            summary, table = forecasting.forecast(values, cadence, model, horizon, period, level, lags, windows)
            model_summaries.append(summary)
            tables.append(table)
        return self._analysis(version, "forecast_comparison", ({
            "variable": variable, "models": model_summaries,
            "horizon": horizon, "period": period, "training_rows": len(values),
        }, {"history": statistics.time_frame(values), "forecast": pd.concat(tables, ignore_index=True)}),
            {"variable": variable, "models": models, "horizon": horizon, "period": period, "level": level,
             "lags": lags, "windows": windows, **selected(selection)})

    def backtest_models(
        self, dataset_id: Identifier, variable: str, models: Models, horizon: Horizon = 7, period: Period = 7,
        folds: Annotated[int, Field(ge=1, le=20)] = 3, step: Horizon | None = None, level: Level | None = 95,
        selection: Selection | None = None, version_id: Identifier | None = None, lags: Features | None = None,
        windows: Features | None = None, exogenous: Names | None = None, known_future_exog: bool = False,
    ) -> Response:
        """Evaluate aligned chronological folds with Naive and SeasonalNaive baselines and train-only fits."""
        version, frame, values, cadence = self._variable(dataset_id, version_id, selection, variable, regular=True)
        unsafe = self.registry.leakage_sources(version)
        if unsafe:
            raise ValueError(f"Backtesting requires an earlier version without potentially future-dependent operations: {unsafe}.")
        if exogenous and (not known_future_exog or "LightGBM" not in models or variable in exogenous):
            raise ValueError("Use only LightGBM covariates genuinely known at every forecast origin and distinct from the target.")
        known = None
        if exogenous:
            names = exploration.columns(version["metadata"], exogenous)
            known = frame.set_index(version["metadata"]["timestamp_column"])[names].reindex(values.index)
        summary, tables = evaluation.backtest(values, cadence, models, horizon, period, folds, step, level,
                                              lags, windows, known)
        tables["history"] = statistics.time_frame(values)
        return self._analysis(version, "backtest", ({"variable": variable, **summary}, tables), {
            "variable": variable, "models": list(dict.fromkeys(["Naive", "SeasonalNaive", *models])),
            "horizon": horizon, "period": period, "folds": folds, "step": step, "level": level,
            "lags": lags, "windows": windows, "exogenous": exogenous, "known_future_exog": known_future_exog,
            **selected(selection),
        })

    def submit_feedback(
        self, result_id: Identifier, kind: Literal["time_range", "anomaly_classification", "model_choice"],
        start: str | None = None, end: str | None = None, decisions: list[Decision] | None = None,
        model: Model | None = None, comment: Annotated[str, Field(max_length=1000)] = "",
    ) -> Response:
        """Validate and persist an explicit range, anomaly classification, or forecast model choice."""
        result = self.registry.result(result_id)
        result_kind = result["result_type"]
        payload: dict[str, Any] = {
            "kind": kind, "dataset_id": result["dataset_id"], "version_id": result["version_id"], "comment": comment,
        }
        if kind == "time_range":
            if result_kind != "exploration" or result["summary"]["time_kind"] != "timestamp" or not start or not end:
                raise ValueError("Submit a start and end timestamp from an Explorer time series result.")
            low, high = bounds(Selection(start=start, end=end))
            timestamps = pd.read_parquet(result["tables"]["series"]["path"], columns=["timestamp"])["timestamp"]
            if not timestamps.between(low, high).any():
                raise ValueError("The selected time range does not contain any observations from this result.")
            payload.update({"start": low.isoformat(), "end": high.isoformat(),
                            "group": result["parameters"]["selection"].get("group", {}),
                            "variables": result["parameters"]["variables"]})
        elif kind == "anomaly_classification":
            if result_kind != "anomalies" or not decisions or len(decisions) > 100:
                raise ValueError("Submit one to 100 decisions from an anomaly result.")
            ids = {decision.observation_id for decision in decisions}
            flagged = pd.read_parquet(result["tables"]["anomalies"]["path"],
                                      columns=["observation_id"])["observation_id"]
            if len(ids) != len(decisions) or not ids.issubset(set(flagged)):
                raise ValueError("Anomaly decisions must refer to distinct observations in this result.")
            payload.update({"variable": result["parameters"]["variable"],
                            "decisions": [decision.model_dump() for decision in decisions]})
        else:
            models = result["parameters"].get("models") or [result["parameters"].get("model")]
            if result_kind not in APP_KINDS["forecasting"] or model not in models:
                raise ValueError("Select one of the models present in this forecast or backtest.")
            payload.update({"model": model, "variable": result["parameters"]["variable"]})
        with self.registry.db() as db:
            return feedback.save_feedback(db, result_id, payload)

    def get_feedback(
        self, result_id: Identifier | None = None, feedback_id: Identifier | None = None,
        limit: Annotated[int, Field(ge=1, le=20)] = 10,
    ) -> Response:
        """Read a saved user decision by feedback ID or retrieve recent decisions for a result."""
        if not result_id and not feedback_id:
            raise ValueError("Provide a result ID or feedback ID.")
        with self.registry.db() as db:
            return {"feedback": feedback.load_feedback(db, result_id, feedback_id, limit)}

    def describe_view(self, result_id: str, view: str) -> Response:
        result = self.get_result(result_id)
        kind = result["result_type"]
        if kind not in APP_KINDS[view]:
            # The opener resources share one bundle. Its launch payload selects the actual view.
            matching_view = next((app for app, kinds in APP_KINDS.items() if kind in kinds), None)
            if matching_view is None:
                raise ValueError(f"No dashboard can display this {kind!r} result. Use get_result to inspect it.")
            view = matching_view
        return {"app": view, "result_id": result_id, "dataset_id": result["dataset_id"],
                "version_id": result["version_id"], "result_type": result["result_type"], "summary": result["summary"]}

    def app_anomaly_context(
        self, result_id: Identifier, observation_id: str,
        radius: Annotated[int, Field(ge=1, le=50)] = 12,
    ) -> Response:
        """Retrieve exact neighboring observations around a selected anomaly."""
        result = self.registry.result(result_id)
        if result["result_type"] != "anomalies":
            raise ValueError("Anomaly context requires an anomaly result.")
        table = pd.read_parquet(result["tables"]["series"]["path"])
        matches = table.index[table["observation_id"].eq(observation_id).fillna(False)]
        if len(matches) != 1:
            raise ValueError("Unknown observation ID in this result.")
        center = int(matches[0])
        return {"rows": records(table.iloc[max(0, center - radius):center + radius + 1])}

    def app_payload(self, result_id: Identifier) -> Response:
        """Return bounded chart tables and dataset controls to the embedded app."""
        result = self.registry.result(result_id)
        version = self.registry.version(result["dataset_id"], result["version_id"])
        metadata = version["metadata"]
        key = metadata["timestamp_column"]
        groups = metadata["groups"]
        controls = pd.read_parquet(version["path"], columns=[key, *groups])
        group_options = records(controls[groups].drop_duplicates().head(100)) if groups else []
        results = {}
        for name, info in result.pop("tables").items():
            data = pd.read_parquet(info["path"])
            if "series_label" in data:
                parts = list(data.groupby("series_label", sort=False))
                data = pd.concat([exploration.downsample(part, max(40, 2800 // len(parts)), ["value", "rolling"])
                                  for _, part in parts], ignore_index=True)
            elif name in {"series", "history"}:
                numeric = list(data.select_dtypes(include="number").columns)
                data = exploration.downsample(data, 1400, [field for field in numeric if field != "threshold"])
            elif name == "anomalies":
                data = data.nlargest(500, "score").sort_values("timestamp")
            elif name in {"predictions", "forecast"} and len(data) > 3500:
                parts = list(data.groupby("model", sort=False))
                data = pd.concat([exploration.downsample(part, 3500 // len(parts), ["residual", "actual", "prediction", "lower", "upper"])
                                  for _, part in parts], ignore_index=True)
            elif name in {"histogram", "statistics", "quality", "segments", "changes", "forecast", "missing_ranges", "duplicate_timestamps"}:
                data = data.head(3000 if name in {"histogram", "forecast"} else 750)
            results[name] = {"total_rows": info["rows"], "rows": records(data)}
        return {**result, "tables": results, "dataset": {**metadata, "group_options": group_options,
                "time_start": str(controls[key].min()), "time_end": str(controls[key].max())}}


TOOLS = (
    "list_datasets", "register_dataset", "inspect_dataset", "get_data", "get_result", "get_statistics",
    "check_data_quality", "filter_data", "resample", "aggregate_by_time", "handle_missing_values",
    "handle_outliers", "smooth_series", "transform_series", "explore_series", "analyze_trend", "rolling_statistics",
    "decompose_series", "analyze_autocorrelation", "test_stationarity", "detect_seasonality", "analyze_correlation",
    "analyze_lagged_correlation", "temporal_heatmap", "detect_changepoints", "detect_anomalies",
    "forecast_series", "compare_forecasts", "backtest_models", "submit_feedback", "get_feedback",
)
