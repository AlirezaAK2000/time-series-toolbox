"""Dataset slicing, cadence validation, diagnostics, and bounded chart sampling."""
from collections.abc import Iterator

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset
from pandas.tseries.offsets import Tick

from server.schemas import Selection, ValueFilter, bounds, records

MAX_ANALYSIS_ROWS = 100_000


def columns(metadata: dict, variables: list[str] | None) -> list[str]:
    resolved = list(dict.fromkeys(variables if variables is not None else metadata["numerical"][:1]))
    if not resolved or set(resolved) - set(metadata["numerical"]):
        raise ValueError(f"Choose numeric variables from {metadata['numerical']}.")
    return resolved


def groups(frame: pd.DataFrame, keys: list[str]) -> Iterator[tuple[dict, pd.DataFrame]]:
    if not keys:
        yield {}, frame
        return
    for label, series in frame.groupby(keys, dropna=False, sort=False, observed=True):
        values = label if isinstance(label, tuple) else (label,)
        yield {key: None if pd.isna(value) else str(value) for key, value in zip(keys, values)}, series


def select(frame: pd.DataFrame, metadata: dict, selection: Selection | None) -> pd.DataFrame:
    if not selection:
        return frame
    start, end = bounds(selection)
    if (start is not None or end is not None) and metadata["time_kind"] != "timestamp":
        raise ValueError("Calendar-indexed versions have no timestamp range.")
    t = frame[metadata["timestamp_column"]]
    mask = pd.Series(True, index=frame.index)
    if start is not None:
        mask &= t.ge(start)
    if end is not None:
        mask &= t.le(end)
    for key, value in selection.group.items():
        if key not in metadata["groups"]:
            raise ValueError(f"{key!r} is not a grouping column.")
        mask &= frame[key].isna() if value is None else frame[key].eq(str(value))
    return frame.loc[mask.fillna(False)]


def filter_values(frame: pd.DataFrame, filters: list[ValueFilter]) -> pd.DataFrame:
    for rule in filters:
        if rule.column not in frame:
            raise ValueError(f"Unknown filter column {rule.column!r}.")
        values = frame[rule.column]
        value = rule.value
        if rule.operator == "in":
            if not isinstance(value, list):
                raise ValueError("The in operator requires a list.")
            mask = values.isin(value)
        elif isinstance(value, list):
            raise ValueError("List values require the in operator.")
        elif value is None:
            if rule.operator not in {"eq", "ne"}:
                raise ValueError("Use eq or ne when filtering for missing values.")
            mask = values.isna() if rule.operator == "eq" else values.notna()
        else:
            try:
                mask = getattr(values, rule.operator)(value)
            except TypeError as exc:
                raise ValueError(f"Filter value has the wrong type for {rule.column!r}.") from exc
        frame = frame.loc[mask.fillna(False)]
    return frame


def timestamp_index(frame: pd.DataFrame, metadata: dict, *, unique: bool = True) -> pd.DatetimeIndex:
    if metadata["time_kind"] != "timestamp":
        raise ValueError("This operation needs a timestamp-indexed dataset.")
    index = pd.DatetimeIndex(frame[metadata["timestamp_column"]])
    if not index.is_monotonic_increasing:
        raise ValueError("Observations must be sorted by timestamp.")
    if unique and index.has_duplicates:
        raise ValueError("Duplicate timestamps in this group. Resolve with resample or filter first.")
    return index


def cadence(index: pd.DatetimeIndex, declared: str | None = None) -> str:
    if len(index) < 2:
        raise ValueError("At least two timestamps are required to establish cadence.")
    if declared:
        expected = pd.date_range(index[0], periods=len(index), freq=declared)
        if expected.equals(index):
            return declared
        raise ValueError(f"Series is irregular at the declared frequency ({declared}). Check gaps or resample.")
    inferred = pd.infer_freq(index) if len(index) >= 3 else None
    if inferred:
        return inferred
    delta = np.diff(index.asi8)
    if (delta == delta[0]).all() and delta[0] > 0:
        return to_offset(pd.Timedelta(int(delta[0]), unit="ns")).freqstr
    raise ValueError("Series is irregular. Check gaps or resample before using this method.")


