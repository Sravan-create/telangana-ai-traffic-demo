export type ArmId = 'NORTH' | 'SOUTH' | 'EAST' | 'WEST';
export type JunctionId = 'J1' | 'J2';
export type NavViewId =
  | 'overview'
  | 'connectors'
  | 'decisions'
  | 'yolo_demo'
  | 'policy';

export const NAV_BREADCRUMBS: Record<
  NavViewId,
  { group: 'Monitoring' | 'Configuration'; title: string; subtitle: string }
> = {
  overview: {
    group: 'Monitoring',
    title: 'Operations Dashboard',
    subtitle: 'Executive overview of autonomous traffic signal control & M4 NPU telemetry',
  },
  connectors: {
    group: 'Monitoring',
    title: 'Corridor Connectors',
    subtitle: 'Dual-crossroad green-wave offset synchronization & 8-signal AI priority arbitration',
  },
  decisions: {
    group: 'Monitoring',
    title: 'AI Decision Runs',
    subtitle: 'Per-signal MLX VLM endpoints, Last-5 timestamped trace & decision history',
  },
  yolo_demo: {
    group: 'Monitoring',
    title: 'YOLO Vision Demo',
    subtitle: 'Live M4 Neural Engine YOLOv11n detections & DPDP masking on real Indian CCTV',
  },
  policy: {
    group: 'Configuration',
    title: 'Policy & Thresholds',
    subtitle: 'Operational timing profiles, 25s green bounds & manual safety overrides',
  },
};

export type SignalColor = 'GREEN' | 'YELLOW' | 'RED';
export type SignalPhase = 'GREEN' | 'YELLOW' | 'ALL_RED' | 'RED';
export type TierId = 'TIER_1' | 'TIER_2' | 'TIER_3';
export type TierStatus = 'healthy' | 'degraded' | 'critical';

export type VehicleType = 'two_wheeler' | 'auto_rickshaw' | 'car' | 'bus' | 'ambulance';

export type ScenarioId =
  | 'NORMAL_BALANCED'
  | 'IT_CORRIDOR_PEAK'
  | 'CONNECTORS_2_CROSSROADS'
  | 'EMERGENCY_AMBULANCE'
  | 'DUAL_AMBULANCE'
  | 'INTERSECTION_BLOCKED'
  | 'VIP_CORRIDOR'
  | 'EMPTY_ACTIVE_ROAD'
  | 'EQUAL_VOLUME_TIE'
  | 'LOW_VOLUME_VLM_EDGE'
  | 'SIMULATE_VLM_STALL'
  | 'SIMULATE_CAMERA_DROP';

export type ProfileId =
  | 'IT_CORRIDOR_PEAK'
  | 'WEEKEND_MALL_SURGE'
  | 'VIP_GREEN_WAVE'
  | 'NIGHT_LOW_VOLUME';

export type RbacRole = 'Super Admin' | 'Traffic DCP' | 'Zone Inspector' | 'Auditor';

export type ConnectorPriorityMode = 'J1_FIRST' | 'J2_FIRST' | 'AI_AUTO';
export type ConnectorSyncStatus = 'GREEN_WAVE_SYNCED' | 'SPILLBACK_HOLD' | 'IDLE';

export interface RolePermissions {
  can_edit_config: boolean;
  can_switch_profile: boolean;
  can_force_override: boolean;
  can_trigger_scenario: boolean;
  can_manage_connector?: boolean;
  can_view_audit: boolean;
}

export interface VehicleCounts {
  two_wheeler: number;
  auto_rickshaw: number;
  car: number;
  bus: number;
  ambulance: number;
}

export interface ArmState {
  color: SignalColor;
  countdown_sec: number;
  queued_vehicles: number;
  pcu: number;
  counts: VehicleCounts;
  emergency: boolean;
  camera_ok: boolean;
  skips: number;
  red_wait_sec: number;
}

export interface SimVehicle {
  id: string;
  arm: ArmId;
  type: VehicleType;
  lane: number;
  progress: number;
  speed: number;
  is_emergency: boolean;
}

export interface HardwareTelemetry {
  npu_compute_unit: string;
  npu_latency_ms: number;
  vlm_model: string;
  vlm_status: string;
  vlm_latency_ms: number;
  mlx_metal_active: boolean;
}

