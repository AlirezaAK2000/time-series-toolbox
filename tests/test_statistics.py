import numpy as np
import pandas as pd
import pytest

from conftest import register
from server.analytics.anomalies import detect
from server.analytics.statistics import lagged, trend
from server.registry import Registry
from server.tools import Toolbox


def test_statistics_routes_and_known_season(toolbox, periodic):
    s = toolbox.get_statistics("fixture", ["signal", "other"])
    mean = s["summary"]["statistics_preview"][0]["mean"]
    assert mean == pytest.approx(periodic.signal.mean())
    assert s["summary"]["statistics_preview"][0]["variance"] == pytest.approx(periodic.signal.var())
    season = toolbox.detect_seasonality("fixture", "signal", max_period=48)
    assert season["summary"]["dominant_period_observations"] == pytest.approx(24)
    assert season["summary"]["autocorrelation_peaks"][0]["lag"] == 24
    stl = toolbox.decompose_series("fixture", "signal", 24)
    assert stl["summary"]["residual_std"] < .01
    ac = toolbox.analyze_autocorrelation("fixture", "signal", 12)
    assert ac["tables"]["lags"] == 13
    stationary = toolbox.test_stationarity("fixture", "signal")
    assert {row["test"] for row in stationary["summary"]["tests"]} == {"ADF", "KPSS"}
    correlation = toolbox.analyze_correlation("fixture", ["signal", "other"], "spearman")
    assert correlation["summary"]["strongest_pairs"][0]["pairs"] == 240
    heatmap = toolbox.temporal_heatmap("fixture", "signal")
    assert heatmap["tables"]["heatmap"] == 168
    with pytest.raises(ValueError, match="two complete"):
        toolbox.decompose_series("fixture", "signal", 150)


def test_linear_trend_exact_and_lag_sign():
    time = pd.date_range("2025", freq="D", periods=80)
    y = pd.Series(2 + 3 * np.arange(len(time)), index=time)
    stats, _ = trend(y)
    assert stats["slope_per_day"] == pytest.approx(3)
    x = pd.Series(np.random.default_rng(42).normal(size=len(time)), index=time)
    summary, _ = lagged(x, x.shift(4), 8)
    assert summary["strongest"] == [{"lag": 4, "correlation": 1.0, "pairs": 76}]


@pytest.mark.parametrize("method", ["zscore", "iqr", "rolling_zscore", "stl", "isolation_forest"])
def test_synthetic_anomalies(method):
    index = np.arange(192)
    values = pd.Series(10 + np.sin(2 * np.pi * index / 12) + .001 * index,
                       index=pd.date_range("2025", periods=len(index), freq="h"))
    values.iloc[116] += 18
    summary, scores = detect(values, method, period=12, window=12)
    assert scores.iloc[116].is_anomaly
    assert summary["anomaly_count"] >= 1
    assert "uncalibrated" in summary["score_type"]


def test_pelt_change(toolbox):
    frame = pd.DataFrame({"time": pd.date_range("2025", periods=100), "x": [0.] * 50 + [7.] * 50})
    register(toolbox, frame)
    result = toolbox.detect_changepoints("fixture", "x", 20, min_segment=8)
    data = toolbox.get_result(result["result_id"], "changes")["rows"]
    assert len(data) == 1 and data[0]["position"] == 50


def test_feedback_exact_version_and_classifications(toolbox):
    frame = pd.DataFrame({"time": pd.date_range("2025", periods=100), "x": np.zeros(100), "location": "A"})
    frame.loc[[40, 65], "x"] = [70, 90]
    register(toolbox, frame, groups=["location"])
    summary = toolbox.detect_anomalies("fixture", "x", "zscore")
    info = toolbox.app_payload(summary["result_id"])
    flags = info["tables"]["anomalies"]["rows"]
    first, second = [row["observation_id"] for row in flags]
    circle = toolbox.app_anomaly_context(summary["result_id"], first)
    assert any(r["observation_id"] == first for r in circle["rows"])
    from server.schemas import Decision
    with pytest.raises(ValueError, match="distinct"):
        toolbox.submit_feedback(summary["result_id"], "anomaly_classification", decisions=[
            Decision(observation_id="outside", classification="unknown"),
        ])
    response = toolbox.submit_feedback(summary["result_id"], "anomaly_classification", decisions=[
        Decision(observation_id=first, classification="measurement_error"),
        Decision(observation_id=second, classification="genuine_event"),
    ])
    reopened = Toolbox(Registry(toolbox.registry.base))
    assert reopened.get_feedback(feedback_id=response["feedback_id"])["feedback"][0]["version_id"] == info["version_id"]
    edited = reopened.handle_outliers("fixture", "x", "mask", feedback_id=response["feedback_id"])
    points = reopened.get_data("fixture", edited["version_id"], offset=40, limit=26)["rows"]
    assert points[0]["x"] is None
    assert points[-1]["x"] == 90
    with pytest.raises(ValueError, match="exact"):
        reopened.handle_outliers("fixture", "x", "mask", feedback_id=response["feedback_id"], version_id=edited["version_id"])
