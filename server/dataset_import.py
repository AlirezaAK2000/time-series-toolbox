"""Bounded file staging, format inspection, and import tools for MCP Apps."""
import base64
import binascii
import csv
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from io import BytesIO, StringIO
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import ZipFile

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import load_workbook
from pydantic import Field

from server import open_meteo
from server.feedback import connect
from server.registry import Registry
from server.schemas import Identifier, Names, Options, records
from server.tools import Response

FILE_LIMIT = 16 * 1024 * 1024
CHUNK_LIMIT = 96 * 1024
DRAFT_TTL = 24 * 60 * 60
MAX_DRAFTS = 20
MAX_ROWS = 250_000
MAX_COLUMNS = 128
MAX_CELLS = 4_000_000
MAX_EXPANDED_BYTES = 128 * 1024 * 1024
EXTENSIONS = {".csv", ".xlsx", ".parquet"}
DraftId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
FileSize = Annotated[int, Field(gt=0, le=FILE_LIMIT)]
Separator = Literal[",", ";", "\t"]
Schema = """
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, metadata TEXT NOT NULL,
    expected INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0, touched REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    draft_id TEXT NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    position INTEGER NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY (draft_id, position)
);
"""


class FileMapping(Options):
    timestamp_column: str
    numerical: Names
    groups: Annotated[list[str], Field(max_length=8)] = Field(default_factory=list)
    sampling_frequency: Annotated[str, Field(max_length=30)] | None = None
    timestamp_format: Annotated[str, Field(max_length=80)] | None = None
    units: dict[str, Annotated[str, Field(max_length=40)]] = Field(default_factory=dict)
    sheet: Annotated[str, Field(max_length=31)] | None = None
    csv_separator: Separator = ","


class Drafts:
    """Persist chunks across processes and enforce ordered, retryable app transfers."""

    def __init__(self, path: Path):
        self.path = path
        with closing(connect(path)) as db:
            db.executescript(Schema)

    @contextmanager
    def transaction(self):
        with closing(connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _create(self, db: sqlite3.Connection, kind: str, metadata: dict, size: int) -> str:
        identifier = uuid4().hex
        now = time.time()
        db.execute("DELETE FROM drafts WHERE touched < ?", (now - DRAFT_TTL,))
        if db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] >= MAX_DRAFTS:
            raise ValueError("Too many pending imports. Cancel an unused draft or wait for it to expire.")
        db.execute("INSERT INTO drafts (id,kind,metadata,expected,touched) VALUES (?,?,?,?,?)",
                   (identifier, kind, json.dumps(metadata, allow_nan=False), size, now))
        return identifier

    def _lookup(self, db: sqlite3.Connection, identifier: str, kind: str) -> sqlite3.Row:
        entry = db.execute("SELECT * FROM drafts WHERE id=? AND kind=? AND touched >= ?",
                           (identifier, kind, time.time() - DRAFT_TTL)).fetchone()
        if entry is None:
            raise ValueError("This import draft expired or was closed. Start a new import.")
        return entry

    def begin(self, name: str, size: int) -> str:
        with self.transaction() as db:
            return self._create(db, "file", {"filename": name}, size)

    def append(self, identifier: str, offset: int, data: bytes) -> int:
        with self.transaction() as db:
            entry = self._lookup(db, identifier, "file")
            if offset < entry["received"]:
                prior = db.execute("SELECT data FROM chunks WHERE draft_id=? AND position=?",
                                   (identifier, offset)).fetchone()
                if prior is None or prior[0] != data:
                    raise ValueError("A different chunk already exists at that offset.")
                db.execute("UPDATE drafts SET touched=? WHERE id=?", (time.time(), identifier))
                return entry["received"]
            if offset != entry["received"] or offset + len(data) > entry["expected"]:
                raise ValueError("The chunk is out of order or exceeds the declared file size.")
            db.execute("INSERT INTO chunks VALUES (?,?,?)", (identifier, offset, data))
            received = offset + len(data)
            db.execute("UPDATE drafts SET received=?,touched=? WHERE id=?", (received, time.time(), identifier))
            return received

    def store_weather(self, frame: pd.DataFrame, units: dict, source: dict) -> str:
        payload = frame.to_parquet(index=False, compression="zstd")
        with self.transaction() as db:
            identifier = self._create(db, "open_meteo", {"units": units, "source": source}, len(payload))
            db.execute("INSERT INTO chunks VALUES (?,?,?)", (identifier, 0, payload))
            db.execute("UPDATE drafts SET received=? WHERE id=?", (len(payload), identifier))
            return identifier

    def read(self, identifier: str, kind: str) -> tuple[dict, bytes]:
        with self.transaction() as db:
            entry = self._lookup(db, identifier, kind)
            if entry["received"] != entry["expected"]:
                raise ValueError("The file upload is incomplete.")
            query = db.execute("SELECT data FROM chunks WHERE draft_id=? ORDER BY position", (identifier,))
            payload = b"".join(row[0] for row in query)
            db.execute("UPDATE drafts SET touched=? WHERE id=?", (time.time(), identifier))
            return json.loads(entry["metadata"]), payload

    def discard(self, identifier: str) -> bool:
        with self.transaction() as db:
            return bool(db.execute("DELETE FROM drafts WHERE id=?", (identifier,)).rowcount)


