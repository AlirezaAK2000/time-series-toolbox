"""Group-aware transformations. Callers store their results as immutable versions."""
from typing import Literal

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset
from pandas.tseries.offsets import Tick

from server.analytics.exploration import groups, timestamp_index
from server.schemas import Aggregation, frequency


def combine(parts: list[pd.DataFrame]) -> pd.DataFrame:
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def aggregate_grouped(grouped, method: Aggregation):
    return grouped.sum(min_count=1) if method == "sum" else getattr(grouped, method)()


def check_sum_units(metadata: dict, variables: list[str]) -> None:
    power = {"w", "kw", "mw", "var", "kvar", "mvar", "va", "kva", "mva"}
    matches = [name for name in variables if metadata["units"].get(name, "").strip().lower() in power]
    if matches:
        raise ValueError(f"Summing power samples is invalid for {matches}. Use mean or integrate kW via power_to_energy.")


def resample_frame(
    frame: pd.DataFrame, metadata: dict, variables: list[str], target_frequency: str, method: Aggregation,
    power_to_energy: dict[str, str] | None = None, min_coverage: float = 1.0,
) -> tuple[pd.DataFrame, dict]:
    """Associate each kW sample with one known fixed source interval; missing coverage stays visible."""
    target = frequency(target_frequency)
    conversion = power_to_energy or {}
    source_step = None
    time_key = metadata["timestamp_column"]
    keys = metadata["groups"]
    units = {name: metadata["units"][name] for name in variables if name in metadata["units"]}
    if conversion:
        target_offset = to_offset(target)
        source_step = to_offset(metadata["frequency"]) if metadata["frequency"] else None
        if method != "sum" or not isinstance(source_step, Tick) or not isinstance(target_offset, Tick):
            raise ValueError("Power integration requires sum, declared fixed source cadence, and fixed target bins.")
        if target_offset.nanos % source_step.nanos:
            raise ValueError("The target interval must be a whole multiple of the source interval.")
        if (set(conversion) - set(variables) or not all(units.get(name, "").lower() == "kw" for name in conversion)
                or len(set(conversion.values())) != len(conversion)
                or any(not name.strip() for name in conversion.values())
                or set(conversion.values()) & {time_key, *keys, *variables}):
            raise ValueError("Map selected kW variables to distinct new energy column names.")
    if method == "sum":
        check_sum_units(metadata, [name for name in variables if name not in conversion])
    parts = []
    for group, part in groups(frame, keys):
        index = timestamp_index(part, metadata, unique=bool(conversion))
        if not len(index):
            continue
        if isinstance(to_offset(target), Tick):
            bins = (index[-1].value - index[0].value) // to_offset(target).nanos + 1
            if bins > 5_000_000:
                raise ValueError("Resample a shorter range or use wider bins (at most five million bins per group).")
        values = part.set_index(time_key)[variables].copy()
        if conversion and source_step:
            origin = index[0].normalize()
            if np.any((index.asi8 - origin.value) % source_step.nanos):
                raise ValueError("Power timestamps must align with the fixed source grid at the resampling origin.")
            hours = source_step.nanos / 3_600_000_000_000
            values[list(conversion)] *= hours
        windows = values.resample(target)
        result = aggregate_grouped(windows, method)
        if conversion and source_step:
            expected = to_offset(target).nanos // source_step.nanos
            counts = windows.count()
            for name in conversion:
                result[name] = result[name].where(counts[name] >= min_coverage * expected)
        parts.append(result.rename(columns=conversion).assign(**group).reset_index())
    units = {name: unit for name, unit in units.items() if name not in conversion}
    units.update({name: "kWh" for name in conversion.values()})
    return combine(parts), {
        **metadata, "units": units, "frequency": target, "categorical": keys,
        "numerical": [conversion.get(name, name) for name in variables],
    }