def one_series(frame: pd.DataFrame, metadata: dict) -> pd.DataFrame:
    if frame.empty:
        raise ValueError("Selection contains no observations.")
    keys = metadata["groups"]
    if keys and len(frame[keys].drop_duplicates()) != 1:
        raise ValueError(f"Select exactly one independent series using {keys}.")
    if len(frame) > MAX_ANALYSIS_ROWS:
        raise ValueError(f"Use a shorter range or resample to at most {MAX_ANALYSIS_ROWS:,} rows.")
    return frame


def numeric_series(
    frame: pd.DataFrame, metadata: dict, variable: str, *, regular: bool = False,
    complete: bool = True, minimum: int = 3,
) -> tuple[pd.Series, str | None]:
    frame = one_series(frame, metadata)
    columns(metadata, [variable])
    index = timestamp_index(frame, metadata)
    values = pd.Series(frame[variable].to_numpy(dtype=float), index=index, name=variable)
    if len(values) < minimum:
        raise ValueError(f"Select at least {minimum} observations for this method.")
    if complete and values.isna().any():
        raise ValueError(f"{variable!r} has missing values. Use a complete range or handle missing values first.")
    return values, cadence(index, metadata["frequency"]) if regular else None


def inspect(frame: pd.DataFrame, metadata: dict) -> dict:
    key = metadata["timestamp_column"]
    return {
        "rows": len(frame),
        "time_start": None if frame.empty else str(frame[key].min()),
        "time_end": None if frame.empty else str(frame[key].max()),
        "schema": {name: str(dtype) for name, dtype in frame.dtypes.items()},
        "independent_series": len(frame[metadata["groups"]].drop_duplicates()) if metadata["groups"] else 1,
    }


def _group_fields(group: dict) -> dict:
    return {f"group:{key}": value for key, value in group.items()}


def _fixed_gaps(index: pd.DatetimeIndex, step: int) -> tuple[np.ndarray, np.ndarray]:
    """Return inclusive endpoints of compressed missing runs on the anchored grid."""
    clock = index.asi8
    aligned = clock[(clock - clock[0]) % step == 0]
    starts = aligned[:-1] + step
    ends = aligned[1:] - step
    missing = starts <= ends
    starts, ends = starts[missing], ends[missing]
    last_aligned_time = clock[0] + (clock[-1] - clock[0]) // step * step
    if last_aligned_time > aligned[-1]:
        starts = np.append(starts, aligned[-1] + step)
        ends = np.append(ends, last_aligned_time)
    return starts, ends


def _calendar_gaps(grid: pd.DatetimeIndex, observed: pd.DatetimeIndex):
    missing = ~grid.isin(observed)
    starts = np.flatnonzero(missing & ~np.r_[False, missing[:-1]])
    ends = np.flatnonzero(missing & ~np.r_[missing[1:], False])
    return grid[starts], grid[ends], ends - starts + 1


def quality(frame: pd.DataFrame, metadata: dict, variables: list[str]) -> dict[str, pd.DataFrame]:
    """Summarize cadence and report exact duplicate times and compressed missing timestamp ranges."""
    results, gap_tables, duplicate_tables = [], [], []
    fields = [f"group:{key}" for key in metadata["groups"]]
    for group, part in groups(frame, metadata["groups"]):
        labels = _group_fields(group)
        index = timestamp_index(part, metadata, unique=False)
        unique = index.unique()
        deltas = np.diff(unique.asi8)
        declared = metadata["frequency"]
        observed = pd.infer_freq(unique) if len(unique) >= 3 else None
        if not observed and len(deltas):
            observed = to_offset(pd.Timedelta(int(pd.Series(deltas).mode().iloc[0]), unit="ns")).freqstr
        expected = to_offset(declared or observed) if declared or observed else None
        missing, irregular, off_grid = None, None, None
        if isinstance(expected, Tick) and len(unique):
            step = expected.nanos
            grid = (unique.asi8 - unique.asi8[0]) % step == 0
            starts, ends = _fixed_gaps(unique, step)
            counts = (ends - starts) // step + 1
            gap_tables.append(pd.DataFrame({"first_missing": pd.to_datetime(starts), "last_missing": pd.to_datetime(ends),
                                            "count": counts}).assign(**labels))
            missing = int(counts.sum())
            irregular = int(np.count_nonzero(deltas != step))
            off_grid = int((~grid).sum())
        elif expected is not None and len(unique):
            grid = pd.date_range(unique[0], unique[-1], freq=expected)
            if len(grid):
                starts, ends, counts = _calendar_gaps(grid, unique)
                gap_tables.append(pd.DataFrame({"first_missing": starts, "last_missing": ends,
                                                "count": counts}).assign(**labels))
                missing = int(counts.sum())
            else:
                missing = 0
            off_grid = len(unique.difference(grid))
            irregular = sum(a + expected != b for a, b in zip(unique[:-1], unique[1:]))
        repeated = index[index.duplicated(keep=False)].value_counts().sort_index()
        if len(repeated):
            duplicates = repeated.rename("rows_at_timestamp").rename_axis("timestamp").reset_index()
            duplicate_tables.append(duplicates.assign(**labels))
        results.append({
            **labels, "rows": len(part), "start": index.min(), "end": index.max(),
            "observed_frequency": observed, "declared_frequency": declared,
            "duplicate_extra_rows": len(index) - len(unique),
            "missing_timestamps": missing, "irregular_intervals": irregular, "off_grid": off_grid,
            **{f"missing:{name}": int(part[name].isna().sum()) for name in variables},
        })
    return {
        "quality": pd.DataFrame(results),
        "missing_ranges": pd.concat(gap_tables, ignore_index=True) if gap_tables else
            pd.DataFrame(columns=["first_missing", "last_missing", "count", *fields]),
        "duplicate_timestamps": pd.concat(duplicate_tables, ignore_index=True) if duplicate_tables else
            pd.DataFrame(columns=["timestamp", "rows_at_timestamp", *fields]),
    }