def _headers(values) -> list[str]:
    names = [name.strip() if isinstance(name, str) else "" for name in values]
    if (not 2 <= len(names) <= MAX_COLUMNS or len(set(names)) != len(names)
            or any(not name or len(name) > 160 for name in names)):
        raise ValueError("Use 2–128 unique, non-empty text column names in the first row (up to 160 characters each).")
    return names


def _row_limit(width: int) -> int:
    return min(MAX_ROWS, MAX_CELLS // width)


def _csv(payload: bytes, separator: str) -> pd.DataFrame:
    with StringIO(payload.decode("utf-8-sig"), newline="") as stream:
        reader = csv.reader(stream, delimiter=separator, strict=True)
        names = _headers(next(reader, []))
        limit = _row_limit(len(names))
        rows = []
        for record in reader:
            if not record or (len(record) == len(names) and not any(record)):
                continue
            if len(record) != len(names):
                raise ValueError(f"CSV line {reader.line_num} has a different number of fields than the header.")
            if len(rows) == limit:
                raise ValueError(f"This table exceeds the upload limit of {limit:,} rows for {len(names)} columns.")
            rows.append([None if cell in {"", "NA", "?"} else cell for cell in record])
    return pd.DataFrame(rows, columns=names)


class WorksheetError(ValueError):
    def __init__(self, message: str, sheets: list[str], sheet: str):
        super().__init__(message)
        self.sheets = sheets
        self.sheet = sheet


def _worksheet_frame(table) -> pd.DataFrame:
    width = table.max_column or MAX_COLUMNS + 1
    if width > MAX_COLUMNS and table.max_column is not None:
        raise ValueError("The worksheet has too many columns. Remove extra columns or use CSV.")
    rows = table.iter_rows(max_col=width, values_only=True)
    first = list(next(rows, ()))
    if table.max_column is None:
        while first and first[-1] is None:
            first.pop()
    names = _headers(first)
    limit = _row_limit(len(names))
    entries = []
    for i, record in enumerate(rows):
        if i >= limit:
            raise ValueError(f"The worksheet exceeds the upload limit of {limit:,} rows for {len(names)} columns.")
        if any(cell is not None for cell in record[len(names):]):
            raise ValueError("Every used column needs a header.")
        row = [None if cell in ("", "NA", "?") else cell for cell in record[:len(names)]]
        if any(cell is not None for cell in row):
            entries.append(row)
    if not entries:
        raise ValueError("This worksheet needs at least one observation below the header.")
    return pd.DataFrame(entries, columns=names)


def _excel(payload: bytes, sheet: str | None) -> tuple[pd.DataFrame, dict]:
    with ZipFile(BytesIO(payload)) as archive:
        members = archive.infolist()
        if len(members) > 5000 or sum(member.file_size for member in members) > MAX_EXPANDED_BYTES:
            raise ValueError("This workbook is too large when opened. Export the needed sheet as CSV.")
    workbook = load_workbook(BytesIO(payload), read_only=True, data_only=True, keep_links=False)
    try:
        sheets = [worksheet.title for worksheet in workbook.worksheets]
        if not sheets or len(sheets) > 50:
            raise ValueError("Use an Excel workbook containing between 1 and 50 worksheets.")
        active = sheet or sheets[0]
        if active not in sheets:
            raise WorksheetError("The selected worksheet does not exist.", sheets, sheets[0])
        try:
            return _worksheet_frame(workbook[active]), {"sheets": sheets, "sheet": active}
        except ValueError as exc:
            raise WorksheetError(str(exc), sheets, active) from exc
    finally:
        workbook.close()


def _parquet(payload: bytes) -> pd.DataFrame:
    with pq.ParquetFile(BytesIO(payload)) as source:
        names = _headers(source.schema_arrow.names)
        if any(pa.types.is_nested(field.type) for field in source.schema_arrow):
            raise ValueError("Use a flat Parquet table without lists or nested columns.")
        meta = source.metadata
        if (meta.num_rows > _row_limit(len(names))
                or sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) > MAX_EXPANDED_BYTES):
            raise ValueError("The Parquet table exceeds the row or expanded size limit.")
        frame = source.read().to_pandas()
        if not all(name in frame.columns for name in source.schema_arrow.names):
            raise ValueError("Store the Parquet timestamp as a regular table column.")
        frame.columns = names
        return frame