def calendar_frame(
    frame: pd.DataFrame, metadata: dict, variables: list[str],
    component: Literal["hour", "day_of_week", "day_of_month", "month", "quarter", "year"],
    method: Aggregation,
) -> tuple[pd.DataFrame, dict]:
    if method == "sum":
        check_sum_units(metadata, variables)
    keys = metadata["groups"]
    if component in {*keys, *variables}:
        raise ValueError("The calendar component name collides with an input column.")
    parts = []
    for group, part in groups(frame, keys):
        index = timestamp_index(part, metadata, unique=False)
        attribute = {"day_of_week": "dayofweek", "day_of_month": "day"}.get(component, component)
        values = part[variables].assign(**{component: getattr(index, attribute)})
        parts.append(aggregate_grouped(values.groupby(component), method).assign(**group).reset_index())
    return combine(parts), {
        **metadata, "time_kind": "calendar", "timestamp_column": component, "frequency": None,
        "numerical": variables, "categorical": keys,
        "units": {name: metadata["units"][name] for name in variables if name in metadata["units"]},
    }


def missing_frame(
    frame: pd.DataFrame, metadata: dict, variables: list[str], method: str, limit: int | None,
) -> pd.DataFrame:
    parts = []
    time_key = metadata["timestamp_column"]
    for _, part in groups(frame, metadata["groups"]):
        part = part.copy()
        if method == "drop":
            part = part.dropna(subset=variables)
        elif method == "interpolate":
            timestamp_index(part, metadata)
            part = part.set_index(time_key)
            part[variables] = part[variables].interpolate(method="time", limit=limit, limit_area="inside")
            part = part.reset_index()
        else:
            part[variables] = getattr(part[variables], method)(limit=limit)
        parts.append(part)
    return combine(parts)


def smooth_frame(frame: pd.DataFrame, metadata: dict, variables: list[str], method: str, window: int) -> pd.DataFrame:
    parts = []
    for _, part in groups(frame, metadata["groups"]):
        timestamp_index(part, metadata)
        part = part.copy()
        values = part[variables]
        part[variables] = (values.rolling(window, min_periods=1).mean() if method == "moving_average"
                           else values.ewm(span=window, adjust=False).mean())
        parts.append(part)
    return combine(parts)


def transform_frame(
    frame: pd.DataFrame, metadata: dict, variables: list[str], method: str, periods: int,
) -> tuple[pd.DataFrame, dict]:
    parts = []
    units = dict(metadata["units"])
    if method in {"log", "standardize"}:
        units.update({name: "dimensionless" for name in variables})
    for _, part in groups(frame, metadata["groups"]):
        part = part.copy()
        values = part[variables]
        if method == "log":
            if values.le(0).any().any():
                raise ValueError("Log transformation requires positive values.")
            part[variables] = np.log(values)
        elif method == "difference":
            timestamp_index(part, metadata)
            part[variables] = values.diff(periods)
        else:
            std = values.std(ddof=0).replace(0, 1)
            part[variables] = (values - values.mean()) / std
        parts.append(part)
    return combine(parts), {**metadata, "units": units}


def edit_outliers(
    frame: pd.DataFrame, metadata: dict, variable: str, method: str, lower: float | None,
    upper: float | None, replacement: float | None, confirmed: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if confirmed is None:
        if lower is None and upper is None:
            raise ValueError("Provide clipping/masking bounds or a feedback ID with confirmed errors.")
        if lower is not None and upper is not None and lower > upper:
            raise ValueError("Lower bound exceeds upper bound.")
        values = frame[variable]
        flagged = values.lt(lower) if lower is not None else pd.Series(False, index=frame.index)
        if upper is not None:
            flagged |= values.gt(upper)
    else:
        keys = [metadata["timestamp_column"], *metadata["groups"]]
        flagged = pd.Series(
            pd.MultiIndex.from_frame(frame[keys]).isin(pd.MultiIndex.from_frame(confirmed[keys])),
            index=frame.index,
        )
    result = frame.copy()
    if method == "remove":
        return result.loc[~flagged]
    if method == "clip":
        if lower is None and upper is None:
            raise ValueError("Clipping requires at least one bound.")
        result.loc[flagged, variable] = result.loc[flagged, variable].clip(lower=lower, upper=upper)
    elif method == "replace":
        if replacement is None:
            raise ValueError("Replacement requires a finite value.")
        result.loc[flagged, variable] = replacement
    else:
        result.loc[flagged, variable] = np.nan
    return result
