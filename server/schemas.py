"""Shared validation and serialization for analytical requests."""
import json
from typing import Annotated, Literal

import pandas as pd
from pandas.tseries.frequencies import to_offset
from pydantic import BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")]
Names = Annotated[list[str], Field(min_length=1, max_length=24)]
GroupValue = str | int | float | bool | None
Aggregation = Literal["mean", "sum", "min", "max", "median", "std"]
Model = Literal["Naive", "SeasonalNaive", "AutoARIMA", "AutoETS", "AutoTheta", "LightGBM"]
AnomalyMethod = Literal["zscore", "iqr", "rolling_zscore", "stl", "isolation_forest"]
Classification = Literal["measurement_error", "genuine_event", "unknown"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Selection(Options):
    start: str | None = None
    end: str | None = None
    group: dict[str, GroupValue] = Field(default_factory=dict, max_length=8)


class ValueFilter(Options):
    column: str
    operator: Literal["eq", "ne", "gt", "ge", "lt", "le", "in"]
    value: GroupValue | list[GroupValue]


class Decision(Options):
    observation_id: str
    classification: Classification


def timestamp(value: str) -> pd.Timestamp:
    try:
        result = pd.Timestamp(value)
        if pd.isna(result):
            raise ValueError
        return result.tz_convert("UTC").tz_localize(None) if result.tz else result
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Invalid timestamp {value!r}. Use an ISO 8601 date or datetime.") from exc


def bounds(selection: Selection | None) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    start = timestamp(selection.start) if selection and selection.start else None
    end = timestamp(selection.end) if selection and selection.end else None
    if start is not None and end is not None and start > end:
        raise ValueError("Start must be at or before end.")
    return start, end


def frequency(value: str) -> str:
    try:
        offset = to_offset(value)
        if offset is None or offset.n < 1:
            raise ValueError
        return offset.freqstr
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Invalid positive sampling frequency {value!r}. Examples: 15min, h, D, MS.") from exc


def records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", date_format="iso", date_unit="ns", double_precision=12))