export interface SignalState {
  active_arm: ArmId;
  phase: SignalPhase;
  remaining_sec: number;
  phase_duration_sec: number;
  interlock_verified: boolean;
  next_planned_arm: string;
  yolo_poll_interval_sec: number;
  yolo_next_check_sec: number;
  lookahead_active: boolean;
  ambulance_post_clear_sec: number;
  vip_active?: boolean;
  intersection_blocked?: boolean;
  halted_arms?: string[];
  dual_ambulance_queue?: string[];
  arms: Record<ArmId, ArmState>;
}

export interface Last5SignalEntry {
  arm: string;
  vehicle_count: number;
  pcu?: number;
  timestamp: string;
  duration_sec?: number;
  red_wait_sec?: number;
}

export interface DecisionState {
  mode: string;
  last_decision: {
    green_arm: string;
    duration_sec: number;
    reason: string;
  };
  last_4_greens: string[];
  last_5_signals?: Last5SignalEntry[];
  fairness_override: boolean;
  emergency_override: boolean;
  decided_at: string;
  endpoint: string;
  trigger: string;
  latency_ms: number;
  http_status: number;
}

export interface PerSignalEndpointState {
  endpoint: string;
  arm?: string;
  status: string;
  http_status: number;
  latency_ms: number;
  trigger?: string;
  calls?: number;
  last_called_at?: string;
  last_payload?: Record<string, unknown>;
}

export interface DecisionHistoryItem {
  id: string | number;
  junction_id: JunctionId | string;
  junction_alias?: JunctionId | string;
  junction_name: string;
  green_arm: string;
  duration_sec: number;
  mode: string;
  trigger_reason?: string;
  red_wait_sec?: number;
  vehicle_count?: number;
  endpoint?: string;
  reason: string;
  latency_ms?: number;
  fairness_override: boolean;
  emergency_override: boolean;
  decided_at: string;
}

export interface ProfileConfig {
  vlm_threshold: number;
  default_green?: number;
  min_green: number;
  max_green: number;
  max_skips: number;
  yolo_poll_sec?: number;
  lookahead_sec?: number;
  ambulance_post_clear_sec?: number;
  yellow_sec: number;
  all_red_sec: number;
  description?: string;
}

export interface ProfileSummary {
  active_profile: string;
  config: ProfileConfig;
}

export interface ProfilesResponse {
  active_profile: string;
  profiles: Record<string, ProfileConfig>;
}

export interface KpiMetrics {
  avg_wait_saved_pct: number;
  ghost_greens_eliminated: number;
  vehicles_cleared_per_hr: number;
  baseline_cleared_per_hr: number;
  avg_wait_ai_sec: number;
  avg_wait_atc_sec: number;
}

export interface AlertItem {
  id: string;
  ts: string;
  tier: string;
  severity: string;
  message: string;
}

export interface ScenarioState {
  active_scenario: string;
  vlm_stall_simulated: boolean;
  camera_drop_simulated: boolean;
  video_source: string;
}

export interface ConnectorEndpoint {
  id: JunctionId;
  name: string;
  arm: ArmId;
}

export interface CorridorDecision {
  j1_green: string;
  j2_green: string;
  red_arms: string[];
  timestamp: string;
  latency_ms?: number;
  reason?: string;
  all_8_counts?: Record<
    string,
    { vehicle_count?: number; pcu?: number; red_wait_sec?: number } | number
  >;
}

export interface BridgeVehicle {
  id: string;
  type: VehicleType;
  dir: 'J1_TO_J2' | 'J2_TO_J1';
  progress: number;
  lane?: number;
  speed?: number;
  is_emergency: boolean;
}

export interface ConnectorState {
  connected: boolean;
  link_id: string;
  junction_1: ConnectorEndpoint;
  junction_2: ConnectorEndpoint;
  priority_mode: ConnectorPriorityMode;
  effective_first: JunctionId;
  travel_offset_sec: number;
  green_wave_active: boolean;
  spillback_guard: boolean;
  sync_status: ConnectorSyncStatus;
  arbitration_reason: string;
  corridor_decision?: CorridorDecision | null;
  bridge_vehicles?: BridgeVehicle[];
}

export interface YoloShowcaseFrame {
  frame_b64: string;
  vehicle_count: number;
  pcu_score: number;
  counts_by_type: {
    two_wheeler?: number;
    auto_rickshaw?: number;
    car?: number;
    bus?: number;
    ambulance?: number;
    [key: string]: number | undefined;
  };
  inference_ms: number;
  compute_unit: string;
  frame_index: number;
  total_frames: number;
  source: string;
}

