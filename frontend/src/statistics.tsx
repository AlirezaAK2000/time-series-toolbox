import { useState } from "react";
import type { Data, Layout } from "plotly.js";
import {
  Card, Chart, Checks, COLORS, Field, line, Metrics, Options, RunButton, Scope, Table, Variable, rows,
} from "./components";
import type { Result, Selection, Update, Value } from "./types";

const METHODS = {
  descriptive: ["Descriptive statistics", "get_statistics"],
  quality: ["Data quality", "check_data_quality"],
  trend: ["Linear trend", "analyze_trend"],
  rolling: ["Rolling statistics", "rolling_statistics"],
  stl: ["STL decomposition", "decompose_series"],
  autocorrelation: ["ACF and PACF", "analyze_autocorrelation"],
  seasonality: ["Seasonality and periodogram", "detect_seasonality"],
  stationarity: ["Stationarity tests", "test_stationarity"],
  correlation: ["Correlation matrix", "analyze_correlation"],
  lagged_correlation: ["Lagged cross-correlation", "analyze_lagged_correlation"],
  temporal_heatmap: ["Weekday × hour", "temporal_heatmap"],
  changepoints: ["Change points (PELT)", "detect_changepoints"],
} as const;

type Kind = keyof typeof METHODS;
const AXIS: Partial<Layout> = { xaxis: {title: { text: "Lag (observations)" }, automargin: true}};
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function StatisticalPlots({ result, theme }: {result: Result; theme: string}) {
  const view = result.result_type as Kind;
  const series = rows(result, "series");
  const lags = rows(result, "lags");
  const unit = result.dataset.units[String(result.parameters.variable)] ?? "";
  const draw = (title: string, traces: Data[], layout?: Partial<Layout>, yUnit?: string) =>
    <Card title={title}><Chart theme={theme} revision={result.result_id} title={title}
      traces={traces} layout={layout} unit={yUnit}/></Card>;
  const bars = (field: string, name: string, color: string): Data => ({
    type: "bar", name, x: lags.map(r => Number(r.lag)), y: lags.map(r => r[field] == null ? null : Number(r[field])),
    marker: {color},
  });
  const curves = (...keys: string[]) => keys.map((key, index) =>
    line(series, key, key === "value" ? "Observed" : key, COLORS[index % COLORS.length]));
  switch (view) {
    case "descriptive": {
      const stats = rows(result, "statistics");
      const histogram = rows(result, "histogram");
      const groupKey = (row: typeof stats[number]) =>
        [row.variable, ...result.dataset.groups.map(k => row[`group:${k}`])].map(value => value ?? "(missing)").join(" · ");
      const labels = [...new Set(histogram.map(groupKey))];
      return <>
        <Card title="Descriptive statistics"><Table rows={stats}/></Card>
        {histogram.length > 0 && draw("Distributions", labels.slice(0, 12).map((label, index) => {
          const subset = histogram.filter(row => groupKey(row) === label);
          return {type: "bar", name: label, x: subset.map(row => (Number(row.low) + Number(row.high)) / 2),
            y: subset.map(row => Number(row.count)), width: subset.map(row => Number(row.high) - Number(row.low)),
            opacity: .63, visible: index < 3 ? true : "legendonly"} as Data;
        }), { barmode: "overlay" }, "Count")}
        {stats.some(r => r.valid) && draw("Box plots", stats.filter(r => r.valid).slice(0, 24).map(row => ({
          type: "box", name: groupKey(row), q1: [Number(row.q25)], median: [Number(row.median)],
          q3: [Number(row.q75)], lowerfence: [Number(row.lower_fence)], upperfence: [Number(row.upper_fence)],
          showlegend: false, boxpoints: false,
        } as Data)))}
      </>;
    }
    case "quality":
      return <>
        <Card title="Data quality by independent series"><Table rows={rows(result, "quality")}/></Card>
        <Card title="Missing timestamp ranges"><Table rows={rows(result, "missing_ranges")}/></Card>
        <Card title="Duplicate timestamps"><Table rows={rows(result, "duplicate_timestamps")}/></Card>
      </>;
    case "trend":
      return <><Metrics entries={[
        ["Slope per day", result.summary.slope_per_day as number], ["R²", result.summary.r_squared as number],
        ["OLS p-value", result.summary.p_value as number],
      ]}/>{draw("Observed and fitted trend", curves("value", "trend"), undefined, unit)}
      <p className="hint">{String(result.summary.inference_note)}</p></>;
    case "rolling":
      return draw("Trailing statistics", curves("value", "mean", "median", "min", "max", "std"), undefined, unit);
    case "stl":
      return <div className="grid-two">
        {["value", "trend", "seasonal", "residual"].map((key, i) => <Card title={["Observed", "Trend", "Seasonal", "Residual"][i]} key={key}>
          <Chart title={key} theme={theme} revision={result.result_id} height={230}
            unit={unit} traces={[line(series, key, key, COLORS[i])]}/>
        </Card>)}
      </div>;
    case "autocorrelation": {
      const bound = Number(result.summary.reference_95);
      const ref = [bound, -bound].map(y => ({type: "line", xref: "paper", x0: 0, x1: 1, y0: y, y1: y,
        line: {dash: "dot", color: "#7d8ca6"}})) as Layout["shapes"];
      return <>
        {draw("Autocorrelation", [bars("acf", "ACF", COLORS[0])], {...AXIS, shapes: ref})}
        {draw("Partial autocorrelation", [bars("pacf", "PACF", COLORS[1])], {...AXIS, shapes: ref})}
      </>;
    }
    case "seasonality": {
      const spectrum = rows(result, "spectrum");
      return <>
        <Metrics entries={[["Dominant period (observations)", result.summary.dominant_period_observations as number]]}/>
        {draw("Periodogram", [{type: "scatter", mode: "lines", x: spectrum.map(r => r.period),
          y: spectrum.map(r => r.power)} as Data], {xaxis: {title: {text: "Period (observations)"}}}, "Spectral power")}
        {draw("Detrended autocorrelation", [bars("acf", "ACF", COLORS[1])], AXIS)}
      </>;
    }
    case "stationarity":
      return <Card title="Stationarity test results"><Table rows={rows(result, "tests")}/>
        {(result.summary.warnings as string[] ?? []).map(note => <p className="hint" key={note}>{note}</p>)}
      </Card>;
    case "correlation": {
      const matrix = rows(result, "matrix");
      const variables = [...new Set(matrix.map(row => row.x))];
      const coefficients = variables.map(y => variables.map(x =>
        matrix.find(r => r.x === x && r.y === y)?.correlation ?? null));
      return <>
        {draw("Correlation matrix", [{type: "heatmap", x: variables, y: variables, z: coefficients,
          zmin: -1, zmax: 1, colorscale: [[0, "#3670c2"], [.5, "#f5f6fa"], [1, "#be475b"]],
          texttemplate: "%{z:.2f}", hoverongaps: false,
        } as Data])}
        <Card title="Aligned observation pairs"><Table rows={matrix}/></Card>
      </>;
    }
    case "lagged_correlation":
      return <>{draw("Lagged Pearson correlation", [bars("correlation", "Correlation", COLORS[0])], AXIS)}
        <p className="hint">{String(result.summary.positive_lag)}</p>
        <Card title="Lag estimates"><Table rows={lags}/></Card></>;
    case "temporal_heatmap": {
      const pairs = rows(result, "heatmap");
      const hours = Array.from({length: 24}, (_, hour) => hour);
      const z = WEEKDAYS.map((_, day) => hours.map(hour =>
        pairs.find(row => row.day === day && row.hour === hour)?.mean ?? null));
      return draw("Mean by weekday and hour", [{type: "heatmap", z, x: hours, y: WEEKDAYS,
        colorscale: "Viridis", hoverongaps: false} as Data], {yaxis: {autorange: "reversed"}});
    }
    case "changepoints": {
      const changes = rows(result, "changes");
      const shapes = changes.map(r => ({type: "line", x0: r.timestamp, x1: r.timestamp, y0: 0, y1: 1, yref: "paper",
        line: {color: "#e45362", dash: "dash"}})) as Layout["shapes"];
      return <>
        <Metrics entries={[["Change points", result.summary.change_count as Value]]}/>
        {draw("Detected segment boundaries", curves("value"), {shapes}, unit)}
        <Card title="Segment statistics"><Table rows={rows(result, "segments")}/></Card>
        <Card title="Detected changes"><Table rows={changes}/></Card>
      </>;
    }
  }
}

