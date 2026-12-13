import { useState, useSyncExternalStore, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Data, Layout, ScatterData } from "plotly.js";
import { Chart, Table, line, number } from "../src/components";
import type { Row } from "../src/types";
import examples from "./air-passengers.json";

const widgets = {
  import: {
    title: "Import Dataset", label: "Import", action: "Open import example",
    description: "Preview the AirPassengers CSV, map its columns, and see the IDs registration returns. The installed widget also accepts Excel, Parquet, and historical Open-Meteo data.",
    task: "Preview the bundled CSV, map the timestamp and measurement, and register the sample.",
  },
  explorer: {
    title: "Time Series Explorer", label: "Explorer", action: "Open explorer example",
    description: "Zoom into the passenger series and overlay a 12-month rolling mean to see growth through the seasonal peaks.",
    task: "Switch to 1958–1960 and toggle the rolling mean. Drag across the chart to zoom and double-click to reset.",
  },
  statistics: {
    title: "Statistical Analysis Dashboard", label: "Statistics", action: "Open decomposition example",
    description: "Separate trend, seasonality, and residuals. Compare the original and log scales to see how the seasonal swings change.",
    task: "Compare the original and natural-log views. Both use robust STL with a seasonal period of 12 months.",
  },
  anomalies: {
    title: "Anomaly Inspector", label: "Anomalies", action: "Open anomaly example",
    description: "Review months flagged by the STL residual method. Inspect a point and its neighboring months.",
    task: "Click a flagged point or choose a month from the list. Compare its observed count with the fitted reference.",
  },
  forecasting: {
    title: "Forecasting and Model Comparison", label: "Forecasting", action: "Open forecasting example",
    description: "Compare AutoETS, SeasonalNaive, and Naive against three held-out years, then look ahead to 1961.",
    task: "Compare the models on 1958, 1959, or 1960. Switch to the forecast to examine predictions for 1961.",
  },
};

type Widget = keyof typeof widgets;
type Replay = { tool: string; request: object; reply: { result_id: string }; launch: object; tables: Record<string, Row[]> };
const ids = Object.keys(widgets) as Widget[];
const UNIT = "thousand passengers";
const teal = "#067c71";
const dark = "#192e3b";
const pink = "#a43763";
const plum = "#6550a1";
const rust = "#9e5318";
const darkTraceColors: Record<string, string> = {
  [teal]: "#83dfc3", [dark]: "#e2edf2", [pink]: "#ff90b6", [plum]: "#c7b2ff", [rust]: "#ffbd88",
};

function subscribeTheme(listener: () => void) {
  document.addEventListener("toolbox-theme-change", listener);
  return () => document.removeEventListener("toolbox-theme-change", listener);
}

function getTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

function darkTrace(trace: Data): Data {
  const scatter = trace as Partial<ScatterData>;
  const line = scatter.line?.color;
  const marker = scatter.marker?.color;
  return {
    ...scatter,
    ...(typeof line === "string" && {line: {...scatter.line, color: darkTraceColors[line] ?? line}}),
    ...(typeof marker === "string" && {marker: {...scatter.marker, color: darkTraceColors[marker] ?? marker}}),
  } as Data;
}
const formatMonth = (stamp: unknown) => String(stamp).slice(0, 7);
const link = (id: Widget) => "./air-passengers/index.html?widget=" + id;

function Plot({ title, traces, preview = false, unit = UNIT, height, onPoint }: {
  title: string; traces: Data[]; preview?: boolean; unit?: string; height?: number;
  onPoint?: (id: string) => void;
}) {
  const theme = useSyncExternalStore(subscribeTheme, getTheme);
  const grid = theme === "dark" ? "#345057" : "#e3e9e9";
  const axis = { gridcolor: grid, zerolinecolor: grid, automargin: true };
  const layout: Partial<Layout> = {
    font: { color: theme === "dark" ? "#c6d9dc" : "#425762", family: "system-ui, sans-serif", size: preview ? 10 : 12 },
    margin: preview ? {t: 8, b: 28, l: 34, r: 10} : {t: 12, b: 40, l: 52, r: 20},
    xaxis: axis,
    yaxis: { ...axis, ...(preview || !unit ? {} : { title: { text: unit } }) },
    showlegend: traces.length > 1,
    legend: { orientation: "h", x: 0, y: 1.11 },
  };
  return <Chart title={title} theme={theme} traces={theme === "dark" ? traces.map(darkTrace) : traces} revision={title}
    height={height ?? (preview ? 155 : 312)} layout={layout} onPoint={onPoint} />;
}

