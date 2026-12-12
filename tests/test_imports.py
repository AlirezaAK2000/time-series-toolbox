import base64
from io import BytesIO

import pandas as pd
import pytest
from openpyxl import Workbook
from pydantic import ValidationError

from server import open_meteo
from server.dataset_import import DatasetImports, FileMapping


def stage(service, name, payload):
    token = service.start_file_upload(name, len(payload))["draft_id"]
    split = min(len(payload), 15)
    for start, end in [(0, split), (split, len(payload))]:
        if end > start:
            data = base64.b64encode(payload[start:end]).decode()
            assert service.append_file_upload(token, start, data)["received"] == end
    return token


def test_csv_upload_keeps_groups_and_is_available_to_analytics(toolbox):
    service = DatasetImports(toolbox.registry)
    source = b"at;load;sensor\n2025-01-01T04:30:00+04:30;7;001\n2025-01-01T05:30:00+04:30;;001\n"
    token = stage(service, "observations.csv", source)
    preview = service.preview_file_upload(token, csv_separator=";")
    assert preview["timestamp_candidates"] == ["at"]
    assert preview["rows"] == 2
    mapping = FileMapping(timestamp_column="at", numerical=["load"], groups=["sensor"], units={"load": "kW"},
                          csv_separator=";", sampling_frequency="h")
    result = service.import_uploaded_file(token, "file_fixture", mapping)
    assert service.import_uploaded_file(token, "file_fixture", mapping) == result
    assert result["rows"] == 2
    rows = toolbox.get_data("file_fixture", variables=["load", "sensor"])["rows"]
    assert rows[0]["at"].startswith("2025-01-01T00:00:00")
    assert rows[0]["sensor"] == "001"
    assert rows[1]["load"] is None
    assert toolbox.explore_series("file_fixture")["summary"]["series_count"] == 1


def test_partial_or_mismatched_upload_and_schema_errors(toolbox):
    service = DatasetImports(toolbox.registry)
    with pytest.raises(ValueError, match="CSV, XLSX, or Parquet"):
        service.start_file_upload("../outside.csv", 12)
    draft = service.start_file_upload("data.csv", 4)["draft_id"]
    first = base64.b64encode(b"ab").decode()
    assert service.append_file_upload(draft, 0, first)["received"] == 2
    assert service.append_file_upload(draft, 0, first)["received"] == 2
    with pytest.raises(ValueError, match="different chunk"):
        service.append_file_upload(draft, 0, "Y2Q=")
    with pytest.raises(ValueError, match="exceeds"):
        service.append_file_upload(draft, 2, "YWJjZA==")
    with pytest.raises(ValueError, match="incomplete"):
        service.preview_file_upload(draft)
    assert service.discard_import(draft)["discarded"]
    with pytest.raises(ValueError, match="expired or was closed"):
        service.preview_file_upload(draft)
    invalid = stage(service, "invalid.csv", b"time,value\nnot-a-date,7\n")
    with pytest.raises(ValueError, match="invalid or missing timestamps"):
        service.import_uploaded_file(invalid, "bad", FileMapping(timestamp_column="time", numerical=["value"]))
    assert not list(toolbox.registry.base.joinpath("imports").iterdir())


def test_xlsx_with_cover_sheet_and_typed_dates(toolbox):
    service = DatasetImports(toolbox.registry)
    from datetime import datetime
    book = Workbook()
    book.active.title = "README"
    book.active.append(["Instructions"])
    sheet = book.create_sheet("Readings")
    sheet.append(["When", "Load"])
    sheet.append([datetime(2025, 1, 1, 2), 1.5])
    sheet.append([datetime(2025, 1, 1, 3), 2.5])
    buffer = BytesIO()
    book.save(buffer)
    token = stage(service, "readings.xlsx", buffer.getvalue())
    cover = service.preview_file_upload(token)
    assert cover["sheets"] == ["README", "Readings"] and cover["error"]
    preview = service.preview_file_upload(token, sheet="Readings")
    assert preview["timestamp_candidates"] == ["When"]
    assert service.import_uploaded_file(token, "xlsx", FileMapping(
        timestamp_column="When", numerical=["Load"], sheet="Readings"))["rows"] == 2


def test_parquet_upload_preview_and_import(toolbox):
    service = DatasetImports(toolbox.registry)
    frame = pd.DataFrame({"timestamp": pd.date_range("2025-01-01", periods=3), "level": [10, 12, 14]})
    token = stage(service, "levels.parquet", frame.to_parquet(index=False))
    preview = service.preview_file_upload(token)
    assert preview["timestamp_candidates"] == ["timestamp"] and preview["numeric_candidates"] == ["level"]
    result = service.import_uploaded_file(token, "pq", FileMapping(timestamp_column="timestamp", numerical=["level"]))
    assert result["rows"] == 3


