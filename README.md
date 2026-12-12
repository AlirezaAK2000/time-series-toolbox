# Time Series Toolbox for Claude Desktop

Import CSV, Excel, Parquet, or historical Open-Meteo weather data and analyze it with Claude Desktop. The Python MCP server handles data quality, versioned preprocessing, statistical analysis, anomaly detection, forecasts, and validation. The Import Dataset app accepts data inside the conversation. Four analytical apps let you explore results, change parameters, and send decisions back to the conversation. Claude Desktop hosts the chat and chooses tools. All model fitting and analytical storage run on your computer.

MCP tool responses give Claude summaries and result IDs. Paged result tables are available when Claude needs individual values. Interactive views retrieve bounded chart data from the same server and issue new tool calls when you change an analytical parameter. No API key or cloud deployment is needed for the toolbox. Claude still receives the summaries, requested data pages, and feedback used in the conversation.

## Project showcase

The showcase introduces the project with five interactive AirPassengers examples, an architecture diagram, and a recording-ready tool-call walkthrough. It uses exported results from a temporary registry and runs as a static site.

```sh
npm --prefix frontend ci
npm --prefix frontend run build:showcase
```

Open [the local introduction](docs/index.html) after building. To publish, select **GitHub Actions** under your repository’s **Settings → Pages → Build and deployment**. Run **Deploy project showcase** under **Actions**. The workflow builds the frontend and publishes `docs/`. Subsequent changes on the default branch publish automatically.