function Panel({ title, children }: {title: string; children: ReactNode}) {
  return <section className="plot-panel"><h3>{title}</h3>{children}</section>;
}

function Switch<T extends string>({ label, choices, value, change }: {
  label: string; choices: [T, string][]; value: T; change: (next: T) => void;
}) {
  return <div className="switch" role="group" aria-label={label}>{choices.map(([key, text]) =>
    <button key={key} type="button" aria-pressed={value === key} onClick={() => change(key)}>{text}</button>)}</div>;
}

function Code({ value }: {value: unknown}) {
  return <pre><code>{JSON.stringify(value, null, 2)}</code></pre>;
}

function Trace({ run, tool, children }: {run: Replay; tool: string; children?: ReactNode}) {
  return <details className="trace">
    <summary>Inspect the MCP calls and result ID</summary>
    <ol>
      <li><strong><code>{run.tool}</code></strong> runs the analysis and returns a summary and <code>result_id</code>.
        <div className="payloads"><div><h4>Arguments</h4><Code value={run.request}/></div><div><h4>Response</h4><Code value={run.reply}/></div></div>
      </li>
      <li><strong><code>{tool}</code></strong> opens the widget with that ID. If the model chooses a different opener, the server still uses the dashboard that matches the saved analysis. The host can fetch the HTML resource separately.
        <div className="payloads"><div><h4>Arguments</h4><Code value={{result_id: run.reply.result_id}}/></div><div><h4>Launch payload</h4><Code value={run.launch}/></div></div>
      </li>
      <li><strong><code>app_payload</code></strong> loads the chart tables for the same ID. The widget receives the rows through the MCP host.
        <Code value={{result_id: run.reply.result_id, tables: Object.fromEntries(Object.entries(run.tables).map(([key, values]) => [key, values.length]))}}/>
      </li>
      {children}
    </ol>
  </details>;
}

const importRun = examples.imported;
function ImportExample({ preview = false }: {preview?: boolean}) {
  const [stage, setStage] = useState<"file" | "preview" | "registered">("file");
  const [timestamp, setTimestamp] = useState("");
  const [numeric, setNumeric] = useState(false);
  if (preview) return <div className="import-preview">
    <div className="file-meta"><strong>air-passengers.csv</strong><span>144 rows</span></div>
    <Table rows={importRun.preview.preview} limit={3} />
  </div>;
  return <>
    <div className="demo-frame">
      <div className="file-meta"><div><strong>air-passengers.csv</strong><p>UTF-8 CSV · 144 monthly observations</p></div><a className="under" href="../assets/air-passengers.csv" download>Download sample</a></div>
      {stage === "file" && <button className="button primary" onClick={() => setStage("preview")}>Preview CSV</button>}
      {stage === "preview" && <>
        <Table rows={importRun.preview.preview} />
        <div className="control-row">
          <label>Timestamp <select value={timestamp} onChange={e => setTimestamp(e.target.value)}><option value="">Choose a column</option><option value="date">date</option></select></label>
          <label className="check"><input type="checkbox" checked={numeric} onChange={e => setNumeric(e.target.checked)}/> Use value as measurement</label>
        </div>
        <button className="button primary" disabled={!timestamp || !numeric} onClick={() => setStage("registered")}>Register sample</button>
      </>}
      {stage === "registered" && <div className="registered" role="status">
        <h3>Registration response</h3>
        <p>The real server stored the source file and the dataset snapshot. This replay displays the IDs from that run.</p>
        <Code value={{dataset_id: importRun.dataset_id, version_id: importRun.version_id, rows: importRun.rows}}/>
        <a className="button primary" href="?widget=explorer">Explore this dataset</a>
        <button className="button" onClick={() => {setStage("file"); setTimestamp(""); setNumeric(false);}}>Start again</button>
      </div>}
    </div>
    <details className="trace"><summary>Inspect the upload and registration calls</summary>
      <ol>
        <li><code>open_import</code> opens the file picker in the conversation.</li>
        <li><code>start_file_upload</code> returns a <code>draft_id</code>. The widget sends the bytes using <code>append_file_upload</code> and calls <code>preview_file_upload</code> for sample rows and suggested columns.</li>
        <li><code>import_uploaded_file</code> registers the selected schema and returns a <code>dataset_id</code> and <code>version_id</code>.
          <Code value={{draft_id: importRun.draft_id, dataset_id: importRun.dataset_id, mapping: importRun.mapping}}/>
        </li>
      </ol>
    </details>
  </>;
}