def read_file(payload: bytes, name: str, sheet: str | None, separator: str) -> tuple[pd.DataFrame, dict]:
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".xlsx":
            frame, detail = _excel(payload, sheet)
        elif suffix == ".csv":
            frame, detail = _csv(payload, separator), {}
        else:
            frame, detail = _parquet(payload), {}
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Use a UTF-8 CSV with the selected delimiter and consistent rows.") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read the {suffix} file. Check its format and make sure it can be opened locally.") from exc
    if frame.empty:
        raise ValueError("The file needs at least one observation below the header.")
    return frame, detail


def sample_rows(frame: pd.DataFrame) -> list[dict]:
    limited = frame.iloc[:8, :16].copy()
    for name in limited:
        if limited[name].dtype == "object" or isinstance(limited[name].dtype, pd.StringDtype):
            limited[name] = limited[name].map(
                lambda value: value if value is None or isinstance(value, (bool, int, float)) else str(value)[:100]
            )
    return records(limited)


def file_preview(frame: pd.DataFrame, detail: dict) -> dict:
    times = []
    numeric = []
    for name, values in frame.items():
        first = values.dropna().head(100)
        if first.empty:
            continue
        if pd.api.types.is_datetime64_any_dtype(values) or (
            first.map(lambda item: isinstance(item, str) and bool(re.match(r"^\d{4}-\d{2}-\d{2}", item))).any()
            and pd.to_datetime(first, format="mixed", errors="coerce", utc=True).notna().all()
        ):
            times.append(name)
        elif not pd.api.types.is_bool_dtype(first) and pd.to_numeric(first, errors="coerce").notna().all():
            numeric.append(name)
    return {**detail, "columns": list(frame.columns), "rows": len(frame), "preview": sample_rows(frame),
            "timestamp_candidates": times, "numeric_candidates": numeric}


