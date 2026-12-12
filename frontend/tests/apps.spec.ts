import { expect, test, type Page } from "@playwright/test";

async function lookup(page: Page, feedback_id: string) {
  const response = await page.request.post("/tool", {data: {name: "get_feedback", arguments: {feedback_id}}});
  return (await response.json()).structuredContent.feedback[0];
}

test("Explorer reruns a real query and sends persisted range feedback", async ({ page }) => {
  await page.goto("/");
  const ui = page.frameLocator("iframe");
  await expect(ui.getByRole("img", {name: "Interactive time series"}).first().locator(".plotly")).toBeVisible();
  await ui.getByLabel("Independent series").selectOption({label: "station: A"});
  await ui.getByLabel("From (inclusive)").fill("2025-01-02");
  await ui.getByLabel("To (inclusive)").fill("2025-01-05");
  await ui.getByLabel("Rolling mean window").fill("3");
  await ui.getByRole("button", {name: "Update view"}).click();
  await expect(ui.getByText("signal · station=A rolling mean", {exact: true}).first()).toBeVisible();
  await ui.getByRole("button", {name: "Send selected range"}).click();
  const status = ui.getByRole("status");
  await expect(status).toContainText("sent a follow-up");
  const id = (await status.innerText()).match(/[0-9a-f]{32}/)![0];
  expect(await lookup(page, id)).toMatchObject({
    start: "2025-01-02T00:00:00", end: "2025-01-05T00:00:00", group: {station: "A"},
  });
  const events = await page.evaluate(() => ((window as Window & {events?: {method: string}[]}).events ?? []).map(event => event.method));
  expect(events).toEqual(expect.arrayContaining(["ui/update-model-context", "ui/message"]));
});

test("Statistical dashboard displays distributions and recomputes a correlation matrix", async ({page}) => {
  await page.goto("/?app=statistics&dark=1");
  const ui = page.frameLocator("iframe");
  await expect(ui.getByRole("img", {name: "Box plots"}).locator(".plotly")).toBeVisible();
  await ui.getByLabel("Analysis").selectOption("correlation");
  await ui.getByLabel("Independent series").selectOption({label: "station: A"});
  await ui.getByRole("button", {name: "Run analysis"}).click();
  await expect(ui.getByRole("img", {name: "Correlation matrix"}).locator(".plotly")).toBeVisible();
  await expect(ui.getByRole("heading", {name: "Aligned observation pairs"})).toBeVisible();
});

test("Anomaly Inspector reruns, inspects exact neighbors, and saves feedback with host fallback", async ({page}) => {
  await page.goto("/?app=anomalies&unsupported=1");
  const ui = page.frameLocator("iframe");
  await ui.getByLabel("Score threshold").fill("4");
  await ui.getByRole("button", {name: "Rerun detection"}).click();
  const classification = ui.getByLabel(/^Classification for /).first();
  await expect(classification).toBeVisible();
  const id = (await classification.getAttribute("aria-label"))!.split(" ").at(-1)!;
  await ui.getByRole("button", {name: id, exact: true}).click();
  await expect(ui.getByRole("img", {name: `Observations near ${id}`}).locator(".plotly")).toBeVisible();
  await classification.selectOption("measurement_error");
  await ui.getByLabel("Review comment").fill("Confirmed test spike");
  await ui.getByRole("button", {name: "Send feedback (1)"}).click();
  const status = ui.getByRole("status");
  await expect(status).toContainText("Paste into chat");
  const saved = (await status.innerText()).match(/[0-9a-f]{32}/)![0];
  expect(await lookup(page, saved)).toMatchObject({comment: "Confirmed test spike",
    decisions: [{observation_id: id, classification: "measurement_error"}]});
});

test("Forecast app computes a backtest, toggles intervals and persists a model choice", async ({page}) => {
  await page.goto("/?app=forecasting");
  const ui = page.frameLocator("iframe");
  await expect(ui.getByRole("img", {name: "Forecast time series"}).locator(".plotly")).toBeVisible();
  await ui.getByLabel("Prediction intervals").uncheck();
  await ui.getByLabel("Run mode").selectOption("backtest");
  await ui.getByLabel("Forecast horizon").fill("5");
  await ui.getByRole("button", {name: "Run backtest"}).click();
  await expect(ui.getByRole("heading", {name: "Error metrics by model"})).toBeVisible();
  await expect(ui.getByRole("img", {name: "Residuals by forecast lead"}).locator(".plotly")).toBeVisible();
  await ui.getByLabel("Model for further analysis").selectOption("Naive");
  await ui.getByRole("button", {name: "Send model choice"}).click();
  const status = ui.getByRole("status");
  await expect(status).toContainText("sent a follow-up");
  expect(await lookup(page, (await status.innerText()).match(/[0-9a-f]{32}/)![0])).toMatchObject({model: "Naive"});
});

test("import widget explains formats, uploads a CSV, and hands its dataset ID to chat", async ({page}) => {
  await page.goto("/?app=import&unsupported=1");
  const ui = page.frameLocator("iframe");
  await expect(ui.getByRole("heading", {name: "Prepare your file"})).toBeVisible();
  await ui.getByLabel("Dataset file").setInputFiles({
    name: "widget_readings.csv", mimeType: "text/csv",
    buffer: Buffer.from("timestamp,load,station\n2025-01-01,4.2,A\n2025-01-02,7.5,A\n"),
  });
  await ui.getByRole("button", {name: "Preview file"}).click();
  await expect(ui.getByRole("heading", {name: "File preview"})).toBeVisible();
  await ui.getByRole("group", {name: "Group columns (optional)"}).getByLabel("station").check();
  await ui.getByRole("button", {name: "Import file"}).click();
  await expect(ui.getByRole("heading", {name: "Dataset imported"})).toBeVisible();
  await ui.getByRole("button", {name: "Analyze in chat"}).click();
  await expect(ui.getByRole("status")).toContainText("Use dataset widget_readings");
  const result = await page.request.post("/tool", {data: {name: "inspect_dataset", arguments: {dataset_id: "widget_readings"}}});
  expect((await result.json()).structuredContent).toMatchObject({rows: 2, groups: ["station"]});
});

test("Open-Meteo widget previews both locations and imports the selected weather snapshot", async ({page}) => {
  test.skip(process.env.TS_TEST_WEATHER_LIVE !== "1", "Requires access to the Open-Meteo archive");
  await page.goto("/?app=import&weather=1");
  const ui = page.frameLocator("iframe");
  await expect(ui.getByRole("button", {name: "Remove Tehran"})).toBeVisible();
  await expect(ui.getByRole("button", {name: "Remove Tabriz"})).toBeVisible();
  await ui.getByRole("button", {name: "Preview weather"}).click();
  await expect(ui.getByRole("heading", {name: "Weather preview"})).toBeVisible();
  await ui.getByRole("button", {name: "Import weather dataset"}).click();
  await expect(ui.getByRole("heading", {name: "Dataset imported"})).toBeVisible();
  const result = await page.request.post("/tool", {data: {name: "inspect_dataset",
    arguments: {dataset_id: "weather_Tehran_daily"}}});
  expect((await result.json()).structuredContent).toMatchObject({
    rows: 8, groups: ["location"], source: {provider: "Open-Meteo", model: "ERA5"},
  });
});