export interface ConnectorUpdateRequest {
  connected: boolean;
  j1_arm: ArmId;
  j2_arm: ArmId;
  priority_mode: ConnectorPriorityMode;
  travel_offset_sec: number;
  green_wave_active: boolean;
  spillback_guard: boolean;
  role: RbacRole;
}

export interface AskLlmResponse {
  recommended_first: JunctionId;
  reason: string;
  j1_pcu: number;
  j2_pcu: number;
  applied: boolean;
  connector?: ConnectorState;
}

export interface JunctionSnapshot {
  id: JunctionId;
  name: string;
  signal_state: SignalState;
  vehicles_sim: SimVehicle[];
  decision: DecisionState;
  camera_feeds: Record<ArmId, string>;
  kpis: KpiMetrics;
  total_pcu: number;
  total_vehicles: number;
}

export interface TelemetryPayload {
  timestamp: number;
  fps: number;
  junction_name: string;
  active_tier: TierId;
  tier_label: string;
  tier_status: TierStatus;
  hardware: HardwareTelemetry;
  signal_state: SignalState;
  vehicles_sim: SimVehicle[];
  decision: DecisionState;
  camera_feeds: Record<ArmId, string>;
  scenario: ScenarioState;
  profile: ProfileSummary;
  kpis: KpiMetrics;
  alerts: AlertItem[];
  connector: ConnectorState;
  junctions: Record<JunctionId, JunctionSnapshot>;
  decision_history: DecisionHistoryItem[];
  per_signal_endpoints: Record<ArmId, PerSignalEndpointState>;
}

export interface AuditLogEntry {
  id: number | string;
  timestamp: string;
  role: string;
  action: string;
  details: string;
}

export interface AuditLogsResponse {
  logs: AuditLogEntry[];
}

export const ARMS: ArmId[] = ['NORTH', 'SOUTH', 'EAST', 'WEST'];

export const ARM_SHORT: Record<ArmId, string> = {
  NORTH: 'N',
  SOUTH: 'S',
  EAST: 'E',
  WEST: 'W',
};

export const DEFAULT_ROLE_PERMISSIONS: Record<RbacRole, RolePermissions> = {
  'Super Admin': {
    can_edit_config: true,
    can_switch_profile: true,
    can_force_override: true,
    can_trigger_scenario: true,
    can_manage_connector: true,
    can_view_audit: true,
  },
  'Traffic DCP': {
    can_edit_config: true,
    can_switch_profile: true,
    can_force_override: true,
    can_trigger_scenario: true,
    can_manage_connector: true,
    can_view_audit: true,
  },
  'Zone Inspector': {
    can_edit_config: false,
    can_switch_profile: true,
    can_force_override: false,
    can_trigger_scenario: true,
    can_manage_connector: true,
    can_view_audit: true,
  },
  Auditor: {
    can_edit_config: false,
    can_switch_profile: false,
    can_force_override: false,
    can_trigger_scenario: false,
    can_manage_connector: false,
    can_view_audit: true,
  },
};

export const ROLE_META: Record<
  RbacRole,
  { initials: string; badge: string; shortDesc: string; tone: string }
> = {
  'Super Admin': {
    initials: 'SA',
    badge: 'Root Control',
    shortDesc: 'Full threshold tuning, signal overrides, connectors & scenarios',
    tone: 'text-emerald-700 border-emerald-200 bg-emerald-50',
  },
  'Traffic DCP': {
    initials: 'TD',
    badge: 'Command Ops',
    shortDesc: 'Full operational overrides, profiles, connectors & tuning',
    tone: 'text-blue-700 border-blue-200 bg-blue-50',
  },
  'Zone Inspector': {
    initials: 'ZI',
    badge: 'Field Ops',
    shortDesc: 'Switch profiles, scenarios & connectors; thresholds/override locked',
    tone: 'text-amber-700 border-amber-200 bg-amber-50',
  },
  Auditor: {
    initials: 'AU',
    badge: 'Read-Only',
    shortDesc: 'Telemetry inspection & SQLite audit log verification only',
    tone: 'text-rose-700 border-rose-200 bg-rose-50',
  },
};

