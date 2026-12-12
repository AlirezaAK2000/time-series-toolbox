"""Fixed-endpoint Open-Meteo geocoding and historical ERA5 imports."""
import json
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd
from pydantic import Field, field_validator, model_validator

from server.schemas import Options

ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
ATTRIBUTION = "Open-Meteo (CC BY 4.0), based on ECMWF/Copernicus ERA5 reanalysis"
ARCHIVE_START = date(1940, 1, 1)
ARCHIVE_DELAY_DAYS = 5
MAX_LOCATIONS = 5
MAX_VARIABLES = 8
RANGE_LIMITS = {"hourly": 366, "daily": 3660}
RESPONSE_LIMIT = 12 * 1024 * 1024

VARIABLES = {
    "daily": {
        "temperature_2m_mean": "Mean temperature", "temperature_2m_max": "Maximum temperature",
        "temperature_2m_min": "Minimum temperature", "precipitation_sum": "Total precipitation",
        "wind_speed_10m_max": "Maximum wind speed", "wind_gusts_10m_max": "Maximum wind gust",
        "precipitation_hours": "Precipitation hours", "shortwave_radiation_sum": "Solar radiation",
    },
    "hourly": {
        "temperature_2m": "Temperature", "relative_humidity_2m": "Relative humidity",
        "dew_point_2m": "Dew point", "precipitation": "Precipitation",
        "wind_speed_10m": "Wind speed", "wind_gusts_10m": "Wind gust",
        "pressure_msl": "Sea-level pressure", "cloud_cover": "Cloud cover",
        "shortwave_radiation": "Solar radiation",
    },
}


class WeatherLocation(Options):
    label: Annotated[str, Field(min_length=1, max_length=140)]
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]

    @field_validator("label", mode="before")
    @classmethod
    def trim_label(cls, value):
        return value.strip() if isinstance(value, str) else value


class WeatherQuery(Options):
    locations: Annotated[list[WeatherLocation], Field(min_length=1, max_length=MAX_LOCATIONS)]
    start_date: date
    end_date: date
    frequency: Literal["hourly", "daily"] = "daily"
    variables: Annotated[list[str], Field(min_length=1, max_length=MAX_VARIABLES)]
    timezone: Literal["local", "UTC"] = "local"
    temperature_unit: Literal["celsius", "fahrenheit"] = "celsius"
    wind_speed_unit: Literal["kmh", "ms", "mph"] = "kmh"
    precipitation_unit: Literal["mm", "inch"] = "mm"

    @model_validator(mode="after")
    def check_request(self):
        if len({item.label.casefold() for item in self.locations}) != len(self.locations):
            raise ValueError("Give each location a distinct label.")
        if len(set(self.variables)) != len(self.variables) or any(
            name not in VARIABLES[self.frequency] for name in self.variables
        ):
            raise ValueError(f"Choose distinct {self.frequency} variables from {', '.join(VARIABLES[self.frequency])}.")
        days = (self.end_date - self.start_date).days + 1
        limit = RANGE_LIMITS[self.frequency]
        if not 1 <= days <= limit:
            raise ValueError(f"Choose an ordered date range of 1–{limit:,} days for {self.frequency} data.")
        if self.start_date < ARCHIVE_START:
            raise ValueError("The ERA5 archive starts on 1940-01-01.")
        latest = latest_archive_date()
        if self.end_date > latest:
            raise ValueError(f"ERA5 arrives with a delay. Use an end date on or before {latest}.")
        return self


def latest_archive_date() -> date:
    return datetime.now(UTC).date() - timedelta(days=ARCHIVE_DELAY_DAYS)