function ExplorerExample({ preview = false }: {preview?: boolean}) {
  const [range, setRange] = useState<"full" | "late">("full");
  const [rolling, setRolling] = useState(true);
  const run = examples.explorer[range];
  const data = run.tables.series;
  const traces = [line(data, "value", "Observed", dark), ...(rolling ? [line(data, "rolling", "12-month mean", teal, true)] : [])];
  return <>
    {!preview && <div className="control-row">
      <Switch label="Date range" choices={[["full", "1949–1960"], ["late", "1958–1960"]]} value={range} change={setRange}/>
      <label className="check"><input type="checkbox" checked={rolling} onChange={e => setRolling(e.target.checked)}/> Show rolling mean</label>
    </div>}
    <Panel title="Monthly passengers"><Plot key={range} preview={preview} title="Passenger counts over time" traces={traces}/></Panel>
    {!preview && <Trace run={run} tool="open_explorer"/>}
  </>;
}

const components = [
  ["Observed", "value", dark], ["Trend", "trend", teal],
  ["Seasonal", "seasonal", rust], ["Residual", "residual", plum],
] as const;
function StatisticsExample({ preview = false }: {preview?: boolean}) {
  const [scale, setScale] = useState<"original" | "log">("original");
  const run = examples.statistics[scale];
  return <>
    {!preview && <div className="control-row">
      <Switch label="Scale" choices={[["original", "Original scale"], ["log", "Log scale"]]} value={scale} change={setScale}/>
      <span className="subtle">Robust STL · period 12 months</span>
    </div>}
    <div className="plot-grid">{components.map(([label, key, color]) => <Panel title={label} key={key}>
      <Plot key={scale} preview={preview} height={preview ? 114 : 210} title={label}
        unit={scale === "log" ? "log count" : UNIT} traces={[line(run.tables.series, key, label, color)]}/>
    </Panel>)}</div>
    {!preview && <><p className="finding">{scale === "original"
      ? "The seasonal swings grow in absolute passenger counts as the series rises. Each chart has its own vertical scale."
      : "On the log scale, seasonal swings are more consistent over time. The server creates a derived dataset version before fitting STL again."}</p>
      <Trace run={run} tool="open_statistics"/></>}
  </>;
}

const flags = examples.anomalies.tables.anomalies;
function AnomalyExample({ preview = false }: {preview?: boolean}) {
  const [id, setId] = useState<string>(flags[0].observation_id);
  const run = examples.anomalies;
  const selected = flags.find(row => row.observation_id === id) ?? flags[0];
  const data = run.tables.series;
  const index = data.findIndex(row => row.observation_id === selected.observation_id);
  const neighborhood = data.slice(Math.max(0, index - 12), index + 13);
  const markers = (subset: typeof flags): Data => ({
    type: "scatter", mode: "markers", name: "Flagged",
    x: subset.map(row => row.timestamp), y: subset.map(row => row.value),
    customdata: subset.map(row => row.observation_id), marker: {color: pink, size: 8},
  } as Data);
  return <>
    <Panel title="Flagged observations"><Plot preview={preview} title="Monthly passengers with STL anomaly flags"
      traces={[line(data, "value", "Observed", dark), markers(flags)]} onPoint={preview ? undefined : setId}/></Panel>
    {!preview && <>
      <div className="control-row"><label>Flagged month <select value={id} onChange={e => setId(e.target.value)}>
        {flags.map(row => <option key={row.observation_id} value={row.observation_id}>{formatMonth(row.timestamp)} · score {number(row.score)}</option>)}
      </select></label><span className="subtle">{flags.length} flags · threshold 3.5</span></div>
      <Panel title={"Neighbors of " + formatMonth(selected.timestamp)}>
        <Plot key={id} height={250} title="Anomaly context" traces={[line(neighborhood, "value", "Observed", dark),
          line(neighborhood, "expected", "STL reference", teal, true), markers([selected])]}/>
        <p className="finding">Observed {number(selected.value)} thousand passengers · reference {number(selected.expected)} thousand · score {number(selected.score)}. The flag is a candidate for review.</p>
      </Panel>
      <Trace run={run} tool="open_anomalies"><li><code>app_anomaly_context</code> requests the neighbors of <code>{selected.observation_id}</code> from the saved result. The demo reconstructs this excerpt from the exported rows.</li></Trace>
    </>}
  </>;
}