export const SCENARIO_META: Array<{
  id: ScenarioId;
  label: string;
  shortTag: string;
  description: string;
  accent: 'cyan' | 'amber' | 'rose' | 'emerald';
}> = [
  {
    id: 'NORMAL_BALANCED',
    label: 'Daily Traffic',
    shortTag: 'DAILY',
    description: 'Balanced 4-arm urban traffic with 25s standard green & Tier 1 AI optimal',
    accent: 'emerald',
  },
  {
    id: 'IT_CORRIDOR_PEAK',
    label: 'Peak Traffic',
    shortTag: 'PEAK',
    description: 'Heavy Cyber Towers / Hitech surge routed by YOLO density scoring',
    accent: 'cyan',
  },
  {
    id: 'CONNECTORS_2_CROSSROADS',
    label: 'Connectors (2 Crossroads)',
    shortTag: 'J1 ↔ J2',
    description: 'Links J1 & J2 side-by-side for green-wave corridor arbitration',
    accent: 'cyan',
  },
  {
    id: 'EMERGENCY_AMBULANCE',
    label: 'Ambulance (Random)',
    shortTag: '108 ONE',
    description: 'Spawns 1 ambulance on a random arm -> immediate green until cleared',
    accent: 'rose',
  },
  {
    id: 'DUAL_AMBULANCE',
    label: 'Dual Ambulance (J1→J2)',
    shortTag: '108 DUAL',
    description: 'Prioritizes nearest ambulance on J1, hands off to J2 & switches to 2nd',
    accent: 'rose',
  },
  {
    id: 'INTERSECTION_BLOCKED',
    label: 'Intersection Blocked',
    shortTag: 'ALL-RED',
    description: 'Detects middle-box jam -> forces ALL_RED clearance then resumes',
    accent: 'amber',
  },
];

export const PROFILE_META: Record<ProfileId, { label: string; badge: string }> = {
  IT_CORRIDOR_PEAK: { label: 'IT Corridor Peak', badge: 'CYBERABAD' },
  WEEKEND_MALL_SURGE: { label: 'Weekend Mall Surge', badge: 'RETAIL' },
  VIP_GREEN_WAVE: { label: 'VIP Green Wave', badge: 'CORRIDOR' },
  NIGHT_LOW_VOLUME: { label: 'Night Low Volume', badge: 'OFF-PEAK' },
};

export function makeDefaultArm(): ArmState {
  return {
    color: 'RED',
    countdown_sec: 0,
    queued_vehicles: 0,
    pcu: 0,
    counts: {
      two_wheeler: 0,
      auto_rickshaw: 0,
      car: 0,
      bus: 0,
      ambulance: 0,
    },
    emergency: false,
    camera_ok: true,
    skips: 0,
    red_wait_sec: 0,
  };
}

export function makeDefaultSignalState(activeArm: ArmId = 'NORTH'): SignalState {
  const arms: Record<ArmId, ArmState> = {
    NORTH: makeDefaultArm(),
    SOUTH: makeDefaultArm(),
    EAST: makeDefaultArm(),
    WEST: makeDefaultArm(),
  };
  arms[activeArm] = { ...makeDefaultArm(), color: 'GREEN', countdown_sec: 25 };
  return {
    active_arm: activeArm,
    phase: 'GREEN',
    remaining_sec: 25,
    phase_duration_sec: 25,
    interlock_verified: true,
    next_planned_arm: 'EAST',
    yolo_poll_interval_sec: 5,
    yolo_next_check_sec: 5,
    lookahead_active: false,
    ambulance_post_clear_sec: 0,
    vip_active: false,
    intersection_blocked: false,
    halted_arms: [],
    dual_ambulance_queue: [],
    arms,
  };
}

function makeDefaultEndpoints(junctionCode = 'HYD-ICCC-04'): Record<ArmId, PerSignalEndpointState> {
  return {
    NORTH: {
      endpoint: `/api/v1/signals/${junctionCode}/north/decide`,
      status: 'READY',
      http_status: 200,
      latency_ms: 0,
    },
    SOUTH: {
      endpoint: `/api/v1/signals/${junctionCode}/south/decide`,
      status: 'READY',
      http_status: 200,
      latency_ms: 0,
    },
    EAST: {
      endpoint: `/api/v1/signals/${junctionCode}/east/decide`,
      status: 'READY',
      http_status: 200,
      latency_ms: 0,
    },
    WEST: {
      endpoint: `/api/v1/signals/${junctionCode}/west/decide`,
      status: 'READY',
      http_status: 200,
      latency_ms: 0,
    },
  };
}

