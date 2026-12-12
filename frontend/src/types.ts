export type Value = string | number | boolean | null;
export type Row = Record<string, Value>;
export type View = "explorer" | "statistics" | "anomalies" | "forecasting";
export type Launch = { app: View; result_id: string };
export type Dataset = {
  numerical: string[];
  units: Record<string, string>;
  groups: string[];
  group_options: Row[];
  time_kind: "timestamp" | "calendar";
  frequency: string | null;
  time_start: string;
  time_end: string;
};
export type Selection = {start?: string; end?: string; group?: Row};
export type Result = {
  result_id: string;
  dataset_id: string;
  version_id: string;
  result_type: string;
  summary: Record<string, unknown>;
  parameters: Record<string, unknown>;
  dataset: Dataset;
  tables: Record<string, { rows: Row[]; total_rows: number }>;
};
export type Update = (tool: string, args: Record<string, unknown>) => Promise<void>;
export type Busy = boolean;
