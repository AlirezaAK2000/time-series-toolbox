from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from server.registry import Registry
from server.tools import Toolbox


@pytest.fixture
def toolbox(tmp_path: Path) -> Toolbox:
    return Toolbox(Registry(tmp_path / "data"))


def register(box: Toolbox, frame: pd.DataFrame, identifier="fixture", **kwargs):
    path = box.registry.base / "imports" / f"{identifier}.parquet"
    frame.to_parquet(path, index=False)
    return box.register_dataset(identifier, str(path), "time", **kwargs)


@pytest.fixture
def periodic(toolbox):
    steps = np.arange(240)
    frame = pd.DataFrame({
        "time": pd.date_range("2024-01-01", periods=len(steps), freq="h"),
        "signal": 10 + .01 * steps + np.sin(2 * np.pi * steps / 24),
        "other": 2 + np.sin(2 * np.pi * (steps - 3) / 24),
    })
    register(toolbox, frame, sampling_frequency="h")
    return frame