export function Statistics({ result, update, theme, busy }: {
  result: Result; update: Update; theme: string; busy: boolean;
}) {
  const params = result.parameters;
  const names = result.dataset.numerical;
  const [kind, setKind] = useState<Kind>(result.result_type as Kind);
  const [scope, setScope] = useState((params.selection ?? {}) as Selection);
  const [variable, setVariable] = useState(String(params.variable ?? (params.variables as string[] | undefined)?.[0] ?? names[0]));
  const [other, setOther] = useState(String(params.other_variable ?? names[1] ?? names[0]));
  const [variables, setVariables] = useState((params.variables ?? names.slice(0, 2)) as string[]);
  const [period, setPeriod] = useState(Number(params.period ?? 24));
  const [window, setWindow] = useState(Number(params.window ?? 7));
  const [lags, setLags] = useState(Number(params.lags ?? params.max_lag ?? 24));
  const [maxPeriod, setMaxPeriod] = useState(Number(params.max_period ?? 168));
  const [method, setMethod] = useState(String(params.method ?? "pearson"));
  const [regression, setRegression] = useState(String(params.regression ?? "c"));
  const [penalty, setPenalty] = useState(Number(params.penalty ?? 10));
  const [cost, setCost] = useState(String(params.cost ?? "l2"));
  const [segment, setSegment] = useState(Number(params.min_segment ?? 8));
  const [jump, setJump] = useState(Number(params.jump ?? 1));
  const [robust, setRobust] = useState(Boolean(params.robust ?? true));
  const many = ["descriptive", "correlation", "quality"].includes(kind);
  const allGroups = kind === "descriptive" || kind === "quality";
  const run = () => {
    const base = {selection: scope, ...(many ? {variables} : {variable})};
    const options = {
      stl: {period, robust}, rolling: {window}, autocorrelation: {lags}, seasonality: {max_period: maxPeriod},
      correlation: {method}, stationarity: {regression}, lagged_correlation: {other_variable: other, max_lag: lags},
      changepoints: {penalty, cost, min_segment: segment, jump},
    };
    void update(METHODS[kind][1], {...base, ...options[kind as keyof typeof options]});
  };
  const n = (label: string, value: number, setter: (value: number) => void, min = 1, step = 1) =>
    <Field label={label}><input type="number" value={value} min={min} step={step} onChange={(e) => setter(Number(e.target.value))}/></Field>;
  return <>
    <form className="panel" onSubmit={(event) => {event.preventDefault(); run();}}>
      <div className="controls">
        <Field label="Analysis"><select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
          <Options options={Object.entries(METHODS).map(([key, [title]]) => [key, title])}/>
        </select></Field>
        <Scope dataset={result.dataset} value={scope} onChange={setScope} allowAll={allGroups}/>
        {!many && <Variable result={result} value={variable} onChange={setVariable}/>}
        {kind === "lagged_correlation" && <Variable result={result} value={other} onChange={setOther} label="Second variable"/>}
        {kind === "stl" && <>
          {n("Seasonal period", period, setPeriod, 2)}
          <label className="check"><input type="checkbox" checked={robust} onChange={(e) => setRobust(e.target.checked)}/> Robust fit</label>
        </>}
        {kind === "rolling" && n("Window", window, setWindow, 2)}
        {(kind === "autocorrelation" || kind === "lagged_correlation") && n("Maximum lag", lags, setLags)}
        {kind === "seasonality" && n("Maximum candidate period", maxPeriod, setMaxPeriod, 3)}
        {kind === "stationarity" && <Field label="Deterministic terms"><select value={regression}
          onChange={(e) => setRegression(e.target.value)}><Options options={[["c", "Constant"], ["ct", "Constant and trend"]]}/></select></Field>}
        {kind === "correlation" && <Field label="Method"><select value={method} onChange={(e) => setMethod(e.target.value)}>
          <Options options={[["pearson", "Pearson"], ["spearman", "Spearman"]]}/></select></Field>}
        {kind === "changepoints" && <>
          {n("Penalty", penalty, setPenalty, .01, .01)}{n("Minimum segment", segment, setSegment, 2)}
          {n("Search stride", jump, setJump)}
          <Field label="Cost"><select value={cost} onChange={(e) => setCost(e.target.value)}>
            <Options options={[["l1", "L1"], ["l2", "L2"], ["rbf", "RBF"]]}/></select></Field>
        </>}
      </div>
      {many && <Checks label="Variables" names={names} selected={variables} onChange={setVariables}/>}
      <div className="actions"><RunButton run={run} disabled={
        busy || (!allGroups && result.dataset.groups.length > 0 && !Object.keys(scope.group ?? {}).length)
        || (many && variables.length < (kind === "correlation" ? 2 : 1))
      }>Run analysis</RunButton></div>
    </form>
    <StatisticalPlots result={result} theme={theme}/>
  </>;
}
