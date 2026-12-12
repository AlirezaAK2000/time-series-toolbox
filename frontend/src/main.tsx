import { createRoot } from "react-dom/client";
import { useEffect, useRef, useState } from "react";
import { Explorer } from "./explorer";
import { Statistics } from "./statistics";
import { Anomalies } from "./anomalies";
import { Forecasting } from "./forecasting";
import { Importer } from "./importer";
import type { ImportLaunch } from "./import_types";
import { app, call } from "./mcp";
import type { Launch, Result } from "./types";
import "./style.css";

const VIEWS = {
  explorer: {title: "Time Series Explorer", component: Explorer},
  statistics: {title: "Statistical Analysis Dashboard", component: Statistics},
  anomalies: {title: "Anomaly Inspector", component: Anomalies},
  forecasting: {title: "Forecasting and Model Comparison", component: Forecasting},
};

function fromResult(message: {structuredContent?: unknown; content?: {type: string}[]}) {
  if (message.structuredContent) return message.structuredContent as Launch | ImportLaunch;
  const block = message.content?.find(item => item.type === "text") as {text: string} | undefined;
  if (!block) throw new Error("The host did not pass a launch result.");
  return JSON.parse(block.text) as Launch | ImportLaunch;
}

function Toolbox() {
  const [launch, setLaunch] = useState<Launch | ImportLaunch>();
  const [result, setResult] = useState<Result>();
  const [theme, setTheme] = useState(matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<Result[]>([]);
  const latest = useRef(0);

  const refresh = async (id: string) => {
    const loaded = await call<Result>("app_payload", {result_id: id});
    return loaded;
  };
  useEffect(() => {
    let active = true;
    const setHostTheme = (context?: {theme?: string}) => {
      if (active && context?.theme) setTheme(context.theme);
    };
    app.onhostcontextchanged = setHostTheme;
    app.ontoolresult = async (message) => {
      if (!active) return;
      const token = ++latest.current;
      setBusy(true);
      setError("");
      try {
        const next = fromResult(message);
        if (next.app === "import") {
          setLaunch(next);
          setResult(undefined);
          setHistory([]);
          return;
        }
        if (!Object.hasOwn(VIEWS, next.app) || !next.result_id) throw new Error("The launch result is invalid.");
        const payload = await refresh(next.result_id);
        if (active && token === latest.current) {
          setLaunch(next);
          setResult(payload);
          setHistory([payload]);
        }
      } catch (exception) {
        if (active && token === latest.current) setError(String(exception));
      } finally {
        if (active && token === latest.current) setBusy(false);
      }
    };
    if (window.parent === window) {
      setError("Open a stored result through an MCP Apps host to start.");
    } else {
      void app.connect().then(() => setHostTheme(app.getHostContext())).catch(exception => {
        if (active) setError(String(exception));
      });
    }
    return () => {active = false;};
  }, []);

  useEffect(() => {document.documentElement.dataset.theme = theme;}, [theme]);
  async function update(tool: string, args: Record<string, unknown>) {
    if (!result || busy) return;
    const token = ++latest.current;
    setError("");
    setBusy(true);
    try {
      const next = await call<{result_id: string}>(tool, {
        dataset_id: result.dataset_id, version_id: result.version_id, ...args,
      });
      const payload = await refresh(next.result_id);
      if (latest.current === token) {
        setResult(payload);
        setHistory(previous => [...previous.slice(-7), payload]);
      }
    } catch (exception) {
      if (latest.current === token) setError(String(exception));
    } finally {
      if (latest.current === token) setBusy(false);
    }
  }

  const View = launch && launch.app !== "import" ? VIEWS[launch.app].component : null;
  const title = launch?.app === "import" ? "Import Dataset" : launch ? VIEWS[launch.app].title : "Time Series Toolbox";
  return <main className="shell" aria-busy={busy}>
    <header className="header">
      <div>
        {result && <p className="dataset-name">{result.dataset_id}{result.dataset.frequency ? ` · ${result.dataset.frequency}` : ""}</p>}
        <h1>{title}</h1>
      </div>
      {history.length > 1 && result && <label className="field history"><span>Session results</span>
        <select value={result.result_id} disabled={busy} onChange={e => {
          const previous = history.find(item => item.result_id === e.target.value);
          if (previous) {setResult(previous); setError("");}
        }}>
          {history.map((item, index) => <option value={item.result_id} key={item.result_id}>
            {index + 1}. {item.result_type.replaceAll("_", " ")} · {item.result_id.slice(0, 7)}
          </option>)}
        </select>
      </label>}
    </header>
    {error && <p role="alert" className="error">{error}</p>}
    {busy && <p role="status" className="status working">Computing and loading results…</p>}
    {!launch && !busy && !error && <p role="status" className="status">Waiting for the host to load a result…</p>}
    {launch?.app === "import" && <Importer initial={launch}/>}
    {View && result && <View key={result.result_id} result={result} theme={theme} update={update} busy={busy}/>}
  </main>;
}
createRoot(document.getElementById("root")!).render(<Toolbox />);
