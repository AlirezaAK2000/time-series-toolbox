"""Statistical methods operating on validated series and data frames."""
import warnings

import numpy as np
import pandas as pd
from scipy import signal, stats
from statsmodels.tsa.seasonal import STL
from statsmodels.tsa.stattools import acf, adfuller, kpss, pacf

from server.schemas import records


def time_frame(values: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"timestamp": values.index, "value": values.to_numpy()})


def trend(values: pd.Series) -> tuple[dict, dict[str, pd.DataFrame]]:
    clean = values.dropna()
    if len(clean) < 3:
        raise ValueError("Linear trend requires at least three non-missing observations.")
    elapsed = (values.index - values.index[0]).total_seconds().to_numpy() / 86_400
    fit = stats.linregress(elapsed[values.notna()], clean.to_numpy())
    return {
        "slope_per_day": float(fit.slope), "intercept_at_first_timestamp": float(fit.intercept),
        "r_squared": float(fit.rvalue ** 2), "p_value": float(fit.pvalue),
        "slope_standard_error": float(fit.stderr), "observations": len(clean),
        "inference_note": "OLS p-values assume independent errors; serial correlation can invalidate them.",
    }, {"series": time_frame(values).assign(trend=fit.intercept + elapsed * fit.slope)}


def rolling(values: pd.Series, window: int) -> tuple[dict, dict[str, pd.DataFrame]]:
    if window > len(values):
        raise ValueError("Rolling window exceeds the series length.")
    part = values.rolling(window, min_periods=window)
    return {"window": window}, {"series": time_frame(values).assign(
        mean=part.mean().to_numpy(), std=part.std().to_numpy(),
        min=part.min().to_numpy(), max=part.max().to_numpy(), median=part.median().to_numpy(),
    )}


def decompose(values: pd.Series, period: int, robust: bool) -> tuple[dict, dict[str, pd.DataFrame]]:
    if period < 2 or len(values) < 2 * period:
        raise ValueError("STL requires a period of at least two and at least two complete cycles.")
    fit = STL(values, period=period, robust=robust).fit()
    return {"period": period, "robust": robust, "residual_std": float(fit.resid.std())}, {
        "series": time_frame(values).assign(trend=fit.trend.to_numpy(), seasonal=fit.seasonal.to_numpy(),
                                          residual=fit.resid.to_numpy()),
    }


def autocorrelation(values: pd.Series, lags: int) -> tuple[dict, dict[str, pd.DataFrame]]:
    if lags >= len(values) // 2 or values.nunique() < 2:
        raise ValueError("ACF/PACF need a non-constant series and lags below half the sample size.")
    auto = acf(values, nlags=lags, fft=True)
    partial = pacf(values, nlags=lags, method="burg")
    return {"lags": lags, "reference_95": 1.96 / np.sqrt(len(values))}, {
        "lags": pd.DataFrame({"lag": np.arange(lags + 1), "acf": auto, "pacf": partial}),
    }


def stationarity(values: pd.Series, regression: str) -> tuple[dict, dict[str, pd.DataFrame]]:
    if len(values) < 20 or values.nunique() < 2:
        raise ValueError("Stationarity testing requires at least 20 non-constant measurements.")
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        adf = adfuller(values, regression=regression, autolag="AIC")
        kp = kpss(values, regression=regression, nlags="auto")
    data = pd.DataFrame([
        {"test": "ADF", "null": "Unit root", "statistic": adf[0], "p_value": adf[1], "lags": adf[2],
         "critical_5_percent": adf[4]["5%"]},
        {"test": "KPSS", "null": "Stationary around level" if regression == "c" else "Stationary around trend",
         "statistic": kp[0], "p_value": kp[1], "lags": kp[2], "critical_5_percent": kp[3]["5%"]},
    ])
    return {"tests": records(data), "warnings": list(dict.fromkeys(str(w.message) for w in captured))}, {"tests": data}


def seasonality(values: pd.Series, max_period: int) -> tuple[dict, dict[str, pd.DataFrame]]:
    ceiling = min(max_period, len(values) // 2)
    if ceiling < 3 or values.nunique() < 2:
        raise ValueError("Seasonality detection requires a non-constant series and candidate periods >= 3.")
    centered = signal.detrend(values.to_numpy())
    frequency, power = signal.periodogram(centered)
    periods = 1 / frequency[1:]
    raw_power = power[1:]
    valid = (periods >= 2 - 1e-10) & (periods <= ceiling + 1e-10)
    spectrum = pd.DataFrame({"period": periods[valid], "power": raw_power[valid]}).sort_values("period")
    auto = acf(centered, nlags=ceiling, fft=True)
    peaks, _ = signal.find_peaks(auto)
    peaks = sorted((int(i) for i in peaks if i >= 2 and auto[i] > 0), key=lambda i: auto[i], reverse=True)
    strongest = spectrum.nlargest(5, "power")
    return {
        "dominant_period_observations": float(strongest.iloc[0]["period"]),
        "spectral_candidates": records(strongest),
        "autocorrelation_peaks": [{"lag": i, "acf": float(auto[i])} for i in peaks[:8]],
    }, {"spectrum": spectrum, "lags": pd.DataFrame({"lag": np.arange(len(auto)), "acf": auto})}


def correlation(frame: pd.DataFrame, variables: list[str], method: str) -> tuple[dict, dict[str, pd.DataFrame]]:
    matrix = frame[variables].corr(method=method, min_periods=3)
    valid = frame[variables].notna().astype(int)
    counts = valid.T @ valid
    data = pd.DataFrame([
        {"x": x, "y": y, "correlation": matrix.at[y, x], "pairs": int(counts.at[y, x])}
        for y in variables for x in variables
    ])
    unique_pairs = data[(data.x < data.y) & data.correlation.notna()].copy()
    unique_pairs["absolute"] = unique_pairs["correlation"].abs()
    return {"method": method, "strongest_pairs": records(unique_pairs.nlargest(6, "absolute").drop(columns="absolute"))}, {
        "matrix": data,
    }


def lagged(x: pd.Series, y: pd.Series, max_lag: int) -> tuple[dict, dict[str, pd.DataFrame]]:
    if (max_lag >= len(x) - 2 or not x.index.equals(y.index)):
        raise ValueError("Lagged correlation requires aligned observations and at least three pairs at each edge.")
    rows = []
    for lag in range(-max_lag, max_lag + 1):
        changed = x.shift(lag)
        usable = changed.notna() & y.notna()
        left, right = changed[usable], y[usable]
        coefficient = (left.corr(right) if len(left) >= 3 and left.nunique() >= 2 and right.nunique() >= 2
                       else np.nan)
        rows.append({"lag": lag, "correlation": coefficient, "pairs": int(usable.sum())})
    result = pd.DataFrame(rows)
    best = result.dropna().loc[lambda df: df["correlation"].abs().nlargest(1).index]
    return {"positive_lag": "The first variable leads the second by this many observations.",
            "strongest": records(best)}, {"lags": result}


def heatmap(values: pd.Series) -> tuple[dict, dict[str, pd.DataFrame]]:
    data = pd.DataFrame({"day": values.index.dayofweek, "hour": values.index.hour, "value": values.to_numpy()})
    table = data.groupby(["day", "hour"]).value.agg(mean="mean", count="count").reset_index()
    return {"timezone": "Dataset clock", "aggregation": "mean"}, {"heatmap": table}
