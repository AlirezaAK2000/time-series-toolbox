import type { Row } from "./types";

export type Source = "file" | "open_meteo";
export type WeatherFrequency = "daily" | "hourly";
export type Location = {label: string; latitude: number; longitude: number};
export type WeatherQuery = {
  locations: Location[];
  start_date: string;
  end_date: string;
  frequency: WeatherFrequency;
  variables: string[];
  timezone: "local" | "UTC";
  temperature_unit: "celsius" | "fahrenheit";
  wind_speed_unit: "kmh" | "ms" | "mph";
  precipitation_unit: "mm" | "inch";
};
export type ImportLaunch = {
  app: "import";
  source: Source;
  dataset_id: string | null;
  weather: WeatherQuery | null;
  options: {
    file_limit: number;
    max_locations: number;
    max_variables: number;
    variables: Record<WeatherFrequency, Record<string, string>>;
    range_limits: Record<WeatherFrequency, number>;
    start_date: string;
    latest_date: string;
  };
};
export type Registered = {
  dataset_id: string;
  version_id: string;
  rows: number;
  timestamp_column: string;
  numerical: string[];
  groups: string[];
  units: Record<string, string>;
  frequency: string | null;
};
export type RegisteredCallback = (result: Registered) => void;

export const identifierPattern = "[A-Za-z0-9][A-Za-z0-9_-]{0,79}";

export function datasetName(name: string) {
  return name.trim().replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^[^A-Za-z0-9]+/, "").slice(0, 80);
}

export type FilePreview = {
  columns: string[];
  rows: number;
  preview: Row[];
  timestamp_candidates: string[];
  numeric_candidates: string[];
  error?: string;
  sheets?: string[];
  sheet?: string;
};
