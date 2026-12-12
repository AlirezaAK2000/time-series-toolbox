import { useState } from "react";
import { Card, Checks, Field, Options, RunButton, Table } from "./components";
import { call } from "./mcp";
import { datasetName, identifierPattern, type FilePreview, type ImportLaunch, type Registered,
  type RegisteredCallback } from "./import_types";

async function base64Chunk(slice: Blob) {
  const bytes = new Uint8Array(await slice.arrayBuffer());
  let binary = "";
  for (let from = 0; from < bytes.length; from += 8192) {
    binary += String.fromCharCode(...bytes.subarray(from, from + 8192));
  }
  return btoa(binary);
}

export function FileImport({ initial, registered }: {initial: ImportLaunch; registered: RegisteredCallback}) {
  const [file, setFile] = useState<File>();
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState<FilePreview>();
  const [separator, setSeparator] = useState(",");
  const [sheet, setSheet] = useState("");
  const [target, setTarget] = useState(initial.dataset_id ?? "");
  const [timeColumn, setTimeColumn] = useState("");
  const [numeric, setNumeric] = useState<string[]>([]);
  const [groups, setGroups] = useState<string[]>([]);
  const [units, setUnits] = useState<Record<string, string>>({});
  const [cadence, setCadence] = useState("");
  const [format, setFormat] = useState("");
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const waiting = Boolean(busy);
  const maxMiB = initial.options.file_limit / (1024 * 1024);

  const resetMapping = () => {
    setPreview(undefined); setTimeColumn(""); setNumeric([]); setGroups([]); setUnits({});
  };
  const choose = (selected?: File) => {
    if (!selected || waiting) return;
    if (!/\.(csv|xlsx|parquet)$/i.test(selected.name) || !selected.size || selected.size > initial.options.file_limit) {
      setError(`Choose a non-empty CSV, XLSX, or Parquet file up to ${maxMiB} MiB.`);
      return;
    }
    if (draft) void call("discard_import", {draft_id: draft}).catch(() => undefined);
    resetMapping();
    setError(""); setDraft(""); setSheet(""); setFile(selected);
    setTarget(initial.dataset_id ?? datasetName(selected.name.replace(/\.[^.]+$/, "")));
    setProgress(0);
  };
  const loadPreview = async () => {
    if (!file || waiting) return;
    setError("");
    resetMapping();
    setBusy("Preparing preview…");
    let id = draft;
    let complete = Boolean(id);
    try {
      if (!id) {
        const session = await call<{draft_id: string; chunk_bytes: number}>("start_file_upload",
          {filename: file.name, size: file.size});
        id = session.draft_id;
        setBusy("Uploading file…");
        let offset = 0;
        while (offset < file.size) {
          const end = Math.min(file.size, offset + session.chunk_bytes);
          const data = await base64Chunk(file.slice(offset, end));
          const response = await call<{received: number}>("append_file_upload", {draft_id: id, offset, data});
          if (response.received !== end) throw new Error("The server did not acknowledge the upload chunk.");
          offset = end;
          setProgress(offset / file.size);
        }
        setDraft(id);
        complete = true;
        setBusy("Preparing preview…");
      }
      const result = await call<FilePreview>("preview_file_upload", {
        draft_id: id, sheet: sheet || null, csv_separator: separator,
      });
      setSheet(result.sheet ?? "");
      if (result.error) setError(result.error);
      const timestamp = result.timestamp_candidates[0] ?? "";
      setTimeColumn(timestamp);
      setNumeric(result.numeric_candidates.filter(name => name !== timestamp).slice(0, 24));
      setPreview(result);
    } catch (exception) {
      if (id && !complete) void call("discard_import", {draft_id: id}).catch(() => undefined);
      setError(String(exception));
    } finally {setBusy("");}
  };
  const save = async () => {
    if (waiting || !preview) return;
    setBusy("Registering dataset…");
    setError("");
    try {
      const result = await call<Registered>("import_uploaded_file", {draft_id: draft, dataset_id: target.trim(), mapping: {
        timestamp_column: timeColumn, numerical: numeric, groups, sheet: sheet || null,
        csv_separator: separator, units: Object.fromEntries(numeric.filter(name => units[name]?.trim())
          .map(name => [name, units[name].trim()])),
        sampling_frequency: cadence.trim() || null, timestamp_format: format.trim() || null,
      }});
      registered(result);
    } catch (exception) {setError(String(exception));}
    finally {setBusy("");}
  };
  const reset = () => {
    if (draft) void call("discard_import", {draft_id: draft}).catch(() => undefined);
    setFile(undefined); setDraft(""); setError(""); setSheet(""); setProgress(0); resetMapping();
  };
  return <>
    <Card title="Prepare your file" note={`Up to ${maxMiB} MiB`}>
      <p>Use a UTF-8 CSV, an Excel <code>.xlsx</code> workbook, or a flat Parquet table. Put unique column names on the first row and observations below it. Excel imports one worksheet at a time.</p>
      <ul className="import-guidance">
        <li>Include one timestamp column with values such as <code>2025-01-01T08:00:00+03:30</code> or <code>2025-01-01</code>. Excel date cells also work.</li>
        <li>Include at least one numeric column with plain numbers. Select optional group columns, such as a city or sensor, to keep independent series separate.</li>
        <li>Use one row per timestamp per group. Leave missing measurements blank and fill in every timestamp. Keep units in the column name or mapping. In Excel, paste formula results as values.</li>
      </ul>
      <pre className="import-example">{`timestamp,temperature,station
2025-01-01T08:00:00,7.3,Tehran
2025-01-01T09:00:00,,Tehran
2025-01-01T08:00:00,1.8,Tabriz`}</pre>
    </Card>
    <div className="panel">
      <label className={dragging ? "file-drop dragging" : "file-drop"}
        onDragOver={event => {event.preventDefault(); if (!waiting) setDragging(true);}}
        onDragLeave={() => setDragging(false)}
        onDrop={event => {
          event.preventDefault(); setDragging(false);
          if (event.dataTransfer.files.length > 1) setError("Choose one file at a time.");
          else choose(event.dataTransfer.files[0]);
        }}>
        <span className="drop-title">Choose or drop a dataset file</span>
        <input aria-label="Dataset file" type="file" accept=".csv,.xlsx,.parquet" disabled={waiting}
          onChange={event => {choose(event.target.files?.[0]); event.target.value = "";}}/>
        {file && <span className="hint">{file.name}</span>}
      </label>
      <div className="controls">
        {file?.name.toLowerCase().endsWith(".csv") && <Field label="CSV delimiter">
          <select value={separator} disabled={waiting} onChange={event => {setSeparator(event.target.value); resetMapping();}}>
            <Options options={[[",", "Comma"], [";", "Semicolon"], ["\t", "Tab"]]}/>
          </select>
        </Field>}
        {preview?.sheets && <Field label="Excel worksheet">
          <select value={sheet} disabled={waiting} onChange={event => setSheet(event.target.value)}>
            <Options options={preview.sheets.map(name => [name, name])}/>
          </select>
        </Field>}
      </div>
      <div className="actions">
        <RunButton disabled={!file || waiting} run={() => void loadPreview()}>Preview file</RunButton>
        {file && <button type="button" disabled={waiting} onClick={reset}>Clear file</button>}
      </div>
      {busy && <p className="status" role="status">{busy}{busy === "Uploading file…" ? ` ${Math.round(progress * 100)}%` : ""}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
    {preview && !preview.error && <Card title="File preview" note={`${preview.rows.toLocaleString()} rows · ${preview.columns.length} columns`}>
      <Table rows={preview.preview} limit={8}/>
      {preview.columns.length > 16 && <p className="hint">The preview shows the first 16 columns. All columns are available for mapping.</p>}
    </Card>}
    {preview && !preview.error && <form className="panel" onSubmit={event => event.preventDefault()}>
      <div className="controls">
        <Field label="Dataset ID"><input value={target} onChange={e => setTarget(e.target.value)}
          required maxLength={80} pattern={identifierPattern}/></Field>
        <Field label="Timestamp column"><select value={timeColumn} required onChange={event => {
          const name = event.target.value;
          setTimeColumn(name); setNumeric(numeric.filter(value => value !== name)); setGroups(groups.filter(value => value !== name));
        }}><option value="">Choose a timestamp</option>
          <Options options={preview.columns.map(name => [name, name])}/>
        </select></Field>
        <Field label="Sampling frequency (optional)"><input value={cadence} maxLength={30}
          placeholder="e.g. h, D, 15min" onChange={e => setCadence(e.target.value)}/></Field>
        <Field label="Custom timestamp format (optional)"><input value={format} maxLength={80}
          placeholder="%d/%m/%Y %H:%M" onChange={e => setFormat(e.target.value)}/></Field>
      </div>
      <Checks label="Numeric columns" names={preview.columns.filter(name => name !== timeColumn && !groups.includes(name))}
        selected={numeric} onChange={setNumeric}/>
      <Checks label="Group columns (optional)" names={preview.columns.filter(name => name !== timeColumn && !numeric.includes(name))}
        selected={groups} onChange={setGroups}/>
      {numeric.length > 0 && <details><summary>Measurement units (optional)</summary>
        <div className="controls">{numeric.map(name => <Field label={name} key={name}>
          <input value={units[name] ?? ""} maxLength={40} placeholder="e.g. °C" onChange={e => setUnits({...units, [name]: e.target.value})}/>
        </Field>)}</div>
      </details>}
      {preview.sheet && preview.sheet !== sheet && <p className="hint">Preview the newly selected sheet before importing.</p>}
      <div className="actions"><RunButton disabled={waiting || !timeColumn || numeric.length < 1 || numeric.length > 24
        || groups.length > 8 || Boolean(preview.sheet && preview.sheet !== sheet)} run={() => void save()}>Import file</RunButton></div>
    </form>}
  </>;
}
