"""Regenerate the public AirPassengers examples in an isolated temporary registry."""
import base64
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from server.dataset_import import DatasetImports, FileMapping
from server.registry import Registry
from server.schemas import Selection
from server.tools import Toolbox

ROOT = Path(__file__).resolve().parents[1]
DATASET = "air_passengers"


def export(directory: Path) -> dict:
    registry = Registry(base=directory)
    imports = DatasetImports(registry)
    toolbox = Toolbox(registry)
    file = ROOT / "docs/assets/air-passengers.csv"
    content = file.read_bytes()
    draft = imports.start_file_upload(file.name, len(content))["draft_id"]
    imports.append_file_upload(draft, 0, base64.b64encode(content).decode("ascii"))
    preview = imports.preview_file_upload(draft)
    mapping = FileMapping(timestamp_column="date", numerical=["value"], sampling_frequency="MS",
                          units={"value": "thousand passengers"})
    imported = imports.import_uploaded_file(draft, DATASET, mapping)
    original = imported["version_id"]
    logged = toolbox.transform_series(DATASET, "log", ["value"], version_id=original)["version_id"]

    def run(tool, view, **arguments):
        args = {"dataset_id": DATASET, "version_id": original, **arguments}
        reply = getattr(toolbox, tool)(**args)
        result_id = reply["result_id"]
        launch = toolbox.describe_view(result_id, view)
        payload = toolbox.app_payload(result_id)
        return {
            "tool": tool, "request": {k: v.model_dump(exclude_none=True) if isinstance(v, Selection) else v
                                      for k, v in args.items()},
            "reply": reply, "launch": launch,
            "tables": {k: v["rows"] for k, v in payload["tables"].items()},
        }

    return {
        "imported": {"dataset_id": DATASET, "version_id": original, "draft_id": draft,
                     "bytes": len(content), "preview": preview, "mapping": mapping.model_dump(exclude_none=True),
                     "rows": imported["rows"]},
        "explorer": {key: run("explore_series", "explorer", variables=["value"], rolling_window=12, **args)
                     for key, args in [("full", {}), ("late", {"selection": Selection(start="1958-01-01")})]},
        "statistics": {key: run("decompose_series", "statistics", variable="value", period=12, robust=True,
                                version_id=version) for key, version in [("original", original), ("log", logged)]},
        "anomalies": run("detect_anomalies", "anomalies", variable="value", method="stl", period=12, threshold=3.5),
        "backtest": run("backtest_models", "forecasting", variable="value", models=["AutoETS"],
                        horizon=12, period=12, folds=3, step=12),
        "forecast": run("compare_forecasts", "forecasting", variable="value",
                        models=["Naive", "SeasonalNaive", "AutoETS"], period=12, horizon=12),
    }


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        examples = export(Path(tmp))
    output = ROOT / "frontend/showcase/air-passengers.json"
    output.write_text(json.dumps(examples, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    walkthrough = ROOT / "docs/question-to-dashboard.html"
    html = walkthrough.read_text(encoding="utf-8")
    reply = examples["statistics"]["original"]["reply"]
    for variable, field in (("rid", "result_id"), ("vid", "version_id")):
        html, count = re.subn(rf"const {variable} = '[0-9a-f]{{32}}';",
                              f"const {variable} = '{reply[field]}';", html)
        if count != 1:
            raise ValueError(f"Expected a single {variable} declaration in the walkthrough")
    walkthrough.write_text(html, encoding="utf-8")
    print(f"Exported five widget examples to {output}")