def describe(frame: pd.DataFrame, metadata: dict, variables: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    summary, histogram = [], []
    for group, part in groups(frame, metadata["groups"]):
        for name in variables:
            values = part[name].dropna()
            q05, q25, q50, q75, q95 = values.quantile([.05, .25, .5, .75, .95])
            spread = q75 - q25
            inliers = values[values.between(q25 - 1.5 * spread, q75 + 1.5 * spread)]
            summary.append({
                **_group_fields(group), "variable": name, "unit": metadata["units"].get(name, ""),
                "observations": len(part), "valid": len(values), "missing": len(part) - len(values),
                "mean": values.mean(), "median": q50, "std": values.std(), "variance": values.var(),
                "minimum": values.min(), "maximum": values.max(), "q05": q05, "q25": q25,
                "q75": q75, "q95": q95, "lower_fence": inliers.min(), "upper_fence": inliers.max(),
            })
            if len(values):
                counts, edges = np.histogram(values, bins=min(40, max(5, int(np.sqrt(len(values))))))
                for low, high, count in zip(edges[:-1], edges[1:], counts):
                    histogram.append({**_group_fields(group), "variable": name, "low": low, "high": high, "count": count})
    return pd.DataFrame(summary), pd.DataFrame(
        histogram, columns=[*[f"group:{key}" for key in metadata["groups"]], "variable", "low", "high", "count"],
    )


def downsample(frame: pd.DataFrame, limit: int, value_columns: list[str]) -> pd.DataFrame:
    """Keep endpoints and bucket extrema. Preserve the order and representative gaps."""
    if len(frame) <= limit:
        return frame
    selected = {0, len(frame) - 1}
    usable = [frame[column].to_numpy(dtype=float) for column in value_columns if column in frame]
    if not usable:
        return frame.iloc[np.linspace(0, len(frame) - 1, limit, dtype=int)]
    if limit < 2 + 3 * len(usable):
        return frame.iloc[np.linspace(0, len(frame) - 1, limit, dtype=int)]
    buckets = max(1, (limit - 2) // (3 * len(usable)))
    edges = np.linspace(1, len(frame) - 1, buckets + 1, dtype=int)
    for start, stop in zip(edges[:-1], edges[1:]):
        if start >= stop:
            continue
        for array in usable:
            chunk = array[start:stop]
            valid = np.isfinite(chunk)
            if valid.any():
                selected.update((start + int(np.nanargmin(chunk)), start + int(np.nanargmax(chunk))))
            if not valid.all():
                selected.add(start + int(np.argmax(~valid)))
    return frame.iloc[sorted(selected)]


def summarize_quality(table: pd.DataFrame) -> dict:
    count_fields = ["duplicate_extra_rows", "missing_timestamps", "irregular_intervals", "off_grid"]
    totals = {name: int(table[name].sum()) if table[name].notna().all() else None for name in count_fields}
    return {**totals, "series_count": len(table), "groups_preview": records(table.head(8))}
