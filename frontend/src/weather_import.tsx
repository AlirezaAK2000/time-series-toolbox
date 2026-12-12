import { useState } from "react";
import { Card, Checks, Field, Options, RunButton, Table } from "./components";
import { call } from "./mcp";
import {
  datasetName, identifierPattern, type ImportLaunch, type Location, type Registered, type RegisteredCallback,
  type WeatherFrequency, type WeatherQuery,
} from "./import_types";
import type { Row } from "./types";

type Match = Omit<Location, "label"> & {id: number; name: string; country?: string; admin1?: string};
type Preview = {
  draft_id: string;
  rows: number;
  preview: Row[];
  units: Record<string, string>;
  source: { attribution: string; clock: string };
};

function defaults(initial: ImportLaunch): WeatherQuery {
  const end = initial.options.latest_date;
  const start = new Date(`${end}T00:00:00Z`);
  start.setUTCDate(start.getUTCDate() - 29);
  return initial.weather ?? {
    locations: [], start_date: start.toISOString().slice(0, 10), end_date: end,
    frequency: "daily", variables: ["temperature_2m_mean", "temperature_2m_max"],
    timezone: "local", temperature_unit: "celsius", wind_speed_unit: "kmh", precipitation_unit: "mm",
  };
}

export function WeatherImport({ initial, registered }: {initial: ImportLaunch; registered: RegisteredCallback}) {
  const options = initial.options;
  const [query, setQuery] = useState(() => defaults(initial));
  const [target, setTarget] = useState(initial.dataset_id ?? "");
  const [place, setPlace] = useState("");
  const [country, setCountry] = useState("");
  const [matches, setMatches] = useState<Match[]>([]);
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const [label, setLabel] = useState("");
  const [snapshot, setSnapshot] = useState<Preview>();
  const [previewOf, setPreviewOf] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [searchStatus, setSearchStatus] = useState("");
  const formKey = JSON.stringify(query);
  function change<K extends keyof WeatherQuery>(key: K, value: WeatherQuery[K]) {
    setQuery(current => ({ ...current, [key]: value }));
  }
  const add = (value: Location) => {
    if (query.locations.length >= options.max_locations) return;
    if (query.locations.some(item => item.label.toLowerCase() === value.label.toLowerCase())) {
      setError("Give each location a distinct name.");
      return;
    }
    change("locations", [...query.locations, value]);
    setError("");
  };
  const lookup = async () => {
    setBusy("Searching for locations…"); setError(""); setSearchStatus(""); setMatches([]);
    try {
      const result = await call<{locations: Match[]}>("search_weather_locations", {
        name: place.trim(), country_code: country.trim() || null,
      });
      setMatches(result.locations);
      if (!result.locations.length) setSearchStatus("No matches. Try another spelling or add coordinates.");
    } catch (exception) {setError(String(exception));}
    finally {setBusy("");}
  };
  const addCoordinates = () => {
    const lat = Number(latitude), lon = Number(longitude);
    if (!latitude.trim() || !longitude.trim() || !Number.isFinite(lat) || !Number.isFinite(lon)
      || Math.abs(lat) > 90 || Math.abs(lon) > 180) {
      setError("Enter latitude between −90 and 90 and longitude between −180 and 180.");
      return;
    }
    add({latitude: lat, longitude: lon, label: label.trim() || `${lat}, ${lon}`});
  };
  const load = async () => {
    setBusy("Fetching historical weather…"); setError("");
    try {
      const result = await call<Preview>("preview_open_meteo", {query});
      if (snapshot) void call("discard_import", {draft_id: snapshot.draft_id}).catch(() => undefined);
      setSnapshot(result); setPreviewOf(formKey);
      if (!target) setTarget(datasetName(`weather_${query.locations[0].label}_${query.frequency}`));
    } catch (exception) {setError(String(exception));}
    finally {setBusy("");}
  };
  const save = async () => {
    if (!snapshot || previewOf !== formKey) return;
    setBusy("Registering weather dataset…"); setError("");
    try {
      registered(await call<Registered>("import_weather_preview", {draft_id: snapshot.draft_id, dataset_id: target.trim()}));
    } catch (exception) {setError(String(exception));}
    finally {setBusy("");}
  };
  const available = options.variables[query.frequency];
  const setFrequency = (frequency: WeatherFrequency) => setQuery(current => ({
    ...current, frequency, variables: frequency === "daily" ? ["temperature_2m_mean"] : ["temperature_2m"],
  }));
  const limited = query.locations.length >= options.max_locations;
  return <>
    <Card title="Locations" note={`Up to ${options.max_locations} locations`}>
      <form className="import-form" onSubmit={event => event.preventDefault()}>
        <div className="controls">
          <Field label="City or postal code"><input value={place} maxLength={120} placeholder="Tehran"
            onChange={event => setPlace(event.target.value)}/></Field>
          <Field label="Country code (optional)"><input value={country} maxLength={2} placeholder="IR" pattern="[A-Za-z]{2}"
            onChange={event => setCountry(event.target.value.toUpperCase())}/></Field>
        </div>
        <div className="actions"><RunButton disabled={Boolean(busy) || place.trim().length < 2 || limited}
          run={() => void lookup()}>Search locations</RunButton></div>
      </form>
      {searchStatus && <p className="hint">{searchStatus}</p>}
      {matches.length > 0 && <ul className="locations">{matches.map(item => {
        const name = [...new Set([item.name, item.admin1, item.country].filter(Boolean))].join(", ");
        return <li key={item.id}><span>{name} <small>{item.latitude.toFixed(3)}, {item.longitude.toFixed(3)}</small></span>
          <button type="button" disabled={Boolean(busy) || limited} onClick={() => add({label: name, latitude: item.latitude, longitude: item.longitude})}>
            Add <span className="visually-hidden">{name}</span>
          </button>
        </li>;
      })}</ul>}
      <details>
        <summary>Enter coordinates</summary>
        <div className="controls">
          <Field label="Location label (optional)"><input value={label} maxLength={140} onChange={e => setLabel(e.target.value)}/></Field>
          <Field label="Latitude"><input value={latitude} type="number" step="any" min="-90" max="90"
            onChange={e => setLatitude(e.target.value)}/></Field>
          <Field label="Longitude"><input value={longitude} type="number" step="any" min="-180" max="180"
            onChange={e => setLongitude(e.target.value)}/></Field>
        </div>
        <div className="actions"><button type="button" disabled={Boolean(busy) || limited || !latitude || !longitude}
          onClick={addCoordinates}>Add coordinates</button></div>
      </details>
      {query.locations.length > 0 && <ul className="locations selected-locations">
        {query.locations.map(item => <li key={item.label}>
          <span>{item.label} <small>{item.latitude.toFixed(3)}, {item.longitude.toFixed(3)}</small></span>
          <button type="button" disabled={Boolean(busy)} onClick={() =>
            change("locations", query.locations.filter(value => value.label !== item.label))}>
            Remove <span className="visually-hidden">{item.label}</span>
          </button>
        </li>)}
      </ul>}
    </Card>
    <form className="panel" onSubmit={event => event.preventDefault()}>
      <div className="controls">
        <Field label="Start date"><input type="date" required min={options.start_date} max={options.latest_date}
          value={query.start_date} onChange={e => change("start_date", e.target.value)}/></Field>
        <Field label="End date (inclusive)"><input type="date" required min={query.start_date || options.start_date}
          max={options.latest_date} value={query.end_date} onChange={e => change("end_date", e.target.value)}/></Field>
        <Field label="Frequency"><select value={query.frequency} onChange={e => setFrequency(e.target.value as WeatherFrequency)}>
          <Options options={[["daily", "Daily"], ["hourly", "Hourly"]]}/></select></Field>
        <Field label="Date boundaries"><select value={query.timezone}
          onChange={e => change("timezone", e.target.value as WeatherQuery["timezone"])}>
          <Options options={[["local", "Local by location"], ["UTC", "UTC"]]}/></select></Field>
        <Field label="Temperature unit"><select value={query.temperature_unit}
          onChange={e => change("temperature_unit", e.target.value as WeatherQuery["temperature_unit"])}>
          <Options options={[["celsius", "°C"], ["fahrenheit", "°F"]]}/></select></Field>
        <Field label="Wind speed unit"><select value={query.wind_speed_unit}
          onChange={e => change("wind_speed_unit", e.target.value as WeatherQuery["wind_speed_unit"])}>
          <Options options={[["kmh", "km/h"], ["ms", "m/s"], ["mph", "mph"]]}/></select></Field>
        <Field label="Precipitation unit"><select value={query.precipitation_unit}
          onChange={e => change("precipitation_unit", e.target.value as WeatherQuery["precipitation_unit"])}>
          <Options options={[["mm", "mm"], ["inch", "inches"]]}/></select></Field>
      </div>
      <Checks label="Weather variables" names={Object.values(available)} selected={query.variables.map(name => available[name])}
        onChange={labels => change("variables", Object.keys(available).filter(key => labels.includes(available[key])))}/>
      <p className="hint">ERA5 historical reanalysis · Up to {options.range_limits[query.frequency].toLocaleString()} days per request.
        {query.frequency === "hourly" ? " Hourly timestamps are stored in UTC." : " Daily timestamps label the calendar day in the selected time zone."}</p>
      <div className="actions"><RunButton disabled={Boolean(busy) || !query.locations.length || !query.variables.length
        || query.variables.length > options.max_variables} run={() => void load()}>Preview weather</RunButton></div>
      {busy && <p className="status" role="status">{busy}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </form>
    {snapshot && <Card title="Weather preview" note={`${snapshot.rows.toLocaleString()} rows · ${snapshot.source.clock}`}>
      <Table rows={snapshot.preview} limit={8}/>
      <p className="hint">{Object.entries(snapshot.units).map(([name, unit]) => `${available[name] ?? name} (${unit})`).join(" · ")}</p>
      <p className="hint">{snapshot.source.attribution}</p>
      {previewOf !== formKey && <p className="hint">Preview the updated settings before importing.</p>}
      <form className="import-form" onSubmit={event => event.preventDefault()}>
        <Field label="Dataset ID"><input required pattern={identifierPattern} maxLength={80}
          value={target} onChange={e => setTarget(e.target.value)}/></Field>
        <div className="actions"><RunButton disabled={Boolean(busy) || previewOf !== formKey}
          run={() => void save()}>Import weather dataset</RunButton></div>
      </form>
    </Card>}
  </>;
}