To regenerate the public widget examples, run `uv run --locked python -m scripts.export_pages_examples`. The exporter uses the bundled AirPassengers CSV and an isolated temporary registry. The [AirPassengers dataset documentation](https://stat.ethz.ch/R-manual/R-devel/library/datasets/html/AirPassengers.html) describes the underlying series. The site’s 1956 Skytrain photograph is credited to [NASA / NACA](https://www.nasa.gov/image-article/douglas-r4d-skytrain-2/).

## Architecture

```mermaid
flowchart LR
    U["User"] <--> H["Claude Desktop"]
    H <-->|"MCP over local stdio"| S["Python MCP server"]
    H <-->|"MCP Apps messages"| I["Sandboxed React / Plotly view"]
    S --> A["Pandas / SciPy / Statsmodels<br/>Ruptures / StatsForecast / LightGBM"]
    A <--> P["Parquet datasets and results"]
    S <--> R["SQLite registry, lineage, and feedback"]
    S -->|"ui:// HTML resources"| H
```

- **Server** validates arguments and routes calls to `server/analytics/`. These functions are importable independently of MCP.
- **Storage** keeps immutable Parquet snapshots, result tables, and an SQLite registry linking versions, parameters, source paths, results, and decisions.
- **Apps** share a self-contained Vite bundle. Each opening tool advertises its own `ui://` resource using the MCP Apps extension. Charts use the run's actual stored data. Controls call the server through the host's tool bridge.
- **Feedback** is committed to SQLite before the app attempts `ui/update-model-context` and `ui/message`. The latter requests a follow-up turn. If the host declines or lacks messaging, the app provides a prompt with the saved feedback ID. A new tool call can retrieve it days later. [MCP Apps overview](https://apps.extensions.modelcontextprotocol.io/api/documents/overview.html) · [Python SDK app registration](https://py.sdk.modelcontextprotocol.io/advanced/apps/) · [App API](https://apps.extensions.modelcontextprotocol.io/api/classes/app.App.html)

## Run with Docker

Start Docker Desktop, then run this from the checkout.

```sh
cd ~/projects/mcp_app
docker compose up -d
```

Compose builds the image on the first launch and starts the toolbox. After the one-time setup below, open Claude Desktop and ask **“Open Import Dataset.”** Choose a file from your computer or try an [example CSV](#example-input-files). The registry starts empty. Uploads and analysis results persist in the named volume across restarts. Stop the toolbox with `docker compose down`.

### Connect Claude Desktop once

In Claude Desktop, open **Settings → Developer → Edit Config**. Add this entry under `mcpServers`, keeping any other entries. Replace the Docker executable and Compose file paths with absolute paths for your machine. On macOS or Linux, `command -v docker` gives the executable path. On Windows, use `(Get-Command docker).Source` in PowerShell and escape backslashes in JSON.

```json
{
  "mcpServers": {
    "time-series-toolbox": {
      "command": "/usr/local/bin/docker",
      "args": [
        "compose", "-f", "/Users/alirezaak/projects/mcp_app/compose.yaml",
        "exec", "-T", "toolbox", "python", "-m", "server.container_transport", "connect"
      ]
    }
  }
}
```

Fully quit and reopen Claude Desktop after changing its configuration. The connector uses the running Compose service and opens the widget in chat. Your selected files are uploaded through the widget, so you can select files anywhere your file picker can access. Open-Meteo needs outbound HTTPS from the container. [Claude local MCP servers](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Docker Compose exec](https://docs.docker.com/reference/cli/docker/compose/exec/)

## Native setup

### Prerequisites

- Python **3.12**, `uv`, and Node.js **22.12 or later** with npm. Git is useful when obtaining the project from a remote.
- Backend and frontend commands target macOS, Linux, and Windows. This checkout was exercised on Apple Silicon macOS. For Claude Desktop, use an official desktop build available for your OS and account with local MCP servers enabled.
- On macOS, install the LightGBM OpenMP runtime with `brew install libomp`. If you are using the locked scikit-learn wheel on Apple Silicon, the alternate launch command below can use its bundled runtime. On Debian/Ubuntu, install `libgomp1` if missing (`sudo apt-get install libgomp1`). On Windows, install the Microsoft Visual C++ Redistributable appropriate for your architecture if the LightGBM DLL cannot load. [LightGBM installation guide](https://github.com/lightgbm-org/LightGBM/blob/main/python-package/README.rst)
- Allow space for uploads, dataset versions, results, and dependency caches. Use Claude Chat in the desktop app for the manual app checks. Managed organizations can disable custom local MCP servers. Interactive app availability and follow-up behavior can vary by build, account, and policy. [Claude local MCP servers](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Claude interactive connectors](https://support.claude.com/en/articles/13454812-use-interactive-connectors-in-claude) · [Claude enterprise settings](https://support.claude.com/en/articles/12622667-enterprise-configuration-for-claude-desktop)

### Installation

1. Open a terminal in the checkout. For this local copy:

   ```sh
   cd ~/projects/mcp_app
   ```

   If you received a Git remote, clone that URL first. Set `REPO_URL` to the URL provided by the project owner.

   ```sh
   git clone "$REPO_URL" mcp_app
   cd mcp_app
   ```

   In PowerShell use `git clone $env:REPO_URL mcp_app` and `Set-Location mcp_app`.

2. Create and install the pinned Python environment. `uv` can locate or install Python 3.12.

   ```sh
   uv venv --python 3.12
   uv sync --locked
   ```

   Activate it on macOS and Linux:

   ```sh
   source .venv/bin/activate
   ```

   In Windows PowerShell use `.\.venv\Scripts\Activate.ps1`. In Command Prompt use `.venv\Scripts\activate.bat`. You can also use `uv run --locked python` without activation.

3. Install and build the frontend from the npm lockfile.

   ```sh
   npm --prefix frontend ci
   npm --prefix frontend run build
   ```

## Claude Desktop configuration

These steps are for the native installation. For Docker, use [Connect Claude Desktop once](#connect-claude-desktop-once).

1. Launch Claude Desktop once. In settings, look for **Developer → Edit Config** or the local MCP server section under **Desktop app → Extensions**. The JSON file is here:

   | OS | Configuration file |
   | --- | --- |
   | macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
   | Windows | `%APPDATA%\Claude\claude_desktop_config.json` |
   | Linux desktop builds | `${XDG_CONFIG_HOME:-$HOME/.config}/Claude/claude_desktop_config.json`, when the build uses the SDK's Linux convention |

   [Official Python SDK host setup](https://py.sdk.modelcontextprotocol.io/get-started/real-host/) · [SDK path conventions](https://py.sdk.modelcontextprotocol.io/api/mcp/cli/claude/)

2. Back up the existing file. Generate a fragment with paths for your system.

   ```sh
   # macOS
   cfg="$HOME/Library/Application Support/Claude/claude_desktop_config.json"
   if [ -f "$cfg" ]; then cp -p "$cfg" "$cfg.backup-$(date +%Y%m%d-%H%M%S)"; fi
   .venv/bin/python -m scripts.claude_config
   ```

   For this checkout's bundled macOS runtime, generate the fragment with:

   ```sh
   cd ~/projects/mcp_app
   .venv/bin/python -m scripts.claude_config --bundled-openmp
   ```

   ```powershell
   # Windows PowerShell
   $cfg = Join-Path $env:APPDATA 'Claude\claude_desktop_config.json'
   if (Test-Path $cfg) { Copy-Item $cfg "$cfg.backup-$(Get-Date -Format yyyyMMdd-HHmmss)" }
   .\.venv\Scripts\python.exe -m scripts.claude_config
   ```

   ```sh
   # Linux builds that use the XDG config path
   cfg="${XDG_CONFIG_HOME:-$HOME/.config}/Claude/claude_desktop_config.json"
   if [ -f "$cfg" ]; then cp -p "$cfg" "$cfg.backup-$(date +%Y%m%d-%H%M%S)"; fi
   .venv/bin/python -m scripts.claude_config
   ```

3. Merge only the `time-series-toolbox` entry into the root object's existing `mcpServers` mapping. If creating a new config, use the whole generated object. Enter the absolute virtual-environment Python path directly, plus the absolute path to `scripts/serve.py`; Claude can launch it from any working directory. Arguments are separate JSON strings and need no extra shell quotes. `TS_MCP_DATA_DIR` points to the writable registry root. `TS_MCP_ALLOWED_ROOTS` is optional and accepts additional import directories separated by `:` on macOS/Linux and `;` on Windows. The generator accepts repeated `--allowed-root` flags.

   <details>
   <summary>Complete JSON examples</summary>

   macOS (with the system OpenMP runtime):

   ```json
   {
     "mcpServers": {
       "time-series-toolbox": {
         "command": "/Users/me/projects/mcp_app/.venv/bin/python",
         "args": ["/Users/me/projects/mcp_app/scripts/serve.py"],
         "env": {"TS_MCP_DATA_DIR": "/Users/me/projects/mcp_app/data"}
       }
     }
   }
   ```

   Windows:

   ```json
   {
     "mcpServers": {
       "time-series-toolbox": {
         "command": "C:\\Users\\me\\projects\\mcp_app\\.venv\\Scripts\\python.exe",
         "args": ["C:\\Users\\me\\projects\\mcp_app\\scripts\\serve.py"],
         "env": {"TS_MCP_DATA_DIR": "C:\\Users\\me\\projects\\mcp_app\\data"}
       }
     }
   }
   ```

   Linux:

   ```json
   {
     "mcpServers": {
       "time-series-toolbox": {
         "command": "/home/me/projects/mcp_app/.venv/bin/python",
         "args": ["/home/me/projects/mcp_app/scripts/serve.py"],
         "env": {"TS_MCP_DATA_DIR": "/home/me/projects/mcp_app/data"}
       }
     }
   }
   ```

   </details>

4. Validate the edited JSON with `python -m json.tool "$cfg"` on macOS/Linux or `Get-Content $cfg -Raw | ConvertFrom-Json | Out-Null` in PowerShell. Fully quit and reopen Claude Desktop. In a new chat, open the connector menu, verify **time-series-toolbox** is connected, and enable its tools if prompted.

5. Ask **“Open Import Dataset”**, then [upload a file](#import-a-file-from-claude-desktop).

## Running the toolbox

1. Ask Claude to open **Import Dataset**. Upload a file or import Open-Meteo historical data. Ask Claude to inspect the registered dataset's column types, units, and time coverage.
2. Run an analytical tool and use the returned `result_id` with the corresponding app opener:

   | App | Example computational tool | Opener |
   | --- | --- | --- |
   | Time Series Explorer | `explore_series` | `open_explorer` |
   | Statistical Analysis Dashboard | `get_statistics`, `decompose_series`, or `detect_changepoints` | `open_statistics` |
   | Anomaly Inspector | `detect_anomalies` | `open_anomalies` |
   | Forecasting and Model Comparison | `forecast_series`, `compare_forecasts`, or `backtest_models` | `open_forecasting` |

3. Change a variable, group, analysis parameter, or horizon, then run the view's update action. Plotly's toolbar supports zoom and pan. The Explorer plots variables of different units separately. The app retains recent results in its session selector; older ones remain retrievable by ID.
4. Send a range, anomaly review, or preferred model using the app's action. To continue explicitly, say “Use `get_feedback` for feedback ID …, then continue.” To apply confirmed measurement errors, request `handle_outliers` with their feedback ID and the original result's exact version and variable. Retrieve the new version ID and use it in later exploration.
### Register an existing server-side file

For native installations, you can also put a CSV or Parquet file in `data/imports` and ask Claude to call `register_dataset` with these arguments.

```json
{
  "dataset_id": "factory_meters",
  "path": "/absolute/path/to/mcp_app/data/imports/meters.csv",
  "timestamp_column": "observed_at",
  "numerical": ["draw"],
  "categorical": ["meter"],
  "groups": ["meter"],
  "units": {"draw": "kW"},
  "sampling_frequency": "15min",
  "description": "Power readings for each meter"
}
```

CSV registration also accepts `csv_separator` and `timestamp_format` such as `%d/%m/%Y %H:%M`. Missing values are allowed. Timestamp cells must parse. Timestamp strings with explicit offsets are normalized to UTC and stored without a timezone marker. Naive source readings keep their wall-clock time, so align clocks and offsets before combining separately registered sources.


## Import a file from Claude Desktop

1. Ask Claude to open the **Import Dataset** widget, for example “Open Import Dataset so I can upload my electricity readings.”
2. On **Local file**, choose or drop a CSV, XLSX, or Parquet file and click **Preview file**. For a semicolon- or tab-delimited CSV, select the delimiter before previewing. For Excel, select one worksheet and preview it.
3. Choose a dataset ID, the timestamp column, and the numeric measurement columns. Group labels such as station or city are optional. Set the sampling frequency and units when you know them.
4. Click **Import file**. Click **Analyze in chat** to pass the registered dataset ID to Claude. If the host shows a prompt instead, paste it into the conversation.

The widget accepts a flat table with a single header row, at least one timestamp column, and at least one numeric measurement. Use unique, non-empty headings, one observation per timestamp per group, and plain numbers with a decimal point. Leave missing measurements blank. ISO dates and timestamps are easiest to import. Excel dates stored as date cells also work. The widget includes this example.

```csv
timestamp,temperature,station
2025-01-01T08:00:00,7.3,Tehran
2025-01-01T09:00:00,,Tehran
2025-01-01T08:00:00,1.8,Tabriz
```

- Upload through the widget inside the conversation. Claude's native attachment transfer does not support custom MCP servers. The widget uses app-only tool calls to send the bytes to the local backend. The handoff to the model carries the dataset ID and schema. [Anthropic's file-transfer documentation](https://support.claude.com/en/articles/18534325-send-files-to-connected-apps-and-save-files-from-them)
- The widget accepts one file per import, up to 16 MiB, 250,000 rows, 128 columns, and 4 million cells. XLSX and Parquet also have a 128 MiB expanded-size limit. The widget previews up to eight rows and the first 16 columns. It accepts up to 24 measurement columns and eight group columns.
- For Excel, keep data on a single sheet, use a text header in row 1, and paste formulas as values if you need their results. The importer does not evaluate formulas or macros. Legacy `.xls`, `.xlsm`, password-protected workbooks, and nested Parquet data are outside the supported formats. Keep a Parquet timestamp in a normal column. CSV encoding is UTF-8, with or without a BOM.
- Offset-aware file timestamps are normalized to UTC. Offset-free timestamps retain their clock time. Specify a custom format for dates such as `31/12/2025 15:00` using `%d/%m/%Y %H:%M`. Missing or invalid timestamps and nonnumeric measurements in selected numeric columns are reported during registration.
- Successful imports preserve the source file under the local data directory and create a registered Parquet snapshot. Pending uploads are cancelable and expire after 24 hours of inactivity. A host must support MCP App rendering and app-to-server calls. Verify the file picker, import, and chat handoff in your Claude Desktop build.

## Import Open-Meteo historical weather

Ask Claude to open **Import Dataset** on **Open-Meteo**, or switch to that option in the widget. Search for a city or postal code and select a match, optionally narrowing by a two-letter country code such as `IR`. You can also enter latitude and longitude and give the site a label. Choose the inclusive dates, frequency, variables, time zone for date boundaries, and units. **Preview weather** fetches the data and shows sample rows. **Import weather dataset** registers the exact previewed snapshot. **Analyze in chat** hands its ID to Claude.

### Input examples

| What to ask Claude | Inputs to use in the widget | Example analysis |
| --- | --- | --- |
| “Compare daily temperatures in Tehran and Tabriz in 2024 and 2025.” | Search `Tehran` and `Tabriz`, country `IR`. Choose 2024-01-01 through 2025-12-31, daily, mean and maximum temperature, local dates, °C. | Compare seasonal curves and rank weeks by average daily maximum temperature. |
| “Show how Berlin's temperature and wind change over the day in July 2025.” | Add coordinates `52.52, 13.405`, label Berlin. Choose 2025-07-01 through 2025-07-31, hourly, temperature and wind speed, UTC boundaries, °C and km/h. | Plot hourly profiles and flag unusual wind or temperature values. |
| “Find the wettest weeks in Lisbon in 2024.” | Search `Lisbon`, country `PT`. Choose 2024-01-01 through 2024-12-31, daily, total precipitation, local dates, mm. | Sum daily precipitation by week and compare the wettest periods. |

Tool-based clients can use `search_weather_locations`, then pass the coordinates to `open_import` to prefill the widget. For example, these arguments open a weather preview form.

```json
{
  "source": "open_meteo",
  "dataset_id": "tehran_tabriz_2024_2025",
  "weather": {
    "locations": [
      {"label": "Tehran", "latitude": 35.6944, "longitude": 51.4215},
      {"label": "Tabriz", "latitude": 38.08, "longitude": 46.29}
    ],
    "start_date": "2024-01-01",
    "end_date": "2025-12-31",
    "frequency": "daily",
    "variables": ["temperature_2m_mean", "temperature_2m_max"],
    "timezone": "local",
    "temperature_unit": "celsius"
  }
}
```

### Open-Meteo limits and interpretation

- This integration uses the Historical Weather API with the ERA5 model. ERA5 starts on 1940-01-01 and Open-Meteo reports a roughly five-day availability delay. The widget restricts the end date to at least five UTC calendar days before today. An upstream delay or outage can make recent data unavailable even within that limit. The integration does not offer forecasts, live conditions, station observations, or a model switch. ERA5 values are gridded estimates, with roughly 25 km grid spacing, and can differ from conditions at the exact coordinates. [Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api)
- The widget supports up to five locations, eight variables, and an inclusive span of 366 days for hourly data or 3,660 days for daily data. Only variables listed in the widget are supported. Data is fetched once per location on preview. Importing the preview does not fetch again. A new preview makes a new request.
- Hourly rows use UTC timestamps even when the requested date boundaries are local. Local boundaries and daily aggregates follow Open-Meteo's fixed-offset handling for each location. This can shift boundaries relative to the actual local clock around daylight-saving changes. Use UTC boundaries for cross-location comparisons on a common clock. Daily local rows align by calendar date, so the same label can refer to different UTC intervals in different cities. [Time-zone behavior](https://open-meteo.com/en/docs/historical-weather-api#api-documentation)
- The integration uses public, keyless endpoints for non-commercial use and needs outbound internet access from the Python server. Open-Meteo applies rate limits and can count wider date ranges or larger queries as multiple calls. An HTTP 429 indicates throttling. Retry later or request fewer locations or a shorter range. Commercial API access and API-key configuration are outside this integration. [Terms](https://open-meteo.com/en/terms) · [Rate limits and pricing](https://open-meteo.com/en/pricing)
- Every city is stored as a separate `location` series. The registry records query settings, units, source grid coordinates, time zones, and attribution. Missing measurement values are kept as null. Incomplete timestamp ranges are rejected instead of silently padding rows. Include Open-Meteo and ERA5 attribution when sharing derived data. [Attribution guidance](https://open-meteo.com/en/docs/historical-weather-api#citation-acknowledgement)

## Example input files

These two CSVs are sample uploads. Choose **Local file** in the widget and open them from `examples/inputs/`. Use the default dataset ID from the filename if you plan to copy the [example prompts](examples/prompts.md).

| File | Timestamp and cadence | Measurement columns and units | Group columns |
| --- | --- | --- | --- |
| [household_power.csv](examples/inputs/household_power.csv) | `timestamp`, `h` | `Global_active_power` (kW), `Voltage` (V) | Leave empty |
| [beijing_air.csv](examples/inputs/beijing_air.csv) | `timestamp`, `h` | `PM2.5` (µg/m³), `TEMP` (°C), `WSPM` (m/s), `DEWP` (°C) | `station` |

## MCP tool reference

See the [complete tool reference](examples/tools.md) for arguments, methods, return tables, and callable examples. Examples default to the original dataset version. Pass a preprocessing result's `version_id` to analyze that snapshot. A `selection` contains inclusive `start` and `end` timestamps and a `group` mapping such as `{"station":"Aotizhongxin"}`. Use a full end timestamp for the final day when working at a subdaily frequency.

## Development

- Start Vite with `npm --prefix frontend run dev`. It serves the React source. A standalone visit shows a host prompt because data and tool calls require an MCP Apps bridge.
- To iterate on the embedded view, run `npm --prefix frontend run build` then `python -m scripts.test_host`. Open the loopback address in a browser and use `?app=import`, `?app=statistics`, `?app=anomalies`, `?app=forecasting`, or the default Explorer. Append `&dark=1` on a query URL to exercise dark theme. For automatic rebuilds, enter `frontend/` and run `npm exec -- vite build --watch`. The harness starts a fresh stdio server per request and reads the latest bundle. Claude Desktop requires a full restart after rebuilding.
- Add a calculation to `server/analytics/` and return a numeric summary plus one or more data frames. Use `Toolbox._analysis` to persist them in `server/tools.py`. Add the typed method name to `TOOLS` and its result kind to the appropriate `APP_KINDS` set.
- Extend the matching React view in `frontend/src/`. Share chart, table, and selection components via `components.tsx`. Call the backend through `mcp.ts`. Preserve the compact model-facing outputs and chart budgets.
- Run `python -m pytest -q`, `npm --prefix frontend run build`, and `npm --prefix frontend test`. Use the host logs for stdio failures and the browser console for UI failures. Print diagnostics to stderr in the server.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Connector missing | Validate the JSON, check that the launch executable and script are absolute, and fully quit and restart Claude. Verify that the desktop app or organization allows local MCP servers. |
| Server disconnects | For Docker, check that the Compose service is running, then reopen Claude Desktop. Read `mcp.log` and `mcp-server-time-series-toolbox.log` under `~/Library/Logs/Claude` on macOS or `%APPDATA%\Claude\logs` on Windows. |
| `ModuleNotFoundError` or `libomp.dylib` error | Run `uv sync --locked` and check the interpreter in the config. Install the system OpenMP runtime or generate the macOS fragment with `--bundled-openmp`. |
| Docker cannot reach a package registry or Open-Meteo | Check Docker's HTTPS access and its configured proxy. |
| Frontend build fails | Confirm Node meets the version requirement, then run `npm --prefix frontend ci` and `npm --prefix frontend run build`. Vite emits a self-contained `frontend/dist/index.html`. |
| Tools work but app does not open | Make sure the UI bundle has been built and try a new Claude chat after restarting. Hosts without MCP Apps support can still use the analytical tools and `get_result`. |
| App tool call fails | Read the in-app error. Check the selection, exact version ID, server logs, and host tool permissions. Try a shorter date range and wider bins for an expensive run. |
| Feedback saved without a new turn | Use the prompt shown by the app. A context update alone is generally deferred until a user message. [Standard context update behavior](https://apps.extensions.modelcontextprotocol.io/api/interfaces/app.McpUiUpdateModelContextRequest.html) |
| Series irregular, missing, or duplicated | Inspect `check_data_quality` by group. Resample to the intended cadence, then check whether the resulting bins contain enough data. For backtesting, prefer complete ranges or defensible causal fills. |
| Large dataset or slow tool | Use a smaller range, one group, or an immutable resampled version. Avoid very large PELT RBF fits and seasonal AutoARIMA periods above 48. |

## Analytical limits

- The import widget accepts timestamped CSV, XLSX, and Parquet files. Path-based registration accepts CSV and Parquet. Grouped time series process in isolation. For analysis that requires one series, select the exact group. Time filtering uses the registered dataset clock. Seasonal periods, lags, windows, and forecast horizons are expressed in observations.
- ACF, PACF, STL, stationarity tests, most temporal anomaly methods, PELT, and forecasting require regular cadence. A fully empty resampling bin stays missing. Fixed-grid kW integration assumes a sample represents the interval beginning at its timestamp. It applies the declared source duration and rejects duplicates and off-grid times. `min_coverage=1.0` leaves incomplete bins missing. A lower threshold measures energy over observed intervals without extrapolating the gaps.
- Forecasting is single target. LightGBM can use externally supplied future covariates for one forecast, or covariates attested as known at each origin in backtesting. Statistical intervals come from StatsForecast when valid bounds exist. LightGBM provides point forecasts.
- The validation runner fits models only on each chronological training prefix and uses identical test windows. Its MASE denominator comes from each fold's seasonal training error. It rejects versions derived with whole-series standardization, interpolation, backward fill, value-dependent filtering, or retrospective anomaly feedback. Causal transformations and fixed aggregation can be used when the prediction task targets the transformed series. External preprocessing done before registration and an analyst's choice of thresholds or time ranges require separate judgment.
- Anomaly scores are method-specific. A flag is a prompt for review. Review classifications tell Claude which points may be masked or replaced while retaining genuine events.
- The local engine loads Parquet snapshots into memory. Single-series analytical methods are capped at 100,000 rows. App charts have display limits. Time-series downsampling preserves endpoints, representative gaps, and bucket extremes. For exact values use `get_data`, `get_result`, or the Anomaly Inspector's exact neighborhood view.
- Numeric summaries and tool outputs can enter the chosen host's conversation. The local storage boundary does not control how that host stores conversation content. Host-specific UI and chat continuation behavior require checking on the target machine.

## Reproducibility and attribution

`uv.lock` and `frontend/package-lock.json` record dependency resolution. Local runtime data and computed results are Git-ignored. Source code is distributed under [MIT](LICENSE).

- **Household electricity sample** uses Georges Hebrail and Alice Berard's *Individual Household Electric Power Consumption* dataset. The CSV covers March 22 through August 16, 2010. Hourly power and voltage are means of the original minute measurements. Hours without 60 valid readings for a variable are blank. Timestamps retain the published local clock. CC BY 4.0. [UCI dataset](https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption)
- **Beijing air quality sample** uses Song Chen's *Beijing Multi-Site Air Quality* dataset. The CSV selects hourly observations for Aotizhongxin and Changping from September 2 through December 31, 2016, in the published Beijing clock. Blank measurements are preserved, and `wd` contains wind direction. CC BY 4.0. [UCI dataset](https://archive.ics.uci.edu/dataset/501/beijing+multi+site+air+quality+data)
