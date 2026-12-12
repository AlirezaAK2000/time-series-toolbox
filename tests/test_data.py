import numpy as np
import pandas as pd
import pytest

from conftest import register
from server.analytics.exploration import downsample
from server.registry import Registry
from server.schemas import Selection, ValueFilter
from server.tools import Toolbox


def test_csv_parsing_quality_and_file_boundary(toolbox, tmp_path):
    source = toolbox.registry.base / "imports" / "values.csv"
    source.write_text("at;group;load\n20240101 0000;A;1\n20240101 0000;A;?\n"
                      "20240101 0020;A;3\n20240101 0000;B;9\n", encoding="utf-8")
    v = toolbox.register_dataset("power", str(source), "at", ["load"], groups=["group"],
                                 units={"load": "kW"}, sampling_frequency="10min", csv_separator=";",
                                 timestamp_format="%Y%m%d %H%M")
    result = toolbox.check_data_quality("power")
    preview = toolbox.get_result(result["result_id"], "quality")["rows"]
    assert preview[0]["duplicate_extra_rows"] == 1
    assert preview[0]["missing_timestamps"] == 1
    assert preview[0]["irregular_intervals"] == 1
    assert preview[0]["missing:load"] == 1
    assert preview[1]["duplicate_extra_rows"] == 0
    gaps = toolbox.get_result(result["result_id"], "missing_ranges")["rows"]
    assert gaps == [{"first_missing": "2024-01-01T00:10:00.000000000",
                     "last_missing": "2024-01-01T00:10:00.000000000", "count": 1, "group:group": "A"}]
    duplicates = toolbox.get_result(result["result_id"], "duplicate_timestamps")["rows"]
    assert duplicates[0]["rows_at_timestamp"] == 2
    assert v["units"] == {"load": "kW"}
    outside = tmp_path / "outside.csv"
    outside.write_bytes(source.read_bytes())
    with pytest.raises(ValueError, match="inside"):
        toolbox.register_dataset("outside", str(outside), "at")
    link = source.with_name("link.csv")
    try:
        link.symlink_to(outside)
    except OSError:
        return
    with pytest.raises(ValueError, match="inside"):
        toolbox.register_dataset("symlink", str(link), "at")


def test_energy_integration_coverage_grouping_and_versions(toolbox):
    times = pd.date_range("2025", periods=120, freq="min")
    a = pd.DataFrame({"time": times, "station": "A", "power": 2.0})
    b = pd.DataFrame({"time": times.delete(61), "station": "B", "power": 5.0})
    original = register(toolbox, pd.concat([a, b]), groups=["station"],
                        units={"power": "kW"}, sampling_frequency="min")
    with pytest.raises(ValueError, match="Summing power"):
        toolbox.resample("fixture", "h", "sum")
    hourly = toolbox.resample("fixture", "h", "sum", ["power"], power_to_energy={"power": "energy"})
    assert hourly["metadata"]["units"] == {"energy": "kWh"}
    rows = toolbox.get_data("fixture", hourly["version_id"], variables=["energy"])["rows"]
    assert [(row["station"], row["energy"]) for row in rows] == [("A", 2), ("A", 2), ("B", 5), ("B", None)]
    partial = toolbox.resample("fixture", "h", "sum", ["power"], power_to_energy={"power": "energy"}, min_coverage=.95)
    assert toolbox.get_data("fixture", partial["version_id"],
                            Selection(group={"station": "B"}))["rows"][-1]["energy"] == pytest.approx(59 * 5 / 60)
    persisted = Toolbox(Registry(toolbox.registry.base))
    assert persisted.inspect_dataset("fixture")["rows"] == 239
    assert persisted.inspect_dataset("fixture", hourly["version_id"])["rows"] == 4
    assert persisted.inspect_dataset("fixture")["version_id"] == original["version_id"]
    assert persisted.registry.history("fixture")[1]["parent_version"] == original["version_id"]


def test_resample_operations_and_calendar(toolbox):
    frame = pd.DataFrame({"time": pd.date_range("2025", periods=4, freq="30min"), "x": [1., 3., 6., 10.]})
    register(toolbox, frame)
    for method, expected in {
        "mean": 2, "sum": 4, "min": 1, "max": 3, "median": 2, "std": np.sqrt(2),
    }.items():
        version = toolbox.resample("fixture", "h", method)
        assert toolbox.get_data("fixture", version["version_id"])["rows"][0]["x"] == pytest.approx(expected)
    calendar = toolbox.aggregate_by_time("fixture", "hour", "max")
    assert calendar["metadata"]["time_kind"] == "calendar"
    assert toolbox.get_data("fixture", calendar["version_id"])["rows"] == [{"hour": 0, "x": 3}, {"hour": 1, "x": 10}]


def test_filter_and_groupwise_transforms(toolbox):
    dates = pd.date_range("2025", periods=5, freq="h")
    frame = pd.DataFrame({
        "time": dates.append(dates), "g": ["A"] * 5 + ["B"] * 5,
        "x": [1., np.nan, 3., 5., 7., np.nan, 101., 102., 103., 104.],
    })
    register(toolbox, frame, groups=["g"], sampling_frequency="h")
    version = toolbox.handle_missing_values("fixture", "ffill", limit=1)
    assert [r["x"] for r in toolbox.get_data("fixture", version["version_id"])["rows"]][:6] == [1, 1, 3, 5, 7, None]
    interpolated = toolbox.handle_missing_values("fixture", "interpolate")
    assert toolbox.get_data("fixture", interpolated["version_id"])["rows"][1]["x"] == 2
    filtered = toolbox.filter_data("fixture", Selection(group={"g": "B"}),
                                  [ValueFilter(column="x", operator="gt", value=102)])
    assert [r["x"] for r in toolbox.get_data("fixture", filtered["version_id"])["rows"]] == [103, 104]
    differenced = toolbox.transform_series("fixture", "difference", version_id=version["version_id"])
    assert toolbox.get_data("fixture", differenced["version_id"])["rows"][0]["x"] is None
    clipped = toolbox.handle_outliers("fixture", "x", "clip", upper=101)
    assert toolbox.get_data("fixture", clipped["version_id"])["rows"][-1]["x"] == 101
    smooth = toolbox.smooth_series("fixture", "moving_average", window=2)
    assert toolbox.get_data("fixture", smooth["version_id"])["rows"][7]["x"] == 101.5


def test_validation_and_downsampling(toolbox):
    register(toolbox, pd.DataFrame({"time": ["2025-01-01", "2025-01-02", "2025-01-04"], "x": [1, 2, 1]}),
             sampling_frequency="D")
    with pytest.raises(ValueError, match="irregular"):
        toolbox.forecast_series("fixture", "x")
    with pytest.raises(ValueError, match="at or before"):
        toolbox.get_data("fixture", selection=Selection(start="2025-01-03", end="2025-01-01"))
    with pytest.raises(ValueError, match="Unknown"):
        toolbox.get_data("fixture", version_id="missing")
    with pytest.raises(ValueError, match="Invalid positive"):
        toolbox.resample("fixture", "-1D")
    frame = pd.DataFrame({"y": [0.0] * 1000})
    frame.loc[571, "y"] = 100
    frame.loc[610, "y"] = -100
    frame.loc[625, "y"] = np.nan
    limited = downsample(frame, 50, ["y"])
    assert len(limited) <= 50
    assert {0, 571, 610, 625, 999}.issubset(limited.index)