const models = ["AutoETS", "SeasonalNaive", "Naive"] as const;
type Model = typeof models[number];
const modelColors = {AutoETS: teal, SeasonalNaive: rust, Naive: plum};
function ForecastExample({ preview = false }: {preview?: boolean}) {
  const [mode, setMode] = useState<"backtest" | "forecast">("backtest");
  const [fold, setFold] = useState(1);
  const [model, setModel] = useState<Model>("AutoETS");
  const backtest = examples.backtest;
  const forecast = examples.forecast;
  const run = examples[mode];
  const heldout = backtest.tables.predictions.filter(row => row.fold === fold);
  const future = forecast.tables.forecast;
  const visible = preview ? ["AutoETS", "SeasonalNaive"] as const : [model];
  const traces: Data[] = mode === "backtest"
    ? [line(heldout.filter(row => row.model === "AutoETS"), "actual", "Actual", dark),
      ...visible.map(name => line(heldout.filter(row => row.model === name), "prediction", name, modelColors[name], true))]
    : [line(forecast.tables.history.slice(-36), "value", "History", dark),
      line(future.filter(row => row.model === model), "prediction", model, modelColors[model], true)];
  const metrics = backtest.tables.fold_metrics.filter(row => row.fold === fold)
    .sort((a, b) => a.mae - b.mae);
  return <>
    {!preview && <div className="control-row">
      <Switch label="Evaluation mode" choices={[["backtest", "Held-out years"], ["forecast", "1961 forecast"]]} value={mode} change={setMode}/>
      {mode === "backtest" && <label>Test year <select value={fold} onChange={e => setFold(Number(e.target.value))}>
        {[1, 2, 3].map(n => <option key={n} value={n}>{1957 + n}</option>)}
      </select></label>}
      <label>Model <select value={model} onChange={e => setModel(e.target.value as Model)}>
        {models.map(name => <option key={name}>{name}</option>)}
      </select></label>
    </div>}
    <Panel title={mode === "backtest" ? "Held-out year · " + (1957 + fold) : "12 months ahead · 1961"}>
      <Plot key={mode + fold} preview={preview} title="Observed passenger counts and model predictions" traces={traces}/>
    </Panel>
    {!preview && <>{mode === "backtest" && <Panel title="Error on this test year">
      <Table rows={metrics} fields={["model", "mae", "rmse"]}/>
      <p className="finding">Lower is better. SeasonalNaive leads in 1958, while AutoETS has the lowest mean absolute error across all three folds.</p>
    </Panel>}<Trace run={run} tool="open_forecasting"/></>}
  </>;
}

const demos = { import: ImportExample, explorer: ExplorerExample, statistics: StatisticsExample,
  anomalies: AnomalyExample, forecasting: ForecastExample };

function Gallery() {
  const featured = widgets.statistics;
  return <>
    <article className="featured">
      <div><h3>{featured.title}</h3><p>{featured.description}</p><a className="under" href={link("statistics")}>{featured.action}</a></div>
      <div className="preview"><StatisticsExample preview/></div>
    </article>
    <div className="gallery-grid">{ids.filter(id => id !== "statistics").map(id => {
      const widget = widgets[id];
      const Demo = demos[id];
      return <article className="gallery-item" key={id}>
        <header><h3>{widget.title}</h3><p>{widget.description}</p></header>
        <div className="preview"><Demo preview/></div>
        <a className="under" href={link(id)}>{widget.action}</a>
      </article>;
    })}</div>
  </>;
}

function Example({ widget }: {widget: Widget}) {
  const Demo = demos[widget];
  return <>
    <p className="eyebrow">AirPassengers browser demo</p>
    <h1>{widgets[widget].title}</h1>
    <p className="lede">{widgets[widget].task}</p>
    <p className="subtle">Recorded Toolbox results. Interactions run in this browser.</p>
    <nav className="demo-nav" aria-label="Widget examples">
      {ids.map(id => <a key={id} href={"?widget=" + id} aria-current={id === widget ? "page" : undefined}>{widgets[id].label}</a>)}
    </nav>
    <div className="demo-widget"><Demo/></div>
    <p className="example-next"><a className="under" href="../question-to-dashboard.html">Follow the complete tool-call walkthrough</a></p>
  </>;
}

const gallery = document.getElementById("widget-gallery");
if (gallery) createRoot(gallery).render(<Gallery/>);
const example = document.getElementById("widget-example");
if (example) {
  const requested = new URLSearchParams(location.search).get("widget");
  const widget = ids.find(id => id === requested) ?? "statistics";
  document.title = widgets[widget].title + " · Time Series Toolbox";
  createRoot(example).render(<Example widget={widget}/>);
}
