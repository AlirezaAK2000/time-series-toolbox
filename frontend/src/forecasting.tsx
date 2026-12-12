import { useState } from "react";
import type { Data } from "plotly.js";
import { Card, Chart, Checks, COLORS, Field, line, Metrics, Options, RunButton, Scope, Table, Variable, rows } from "./components";
import { call, continueInChat } from "./mcp";
import type { Result, Row, Selection, Update } from "./types";

const MODELS = ["Naive", "SeasonalNaive", "AutoARIMA", "AutoETS", "AutoTheta", "LightGBM"];
const MODE_OPTIONS: [string, string][] = [["forecast", "New forecast"], ["backtest", "Model backtest"]];

function predicted(points: Row[], models: string[], intervals: boolean): Data[] {
  return models.flatMap((model, index) => {
    const data = points.filter(r => r.model === model);
    const color = COLORS[index % COLORS.length];
    const bands: Data[] = intervals && data.some(r => r.lower != null && r.upper != null) ? [
      { ...line(data, "lower", `${model} lower`, color), line: {width: 0}, showlegend: false,
        hoverinfo: "skip", legendgroup: model } as Data,
      { ...line(data, "upper", `${model} interval`, color), line: {width: 0}, showlegend: false,
        fill: "tonexty", fillcolor: `${color}29`, hoverinfo: "skip", legendgroup: model } as Data,
    ] : [];
    return [...bands, { ...line(data, "prediction", model, color), legendgroup: model } as Data];
  });
}

