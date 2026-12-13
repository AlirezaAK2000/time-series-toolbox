import asyncio
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from conftest import register
from scripts.smoke_mcp import APP_EXTENSION

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_stdio_discovery_resource_refresh_and_feedback(toolbox, periodic):
    async def verify():
        params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "scripts/serve.py")], env={
            **os.environ, "TS_MCP_DATA_DIR": str(toolbox.registry.base),
        })
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, extensions=APP_EXTENSION) as session:
                initialized = await session.discover()
                assert "io.modelcontextprotocol/ui" in initialized.capabilities.extensions
                tools = {t.name: t for t in (await session.list_tools()).tools}
                assert {"open_import", "search_weather_locations", "import_open_meteo"} <= set(tools)
                assert tools["app_payload"].meta["ui"]["visibility"] == ["app"]
                for app in ("explorer", "statistics", "anomalies", "forecasting", "import"):
                    uri = tools[f"open_{app}"].meta["ui"]["resourceUri"]
                    assert uri == f"ui://time-series/{app}.html"
                    resource = (await session.read_resource(uri)).contents[0]
                    assert resource.mime_type == "text/html;profile=mcp-app"
                    assert "<!doctype html>" in resource.text.lower()
                assert tools["append_file_upload"].meta["ui"]["visibility"] == ["app"]
                widget = await session.call_tool("open_import", {"source": "open_meteo"})
                assert not widget.is_error and widget.structured_content["app"] == "import"
                source = b"timestamp,reading\n2025-01-01,4.2\n2025-01-02,6.1\n"
                upload = await session.call_tool("start_file_upload", {"filename": "demo.csv", "size": len(source)})
                token = upload.structured_content["draft_id"]
                ack = await session.call_tool("append_file_upload", {
                    "draft_id": token, "offset": 0, "data": base64.b64encode(source).decode(),
                })
                assert ack.structured_content["received"] == len(source)
                preview = await session.call_tool("preview_file_upload", {"draft_id": token})
                assert preview.structured_content["timestamp_candidates"] == ["timestamp"]
                done = await session.call_tool("import_uploaded_file", {
                    "draft_id": token, "dataset_id": "widget_upload",
                    "mapping": {"timestamp_column": "timestamp", "numerical": ["reading"]},
                })
                assert not done.is_error and done.structured_content["rows"] == 2
                explore = await session.call_tool("explore_series", {"dataset_id": "widget_upload"})
                assert explore.structured_content["summary"]["series_count"] == 1
                original = await session.call_tool("explore_series", {"dataset_id": "fixture", "variables": ["signal"]})
                result_id = original.structured_content["result_id"]
                opened = await session.call_tool("open_explorer", {"result_id": result_id})
                assert opened.structured_content["app"] == "explorer"
                payload = await session.call_tool("app_payload", {"result_id": result_id})
                assert payload.structured_content["tables"]["series"]["total_rows"] == 240
                redirected = await session.call_tool("open_anomalies", {"result_id": result_id})
                assert not redirected.is_error and redirected.structured_content == opened.structured_content

                decomposition = await session.call_tool("decompose_series", {
                    "dataset_id": "fixture", "variable": "signal", "period": 24,
                })
                stl_id = decomposition.structured_content["result_id"]
                from_explorer = await session.call_tool("open_explorer", {"result_id": stl_id})
                assert not from_explorer.is_error
                assert from_explorer.structured_content["app"] == "statistics"
                assert from_explorer.structured_content["result_id"] == stl_id
                assert from_explorer.structured_content["result_type"] == "stl"

                missing = await session.call_tool("open_explorer", {"result_id": "missing"})
                assert missing.is_error
                saved = await session.call_tool("submit_feedback", {
                    "result_id": result_id, "kind": "time_range", "start": "2024-01-02", "end": "2024-01-04",
                })
                entry = saved.structured_content
                received = await session.call_tool("get_feedback", {"feedback_id": entry["feedback_id"]})
                assert received.structured_content["feedback"][0]["start"] == "2024-01-02T00:00:00"
    asyncio.run(verify())


def test_initialization_with_older_mcp_protocol(toolbox):
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {"extensions": APP_EXTENSION},
        "clientInfo": {"name": "compatibility-client", "version": "1.0"},
    }}
    child = subprocess.Popen([sys.executable, str(ROOT / "scripts/serve.py")], text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env={**os.environ, "TS_MCP_DATA_DIR": str(toolbox.registry.base)})
    try:
        child.stdin.write(json.dumps(message) + "\n")
        child.stdin.flush()
        result = json.loads(child.stdout.readline())["result"]
        assert result["protocolVersion"] == "2025-11-25"
    finally:
        child.communicate(timeout=10)
