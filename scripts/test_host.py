"""Local integration harness that proxies test-app requests to a real stdio server."""
import asyncio
import math
import json
import os
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from server.registry import Registry
from server.tools import Toolbox
from scripts.smoke_mcp import APP_EXTENSION

ROOT = Path(__file__).resolve().parents[1]
HOST_PAGE = """
<!doctype html><meta charset="utf-8"><title>MCP Apps integration test host</title>
<iframe sandbox="allow-scripts" style="border:0;width:100%;height:1000px"></iframe>
<script>
const frame = document.querySelector("iframe");
const ready = fetch("/initial" + location.search).then(r => r.json());
window.events = [];
window.addEventListener("message", async ({source, data}) => {
  if (source !== frame.contentWindow || data.jsonrpc !== "2.0") return;
  window.events.push(data);
  const post = (body) => source.postMessage({jsonrpc: "2.0", ...body}, "*");
  if (data.method === "ui/notifications/initialized") {
    const {result} = await ready;
    post({method: "ui/notifications/tool-result", params: result});
  }
  if (data.id == null) return;
  if (data.method === "ui/initialize") {
    post({id:data.id,result:{protocolVersion:data.params.protocolVersion,
      hostInfo:{name:"Browser test host",version:"0.1.0"},
      hostCapabilities:{serverTools:{},message:{},updateModelContext:{}},
      hostContext:{theme:location.search.includes("dark") ? "dark" : "light",displayMode:"inline",availableDisplayModes:["inline"]}}});
  } else if (data.method === "tools/call") {
    const response = await fetch("/tool", {method:"POST",body:JSON.stringify(data.params)});
    post({id:data.id, result:await response.json()});
  } else if (location.search.includes("unsupported") && ["ui/message","ui/update-model-context"].includes(data.method)) {
    post({id:data.id,error:{code:-32601,message:"Capability disabled for test"}});
  } else {
    post({id:data.id,result:{}});
  }
});
ready.then(({html}) => { frame.srcdoc = html; });
</script>
"""


# Web views whose automation cannot operate the native picker can still exercise
# the widget's real drop handler with a disposable browser File.
SAMPLE_DROP = """
<script>
const fixture = document.createElement("button");
fixture.textContent = "Drop test CSV";
fixture.addEventListener("click", () => {
  const csv = ["timestamp,load,station", "2025-01-01,4.2,A", "2025-01-02,7.5,A"].join(String.fromCharCode(10));
  const drop = new DataTransfer();
  drop.items.add(new File([csv], "widget_readings.csv", {type: "text/csv"}));
  document.querySelector(".file-drop").dispatchEvent(new DragEvent("drop", {dataTransfer: drop, bubbles: true}));
});
document.body.prepend(fixture);
</script>
"""


async def request(arguments: dict | None, query: str = "") -> dict:
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "server.main"], cwd=ROOT, env=dict(os.environ),
    )
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write, extensions=APP_EXTENSION) as session:
            await session.initialize()
            if arguments is not None:
                result = await session.call_tool(arguments["name"], arguments.get("arguments", {}))
                return result.model_dump(by_alias=True, exclude_none=True)
            view = parse_qs(urlparse(query).query).get("app", ["explorer"])[0]
            options = {
                "explorer": ("explore_series", {"variables": ["signal"]}),
                "statistics": ("get_statistics", {"variables": ["signal", "other"]}),
                "anomalies": ("detect_anomalies", {"variable": "signal"}),
                "forecasting": ("forecast_series", {"variable": "signal", "model": "SeasonalNaive", "period": 24}),
            }
            if view == "import":
                weather = parse_qs(urlparse(query).query).get("weather") == ["1"]
                args = {"source": "open_meteo", "weather": {
                    "locations": [{"label": "Tehran", "latitude": 35.6944, "longitude": 51.4215},
                                  {"label": "Tabriz", "latitude": 38.08, "longitude": 46.29}],
                    "start_date": "2025-07-01", "end_date": "2025-07-04", "frequency": "daily",
                    "variables": ["temperature_2m_max", "precipitation_sum"],
                }} if weather else {}
                result = await session.call_tool("open_import", args)
            else:
                name, args = options[view]
                if view in {"anomalies", "forecasting"}:
                    args["selection"] = {"group": {"station": "A"}}
                analysis = await session.call_tool(name, {"dataset_id": "integration", **args})
                if analysis.is_error:
                    raise RuntimeError(analysis.content[0].text)
                result = await session.call_tool(f"open_{view}", {"result_id": analysis.structured_content["result_id"]})
            resource = await session.read_resource(f"ui://time-series/{view}.html")
            csp = '''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">'''
            html = resource.contents[0].text.replace("<head>", f"<head>{csp}", 1)
            if view == "import" and parse_qs(urlparse(query).query).get("sample") == ["1"]:
                html = html.replace("</body>", f"{SAMPLE_DROP}</body>", 1)
            return {"result": result.model_dump(by_alias=True, exclude_none=True), "html": html}


class Handler(BaseHTTPRequestHandler):
    def respond(self, body: str, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self) -> None:
        if self.path.startswith("/initial"):
            self.respond(json.dumps(asyncio.run(request(None, self.path))), "application/json")
        else:
            self.respond(HOST_PAGE, "text/html")

    def do_POST(self) -> None:
        arguments = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.respond(json.dumps(asyncio.run(request(arguments))), "application/json")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data_dir:
        os.environ["TS_MCP_DATA_DIR"] = data_dir
        registry = Registry(Path(data_dir))
        sample = registry.base / "imports" / "integration.parquet"
        index = np.arange(240)
        value = 10 + np.sin(index * math.tau / 24) + .008 * index
        value[[77, 123]] += [18, 30]
        time = pd.date_range("2025-01-01", periods=len(index), freq="h")
        pd.concat([
            pd.DataFrame({"timestamp": time, "station": "A", "signal": value, "other": 2 + np.sin(index * math.tau / 24)}),
            pd.DataFrame({"timestamp": time, "station": "B", "signal": value + 1, "other": 5 + np.cos(index * math.tau / 24)}),
        ], ignore_index=True).to_parquet(sample)
        Toolbox(registry).register_dataset("integration", str(sample), "timestamp", groups=["station"],
                                           units={"signal": "units"}, sampling_frequency="h")
        ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
