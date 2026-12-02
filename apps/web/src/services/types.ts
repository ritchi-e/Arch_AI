export type Dist = { type: "constant" | "normal" | "lognormal" | "exponential" | "uniform" | "empirical"; mean: number; cv?: number; min?: number | null; max?: number | null; samples?: number[] | null };

export interface CNode {
  id: string;
  type: string;
  name?: string;
  schema_version?: string;
  execution_mode?: "simulated" | "real" | "hybrid";
  config: Record<string, any>;
  resources?: Record<string, any>;
  behaviour?: Record<string, any>;
  metadata?: Record<string, any>;
  parent_id?: string | null;
  position?: { x: number; y: number } | null;
  adapter?: Record<string, any> | null;
}

export interface CEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  config?: Record<string, any>;
}

export interface Graph {
  schema_version?: string;
  id?: string | null;
  name: string;
  description?: string;
  nodes: CNode[];
  edges: CEdge[];
  metadata?: Record<string, any>;
}

export interface ComponentType {
  type: string;
  label: string;
  category: string;
  description: string;
  icon: string;
  request_path: boolean;
  is_group: boolean;
  is_source: boolean;
  group: string;
  base_type: string;
  incoming: string[] | null;
  default_incoming_edge: string;
  defaults: Record<string, any>;
  config_schema: any;
}

export interface Catalog {
  categories: Record<string, string>;
  edge_types: string[];
  components: ComponentType[];
}

export interface Project {
  id: string; name: string; description: string; visibility: string; role: string;
  settings: Record<string, any>; architectures: number; simulations: number; created_at: string; updated_at: string;
  first_architecture_id?: string;
}

export interface Version { id: string; version_number: number; label: string; created_at: string; graph?: Graph; components?: number }
export interface Architecture { id: string; project_id: string; name: string; active_version: Version & { graph: Graph }; version_count: number }

export interface Summary {
  requests: number; completed: number; failed: number; error_rate: number; throughput_rps: number; offered_rps: number;
  latency_ms: Record<"mean" | "p50" | "p90" | "p95" | "p99" | "max" | "min" | "count", number>;
  failure_kinds: Record<string, number>; failure_components: Record<string, number>;
  async_latency_ms: Record<string, number>; counters: Record<string, number>;
  network_ms_per_request: number; retry_ms_per_request: number; wall_clock_s: number; speedup: number | null;
}

export interface SimRun {
  id: string; project_id: string; architecture_id?: string; architecture_name?: string; version_number?: number;
  architecture_version_id: string; name: string; execution_mode: string; status: string; progress: number;
  error?: string | null; configuration: any; random_seed: number; created_at: string; completed_at?: string | null;
  summary?: Pick<Summary, "throughput_rps" | "error_rate" | "latency_ms" | "requests">; hourly_cost?: number | null;
}

export interface ComponentResult {
  id: string; type: string; name: string; provenance: string; arrivals: number; completed: number; errors: number;
  error_kinds: Record<string, number>; rejected: number; retries: number; throughput_rps: number;
  utilisation_avg: number; utilisation_peak: number; queue_avg: number; queue_peak: number;
  queue_wait_ms: Record<string, number>; latency_ms: Record<string, number>;
  latency_contribution_ms: { queue: number; service: number }; counters: Record<string, number>; details: any;
}

export interface Bottleneck {
  component_id: string; component_type: string; name: string; reasons: string[]; severity: number;
  evidence: Record<string, number>; likely_root_cause?: boolean; likely_symptom_of?: string[]; provenance: string;
}

export interface Costs {
  hourly_cost: number; monthly_cost: number; by_category: Record<string, number>;
  lines: { component_id: string | null; name: string; category: string; hourly: number; basis: string; usage_based: boolean }[];
  energy: any; gpu: any; unit_economics: Record<string, number | null>; basis: string; assumptions: any;
}

export interface Result {
  simulation: SimRun;
  run: any;
  summary: Summary;
  components: Record<string, ComponentResult>;
  edges: Record<string, Record<string, number>>;
  timeseries: { t: number[]; global: Record<string, number[]>; components: Record<string, Record<string, number[]>> };
  events: { t: number; type: string; component: string | null; payload: any }[];
  failures: any[];
  traces: { correlation_id: string; latency_ms: number; status: string; start_ms: number; spans: { component: string; start_ms: number; end_ms: number; queue_ms: number; status: string }[] }[];
  bottlenecks: Bottleneck[];
  costs: Costs;
  replications?: any;
  measurements?: Record<string, any>;
}

export interface Recommendation {
  id: string; recommendation_id?: string; type: string; component_id: string | null; problem: string; evidence: Record<string, any>;
  suggested_change: string; patch: any[]; patch_description?: string[]; expected_effect: { label: string; text: string };
  cost_implication: string; confidence: string; assumptions: string[]; status: string; applied_version_id?: string | null;
}