def get_json(endpoint: str, params: dict) -> dict:
    try:
        with urlopen(f"{endpoint}?{urlencode(params)}", timeout=20) as response:
            payload = response.read(RESPONSE_LIMIT + 1)
        if len(payload) > RESPONSE_LIMIT:
            raise ValueError("Open-Meteo returned too much data. Choose a shorter period or fewer variables.")
        result = json.loads(payload)
    except HTTPError as exc:
        if exc.code == 429:
            raise ValueError("Open-Meteo rate-limited the request. Wait and try again.") from exc
        try:
            reason = str(json.loads(exc.read(4096)).get("reason") or "")[:300]
        except (ValueError, AttributeError, OSError):
            reason = ""
        raise ValueError(f"Open-Meteo returned HTTP {exc.code}." + (f" {reason}" if reason else "")) from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise ValueError("Could not reach Open-Meteo. Check the server's internet connection and try again.") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Open-Meteo returned unreadable data.") from exc
    if not isinstance(result, dict):
        raise ValueError("Open-Meteo returned an unexpected response.")
    if result.get("error"):
        raise ValueError(f"Open-Meteo rejected the request. {str(result.get('reason') or '')[:300]}")
    return result


def search_locations(name: str, country_code: str | None) -> list[dict]:
    name = name.strip()
    if len(name) < 2:
        raise ValueError("Enter at least two characters to search for a place.")
    params = {"name": name, "count": 8, "language": "en"}
    if country_code:
        params["countryCode"] = country_code.upper()
    matches = get_json(GEOCODING, params).get("results") or []
    return [
        {"id": item["id"], "name": item["name"], "admin1": item.get("admin1"), "country": item.get("country"),
         "latitude": item["latitude"], "longitude": item["longitude"], "timezone": item.get("timezone")}
        for item in matches
    ]


def fetch_weather(query: WeatherQuery) -> tuple[pd.DataFrame, dict[str, str], dict]:
    frames = []
    units = None
    stations = []
    zone = "auto" if query.timezone == "local" else "GMT"
    dates = pd.date_range(query.start_date, query.end_date, freq="D")
    for location in query.locations:
        result = get_json(ARCHIVE, {
            "latitude": location.latitude, "longitude": location.longitude, "models": "era5",
            "start_date": query.start_date.isoformat(), "end_date": query.end_date.isoformat(),
            "timezone": zone, query.frequency: ",".join(query.variables),
            "timeformat": "unixtime" if query.frequency == "hourly" else "iso8601",
            "temperature_unit": query.temperature_unit, "wind_speed_unit": query.wind_speed_unit,
            "precipitation_unit": query.precipitation_unit,
        })
        try:
            series = result[query.frequency]
            time = (pd.to_datetime(series["time"], unit="s", utc=True).tz_localize(None)
                    if query.frequency == "hourly" else pd.to_datetime(series["time"], format="%Y-%m-%d"))
            current_units = {name: result[f"{query.frequency}_units"][name] for name in query.variables}
            values = pd.DataFrame({name: pd.to_numeric(series[name]) for name in query.variables}, index=time)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Open-Meteo returned invalid data for {location.label}.") from exc
        if query.frequency == "daily":
            complete = time.equals(dates)
        else:
            # The archive uses one offset per response. Keep a continuous UTC axis for analysis.
            if zone == "auto" and not isinstance(result.get("utc_offset_seconds"), int):
                raise ValueError(f"Open-Meteo did not return a local offset for {location.label}.")
            offset = result.get("utc_offset_seconds", 0) if zone == "auto" else 0
            start = pd.Timestamp(query.start_date) - pd.Timedelta(seconds=offset)
            complete = time.equals(pd.date_range(start, periods=len(dates) * 24, freq="h"))
        if not complete or not values.notna().any().any():
            raise ValueError(f"Open-Meteo returned incomplete timestamps or no measurements for {location.label}. "
                             "Try older dates or a different location.")
        if units is not None and current_units != units:
            raise ValueError("Open-Meteo returned inconsistent measurement units across locations.")
        units = current_units
        frames.append(values.rename_axis("timestamp").reset_index().assign(location=location.label))
        stations.append({"label": location.label, "grid_latitude": result.get("latitude"),
                         "grid_longitude": result.get("longitude"), "timezone": result.get("timezone"),
                         "utc_offset_seconds": result.get("utc_offset_seconds")})
    source = {
        "provider": "Open-Meteo", "url": ARCHIVE, "model": "ERA5", "query": query.model_dump(mode="json"),
        "attribution": ATTRIBUTION, "locations": stations,
        "clock": "UTC" if query.frequency == "hourly" or query.timezone == "UTC" else "Local calendar dates by location",
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    return pd.concat(frames, ignore_index=True), units or {}, source