class DatasetImports:
    def __init__(self, registry: Registry):
        self.registry = registry
        self.drafts = Drafts(registry.base / "import_drafts.sqlite")

    def options(self) -> dict:
        return {
            "file_limit": FILE_LIMIT, "max_locations": open_meteo.MAX_LOCATIONS,
            "max_variables": open_meteo.MAX_VARIABLES, "variables": open_meteo.VARIABLES,
            "range_limits": open_meteo.RANGE_LIMITS, "start_date": open_meteo.ARCHIVE_START.isoformat(),
            "latest_date": open_meteo.latest_archive_date().isoformat(),
        }

    def start_file_upload(self, filename: Annotated[str, Field(min_length=1, max_length=255)],
                          size: FileSize) -> Response:
        """Create a short-lived upload for a user-selected file."""
        if ("/" in filename or "\\" in filename or any(ord(char) < 32 for char in filename)
                or Path(filename).suffix.lower() not in EXTENSIONS):
            raise ValueError("Choose a CSV, XLSX, or Parquet file.")
        return {"draft_id": self.drafts.begin(filename, size), "chunk_bytes": CHUNK_LIMIT}

    def append_file_upload(self, draft_id: DraftId, offset: Annotated[int, Field(ge=0, le=FILE_LIMIT)],
                           data: Annotated[str, Field(min_length=4, max_length=CHUNK_LIMIT * 4 // 3)]) -> Response:
        """Append a bounded base64 chunk at its original byte offset."""
        try:
            chunk = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid upload chunk.") from exc
        return {"received": self.drafts.append(draft_id, offset, chunk)}

    def preview_file_upload(self, draft_id: DraftId, sheet: str | None = None,
                            csv_separator: Separator = ",") -> Response:
        """Preview the file and suggest timestamp and numeric columns."""
        meta, payload = self.drafts.read(draft_id, "file")
        try:
            frame, detail = read_file(payload, meta["filename"], sheet, csv_separator)
        except WorksheetError as exc:
            return {"sheets": exc.sheets, "sheet": exc.sheet, "error": str(exc), "rows": 0,
                    "columns": [], "preview": [], "timestamp_candidates": [], "numeric_candidates": []}
        return file_preview(frame, detail)

    def import_uploaded_file(self, draft_id: DraftId, dataset_id: Identifier, mapping: FileMapping) -> Response:
        """Register the mapped file as a local time-series dataset."""
        existing = self._existing(dataset_id, draft_id)
        if existing:
            return existing
        meta, payload = self.drafts.read(draft_id, "file")
        filename = meta["filename"]
        frame, details = read_file(payload, filename, mapping.sheet, mapping.csv_separator)
        source = {"provider": "File upload", "filename": filename, "draft_id": draft_id, **details}
        saved = self._save(
            dataset_id, payload, Path(filename).suffix.lower(), frame, mapping.timestamp_column, source,
            numerical=mapping.numerical, groups=mapping.groups, units=mapping.units,
            sampling_frequency=mapping.sampling_frequency, timestamp_format=mapping.timestamp_format,
            description=f"Uploaded from {filename}",
        )
        self.drafts.discard(draft_id)
        return saved

    def discard_import(self, draft_id: DraftId) -> Response:
        """Discard a pending import and its staged bytes."""
        return {"discarded": self.drafts.discard(draft_id)}

    def search_weather_locations(
        self, name: Annotated[str, Field(min_length=2, max_length=120)],
        country_code: Annotated[str, Field(pattern=r"^[A-Za-z]{2}$")] | None = None,
    ) -> Response:
        """Search Open-Meteo for city coordinates. Optionally filter by a two-letter country code."""
        return {"locations": open_meteo.search_locations(name, country_code)}

    def preview_open_meteo(self, query: open_meteo.WeatherQuery) -> Response:
        """Fetch, validate and preview an Open-Meteo ERA5 dataset for user confirmation."""
        frame, units, source = open_meteo.fetch_weather(query)
        identifier = self.drafts.store_weather(frame, units, source)
        preview = pd.concat([part.head(max(1, 8 // len(query.locations)))
                             for _, part in frame.groupby("location", sort=False)], ignore_index=True)
        return {"draft_id": identifier, "rows": len(frame), "preview": sample_rows(preview),
                "units": units, "source": source}

    def import_weather_preview(self, draft_id: DraftId, dataset_id: Identifier) -> Response:
        """Register the exact weather snapshot shown in an import preview."""
        existing = self._existing(dataset_id, draft_id)
        if existing:
            return existing
        meta, payload = self.drafts.read(draft_id, "open_meteo")
        result = self._save_weather(dataset_id, pd.read_parquet(BytesIO(payload)), meta["units"],
                                    {**meta["source"], "draft_id": draft_id}, payload)
        self.drafts.discard(draft_id)
        return result

    def import_open_meteo(self, dataset_id: Identifier, query: open_meteo.WeatherQuery) -> Response:
        """Fetch and register historical weather after the user authorizes the location and date range."""
        with self.registry.db() as db:
            if db.execute("SELECT 1 FROM datasets WHERE dataset_id=?", (dataset_id,)).fetchone():
                raise ValueError(f"Dataset {dataset_id!r} already exists. Choose a new dataset identifier.")
        frame, units, source = open_meteo.fetch_weather(query)
        return self._save_weather(dataset_id, frame, units, source, frame.to_parquet(index=False, compression="zstd"))

    def _existing(self, dataset_id: str, draft_id: str) -> dict | None:
        with self.registry.db() as db:
            row = db.execute("SELECT 1 FROM datasets WHERE dataset_id=?", (dataset_id,)).fetchone()
        if row is None:
            return None
        version = self.registry.version(dataset_id)
        info = version["metadata"]
        if info.get("source", {}).get("draft_id") != draft_id:
            raise ValueError(f"Dataset {dataset_id!r} already exists. Choose a new dataset identifier.")
        return {"dataset_id": dataset_id, "version_id": version["version_id"],
                "rows": pq.ParquetFile(version["path"]).metadata.num_rows, **info}

    def _save_weather(self, dataset_id: str, frame: pd.DataFrame, units: dict,
                      source: dict, payload: bytes) -> dict:
        cadence = "h" if source["query"]["frequency"] == "hourly" else "D"
        return self._save(dataset_id, payload, ".parquet", frame, "timestamp", source,
                          numerical=list(units), groups=["location"], units=units, sampling_frequency=cadence,
                          description=open_meteo.ATTRIBUTION)

    def _save(self, dataset_id: str, payload: bytes, suffix: str, frame: pd.DataFrame,
              timestamp_column: str, source: dict, **kwargs) -> dict:
        target = self.registry.base / "imports" / f"{uuid4().hex}{suffix}"
        try:
            target.write_bytes(payload)
            return self.registry.register_frame(
                dataset_id, target, frame, timestamp_column, source_info=source, **kwargs,
            )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