const DEFAULT_CONNECTOR: ConnectorState = {
  connected: false,
  link_id: 'CORRIDOR-HITEC-01',
  junction_1: {
    id: 'J1',
    name: 'Gachibowli / Madhapur (HYD-ICCC-04)',
    arm: 'EAST',
  },
  junction_2: {
    id: 'J2',
    name: 'Cyber Towers / HITEC (HYD-ICCC-05)',
    arm: 'WEST',
  },
  priority_mode: 'AI_AUTO',
  effective_first: 'J1',
  travel_offset_sec: 12,
  green_wave_active: true,
  spillback_guard: true,
  sync_status: 'IDLE',
  arbitration_reason: 'Corridor link idle; enable connector to synchronize J1 ↔ J2 green waves.',
};

const DEFAULT_KPIS: KpiMetrics = {
  avg_wait_saved_pct: 34,
  ghost_greens_eliminated: 0,
  vehicles_cleared_per_hr: 0,
  baseline_cleared_per_hr: 1420,
  avg_wait_ai_sec: 19.4,
  avg_wait_atc_sec: 29.5,
};

const DEFAULT_J1: JunctionSnapshot = {
  id: 'J1',
  name: 'Gachibowli / Madhapur Junction (HYD-ICCC-04)',
  signal_state: makeDefaultSignalState('NORTH'),
  vehicles_sim: [],
  decision: {
    mode: 'DETERMINISTIC_NPU',
    last_decision: {
      green_arm: 'NORTH',
      duration_sec: 25,
      reason: 'Awaiting live telemetry stream from Hyderabad ICCC backend engine...',
    },
    last_4_greens: ['NORTH'],
    fairness_override: false,
    emergency_override: false,
    decided_at: '--:--:--',
    endpoint: '/api/v1/signals/HYD-ICCC-04/north/decide',
    trigger: 'T-10_LOOKAHEAD',
    latency_ms: 0,
    http_status: 200,
  },
  camera_feeds: { NORTH: '', SOUTH: '', EAST: '', WEST: '' },
  kpis: DEFAULT_KPIS,
  total_pcu: 0,
  total_vehicles: 0,
};

const DEFAULT_J2: JunctionSnapshot = {
  id: 'J2',
  name: 'Cyber Towers / HITEC (HYD-ICCC-05)',
  signal_state: makeDefaultSignalState('WEST'),
  vehicles_sim: [],
  decision: {
    mode: 'DETERMINISTIC_NPU',
    last_decision: {
      green_arm: 'WEST',
      duration_sec: 25,
      reason: 'Standby secondary junction awaiting telemetry...',
    },
    last_4_greens: ['WEST'],
    fairness_override: false,
    emergency_override: false,
    decided_at: '--:--:--',
    endpoint: '/api/v1/signals/HYD-ICCC-05/west/decide',
    trigger: 'T-10_LOOKAHEAD',
    latency_ms: 0,
    http_status: 200,
  },
  camera_feeds: { NORTH: '', SOUTH: '', EAST: '', WEST: '' },
  kpis: DEFAULT_KPIS,
  total_pcu: 0,
  total_vehicles: 0,
};

export const INITIAL_TELEMETRY: TelemetryPayload = {
  timestamp: Date.now() / 1000,
  fps: 0,
  junction_name: 'Gachibowli / Madhapur Junction (HYD-ICCC-04)',
  active_tier: 'TIER_1',
  tier_label: 'AI OPTIMAL — M4 NPU + MLX VLM',
  tier_status: 'healthy',
  hardware: {
    npu_compute_unit: 'M4 Apple Neural Engine (ANE)',
    npu_latency_ms: 0,
    vlm_model: 'mlx-community/Qwen3-VL-4B-Instruct-4bit',
    vlm_status: 'initializing',
    vlm_latency_ms: 0,
    mlx_metal_active: true,
  },
  signal_state: DEFAULT_J1.signal_state,
  vehicles_sim: [],
  decision: DEFAULT_J1.decision,
  camera_feeds: DEFAULT_J1.camera_feeds,
  scenario: {
    active_scenario: 'NORMAL_BALANCED',
    vlm_stall_simulated: false,
    camera_drop_simulated: false,
    video_source: 'synthetic_indian_traffic',
  },
  profile: {
    active_profile: 'IT_CORRIDOR_PEAK',
    config: {
      vlm_threshold: 5,
      default_green: 25,
      min_green: 10,
      max_green: 35,
      max_skips: 3,
      yolo_poll_sec: 5,
      lookahead_sec: 10,
      ambulance_post_clear_sec: 5,
      yellow_sec: 3,
      all_red_sec: 1,
    },
  },
  kpis: DEFAULT_KPIS,
  alerts: [],
  connector: DEFAULT_CONNECTOR,
  junctions: {
    J1: DEFAULT_J1,
    J2: DEFAULT_J2,
  },
  decision_history: [],
  per_signal_endpoints: makeDefaultEndpoints('HYD-ICCC-04'),
};

