"""Uncalibrated point-anomaly scores and reference values."""
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from server.analytics.statistics import decompose, time_frame
from server.schemas import AnomalyMethod


def temporal_features(values: pd.Series, lags: list[int], windows: list[int]) -> pd.DataFrame:
    """Feature order is stable. Rolling features use observations strictly before the current row."""
    past = values.shift()
    features = {f"lag_{lag}": values.shift(lag) for lag in lags}
    for window in windows:
        roll = past.rolling(window)
        features[f"mean_{window}"] = roll.mean()
        features[f"std_{window}"] = roll.std(ddof=0)
    return pd.DataFrame(features, index=values.index)


def detect(
    values: pd.Series, method: AnomalyMethod, threshold: float | None = None,
    window: int = 24, period: int = 24, contamination: float = .03,
    lags: list[int] | None = None, windows: list[int] | None = None,
) -> tuple[dict, pd.DataFrame]:
    expected = pd.Series(np.nan, index=values.index)
    score = expected.copy()
    effective = threshold
    if method == "zscore":
        expected[:] = values.mean()
        std = values.std(ddof=0)
        score = (values - expected).abs().div(std) if std > 0 else values * 0
        effective = 3.0 if threshold is None else threshold
    elif method == "iqr":
        q1, median, q3 = values.quantile([.25, .5, .75])
        expected[:] = median
        outside = pd.concat([q1 - values, values - q3], axis=1).max(axis=1).clip(lower=0)
        spread = q3 - q1
        if spread == 0:
            # Positive deviations from a zero-width reference are flagged at any finite cutoff.
            score = outside.where(outside.eq(0), np.finfo(float).max)
        else:
            score = outside / spread
        effective = 1.5 if threshold is None else threshold
    elif method == "rolling_zscore":
        if window >= len(values):
            raise ValueError("Rolling Z-score needs more observations than the window.")
        past = values.shift().rolling(window)
        expected = past.mean()
        std = past.std(ddof=0)
        difference = (values - expected).abs()
        score = difference.div(std.where(std.ne(0)))
        score = score.mask(std.eq(0), np.where(difference.gt(0), np.finfo(float).max, 0))
        effective = 3.0 if threshold is None else threshold
    elif method == "stl":
        _, tables = decompose(values, period, robust=True)
        residual = pd.Series(tables["series"]["residual"].to_numpy(), index=values.index)
        expected = values - residual
        centered = (residual - residual.median()).abs()
        mad = centered.median() * 1.4826
        std = residual.std(ddof=0)
        scale = mad if mad > 0 else std
        score = centered / scale if scale > 0 else centered * 0
        effective = 3.5 if threshold is None else threshold
    else:
        features = temporal_features(values, lags or [1, 2], windows or [window]).assign(observed=values).dropna()
        if len(features) < 16:
            raise ValueError("Isolation Forest requires at least 16 complete rows after temporal warmup.")
        model = IsolationForest(contamination=contamination, n_estimators=100, random_state=42, n_jobs=1)
        model.fit(features.to_numpy())
        score.loc[features.index] = -model.score_samples(features.to_numpy())
        effective = float(-model.offset_) if threshold is None else threshold
    flagged = score.gt(effective)
    output = time_frame(values).assign(
        expected=expected.to_numpy(), score=score.to_numpy(), threshold=float(effective), method=method,
        is_anomaly=flagged.to_numpy(),
    )
    output["observation_id"] = pd.Series(pd.NA, index=output.index, dtype="string")
    output.loc[output.is_anomaly, "observation_id"] = [f"A{row + 1}" for row in output.index[output.is_anomaly]]
    return {
        "method": method, "threshold": float(effective), "anomaly_count": int(flagged.sum()),
        "scored_observations": int(score.notna().sum()), "score_type": "Method-specific uncalibrated score",
    }, output
