import { useState } from "react";
import { Card, Chart, Checks, COLORS, Field, line, Metrics, RunButton, Scope, Table, rows, Options } from "./components";
import { call, continueInChat } from "./mcp";
import type { Result, Selection, Update } from "./types";

const SERVICES = ["mean", "sum", "min", "max", "median", "std"];

export function Explorer({ result, update, theme, busy }: {
  result: Result; update: Update; theme: string; busy: boolean;
}) {
  const p = result.parameters;
  const [variables, setVariables] = useState(p.variables as string[]);
  const [selection, setSelection] = useState((p.selection ?? {}) as Selection);
  const [frequency, setFrequency] = useState(String(p.frequency ?? ""));
  const [method, setMethod] = useState(String(p.method ?? "mean"));
  const [window, setWindow] = useState(String(p.rolling_window ?? ""));
  const [range, setRange] = useState<[string, string]>();
  const [report, setReport] = useState("");
  const [saving, setSaving] = useState(false);
  const data = rows(result, "series");
  const statistics = rows(result, "statistics");
  const units = [...new Set(data.map(row => String(row.unit)))];
  const submitRange = async () => {
    const first = range?.[0] || (p.selection as Selection)?.start || result.dataset.time_start;
    const last = range?.[1] || (p.selection as Selection)?.end || result.dataset.time_end;
    setSaving(true);
    try {
      const entry = await call<Record<string, unknown>>("submit_feedback", {
        result_id: result.result_id, kind: "time_range", start: first, end: last,
      });
      setReport(await continueInChat(entry));
    } catch (error) { setReport(String(error)); }
    finally { setSaving(false); }
  };
  const run = () => void update("explore_series", {variables, selection, frequency: frequency.trim() || null,
    method, rolling_window: window ? Number(window) : null});
  return <>
    <form className="panel" onSubmit={(event) => {event.preventDefault(); run();}}>
      <Checks label="Variables" names={result.dataset.numerical} selected={variables} onChange={setVariables}/>
      <div className="controls">
        <Scope dataset={result.dataset} value={selection} onChange={setSelection}/>
        {result.dataset.time_kind === "timestamp" && <>
          <Field label="Resample frequency"><input placeholder="Original (e.g. D or MS)" value={frequency}
            onChange={(e) => setFrequency(e.target.value)}/></Field>
          <Field label="Aggregation method"><select value={method} onChange={(e) => setMethod(e.target.value)}>
            <Options options={SERVICES.map(name => [name, name])}/>
          </select></Field>
        </>}
        <Field label="Rolling mean window"><input type="number" min="2" max="10000" placeholder="Off"
          value={window} onChange={(e) => setWindow(e.target.value)}/></Field>
      </div>
      <div className="actions"><RunButton disabled={busy || !variables.length} run={run}>Update view</RunButton></div>
    </form>
    <Metrics entries={[
      ["Observation rows", result.summary.rows as number], ["Chart series", result.summary.series_count as number],
      ["Displayed points", data.length],
    ]}/>
    {units.map(unit => {
      const same = data.filter(row => row.unit === unit);
      const labels = [...new Set(same.map(row => String(row.series_label)))];
      return <Card key={unit} title={unit ? `Observations · ${unit}` : "Observations"}>
        <Chart theme={theme} revision={result.result_id} title="Interactive time series" unit={unit}
          onRange={setRange} traces={labels.flatMap((label, index) => {
            const points = same.filter(row => row.series_label === label);
            const color = COLORS[index % COLORS.length];
            return [line(points, "value", label, color), ...(p.rolling_window
              ? [line(points, "rolling", `${label} rolling mean`, color, true)] : [])];
          })}/>
      </Card>;
    })}
    {result.dataset.time_kind === "timestamp" && <div className="panel">
      <div className="actions"><button type="button" disabled={saving || busy} onClick={() => void submitRange()}>
        {saving ? "Saving selection…" : "Send selected range"}</button>
        <span className="hint">{range ? `${range[0]} → ${range[1]}` : "Zoom the chart to select a narrower range."}</span>
      </div>
      {report && <p className="status" role="status">{report}</p>}
    </div>}
    <Card title="Summary statistics"><Table rows={statistics}/></Card>
  </>;
}
