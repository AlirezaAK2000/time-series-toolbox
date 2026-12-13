"""Run the Time Series Toolbox as a local MCP stdio server."""
from collections.abc import Callable
from typing import Any, Literal

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer

from server.dataset_import import DatasetImports
from server.open_meteo import WeatherQuery
from server.registry import ROOT, Registry
from server.schemas import Identifier
from server.tools import APP_KINDS, TOOLS, Toolbox

VIEWS = {
    "explorer": "Time Series Explorer", "statistics": "Statistical Analysis Dashboard",
    "anomalies": "Anomaly Inspector", "forecasting": "Forecasting and Model Comparison",
}


def create_server(registry: Registry | None = None) -> MCPServer:
    registry = registry or Registry()
    toolbox = Toolbox(registry)
    importer = DatasetImports(registry)
    apps = Apps()
    bundle = ROOT / "frontend/dist/index.html"
    html = (bundle.read_text(encoding="utf-8") if bundle.is_file() else
            "<!doctype html><meta charset=utf-8><p>Build the UI with npm --prefix frontend run build and restart the server.</p>")

    def opener(view: str) -> Callable[[str], dict[str, Any]]:
        def open_result(result_id: Identifier) -> dict[str, Any]:
            return toolbox.describe_view(result_id, view)
        return open_result

    for view, title in VIEWS.items():
        uri = f"ui://time-series/{view}.html"
        apps.add_html_resource(uri, html, name=view, title=title, prefers_border=True)
        kinds = ", ".join(sorted(APP_KINDS[view]))
        apps.tool(
            resource_uri=uri, name=f"open_{view}", title=title, structured_output=True,
            description=f"Open {title} for a result_id from a completed analysis. Prefer this opener for "
                        f"these result types: {kinds}. A result of another supported type opens in its matching app.",
        )(opener(view))
    import_uri = "ui://time-series/import.html"
    apps.add_html_resource(import_uri, html, name="import", title="Import Dataset", prefers_border=True)

    @apps.tool(resource_uri=import_uri, title="Import Dataset", structured_output=True)
    def open_import(
        source: Literal["file", "open_meteo"] = "file", dataset_id: Identifier | None = None,
        weather: WeatherQuery | None = None,
    ) -> dict[str, Any]:
        """Open a file picker for CSV, Excel or Parquet, or a historical Open-Meteo import form.
        Search locations before prefilling a complete weather query. The user can preview and confirm.
        """
        return {"app": "import", "source": source, "dataset_id": dataset_id,
                "weather": weather.model_dump(mode="json") if weather else None, "options": importer.options()}

    server = MCPServer(
        "time-series-toolbox", extensions=[apps],
        instructions="Use the result_id and result_type from the completed analysis. "
                     "Use open_explorer for exploration and open_statistics for decompositions (stl) or statistical results. "
                     "Grouped statistical methods and forecasts require a specific independent series. "
                     "Read saved human decisions with get_feedback. Only confirmed measurement errors are "
                     "eligible for feedback-driven masking or replacement. Use get_result for paged tables. "
                     "For a file the user wants to upload, call open_import. For Open-Meteo, prefer "
                     "open_import with source=open_meteo for preview and confirmation. A registered "
                     "import can be used in the Explorer and analytical tools by dataset ID.",
    )
    for name in TOOLS:
        server.add_tool(getattr(toolbox, name), structured_output=True)
    for tool in (importer.search_weather_locations, importer.import_open_meteo):
        server.add_tool(tool, structured_output=True)
    for tool in (toolbox.app_payload, toolbox.app_anomaly_context, importer.start_file_upload,
                 importer.append_file_upload, importer.preview_file_upload, importer.import_uploaded_file,
                 importer.preview_open_meteo, importer.import_weather_preview, importer.discard_import):
        server.add_tool(tool, structured_output=True, meta={"ui": {"visibility": ["app"]}})
    return server


if __name__ == "__main__":
    create_server().run("stdio")
