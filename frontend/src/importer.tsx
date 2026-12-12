import { useState } from "react";
import { Card, Metrics } from "./components";
import { FileImport } from "./file_import";
import type { ImportLaunch, Registered, Source } from "./import_types";
import { sendChatContext } from "./mcp";
import { WeatherImport } from "./weather_import";

export function Importer({ initial }: {initial: ImportLaunch}) {
  const [source, setSource] = useState<Source>(initial.source);
  const [result, setResult] = useState<Registered>();
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState("");
  const analyze = async (data: Registered) => {
    setSending(true);
    const prompt = `Use dataset ${data.dataset_id} (version ${data.version_id}) for my time-series analysis. `
      + "Continue my request, or explore the dataset and open the Time Series Explorer.";
    try {
      const sent = await sendChatContext({
        dataset_id: data.dataset_id, version_id: data.version_id, rows: data.rows,
        timestamp_column: data.timestamp_column, numerical: data.numerical, groups: data.groups, units: data.units,
      }, prompt);
      setStatus(sent ? "Shared the dataset ID in the conversation." : `Paste into chat: ${prompt}`);
    } finally {setSending(false);}
  };
  if (result) return <>
    <Card title="Dataset imported">
      <Metrics entries={[["Dataset ID", result.dataset_id], ["Rows", result.rows], ["Numeric columns", result.numerical.length]]}/>
      <p className="import-summary">Measurements: {result.numerical.join(", ")}</p>
      {result.groups.length > 0 && <p className="hint">Grouped by {result.groups.join(", ")}</p>}
      <div className="actions">
        <button type="button" className="primary" disabled={sending} onClick={() => void analyze(result)}>
          {sending ? "Sending dataset ID…" : "Analyze in chat"}
        </button>
        <button type="button" disabled={sending} onClick={() => {setResult(undefined); setStatus("");}}>Import another dataset</button>
      </div>
      {status && <p className="status" role="status">{status}</p>}
    </Card>
  </>;
  return <>
    <div className="actions import-source" aria-label="Dataset source">
      <button type="button" aria-pressed={source === "file"} onClick={() => setSource("file")}>Local file</button>
      <button type="button" aria-pressed={source === "open_meteo"} onClick={() => setSource("open_meteo")}>Open-Meteo</button>
    </div>
    <div className="import-pane" hidden={source !== "file"}><FileImport initial={initial} registered={setResult}/></div>
    <div className="import-pane" hidden={source !== "open_meteo"}><WeatherImport initial={initial} registered={setResult}/></div>
  </>;
}
