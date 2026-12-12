"""Single-target statistical and recursive LightGBM forecasts."""
import warnings

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset

from server.analytics.anomalies import temporal_features
from server.schemas import Model

MODELS: tuple[Model, ...] = ("Naive", "SeasonalNaive", "AutoARIMA", "AutoETS", "AutoTheta", "LightGBM")


def future_index(last: pd.Timestamp, cadence: str, horizon: int) -> pd.DatetimeIndex:
    return pd.date_range(last + to_offset(cadence), periods=horizon, freq=cadence)


def calendar(index: pd.DatetimeIndex) -> pd.DataFrame:
    cycles = {"hour": (index.hour, 24), "weekday": (index.dayofweek, 7), "month": (index.month - 1, 12)}
    features = {}
    for name, (value, period) in cycles.items():
        radians = 2 * np.pi * value / period
        features[f"{name}_sin"] = np.sin(radians)
        features[f"{name}_cos"] = np.cos(radians)
    return pd.DataFrame(features, index=index)


def lightgbm_forecast(
    values: pd.Series, dates: pd.DatetimeIndex, lags: list[int], windows: list[int],
    known: pd.DataFrame | None, future_known: pd.DataFrame | None,
) -> np.ndarray:
    try:
        from lightgbm import LGBMRegressor
    except OSError as exc:
        raise ValueError("LightGBM could not load its OpenMP runtime. See the platform setup in README.md.") from exc

    warmup = max(*lags, *windows)
    if len(values) < warmup + 24:
        raise ValueError(f"LightGBM needs at least {warmup + 24} observations for these lag and window settings.")
    train = temporal_features(values, lags, windows).join(calendar(values.index))
    if known is not None:
        train = train.join(known.add_prefix("exog:"))
    features = train.iloc[warmup:]
    if not np.isfinite(features.to_numpy()).all():
        raise ValueError("LightGBM training features must be finite and cover every training timestamp.")
    model = LGBMRegressor(
        n_estimators=150, learning_rate=.05, num_leaves=15, min_child_samples=8,
        random_state=42, deterministic=True, force_col_wise=True, n_jobs=1, verbosity=-1,
    )
    model.fit(features.to_numpy(), values.iloc[warmup:].to_numpy())
    history = values.to_list()
    predictions = []
    time_features = calendar(dates)
    for position in range(len(dates)):
        row = [history[-lag] for lag in lags]
        for window in windows:
            trailing = history[-window:]
            row.extend([float(np.mean(trailing)), float(np.std(trailing))])
        row.extend(time_features.iloc[position].to_list())
        if future_known is not None:
            row.extend(future_known.iloc[position].to_list())
        # Booster avoids feature-name warnings from the sklearn wrapper on array inputs.
        point = float(model.booster_.predict(np.asarray([row]), num_threads=1)[0])
        history.append(point)
        predictions.append(point)
    return np.asarray(predictions)


def forecast(
    values: pd.Series, cadence: str, model: Model, horizon: int, period: int,
    level: int | None = 95, lags: list[int] | None = None, windows: list[int] | None = None,
    known: pd.DataFrame | None = None, future_known: pd.DataFrame | None = None,
) -> tuple[dict, pd.DataFrame]:
    """Fit on values available at the origin and recursively predict the next timestamps."""
    if not np.isfinite(values.to_numpy()).all() or len(values) < 2:
        raise ValueError("Forecasting needs at least two finite observations and a complete target.")
    if model == "SeasonalNaive" and (period < 2 or len(values) < 2 * period):
        raise ValueError("SeasonalNaive needs a seasonal period >= 2 and at least two full cycles.")
    if model in {"AutoARIMA", "AutoETS", "AutoTheta"} and len(values) < max(12, 2 * period):
        raise ValueError(f"{model} needs at least {max(12, 2 * period)} observations for this period.")
    if model == "AutoARIMA" and period > 48:
        raise ValueError("AutoARIMA seasonal periods are capped at 48. Resample or choose another model.")
    if model != "LightGBM" and (known is not None or future_known is not None):
        raise ValueError("Explanatory variables are supported only by LightGBM.")
    dates = future_index(values.index[-1], cadence, horizon)
    notes: list[str] = []
    lower, upper = None, None
    if model == "LightGBM":
        lags = sorted(set(lags or [1, 2, min(max(period, 3), 48)]))
        windows = sorted(set(windows or [3, min(max(period, 4), 48)]))
        if (known is None) != (future_known is None):
            raise ValueError("Provide both historic and future explanatory values.")
        if known is not None and future_known is not None:
            if (not known.index.equals(values.index) or not future_known.index.equals(dates)
                    or not known.columns.equals(future_known.columns)
                    or not np.isfinite(future_known.to_numpy(dtype=float)).all()):
                raise ValueError("Explanatory variables must align exactly and be finite throughout the horizon.")
        predictions = lightgbm_forecast(values, dates, lags, windows, known, future_known)
        if level is not None:
            notes.append("LightGBM returns point forecasts. Prediction intervals are unavailable.")
    else:
        from statsforecast.models import AutoARIMA, AutoETS, AutoTheta, Naive, SeasonalNaive

        estimators = {
            "Naive": Naive, "SeasonalNaive": SeasonalNaive, "AutoARIMA": AutoARIMA,
            "AutoETS": AutoETS, "AutoTheta": AutoTheta,
        }
        estimator = estimators[model]() if model == "Naive" else estimators[model](season_length=period)
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always")
            output = estimator.forecast(y=values.to_numpy(), h=horizon, level=None if level is None else [level])
        notes.extend(dict.fromkeys(str(w.message) for w in captured[:8]))
        predictions = output["mean"]
        if level is not None:
            lower, upper = output.get(f"lo-{level}"), output.get(f"hi-{level}")
            if (lower is None or upper is None or not np.isfinite(lower).all() or not np.isfinite(upper).all()
                    or np.any(lower > upper)):
                lower, upper = None, None
                notes.append(f"{model} did not return valid {level}% interval bounds for this fit.")
    if len(predictions) != horizon or not np.isfinite(predictions).all():
        raise ValueError(f"{model} did not return {horizon} finite predictions. Try another range or model.")
    data = pd.DataFrame({"timestamp": dates, "model": model, "prediction": predictions})
    if lower is not None:
        data = data.assign(lower=lower, upper=upper, level=level)
    summary = {
        "model": model, "horizon": horizon, "period": period, "interval_level": level if lower is not None else None,
        "forecast_min": float(np.min(predictions)), "forecast_max": float(np.max(predictions)),
        "forecast_mean": float(np.mean(predictions)), "training_rows": len(values),
        "training_start": values.index[0].isoformat(), "training_end": values.index[-1].isoformat(),
        "frequency": cadence, "warnings": notes,
    }
    if model == "LightGBM":
        summary.update({"lags": lags, "windows": windows, "exogenous": list(known.columns) if known is not None else []})
    return summary, data
