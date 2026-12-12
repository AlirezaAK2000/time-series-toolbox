"""Local immutable dataset versions and analytical artifacts."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from server.feedback import DDL, connect
from server.schemas import frequency

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id TEXT PRIMARY KEY, source_path TEXT NOT NULL, metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    version_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(dataset_id),
    parent_version TEXT REFERENCES versions(version_id), path TEXT NOT NULL,
    metadata TEXT NOT NULL, operation TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS versions_dataset ON versions(dataset_id, created_at);
CREATE TABLE IF NOT EXISTS results (
    result_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(dataset_id),
    version_id TEXT NOT NULL REFERENCES versions(version_id),
    result_type TEXT NOT NULL, summary TEXT NOT NULL,
    parameters TEXT NOT NULL, tables TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""


def json_text(value: object) -> str:
    return json.dumps(value, allow_nan=False, ensure_ascii=False)


def parquet(frame: pd.DataFrame, destination: Path) -> None:
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}")
    try:
        frame.to_parquet(temporary, index=False, compression="zstd")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


class Registry:
    """SQLite metadata with Parquet snapshots, opened per request or process."""

    def __init__(self, base: Path | None = None, roots: list[Path] | None = None):
        self.base = (base or Path(os.environ.get("TS_MCP_DATA_DIR", ROOT / "data"))).resolve()
        configured = os.environ.get("TS_MCP_ALLOWED_ROOTS", "")
        self.roots = [
            root.resolve() for root in (
                roots if roots is not None else
                [self.base / "processed", self.base / "imports",
                 *(Path(path) for path in configured.split(os.pathsep) if path)]
            )
        ]
        for name in ("versions", "results", "imports", "processed"):
            (self.base / name).mkdir(parents=True, exist_ok=True)
        self.db_path = self.base / "registry.sqlite"
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA + DDL)

    @contextmanager
    def db(self):
        db = connect(self.db_path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def permitted_source(self, path: str) -> Path:
        source = Path(path).expanduser().resolve()
        if (not any(source.is_relative_to(root) for root in self.roots)
                or any(source.is_relative_to(self.base / subdir) for subdir in ("versions", "results"))):
            raise ValueError("Source must be inside data/imports, data/processed, or TS_MCP_ALLOWED_ROOTS.")
        if source.suffix.lower() not in {".csv", ".parquet"} or not source.is_file():
            raise ValueError("Source must be an existing CSV or Parquet file.")
        return source

    def register(
        self, dataset_id: str, path: str, timestamp_column: str, numerical: list[str] | None = None,
        categorical: list[str] | None = None, groups: list[str] | None = None,
        units: dict[str, str] | None = None, sampling_frequency: str | None = None,
        description: str = "", csv_separator: str = ",", timestamp_format: str | None = None,
    ) -> dict:
        source = self.permitted_source(path)
        frame = (pd.read_csv(source, sep=csv_separator, na_values=["?", "NA"], low_memory=False)
                 if source.suffix.lower() == ".csv" else pd.read_parquet(source))
        return self.register_frame(dataset_id, source, frame, timestamp_column, numerical, categorical,
                                   groups, units, sampling_frequency, description, timestamp_format)

    def register_frame(
        self, dataset_id: str, source: Path, frame: pd.DataFrame, timestamp_column: str,
        numerical: list[str] | None = None, categorical: list[str] | None = None,
        groups: list[str] | None = None, units: dict[str, str] | None = None,
        sampling_frequency: str | None = None, description: str = "", timestamp_format: str | None = None,
        source_info: dict | None = None,
    ) -> dict:
        """Validate and snapshot data parsed by a trusted local importer."""
        with self.db() as db:
            if db.execute("SELECT 1 FROM datasets WHERE dataset_id=?", (dataset_id,)).fetchone():
                raise ValueError(f"Dataset {dataset_id!r} already exists. Choose a new dataset identifier.")
        df = frame.copy()
        if not df.columns.is_unique or not all(isinstance(name, str) for name in df.columns):
            raise ValueError("Dataset columns must have unique string names.")
        if timestamp_column not in df or df.empty:
            raise ValueError("Provide a non-empty dataset and an existing timestamp column.")
        original = df[timestamp_column]
        if pd.api.types.is_numeric_dtype(original) and not timestamp_format:
            raise ValueError("Numeric timestamps require a timestamp_format such as %Y%m%d.")
        parsed = pd.to_datetime(original, format=timestamp_format or "mixed", errors="coerce", utc=True)
        if parsed.isna().any():
            raise ValueError(f"Found {int(parsed.isna().sum())} invalid or missing timestamps.")
        df[timestamp_column] = parsed.dt.tz_localize(None).astype("datetime64[ns]")
        group_names = list(dict.fromkeys(groups or []))
        excluded = {timestamp_column, *group_names, *(categorical or [])}
        numeric_names = list(dict.fromkeys(numerical if numerical is not None else [
            column for column in df.select_dtypes(include="number").columns if column not in excluded
        ]))
        category_names = list(dict.fromkeys(categorical if categorical is not None else [
            column for column in df.columns if column not in {timestamp_column, *numeric_names}
        ]))
        category_names = list(dict.fromkeys([*category_names, *group_names]))
        selected = {timestamp_column, *numeric_names, *category_names}
        if (not numeric_names or selected - set(df.columns)
                or timestamp_column in {*numeric_names, *category_names}
                or set(numeric_names) & set(category_names)):
            raise ValueError("Choose existing, disjoint timestamp, numeric and categorical columns with at least one numeric variable.")
        if set(units or {}) - set(numeric_names):
            raise ValueError("Units may only be specified for numeric columns.")
        for name in numeric_names:
            converted = pd.to_numeric(df[name], errors="coerce")
            if (df[name].notna() & converted.isna()).any() or np.isinf(converted.to_numpy(dtype=float, na_value=np.nan)).any():
                raise ValueError(f"Numeric column {name!r} contains non-numeric or infinite values.")
            df[name] = converted.astype(float)
        for name in category_names:
            df[name] = df[name].astype("string")
        df = df[[timestamp_column, *numeric_names, *category_names]]
        metadata = {
            "timestamp_column": timestamp_column, "numerical": numeric_names, "categorical": category_names,
            "groups": group_names, "units": units or {}, "description": description,
            "frequency": frequency(sampling_frequency) if sampling_frequency else None,
            "time_kind": "timestamp",
        }
        if source_info is not None:
            metadata["source"] = source_info
        version_id = uuid4().hex
        target = self.base / "versions" / f"{version_id}.parquet"
        parquet(df.sort_values([*group_names, timestamp_column], kind="stable"), target)
        try:
            with self.db() as db:
                db.execute("INSERT INTO datasets VALUES (?,?,?)", (dataset_id, str(source), json_text(metadata)))
                db.execute(
                    "INSERT INTO versions (version_id,dataset_id,path,metadata,operation) VALUES (?,?,?,?,?)",
                    (version_id, dataset_id, str(target), json_text(metadata), '{"name":"register"}'),
                )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {"dataset_id": dataset_id, "version_id": version_id, "rows": len(df), **metadata}

    def datasets(self, limit: int, offset: int) -> list[dict]:
        with self.db() as db:
            return [
                {"dataset_id": row["dataset_id"], **json.loads(row["metadata"])}
                for row in db.execute("SELECT * FROM datasets ORDER BY dataset_id LIMIT ? OFFSET ?", (limit, offset))
            ]

    def version(self, dataset_id: str, version_id: str | None = None) -> dict:
        with self.db() as db:
            row = db.execute(
                """SELECT v.* FROM versions v WHERE dataset_id=? AND
                ((? IS NULL AND parent_version IS NULL) OR version_id=?)""",
                (dataset_id, version_id, version_id),
            ).fetchone()
        if row is None:
            raise ValueError(f"Unknown dataset/version: {dataset_id!r} / {version_id or 'original'!r}.")
        return {**dict(row), "metadata": json.loads(row["metadata"]), "operation": json.loads(row["operation"])}

    def history(self, dataset_id: str) -> list[dict]:
        self.version(dataset_id)
        with self.db() as db:
            return [
                {"version_id": row["version_id"], "parent_version": row["parent_version"],
                 "operation": json.loads(row["operation"]), "created_at": row["created_at"]}
                for row in db.execute("SELECT * FROM versions WHERE dataset_id=? ORDER BY rowid", (dataset_id,))
            ]

    def leakage_sources(self, version: dict) -> list[str]:
        operations = []
        while version["parent_version"]:
            if version["operation"].get("uses_future"):
                operations.append(version["operation"]["name"])
            version = self.version(version["dataset_id"], version["parent_version"])
        return operations

    def save_version(self, parent: dict, frame: pd.DataFrame, metadata: dict, operation: dict) -> dict:
        if frame.empty:
            raise ValueError("The operation produced an empty dataset.")
        identifier = uuid4().hex
        target = self.base / "versions" / f"{identifier}.parquet"
        parquet(frame, target)
        try:
            with self.db() as db:
                db.execute(
                    """INSERT INTO versions (version_id,dataset_id,parent_version,path,metadata,operation)
                    VALUES (?,?,?,?,?,?)""",
                    (identifier, parent["dataset_id"], parent["version_id"], str(target),
                     json_text(metadata), json_text(operation)),
                )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {"dataset_id": parent["dataset_id"], "version_id": identifier, "rows": len(frame),
                "parent_version": parent["version_id"], "operation": operation, "metadata": metadata}

    def save_result(
        self, version: dict, kind: str, summary: dict, parameters: dict, frames: dict[str, pd.DataFrame]
    ) -> dict:
        identifier = uuid4().hex
        paths: dict[str, dict] = {}
        try:
            for name, frame in frames.items():
                target = self.base / "results" / f"{identifier}-{name}.parquet"
                paths[name] = {"path": str(target), "rows": len(frame), "columns": list(frame.columns)}
                parquet(frame, target)
            with self.db() as db:
                db.execute(
                    """INSERT INTO results (result_id,dataset_id,version_id,result_type,summary,parameters,tables)
                    VALUES (?,?,?,?,?,?,?)""",
                    (identifier, version["dataset_id"], version["version_id"], kind,
                     json_text(summary), json_text(parameters), json_text(paths)),
                )
        except BaseException:
            for entry in paths.values():
                Path(entry["path"]).unlink(missing_ok=True)
            raise
        return {"result_id": identifier, "dataset_id": version["dataset_id"], "version_id": version["version_id"],
                "result_type": kind, "summary": summary,
                "tables": {name: entry["rows"] for name, entry in paths.items()}}

    def result(self, result_id: str) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM results WHERE result_id=?", (result_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown analytical result {result_id!r}.")
        return {**dict(row), **{field: json.loads(row[field]) for field in ("summary", "parameters", "tables")}}
