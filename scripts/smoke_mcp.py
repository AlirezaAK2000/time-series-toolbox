"""Check an installed toolbox through the official MCP stdio client."""
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
APP_EXTENSION = {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}


async def smoke() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "scripts/serve.py")], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write, extensions=APP_EXTENSION) as session:
            initialized = await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            resources = (await session.list_resources()).resources
            for suffix in ("explorer", "statistics", "anomalies", "forecasting", "import"):
                uri = str(tools[f"open_{suffix}"].meta["ui"]["resourceUri"])
                assert any(str(resource.uri) == uri for resource in resources)
                contents = (await session.read_resource(uri)).contents[0]
                assert contents.mime_type == "text/html;profile=mcp-app"
                assert "<script" in contents.text, "Build frontend/dist before running the smoke test."
            listing = await session.call_tool("list_datasets", {})
            assert not listing.is_error
            print(f"{initialized.server_info.name}: {len(tools)} tools, {len(resources)} UI resources")
            print(json.dumps({"datasets": [item["dataset_id"] for item in listing.structured_content["datasets"]]}))


if __name__ == "__main__":
    asyncio.run(smoke())
