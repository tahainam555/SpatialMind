export type Wall = 'north' | 'south' | 'east' | 'west';
export type OpeningKind = 'door' | 'window';
export type RoomType = 'bedroom' | 'living_room' | 'office';

export interface Opening {
  kind: OpeningKind;
  wall: Wall;
  offset: number;
  width: number;
}

export interface Room {
  width: number;
  depth: number;
  height: number;
  openings: Opening[];
}

export interface PlacedObject {
  id: string;
  category: string;
  width: number;
  depth: number;
  height: number;
  x: number;
  y: number;
  rotation: number;
  elevation: number;
  supported_by?: string | null;
}

export interface ObjectRequest {
  category: string;
  quantity: number;
}

export interface Constraint {
  type: string;
  subject: string;
  target?: string | null;
  wall?: Wall | null;
  distance?: number | null;
}

export interface SceneSpec {
  room_type: RoomType;
  room?: Room | null;
  objects: ObjectRequest[];
  constraints: Constraint[];
  style?: string | null;
}

export type Severity = 'critical' | 'major' | 'minor';

export interface Violation {
  kind: string;
  objects: string[];
  message: string;
  magnitude: number;
  hard: boolean;
  severity: Severity;
  suggestion: string;
}

export interface ConstraintResult {
  constraint: string;
  satisfied: boolean;
  detail: string;
}

export interface VerificationReport {
  violations: Violation[];
  constraint_results: ConstraintResult[];
  metrics: Record<string, number>;
  score: number;
  passed: boolean;
}

export interface TraceStep {
  stage: string;
  iteration: number;
  duration_ms: number;
  summary: string;
  passed?: boolean | null;
}

export interface ScenePayloadObject {
  id: string;
  category: string;
  asset: string;
  asset_source: string;
  model_path?: string | null;
  texture_path?: string | null;
  thumbnail_path?: string | null;
  scale: [number, number, number];
  location: [number, number, number];
  rotation_z_deg: number;
  dimensions: [number, number, number];
  supported_by?: string | null;
  front_clearance: number;
}

export interface ScenePayload {
  format: string;
  style?: string | null;
  room: Room;
  objects: ScenePayloadObject[];
}

export interface SemanticResult {
  constraint: string;
  statement: string;
  satisfied: boolean;
  confidence: number;
  reason: string;
  geometric: boolean;
  agrees: boolean;
}

export interface SemanticReport {
  verifier: string;
  status: 'ok' | 'skipped' | 'failed';
  message: string;
  results: SemanticResult[];
  agreement: number;
  image_png_b64?: string | null;
}

export interface RenderResult {
  status: 'skipped' | 'rendered' | 'failed';
  message: string;
  run_id?: string | null;
  renders: string[];
  blend_file?: string | null;
  blender_version?: string | null;
  construction_issues: string[];
  duration_ms: number;
}

export interface GenerationResult {
  prompt: string;
  provider: string;
  spec: SceneSpec;
  memory: {
    room: Room;
    constraints: Constraint[];
    objects: Record<string, PlacedObject>;
    iteration: number;
    events: Array<{ iteration: number; action: string; detail: string }>;
  };
  scene: ScenePayload;
  initial_report: VerificationReport;
  final_report: VerificationReport;
  iterations: number;
  passed: boolean;
  refined: boolean;
  fault_injected: string | null;
  reference_image: 'none' | 'used' | 'ignored';
  semantic?: SemanticReport | null;
  render?: RenderResult | null;
  trace: TraceStep[];
  total_ms: number;
}

export interface CatalogItem {
  category: string;
  width: number;
  depth: number;
  height: number;
  freestanding: boolean;
  front_clearance: number;
  supported_on: string[];
}

export interface HealthInfo {
  status: string;
  version: string;
  provider: string;
  vision?: boolean;
  blender?: boolean;
  assets?: number;
  degraded?: string;
}

export interface SystemSummary {
  system: string;
  runs: number;
  pass_rate: number;
  completeness: number;
  relation_satisfaction: number;
  collisions: number;
  boundary_violations: number;
  clearance_violations: number;
  opening_blocks: number;
  support_violations: number;
  mean_iterations: number;
  mean_score: number;
  mean_ms: number;
}

export interface RunMetrics {
  case_id: string;
  room_type: string;
  system: string;
  objects_requested: number;
  objects_placed: number;
  completeness: number;
  relations_total: number;
  relations_satisfied: number;
  relation_satisfaction: number;
  collisions: number;
  hard_violations: number;
  passed: boolean;
  iterations: number;
  initial_score: number;
  final_score: number;
}

export interface EvaluationReport {
  provider: string;
  cases: number;
  runs: RunMetrics[];
  summaries: SystemSummary[];
  refinement: {
    faulted_runs: number;
    detected: number;
    repaired: number;
    repaired_without_loop: number;
    mean_score_before: number;
    mean_score_after: number;
    mean_iterations: number;
  };
  errors: Array<{ case_id: string; error: string }>;
  duration_ms: number;
}
