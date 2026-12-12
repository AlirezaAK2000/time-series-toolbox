"""Change point segmentation and per-segment summaries."""
import pandas as pd
import ruptures as rpt

from server.analytics.statistics import time_frame


def pelt(
    values: pd.Series, cost: str, penalty: float, min_segment: int, jump: int,
) -> tuple[dict, dict[str, pd.DataFrame]]:
    if len(values) < 2 * min_segment:
        raise ValueError("PELT requires enough observations for at least two segments of the requested length.")
    if cost == "rbf" and len(values) > 4000:
        raise ValueError("The quadratic RBF cost is limited to 4,000 observations. Try l2 or resample.")
    if len(values) > 12_000 and jump < 5:
        raise ValueError("For more than 12,000 observations, increase jump to at least 5 or shorten the range.")
    indexes = rpt.Pelt(model=cost, min_size=min_segment, jump=jump).fit(values.to_numpy()).predict(pen=penalty)
    segments = []
    points = []
    start = 0
    for end in indexes:
        part = values.iloc[start:end]
        segments.append({"start": part.index[0], "end": part.index[-1], "count": len(part),
                         "mean": part.mean(), "std": part.std(), "min": part.min(), "max": part.max()})
        if start:
            points.append({"timestamp": part.index[0], "position": start,
                           "previous_mean": segments[-2]["mean"], "mean": part.mean()})
        start = end
    return {"change_count": len(points), "cost": cost, "penalty": penalty, "jump": jump}, {
        "series": time_frame(values),
        "changes": pd.DataFrame(points, columns=["timestamp", "position", "previous_mean", "mean"]),
        "segments": pd.DataFrame(segments),
    }
