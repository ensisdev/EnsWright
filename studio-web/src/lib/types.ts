export interface Part3D {
  id: string;
  kind?: string;
  label?: string;
  material?: string;
  pos: [number, number, number];
  scale: [number, number, number];
  quat?: [number, number, number, number];
  euler?: [number, number, number];
  color?: [number, number, number];
}

export interface AnimFrame {
  index: number;
  label?: string;
  live_displays?: number;
  parts: Part3D[];
}

export interface Scene3DSummary {
  id: string;
  title: string;
  updated_ms?: number;
  parts: number;
  frame_count?: number;
  sheet?: string | null;
}

export interface Scene3DDetail {
  id: string;
  title: string;
  parts: Part3D[];
  frames?: AnimFrame[];
  sheet_rel?: string | null;
  analysis?: {
    part_count?: number;
    frame_count?: number;
    anomalies?: unknown[];
    bounds?: { center?: [number, number, number]; size?: [number, number, number] };
  };
}

export interface RunSummary {
  id: string;
  kind: string;
  status: string;
  title: string;
  duration_ms?: number;
  updated_ms?: number;
}

export interface InventoryItem {
  slot: number;
  material?: string;
  name?: string;
  amount?: number;
  count?: number;
}

export interface SecurityFinding {
  code: string;
  severity: string;
  message: string;
  file?: string;
  class?: string;
}

export interface RunDetail extends RunSummary {
  results?: Array<{ target: string; passed: boolean; build?: string; startup_seconds?: number }>;
  checks?: Array<{ name: string; passed: boolean; detail?: unknown }>;
  inventory?: { title?: string; size?: number; items?: InventoryItem[]; slots?: InventoryItem[] };
  inventories?: Array<{ title?: string; size?: number; items?: InventoryItem[]; slots?: InventoryItem[] }>;
  security_findings?: SecurityFinding[];
  audit?: { verdict?: string; security_findings?: SecurityFinding[] };
  plugin_attribution?: Array<{ package: string; weight: number }>;
  blocking_alerts?: Array<{ code: string; severity: string; thread: string; symbol: string }>;
  frames?: Array<{ index: number; elapsed_ms: number; kind: string; player?: string; payload?: unknown }>;
  summary?: Record<string, unknown>;
}

export interface Overview {
  name: string;
  version: string;
  root: string;
  families: string[];
  runs: RunSummary[];
  scenes3d: Scene3DSummary[];
  recent_events?: Array<{ seq: number; kind: string }>;
  counts: { runs: number; passed: number; failed: number; scenes3d: number };
}
