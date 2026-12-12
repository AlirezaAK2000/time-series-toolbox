import numpy as np
import pandas as pd
import pytest

from conftest import register
from server.analytics import evaluation, forecasting


@pytest.mark.parametrize("model", forecasting.MODELS)
def test_forecast_outputs_for_all_models(toolbox, periodic, model):
    result = toolbox.forecast_series("fixture", "signal", model, horizon=8, period=24, level=90)
    metadata = toolbox.get_result(result["result_id"], "forecast")
    data = metadata["rows"]
    assert len(data) == 8
    start = periodic.time.iloc[-1] + pd.Timedelta(hours=1)
    assert pd.Timestamp(data[0]["timestamp"]) == start
    assert pd.Timestamp(data[-1]["timestamp"]) == start + pd.Timedelta(hours=7)
    assert all(np.isfinite(row["prediction"]) for row in data)
    if model == "LightGBM":
        assert "lower" not in data[0]
    else:
        assert data[0]["lower"] <= data[0]["upper"]
        assert data[0]["level"] == 90


def test_backtest_equal_windows_forecast_leakage_and_metrics(toolbox, periodic):
    values = periodic.set_index("time").signal.copy()
    _, tables = evaluation.backtest(values, "h", ["LightGBM"], 6, 24, 3, level=90)
    predictions = tables["predictions"]
    assert predictions.groupby("model").size().to_dict() == {"Naive": 18, "SeasonalNaive": 18, "LightGBM": 18}
    assert (predictions.timestamp > predictions.origin).all()
    for _, fold in predictions.groupby("fold"):
        assert fold.groupby("model").timestamp.apply(tuple).nunique() == 1
    changed = values.copy()
    changed.iloc[-6:] += 1000
    _, changed_tables = evaluation.backtest(changed, "h", ["LightGBM"], 6, 24, 3, level=90)
    pd.testing.assert_series_equal(predictions.prediction, changed_tables["predictions"].prediction)
    naive = tables["metrics"].set_index("model").loc["Naive"]
    assert naive["mae"] == pytest.approx(predictions.loc[predictions.model == "Naive", "residual"].abs().mean())
    assert 0 <= naive["coverage"] <= 1
    transformed = toolbox.transform_series("fixture", "standardize", ["signal"])
    with pytest.raises(ValueError, match="future-dependent"):
        toolbox.backtest_models("fixture", "signal", ["Naive"], version_id=transformed["version_id"])
    holdout = toolbox.backtest_models("fixture", "signal", ["Naive"], period=24, folds=1)
    assert holdout["summary"]["strategy"] == "holdout"


def test_lightgbm_known_future_covariates(toolbox, periodic):
    times = pd.date_range(periodic.time.iloc[-1] + pd.Timedelta(hours=1), periods=5, freq="h")
    register(toolbox, pd.DataFrame({"time": times, "other": np.linspace(1., 2., len(times))}), "future")
    result = toolbox.forecast_series("fixture", "signal", "LightGBM", horizon=5, period=24,
                                     exogenous=["other"], future_dataset_id="future")
    assert result["summary"]["exogenous"] == ["other"]
    with pytest.raises(ValueError, match="align exactly"):
        toolbox.forecast_series("fixture", "signal", "LightGBM", horizon=6, period=24,
                                exogenous=["other"], future_dataset_id="future")
    with pytest.raises(ValueError, match="genuinely known"):
        toolbox.backtest_models("fixture", "signal", ["LightGBM"], period=24, exogenous=["other"])