export function Forecasting({ result, update, theme, busy }: {
  result: Result; update: Update; theme: string; busy: boolean;
}) {
  const params = result.parameters;
  const [scope, setScope] = useState((params.selection ?? {}) as Selection);
  const [variable, setVariable] = useState(String(params.variable));
  const [horizon, setHorizon] = useState(Number(params.horizon ?? 7));
  const [period, setPeriod] = useState(Number(params.period ?? 7));
  const [level, setLevel] = useState(String(params.level ?? ""));
  const [mode, setMode] = useState(result.result_type === "backtest" ? "backtest" : "forecast");
  const [folds, setFolds] = useState(Number(params.folds ?? 3));
  const [step, setStep] = useState(String(params.step ?? ""));
  const [lags, setLags] = useState((params.lags as number[] | null)?.join(", ") ?? "");
  const [windows, setWindows] = useState((params.windows as number[] | null)?.join(", ") ?? "");
  const [exogenous, setExogenous] = useState((params.exogenous as string[] | null)?.join(", ") ?? "");
  const [futureDataset, setFutureDataset] = useState(String(params.future_dataset_id ?? ""));
  const [futureVersion, setFutureVersion] = useState(String(params.future_version_id ?? ""));
  const [knownFuture, setKnownFuture] = useState(Boolean(params.known_future_exog));
  const [models, setModels] = useState<string[]>((params.models ?? [params.model ?? "Naive"]) as string[]);
  const [intervals, setIntervals] = useState(true);
  const [status, setStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const history = rows(result, "history");
  const isEvaluation = result.result_type === "backtest";
  const points = rows(result, isEvaluation ? "predictions" : "forecast");
  const present = [...new Set(points.map(row => String(row.model)))];
  const [chosen, setChosen] = useState(String(result.summary.best_by_mae ?? present[0]));
  const [visible, setVisible] = useState(present);
  const displayed = present.filter(name => visible.includes(name));
  const availableFolds = [...new Set(points.map(r => Number(r.fold)))].filter(Number.isFinite).sort((a, b) => a - b);
  const [fold, setFold] = useState(availableFolds.at(-1) ?? 1);
  const warnings = result.result_type === "forecast_comparison"
    ? (result.summary.models as {model: string; warnings: string[]}[]).flatMap(model =>
      model.warnings.map(note => `${model.model}: ${note}`))
    : result.summary.warnings as string[] ?? [];
  const unit = result.dataset.units[String(params.variable)] ?? "";

  const setModel = async () => {
    setSaving(true);
    try {
      const entry = await call<Record<string, unknown>>("submit_feedback", {
        kind: "model_choice", result_id: result.result_id, model: chosen,
      });
      setStatus(await continueInChat(entry));
    } catch (error) { setStatus(String(error)); }
    finally { setSaving(false); }
  };
  const features = (value: string) => value.trim() ? value.split(",").map(token => Number(token.trim())) : null;
  const names = exogenous.split(",").map(item => item.trim()).filter(Boolean);
  const run = () => {
    const base = {variable, selection: scope, horizon, period, level: level ? Number(level) : null,
      ...(models.includes("LightGBM") ? {lags: features(lags), windows: features(windows)} : {})};
    if (mode === "backtest") {
      void update("backtest_models", {...base, models, folds, step: step ? Number(step) : null,
        ...(names.length && models.includes("LightGBM") ? {exogenous: names, known_future_exog: knownFuture} : {})});
    } else if (models.length === 1) {
      void update("forecast_series", {...base, model: models[0], ...(names.length && models[0] === "LightGBM"
        ? {exogenous: names, future_dataset_id: futureDataset || null, future_version_id: futureVersion || null} : {})});
    } else {
      void update("compare_forecasts", {...base, models});
    }
  };
  const windowPoints = isEvaluation ? points.filter(row => row.fold === fold) : points;
  const actual = windowPoints.filter(r => r.model === present[0]);
  return <>
    <form className="panel" onSubmit={(event) => {event.preventDefault(); run();}}>
      <div className="controls">
        <Field label="Run mode"><select value={mode} onChange={(e) => setMode(e.target.value)}>
          <Options options={MODE_OPTIONS}/></select></Field>
        <Scope dataset={result.dataset} value={scope} onChange={setScope} allowAll={false}/>
        <Variable result={result} value={variable} onChange={setVariable}/>
        <Field label="Forecast horizon"><input type="number" min="1" max="1000" value={horizon}
          onChange={e => setHorizon(Number(e.target.value))}/></Field>
        <Field label="Seasonal period"><input type="number" min={mode === "backtest" ? 2 : 1}
          max="1000" value={period} onChange={e => setPeriod(Number(e.target.value))}/></Field>
        <Field label="Interval level (%)"><input type="number" min="1" max="99" placeholder="Off" value={level}
          onChange={e => setLevel(e.target.value)}/></Field>
        {mode === "backtest" && <>
          <Field label="Validation folds"><input type="number" min="1" max="20" value={folds}
            onChange={e => setFolds(Number(e.target.value))}/></Field>
          <Field label="Step between origins"><input type="number" min="1" max="1000" value={step} placeholder="Horizon"
            onChange={e => setStep(e.target.value)}/></Field>
        </>}
        {models.includes("LightGBM") && <>
          <Field label="Lag features"><input placeholder="Automatic" value={lags} onChange={e => setLags(e.target.value)}/></Field>
          <Field label="Rolling features"><input placeholder="Automatic" value={windows} onChange={e => setWindows(e.target.value)}/></Field>
          {(mode === "backtest" || models.length === 1) && <>
            <Field label="Known-future variables"><input value={exogenous} placeholder="Comma-separated variables"
              onChange={e => setExogenous(e.target.value)}/></Field>
            {mode === "forecast" && names.length > 0 && <>
              <Field label="Future dataset ID"><input value={futureDataset} onChange={e => setFutureDataset(e.target.value)}/></Field>
              <Field label="Future version ID"><input value={futureVersion} placeholder="Original version"
                onChange={e => setFutureVersion(e.target.value)}/></Field>
            </>}
            {mode === "backtest" && names.length > 0 && <label className="check"><input type="checkbox" checked={knownFuture}
              onChange={e => setKnownFuture(e.target.checked)}/> Values were known at every origin</label>}
          </>}
        </>}
      </div>
      <Checks label="Forecast models" names={MODELS} selected={models} onChange={setModels}/>
      <div className="actions"><RunButton run={run} disabled={busy || saving || !models.length
        || (result.dataset.groups.length > 0 && !Object.keys(scope.group ?? {}).length)
        || (names.length > 0 && models.includes("LightGBM") && ((mode === "backtest" && !knownFuture)
          || (mode === "forecast" && models.length === 1 && !futureDataset)))}>
        {mode === "backtest" ? "Run backtest" : "Generate forecasts"}</RunButton></div>
    </form>
    <Metrics entries={[
      ["Horizon", result.summary.horizon as number],
      [isEvaluation ? "Validation folds" : "Training observations", Number(result.summary.folds ?? result.summary.training_rows)],
      [isEvaluation ? "Lowest MAE" : "Forecast models", isEvaluation ? String(result.summary.best_by_mae) : present.length],
    ]}/>
    <div className="panel">
      <Checks label="Show models" names={present} selected={visible} onChange={setVisible}/>
      <div className="actions">
        {points.some(row => row.lower != null) && <label className="check">
          <input type="checkbox" checked={intervals} onChange={e => setIntervals(e.target.checked)}/> Prediction intervals
        </label>}
        {isEvaluation && <Field label="Validation fold">
          <select value={fold} onChange={e => setFold(Number(e.target.value))}>
            <Options options={availableFolds.map(i => [String(i), `Fold ${i}`])}/>
          </select>
        </Field>}
      </div>
    </div>
    <Card title={isEvaluation ? "Validation forecasts and actuals" : "History and forecast"}>
      <Chart theme={theme} revision={`${result.result_id}:${fold}`} title="Forecast time series" unit={unit} traces={[
        ...(isEvaluation ? [line(actual, "actual", "Actual", "#8b93a5")] : [line(history, "value", "History", "#8b93a5")]),
        ...predicted(windowPoints, displayed, intervals),
      ]}/>
    </Card>
    {isEvaluation && <>
      <Card title="Error metrics by model"><Table rows={rows(result, "metrics")}/></Card>
      <Card title="Validation residuals" note="Actual minus forecast across validation folds.">
        <Chart theme={theme} revision={result.result_id} unit={unit} title="Residuals by forecast lead" traces={
          displayed.map((model, index) => {
            const errors = points.filter(r => r.model === model);
            return {type: "scatter", mode: "markers", name: model,
              x: errors.map(r => r.lead), y: errors.map(r => r.residual),
              text: errors.map(r => `Fold ${r.fold}: ${r.timestamp}`), marker: {size: 6, color: COLORS[index % COLORS.length]},
            } as Data;
          })
        } layout={{xaxis: {title: {text: "Forecast lead (observations)"}}}}/>
      </Card>
      <Card title="Metrics by fold"><Table rows={rows(result, "fold_metrics")}/></Card>
    </>}
    {warnings.length > 0 && <Card title="Model notes"><ul>{warnings.map(note => <li key={note}>{note}</li>)}</ul></Card>}
    <div className="panel">
      <div className="actions">
        <Field label="Model for further analysis"><select value={chosen} onChange={e => setChosen(e.target.value)}>
          <Options options={present.map(model => [model, model])}/></select></Field>
        <button type="button" disabled={saving || busy || !chosen} onClick={() => void setModel()}>
          {saving ? "Saving selection…" : "Send model choice"}</button>
      </div>
      {status && <p className="status" role="status">{status}</p>}
    </div>
  </>;
}