def weather_query(**kwargs):
    return open_meteo.WeatherQuery.model_validate({
        "locations": [{"label": "Tehran", "latitude": 35.69, "longitude": 51.42},
                      {"label": "Tabriz", "latitude": 38.08, "longitude": 46.29}],
        "start_date": "2025-07-01", "end_date": "2025-07-02",
        "variables": ["temperature_2m_max"], **kwargs,
    })


def mock_open_meteo(endpoint, params):
    if endpoint == open_meteo.GEOCODING:
        assert params["countryCode"] == "IR"
        return {"results": [{"id": 112931, "name": "Tehran", "latitude": 35.69, "longitude": 51.42,
                             "country": "Iran", "timezone": "Asia/Tehran"}]}
    assert endpoint == open_meteo.ARCHIVE and params["models"] == "era5"
    output = {"latitude": params["latitude"], "longitude": params["longitude"],
              "utc_offset_seconds": 12600, "timezone": "Asia/Tehran"}
    if "daily" in params:
        return {**output, "daily_units": {"temperature_2m_max": "°F"},
                "daily": {"time": ["2025-07-01", "2025-07-02"], "temperature_2m_max": [91.0, 93.0]}}
    start = pd.Timestamp(params["start_date"], tz="UTC") - pd.Timedelta(seconds=12600)
    axis = [int(value.timestamp()) for value in pd.date_range(start, periods=48, freq="h")]
    return {**output, "hourly_units": {"temperature_2m": "°C"},
            "hourly": {"time": axis, "temperature_2m": list(range(48))}}


def test_weather_preview_registers_exact_snapshot_and_provenance(toolbox, monkeypatch):
    monkeypatch.setattr(open_meteo, "get_json", mock_open_meteo)
    service = DatasetImports(toolbox.registry)
    location = service.search_weather_locations("Tehran", "ir")["locations"][0]
    assert location["timezone"] == "Asia/Tehran"
    preview = service.preview_open_meteo(weather_query(temperature_unit="fahrenheit"))
    assert preview["rows"] == 4
    assert {row["location"] for row in preview["preview"]} == {"Tehran", "Tabriz"}
    def no_fetch(*args):
        raise AssertionError("Confirmation should reuse the previewed snapshot")
    monkeypatch.setattr(open_meteo, "get_json", no_fetch)
    saved = service.import_weather_preview(preview["draft_id"], "weather")
    assert saved["groups"] == ["location"] and saved["units"] == {"temperature_2m_max": "°F"}
    assert toolbox.inspect_dataset("weather")["source"]["model"] == "ERA5"
    assert toolbox.explore_series("weather")["summary"]["series_count"] == 2


def test_weather_local_hourly_is_regular_utc(toolbox, monkeypatch):
    monkeypatch.setattr(open_meteo, "get_json", mock_open_meteo)
    service = DatasetImports(toolbox.registry)
    result = service.import_open_meteo("hourly", weather_query(frequency="hourly", variables=["temperature_2m"]))
    assert result["rows"] == 96
    assert result["source"]["clock"] == "UTC"
    data = toolbox.get_data("hourly", variables=["temperature_2m"])
    assert data["rows"][0]["timestamp"].startswith("2025-06-30T20:30:00")


def test_weather_rejects_bad_requests_and_incomplete_api_results(monkeypatch):
    with pytest.raises(ValidationError, match="ERA5 archive starts"):
        weather_query(start_date="1939-12-31", end_date="1940-01-02")
    with pytest.raises(ValidationError, match="distinct hourly"):
        weather_query(frequency="hourly")
    with pytest.raises(ValidationError, match="366 days"):
        weather_query(frequency="hourly", variables=["temperature_2m"], start_date="2020-01-01")
    with pytest.raises(ValidationError, match="ERA5 arrives with a delay"):
        weather_query(start_date="2099-01-01", end_date="2099-01-02")
    def incomplete(endpoint, params):
        response = mock_open_meteo(endpoint, params)
        response["daily"]["time"] = ["2025-07-02", "2025-07-03"]
        return response
    monkeypatch.setattr(open_meteo, "get_json", incomplete)
    with pytest.raises(ValueError, match="incomplete timestamps"):
        open_meteo.fetch_weather(weather_query())