function normalizeSignalState(rawSignal?: Partial<SignalState>, fallbackArm: ArmId = 'NORTH'): SignalState {
  const base = makeDefaultSignalState(fallbackArm);
  const arms: Record<ArmId, ArmState> = {
    NORTH: { ...makeDefaultArm(), ...(rawSignal?.arms?.NORTH ?? {}) },
    SOUTH: { ...makeDefaultArm(), ...(rawSignal?.arms?.SOUTH ?? {}) },
    EAST: { ...makeDefaultArm(), ...(rawSignal?.arms?.EAST ?? {}) },
    WEST: { ...makeDefaultArm(), ...(rawSignal?.arms?.WEST ?? {}) },
  };
  for (const arm of ARMS) {
    arms[arm].counts = {
      ...makeDefaultArm().counts,
      ...(arms[arm].counts ?? {}),
    };
  }
  return {
    ...base,
    ...(rawSignal ?? {}),
    vip_active: Boolean(rawSignal?.vip_active ?? false),
    intersection_blocked: Boolean(rawSignal?.intersection_blocked ?? false),
    halted_arms: Array.isArray(rawSignal?.halted_arms) ? rawSignal.halted_arms : [],
    dual_ambulance_queue: Array.isArray(rawSignal?.dual_ambulance_queue)
      ? rawSignal.dual_ambulance_queue
      : [],
    arms,
  };
}

function normalizeDecision(rawDecision?: Partial<DecisionState>, fallback?: DecisionState): DecisionState {
  const base = fallback ?? DEFAULT_J1.decision;
  return {
    ...base,
    ...(rawDecision ?? {}),
    last_decision: {
      ...base.last_decision,
      ...(rawDecision?.last_decision ?? {}),
    },
    last_4_greens: Array.isArray(rawDecision?.last_4_greens)
      ? rawDecision.last_4_greens
      : base.last_4_greens,
    last_5_signals: Array.isArray(rawDecision?.last_5_signals)
      ? rawDecision.last_5_signals
      : base.last_5_signals ?? [],
  };
}

function normalizeJunctionSnapshot(
  id: JunctionId,
  rawNode: Partial<JunctionSnapshot> & { junction_name?: string },
  fallback: JunctionSnapshot
): JunctionSnapshot {
  const signal = normalizeSignalState(rawNode.signal_state, id === 'J1' ? 'NORTH' : 'WEST');
  const computedPcu = ARMS.reduce((sum, arm) => sum + (signal.arms[arm]?.pcu ?? 0), 0);
  const computedVeh = ARMS.reduce((sum, arm) => sum + (signal.arms[arm]?.queued_vehicles ?? 0), 0);

  return {
    id,
    name: rawNode.name ?? rawNode.junction_name ?? fallback.name,
    signal_state: signal,
    vehicles_sim: Array.isArray(rawNode.vehicles_sim) ? rawNode.vehicles_sim : fallback.vehicles_sim,
    decision: normalizeDecision(rawNode.decision, fallback.decision),
    camera_feeds: {
      ...fallback.camera_feeds,
      ...(rawNode.camera_feeds ?? {}),
    },
    kpis: {
      ...fallback.kpis,
      ...(rawNode.kpis ?? {}),
    },
    total_pcu: typeof rawNode.total_pcu === 'number' ? rawNode.total_pcu : Number(computedPcu.toFixed(1)),
    total_vehicles: typeof rawNode.total_vehicles === 'number' ? rawNode.total_vehicles : computedVeh,
  };
}

