import { useEffect, useRef, useState } from "react";
import type { Data } from "plotly.js";
import { Card, Chart, COLORS, DANGER, Field, formatted, line, Metrics, Options, RunButton, Scope, Variable, rows } from "./components";
import { call, continueInChat } from "./mcp";
import type { Result, Row, Selection, Update } from "./types";

const METHODS: [string, string][] = [
  ["zscore", "Z-score"], ["iqr", "Interquartile range"], ["rolling_zscore", "Rolling Z-score"],
  ["stl", "STL residuals"], ["isolation_forest", "Isolation Forest"],
];
const LABELS: [string, string][] = [
  ["unknown", "Unknown"], ["genuine_event", "Genuine event"], ["measurement_error", "Measurement error"],
];

export function Anomalies({ result, update, theme, busy }: {
  result: Result; update: Update; theme: string; busy: boolean;
}) {
  const params = result.parameters;
  const [scope, setScope] = useState((params.selection ?? {}) as Selection);
  const [method, setMethod] = useState(String(params.method ?? "zscore"));
  const [variable, setVariable] = useState(String(params.variable));
  const [threshold, setThreshold] = useState(String(params.threshold ?? ""));
  const [window, setWindow] = useState(Number(params.window ?? 24));
  const [period, setPeriod] = useState(Number(params.period ?? 24));
  const [contamination, setContamination] = useState(Number(params.contamination ?? .03));
  const [lags, setLags] = useState((params.lags as number[] | null)?.join(", ") ?? "");
  const [windows, setWindows] = useState((params.windows as number[] | null)?.join(", ") ?? "");
  const [markings, setMarkings] = useState<Record<string, string>>({});
  const [comment, setComment] = useState("");
  const [status, setStatus] = useState("");
  const [focus, setFocus] = useState<string>();
  const [context, setContext] = useState<Row[]>([]);
  const [page, setPage] = useState(0);
  const [pageData, setPageData] = useState<Row[]>([]);
  const [saving, setSaving] = useState(false);
  const request = useRef(0);

  const observed = rows(result, "series");
  const candidates = rows(result, "anomalies");
  const count = result.tables.anomalies?.total_rows ?? 0;
  const unit = result.dataset.units[String(params.variable)] ?? "";
  const pageSize = 12;
  useEffect(() => {
    let active = true;
    setPageData([]);
    if (count > 0) void call<{rows: Row[]}>("get_result", {
      result_id: result.result_id, table: "anomalies", limit: pageSize, offset: page * pageSize,
    }).then(response => {if (active) setPageData(response.rows);}).catch(error => {if (active) setStatus(String(error));});
    return () => {active = false;};
  }, [page, result.result_id, count]);
  const inspect = async (id: string) => {
    const token = ++request.current;
    setFocus(id);
    setContext([]);
    try {
      const response = await call<{rows: Row[]}>("app_anomaly_context", {
        result_id: result.result_id, observation_id: id,
      });
      if (token === request.current) setContext(response.rows);
    } catch (error) {
      if (token === request.current) setStatus(String(error));
    }
  };
  const marks: Data = {
    type: "scatter", mode: "markers", name: "Detected anomalies",
    x: candidates.map(row => row.timestamp), y: candidates.map(row => row.value),
    customdata: candidates.map(row => row.observation_id),
    marker: {color: DANGER, size: 7}, hovertemplate: "%{customdata}<br>%{x}<br>%{y}<extra></extra>",
  } as Data;
  const submit = async () => {
    setSaving(true);
    try {
      const saved = await call<Record<string, unknown>>("submit_feedback", {
        result_id: result.result_id, kind: "anomaly_classification", comment,
        decisions: Object.entries(markings).map(([observation_id, classification]) => ({observation_id, classification})),
      });
      setStatus(await continueInChat(saved));
    } catch (error) { setStatus(String(error)); }
    finally { setSaving(false); }
  };
  const list = (value: string) => value.trim() ? value.split(",").map(token => Number(token.trim())) : null;
  const run = () => void update("detect_anomalies", {
    variable, selection: scope, method, threshold: threshold ? Number(threshold) : null,
    window, period, contamination, lags: list(lags), windows: list(windows),
  });
  return <>
    <form className="panel" onSubmit={(event) => {event.preventDefault(); run();}}>
      <div className="controls">
        <Scope dataset={result.dataset} value={scope} onChange={setScope} allowAll={false}/>
        <Variable result={result} value={variable} onChange={setVariable}/>
        <Field label="Detection method"><select value={method} onChange={(e) => {
          setMethod(e.target.value); setThreshold("");
        }}><Options options={METHODS}/></select></Field>
        <Field label="Score threshold"><input type="number" step="any" min="0" placeholder="Method default"
          value={threshold} onChange={e => setThreshold(e.target.value)}/></Field>
        {["rolling_zscore", "isolation_forest"].includes(method) && <Field label="Rolling window">
          <input type="number" min="2" value={window} onChange={e => setWindow(Number(e.target.value))}/></Field>}
        {method === "stl" && <Field label="Seasonal period"><input type="number" min="2" value={period}
          onChange={e => setPeriod(Number(e.target.value))}/></Field>}
        {method === "isolation_forest" && <>
          <Field label="Training contamination"><input type="number" min=".001" max=".5" step=".001" value={contamination}
            onChange={e => setContamination(Number(e.target.value))}/></Field>
          <Field label="Lag features"><input placeholder="1, 2" value={lags} onChange={e => setLags(e.target.value)}/></Field>
          <Field label="Rolling features"><input placeholder="Default window" value={windows} onChange={e => setWindows(e.target.value)}/></Field>
        </>}
      </div>
      <div className="actions"><RunButton run={run} disabled={busy || saving
        || (result.dataset.groups.length > 0 && !Object.keys(scope.group ?? {}).length)}>Rerun detection</RunButton></div>
    </form>
    <Metrics entries={[
      ["Detected anomalies", count], ["Scored observations", result.summary.scored_observations as number],
      ["Score threshold", result.summary.threshold as number],
    ]}/>
    <Card title="Observations and flagged values" note={count > candidates.length
      ? `Showing the ${candidates.length} highest-scoring flags. The review table includes every flag.` : "Select a marker to inspect its neighbors."}>
      <Chart theme={theme} revision={result.result_id} title="Time series with anomaly markers" unit={unit}
        onPoint={id => void inspect(id)} traces={[
          line(observed, "value", "Observed", COLORS[0]), ...(observed.some(row => row.expected != null)
            ? [line(observed, "expected", "Reference", COLORS[1], true)] : []), marks,
        ]}/>
    </Card>
    <Card title="Anomaly scores" note="Scores are method-specific and uncalibrated.">
      <Chart theme={theme} revision={result.result_id} title="Scores and detection threshold" traces={[
        line(observed, "score", "Score", COLORS[3]), line(observed, "threshold", "Threshold", DANGER, true),
      ]}/>
    </Card>
    {focus && <Card title={`Context for ${focus}`}>
      {context.length ? <Chart title={`Observations near ${focus}`} theme={theme} revision={focus}
        unit={unit} traces={[line(context, "value", "Observed", COLORS[0]),
          {...marks, x: context.filter(r => r.observation_id === focus).map(r => r.timestamp),
            y: context.filter(r => r.observation_id === focus).map(r => r.value), customdata: [focus]} as Data]}/>
        : <p className="muted">Loading neighboring observations…</p>}
    </Card>}
    <Card title="Review anomalies">
      {count === 0 ? <p className="muted">No observations exceeded this threshold.</p> : <>
        <div className="table-scroll"><table><thead><tr>
          {["Anomaly", "Timestamp", "Observed", "Reference", "Score", "Review", "Classification"].map(label =>
            <th key={label} scope="col">{label}</th>)}
        </tr></thead><tbody>
          {pageData.map(row => {
            const id = String(row.observation_id);
            return <tr key={id}>
              <td><button className="link" type="button" onClick={() => void inspect(id)}>{id}</button></td>
              {["timestamp", "value", "expected", "score"].map(key => <td key={key}>{formatted(row[key])}</td>)}
              <td><input aria-label={`Review ${id}`} type="checkbox" checked={id in markings} onChange={(e) => {
                if (e.target.checked) setMarkings({...markings, [id]: "unknown"});
                else setMarkings(Object.fromEntries(Object.entries(markings).filter(([key]) => key !== id)));
              }}/></td>
              <td><select aria-label={`Classification for ${id}`} value={markings[id] ?? "unknown"}
                onChange={(e) => setMarkings({...markings, [id]: e.target.value})}><Options options={LABELS}/></select></td>
            </tr>;
          })}
        </tbody></table></div>
        {count > pageSize && <div className="actions">
          <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="hint">Page {page + 1} of {Math.ceil(count / pageSize)}</span>
          <button type="button" disabled={(page + 1) * pageSize >= count} onClick={() => setPage(page + 1)}>Next</button>
        </div>}
        <Field label="Review comment"><textarea value={comment} maxLength={1000} rows={2}
          onChange={(e) => setComment(e.target.value)}/></Field>
        <div className="actions"><button type="button" disabled={!Object.keys(markings).length || Object.keys(markings).length > 100 || busy || saving}
          onClick={() => void submit()}>{saving ? "Saving feedback…" : `Send feedback (${Object.keys(markings).length})`}</button></div>
      </>}
      {status && <p className="status" role="status">{status}</p>}
    </Card>
  </>;
}
