import { useEffect, useRef, type ReactNode } from "react";
import Plotly from "plotly.js-cartesian-dist-min";
import type { Config, Data, Layout, PlotRelayoutEvent, PlotlyHTMLElement } from "plotly.js";
import type { Dataset, Result, Row, Selection, Value } from "./types";

export const COLORS = ["#5777e5", "#0b9a91", "#d48029", "#a363cf", "#de5b77", "#6a8c35", "#366fbb", "#a87255"];
export const DANGER = "#e45362";

export function number(value: number) {
  if (Math.abs(value) >= 1e9 || (Math.abs(value) < .001 && value !== 0)) return value.toExponential(3);
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(value);
}

export function formatted(value: Value | undefined): string {
  if (value == null) return "—";
  if (typeof value === "number") return number(value);
  return String(value).replace(/(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(\.0+)?$/, "$1 $2");
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

export function Options({ options }: {options: [string, string][]}) {
  return options.map(([value, name]) => <option key={value} value={value}>{name}</option>);
}

// The host can sandbox native form submission, so run through an explicit click.
export function RunButton({ children, disabled, run }: {
  children: ReactNode; disabled: boolean; run: () => void;
}) {
  return <button type="button" className="primary" disabled={disabled}
    onClick={event => { if (event.currentTarget.form?.reportValidity() ?? true) run(); }}>
    {children}
  </button>;
}

export function Table({ rows, fields, limit = 30 }: {
  rows: Row[]; fields?: string[]; limit?: number;
}) {
  if (!rows.length) return <p className="muted">No rows for this result.</p>;
  const keys = fields ?? Object.keys(rows[0]);
  return <div className="table-scroll"><table><thead><tr>{keys.map(key =>
    <th key={key} scope="col">{key.replace(/^group:/, "").replaceAll("_", " ")}</th>)}</tr></thead>
    <tbody>{rows.slice(0, limit).map((row, i) => <tr key={i}>{keys.map(key =>
      <td key={key}>{formatted(row[key])}</td>)}</tr>)}</tbody>
  </table>{rows.length > limit && <p className="hint">Showing {limit} of {rows.length} available rows.</p>}</div>;
}

export function Card({ title, children, note }: {title: string; children: ReactNode; note?: string}) {
  return <section className="card"><div className="card-head"><h2>{title}</h2>
    {note && <span className="hint">{note}</span>}</div>{children}</section>;
}

export function Metrics({ entries }: { entries: [string, Value | undefined][] }) {
  return <dl className="metrics">{entries.map(([key, value]) => <div key={key}>
    <dt>{key}</dt><dd>{formatted(value)}</dd></div>)}</dl>;
}

export function Checks({ label, names, selected, onChange }: {
  label: string; names: string[]; selected: string[]; onChange: (selection: string[]) => void;
}) {
  return <fieldset className="checks"><legend>{label}</legend>{names.map(name =>
    <label key={name}><input type="checkbox" checked={selected.includes(name)}
      onChange={(e) => onChange(e.target.checked ? [...selected, name] : selected.filter(item => item !== name))}/>
      {name}</label>)}</fieldset>;
}

export function labelGroup(group: Row) {
  return Object.entries(group).map(([key, value]) => `${key}: ${value ?? "(missing)"}`).join(" · ");
}

export function Scope({ dataset, value, onChange, allowAll = true }: {
  dataset: Dataset; value: Selection; onChange: (selection: Selection) => void; allowAll?: boolean;
}) {
  const groups = dataset.group_options;
  const groupIndex = groups.findIndex(group => Object.keys(group).length === Object.keys(value.group ?? {}).length
    && Object.entries(group).every(([key, item]) => value.group?.[key] === item));
  const options = groups.map((group, i): [string, string] => [String(i), labelGroup(group)]);
  const chooseGroup = (option: string) => onChange({ ...value, group: option === "" ? {} : groups[Number(option)] });
  return <>
    {groups.length > 0 && <Field label="Independent series">
      <select value={groupIndex < 0 ? "" : groupIndex} onChange={(e) => chooseGroup(e.target.value)}>
        <option value="">{allowAll ? "All series" : "Choose a series"}</option>
        <Options options={options}/>
      </select>
    </Field>}
    {dataset.time_kind === "timestamp" && <>
      <Field label="From (inclusive)"><input value={value.start ?? ""} placeholder={dataset.time_start}
        onChange={(e) => onChange({ ...value, start: e.target.value || undefined })}/></Field>
      <Field label="To (inclusive)"><input value={value.end ?? ""} placeholder={dataset.time_end}
        onChange={(e) => onChange({ ...value, end: e.target.value || undefined })}/></Field>
    </>}
  </>;
}

export function Variable({ result, value, onChange, label = "Variable" }: {
  result: Result; value: string; onChange: (value: string) => void; label?: string;
}) {
  return <Field label={label}><select value={value} onChange={e => onChange(e.target.value)}>
    <Options options={result.dataset.numerical.map(name => [name, name])}/>
  </select></Field>;
}

export function rows(result: Result, table: string) {
  return result.tables[table]?.rows ?? [];
}

type ChartProps = {
  traces: Data[]; revision: string; theme: string; title: string; unit?: string; height?: number;
  layout?: Partial<Layout>; onRange?: (range: [string, string] | undefined) => void;
  onPoint?: (id: string) => void;
};

export function Chart({ traces, revision, theme, title, unit, height = 300, layout, onRange, onPoint }: ChartProps) {
  const element = useRef<HTMLDivElement>(null);
  const listeners = useRef({ onRange, onPoint });
  listeners.current = { onRange, onPoint };
  const attached = useRef(false);
  useEffect(() => {
    const node = element.current;
    if (!node) return;
    let active = true;
    const dark = theme === "dark";
    const grid = dark ? "#354052" : "#e4e9f1";
    const foreground = dark ? "#dfe7f4" : "#334058";
    const axis = { gridcolor: grid, zerolinecolor: grid, automargin: true };
    const settings: Partial<Layout> = {
      paper_bgcolor: "transparent", plot_bgcolor: "transparent", margin: { t: 12, r: 16, b: 42, l: 54 },
      font: { color: foreground, family: "system-ui, sans-serif", size: 12 },
      colorway: COLORS, height, autosize: true, dragmode: "zoom", hovermode: "closest",
      xaxis: axis, yaxis: { ...axis, ...(unit ? { title: { text: unit } } : {}) },
      legend: { orientation: "h", y: -0.22 }, uirevision: revision,
      ...layout,
    };
    const config: Partial<Config> = { responsive: true, displaylogo: false, scrollZoom: false,
      modeBarButtonsToRemove: ["toImage", "lasso2d", "select2d"] };
    void Plotly.react(node, traces, settings, config).then(plot => {
      if (!active || attached.current) return;
      attached.current = true;
      (plot as PlotlyHTMLElement).on("plotly_relayout", (event: PlotRelayoutEvent) => {
        const changes = event as unknown as Record<string, unknown>;
        const range = changes["xaxis.range"];
        const from = Array.isArray(range) ? range[0] : changes["xaxis.range[0]"];
        const to = Array.isArray(range) ? range[1] : changes["xaxis.range[1]"];
        if (typeof from === "string" && typeof to === "string") listeners.current.onRange?.([from, to]);
        if (changes["xaxis.autorange"] === true) listeners.current.onRange?.(undefined);
      });
      (plot as PlotlyHTMLElement).on("plotly_click", event => {
        const id = (event.points[0] as unknown as { customdata?: unknown }).customdata;
        if (typeof id === "string") listeners.current.onPoint?.(id);
      });
    }).catch(error => {
      if (active) node.textContent = `Plot could not render: ${String(error)}`;
    });
    return () => { active = false; };
  }, [traces, layout, unit, revision, theme, height]);
  useEffect(() => {
    const node = element.current;
    if (!node) return;
    const observer = new ResizeObserver(() => {
      if (attached.current && node.offsetWidth > 0) void Plotly.Plots.resize(node);
    });
    observer.observe(node);
    return () => { observer.disconnect(); attached.current = false; Plotly.purge(node); };
  }, []);
  return <div ref={element} className="chart" role="img" aria-label={title} />;
}

export function line(data: Row[], y: string, name: string, color: string, dash = false): Data {
  return {
    type: "scatter", mode: "lines", name, x: data.map(row => row.timestamp),
    y: data.map(row => row[y]), connectgaps: false, line: { color, width: 1.8, ...(dash ? {dash: "dot"} : {}) },
  } as Data;
}