function normalizePerSignalEndpoints(
  rawEndpoints?: Partial<Record<string, Partial<PerSignalEndpointState>>>
): Record<ArmId, PerSignalEndpointState> {
  const defaults = makeDefaultEndpoints('HYD-ICCC-04');
  const out = { ...defaults };
  if (!rawEndpoints) return out;
  for (const arm of ARMS) {
    const match =
      rawEndpoints[arm] ??
      rawEndpoints[arm.toLowerCase()] ??
      rawEndpoints[`/${arm.toLowerCase()}/decide`];
    if (match) {
      out[arm] = { ...defaults[arm], ...match };
    }
  }
  return out;
}

export function normalizeTelemetry(raw: Partial<TelemetryPayload>): TelemetryPayload {
  const signal_state = normalizeSignalState(raw.signal_state, 'NORTH');
  const decision = normalizeDecision(raw.decision, DEFAULT_J1.decision);
  const kpis = { ...DEFAULT_KPIS, ...(raw.kpis ?? {}) };
  const camera_feeds = { ...DEFAULT_J1.camera_feeds, ...(raw.camera_feeds ?? {}) };
  const vehicles_sim = Array.isArray(raw.vehicles_sim) ? raw.vehicles_sim : [];

  const j1Fallback: JunctionSnapshot = {
    id: 'J1',
    name: raw.junction_name ?? DEFAULT_J1.name,
    signal_state,
    vehicles_sim,
    decision,
    camera_feeds,
    kpis,
    total_pcu: Number(ARMS.reduce((s, a) => s + (signal_state.arms[a]?.pcu ?? 0), 0).toFixed(1)),
    total_vehicles: ARMS.reduce((s, a) => s + (signal_state.arms[a]?.queued_vehicles ?? 0), 0),
  };

  const j1Raw = raw.junctions?.J1;
  const j2Raw = raw.junctions?.J2;

  const junctions: Record<JunctionId, JunctionSnapshot> = {
    J1: j1Raw ? normalizeJunctionSnapshot('J1', j1Raw, j1Fallback) : j1Fallback,
    J2: j2Raw ? normalizeJunctionSnapshot('J2', j2Raw, DEFAULT_J2) : DEFAULT_J2,
  };

  const connector: ConnectorState = {
    ...DEFAULT_CONNECTOR,
    ...(raw.connector ?? {}),
    junction_1: {
      ...DEFAULT_CONNECTOR.junction_1,
      ...(raw.connector?.junction_1 ?? {}),
    },
    junction_2: {
      ...DEFAULT_CONNECTOR.junction_2,
      ...(raw.connector?.junction_2 ?? {}),
    },
  };

  return {
    ...INITIAL_TELEMETRY,
    ...raw,
    hardware: {
      ...INITIAL_TELEMETRY.hardware,
      ...(raw.hardware ?? {}),
    },
    signal_state,
    vehicles_sim,
    decision,
    camera_feeds,
    scenario: {
      ...INITIAL_TELEMETRY.scenario,
      ...(raw.scenario ?? {}),
    },
    profile: {
      ...INITIAL_TELEMETRY.profile,
      ...(raw.profile ?? {}),
      config: {
        ...INITIAL_TELEMETRY.profile.config,
        ...(raw.profile?.config ?? {}),
      },
    },
    kpis,
    alerts: Array.isArray(raw.alerts) ? raw.alerts : [],
    connector,
    junctions,
    decision_history: Array.isArray(raw.decision_history) ? raw.decision_history : [],
    per_signal_endpoints: normalizePerSignalEndpoints(raw.per_signal_endpoints),
  };
}

export function formatShortTime(ts?: string): string {
  if (!ts) return '--:--:--';
  const tIdx = ts.indexOf('T');
  if (tIdx !== -1 && ts.length >= tIdx + 9) {
    return ts.slice(tIdx + 1, tIdx + 9);
  }
  return ts.slice(0, 8);
}

export function getWsUrlCandidates(): string[] {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return [`${proto}//${window.location.host}/ws/telemetry`];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    throw err instanceof Error ? err : new Error('Backend unreachable');
  }

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: string; message?: string };
      if (data.detail) message = data.detail;
      else if (data.message) message = data.message;
    } catch {
      // Ignore parse errors on non-JSON responses
    }
    throw new Error(message);
  }

  return (await response.json()) as T;
}
