"""Equal-window holdout and expanding-window validation."""
import numpy as np
import pandas as pd

from server.analytics.forecasting import forecast
from server.schemas import Model, records


def metrics(data: pd.DataFrame) -> dict:
    diff = data["actual"] - data["prediction"]
    denominator = data["actual"].abs() + data["prediction"].abs()
    smape = 200 * diff.abs().div(denominator.where(denominator.ne(0))).mask(denominator.eq(0), 0)
    scaled = diff.abs() / data["mase_scale"]
    covered = data["lower"].notna() & data["upper"].notna() if "lower" in data else None
    count = int(covered.sum()) if covered is not None else 0
    return {
        "mae": float(diff.abs().mean()), "rmse": float(np.sqrt(np.square(diff).mean())),
        "smape_percent": float(smape.mean()), "mase": float(scaled.mean()) if scaled.notna().any() else None,
        "bias_actual_minus_predicted": float(diff.mean()),
        "residual_std": float(diff.std(ddof=0)),
        "coverage": float(data.loc[covered, "actual"].between(
            data.loc[covered, "lower"], data.loc[covered, "upper"]).mean()) if count else None,
        "interval_observations": count, "observations": len(data),
    }


def backtest(
    values: pd.Series, cadence: str, models: list[Model], horizon: int, period: int, folds: int,
    step: int | None = None, level: int | None = 95, lags: list[int] | None = None,
    windows: list[int] | None = None, known: pd.DataFrame | None = None,
) -> tuple[dict, dict[str, pd.DataFrame]]:
    models = list(dict.fromkeys(["Naive", "SeasonalNaive", *models]))
    if period < 2:
        raise ValueError("Backtests include SeasonalNaive and require period >= 2.")
    step = step or horizon
    last_origin = len(values) - horizon
    first_origin = last_origin - (folds - 1) * step
    if first_origin < max(2 * period, 12):
        raise ValueError("Insufficient training history for the requested backtest windows and period.")
    pieces = []
    notes = []
    for fold, origin in enumerate(range(first_origin, last_origin + 1, step), start=1):
        train, test = values.iloc[:origin], values.iloc[origin:origin + horizon]
        seasonal_errors = (train - train.shift(period)).dropna().abs()
        scale = seasonal_errors.mean()
        for model in models:
            uses_exog = known is not None and model == "LightGBM"
            try:
                info, prediction = forecast(
                    train, cadence, model, horizon, period, level, lags, windows,
                    known.iloc[:origin] if uses_exog else None,
                    known.iloc[origin:origin + horizon] if uses_exog else None,
                )
            except (ValueError, RuntimeError) as exc:
                raise ValueError(f"{model} failed on validation fold {fold}: {exc}") from exc
            notes.extend(f"{model}: {note}" for note in info["warnings"])
            if not pd.DatetimeIndex(prediction["timestamp"]).equals(test.index):
                raise ValueError("Forecast timestamps did not match the validation window.")
            pieces.append(prediction.assign(
                actual=test.to_numpy(), residual=test.to_numpy() - prediction["prediction"],
                fold=fold, lead=np.arange(1, horizon + 1), origin=train.index[-1],
                mase_scale=np.nan if scale == 0 else scale,
            ))
    predictions = pd.concat(pieces, ignore_index=True)
    by_model = pd.DataFrame([
        {"model": model, **metrics(part)} for model, part in predictions.groupby("model", sort=False)
    ]).sort_values(["mae", "model"])
    by_fold = pd.DataFrame([
        {"model": model, "fold": fold, **metrics(part)}
        for (model, fold), part in predictions.groupby(["model", "fold"], sort=False)
    ])
    return {
        "strategy": "holdout" if folds == 1 else "rolling_origin", "horizon": horizon, "folds": folds,
        "step": step, "period": period, "best_by_mae": str(by_model.iloc[0]["model"]),
        "metrics": records(by_model), "warnings": list(dict.fromkeys(notes))[:16],
        "known_future_exog": [] if known is None else list(known.columns),
    }, {"predictions": predictions, "metrics": by_model, "fold_metrics": by_fold}
