import React from 'react';
import {
  Activity,
  ArrowRight,
  Brain,
  Clock,
  Cpu,
  Gauge,
  GitCompareArrows,
  Play,
  ShieldCheck,
  Sliders,
  TrendingUp,
  Zap,
} from 'lucide-react';
import {
  NavViewId,
  RbacRole,
  RolePermissions,
  SCENARIO_META,
  ScenarioId,
  TelemetryPayload,
} from '../types';
import { IntersectionCanvas } from './IntersectionCanvas';
import { TelemetryPanel } from './TelemetryPanel';

interface OverviewViewProps {
  telemetry: TelemetryPayload;
  activeRole: RbacRole;
  permissions: RolePermissions;
  pendingScenario: ScenarioId | null;
  onTriggerScenario: (scenarioId: ScenarioId) => void;
  onNavigate: (view: NavViewId) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  telemetry,
  activeRole,
  permissions,
  pendingScenario,
  onTriggerScenario,
  onNavigate,
}) => {
  const { connector, junctions, kpis, scenario, hardware, signal_state, active_tier } = telemetry;
  const j1 = junctions.J1;
  const j2 = junctions.J2;

  const throughputLiftPct =
    kpis.baseline_cleared_per_hr > 0
      ? Math.round(
          ((kpis.vehicles_cleared_per_hr - kpis.baseline_cleared_per_hr) /
            kpis.baseline_cleared_per_hr) *
            100
        )
      : 0;

  const vlmDisplay =
    hardware.vlm_latency_ms > 0 ? `${Math.round(hardware.vlm_latency_ms)} ms` : '<700 ms';

  const kpiCards = [
    {
      label: 'M4 ANE Latency',
      value: `${hardware.npu_latency_ms.toFixed(1)} ms`,
      sub: 'CPU_AND_NE CoreML',
      subTone: 'text-emerald-600',
      icon: Cpu,
      iconTone: 'bg-blue-50 text-blue-600 border-blue-100',
    },
    {
      label: 'MLX VLM Latency',
      value: vlmDisplay,
      sub: hardware.mlx_metal_active ? 'Metal GPU ready' : hardware.vlm_status,
      subTone: active_tier === 'TIER_2' ? 'text-amber-600' : 'text-slate-500',
      icon: Brain,
      iconTone: 'bg-indigo-50 text-indigo-600 border-indigo-100',
    },
    {
      label: 'Active Green',
      value: `${signal_state.active_arm} • ${Math.max(0, Math.ceil(signal_state.remaining_sec))}s`,
      sub: `Phase: ${signal_state.phase}`,
      subTone:
        signal_state.phase === 'GREEN'
          ? 'text-emerald-600'
          : signal_state.phase === 'YELLOW'
            ? 'text-amber-600'
            : 'text-rose-600',
      icon: Activity,
      iconTone: 'bg-emerald-50 text-emerald-600 border-emerald-100',
    },
    {
      label: 'Vehicles / Hr',
      value: kpis.vehicles_cleared_per_hr.toLocaleString(),
      sub:
        throughputLiftPct > 0
          ? `↑ +${throughputLiftPct}% vs ATC`
          : `ATC ${kpis.baseline_cleared_per_hr.toLocaleString()}`,
      subTone: 'text-emerald-600',
      icon: TrendingUp,
      iconTone: 'bg-blue-50 text-blue-600 border-blue-100',
    },
    {
      label: 'Avg Wait Saved',
      value: `-${Math.abs(Math.round(kpis.avg_wait_saved_pct))}%`,
      sub: `${kpis.avg_wait_ai_sec.toFixed(1)}s vs ${kpis.avg_wait_atc_sec.toFixed(1)}s`,
      subTone: 'text-emerald-600',
      icon: Clock,
      iconTone: 'bg-emerald-50 text-emerald-600 border-emerald-100',
    },
    {
      label: 'Ghost Greens Cut',
      value: String(kpis.ghost_greens_eliminated),
      sub: '0-veh cutoffs',
      subTone: 'text-slate-500',
      icon: Gauge,
      iconTone: 'bg-amber-50 text-amber-600 border-amber-100',
    },
    {
      label: 'Failover Tier',
      value: active_tier.replace('_', ' '),
      sub:
        active_tier === 'TIER_1'
          ? 'AI Optimal'
          : active_tier === 'TIER_2'
            ? 'Python Fallback'
            : 'Fixed ATC',
      subTone:
        active_tier === 'TIER_1'
          ? 'text-emerald-600'
          : active_tier === 'TIER_2'
            ? 'text-amber-600'
            : 'text-rose-600',
      icon: ShieldCheck,
      iconTone:
        active_tier === 'TIER_1'
          ? 'bg-emerald-50 text-emerald-600 border-emerald-100'
          : active_tier === 'TIER_2'
            ? 'bg-amber-50 text-amber-600 border-amber-100'
            : 'bg-rose-50 text-rose-600 border-rose-100',
    },
  ];

  const syncBadgeTone =
    connector.sync_status === 'GREEN_WAVE_SYNCED'
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : connector.sync_status === 'SPILLBACK_HOLD'
        ? 'border-amber-200 bg-amber-50 text-amber-700'
        : 'border-slate-200 bg-slate-100 text-slate-600';

  return (
    <div className="flex flex-col gap-3.5 xl:h-full xl:min-h-0">
      {/* Top 7-Card Executive KPI Strip (Modeled on GMR Operations Dashboard) */}
      <div className="grid shrink-0 grid-cols-2 gap-2.5 sm:grid-cols-4 xl:grid-cols-7">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <div key={card.label} className="enterprise-card flex flex-col justify-between p-3">
              <div className="flex items-center gap-2">
                <div
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border ${card.iconTone}`}
                >
                  <Icon className="h-3.5 w-3.5" />
                </div>
                <span className="truncate text-[11px] font-medium text-slate-500">
                  {card.label}
                </span>
              </div>
              <div className="mt-2 truncate font-mono text-lg font-bold tracking-tight text-slate-900 tabular-nums">
                {card.value}
              </div>
              <div className={`mt-0.5 truncate text-[11px] font-medium ${card.subTone}`}>
                {card.sub}
              </div>
            </div>
          );
        })}
      </div>

      {/* Main Workspace Grid */}
      {!connector.connected ? (
        <div className="grid flex-1 min-h-0 grid-cols-1 gap-3.5 xl:grid-cols-12 xl:grid-rows-[minmax(0,1fr)]">
          <section className="xl:col-span-7 min-w-0 xl:h-full xl:min-h-0">
            <IntersectionCanvas
              junctionId="J1"
              junctionTitle={j1.name}
              signalState={j1.signal_state}
              vehicles={j1.vehicles_sim}
              cameraFeeds={j1.camera_feeds}
              cameraDropSimulated={scenario.camera_drop_simulated}
              videoSource={scenario.video_source}
              showCameras={false}
            />
          </section>

          <section className="xl:col-span-5 min-w-0 xl:h-full xl:min-h-0">
            <TelemetryPanel
              telemetry={telemetry}
              activeRole={activeRole}
              permissions={permissions}
              pendingScenario={pendingScenario}
              onTriggerScenario={onTriggerScenario}
              onOpenDecisionRuns={() => onNavigate('decisions')}
            />
          </section>
        </div>
      ) : (
        <div className="flex flex-1 min-h-0 flex-col gap-3.5">
          {/* Corridor Bridge Banner */}
          <div className="enterprise-card shrink-0 border-l-4 border-l-blue-600 px-4 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-blue-50 border border-blue-200 px-2.5 py-1 font-mono text-xs font-semibold text-blue-700">
                  <GitCompareArrows className="h-3.5 w-3.5" />
                  {connector.link_id}
                </span>

                <div className="flex items-center gap-1.5 font-mono text-xs font-bold text-slate-900">
                  <span>J1.{connector.junction_1.arm}</span>
                  <ArrowRight
                    className={`h-4 w-4 text-emerald-600 animate-pulse ${
                      connector.effective_first === 'J2' ? 'rotate-180' : ''
                    }`}
                  />
                  <span>J2.{connector.junction_2.arm}</span>
                </div>

                <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 font-mono text-[11px] font-bold text-blue-700">
                  First: {connector.effective_first}
                </span>

                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-mono text-[11px] text-slate-600">
                  Offset: <strong className="text-slate-900">{connector.travel_offset_sec}s</strong>
                </span>

                <span
                  className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${syncBadgeTone}`}
                >
                  {connector.sync_status}
                </span>
              </div>

              <button
                type="button"
                onClick={() => onNavigate('connectors')}
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-700"
              >
                <Sliders className="h-3.5 w-3.5" />
                Manage Connector
              </button>
            </div>
            <p className="mt-1 truncate text-xs text-slate-500">
              {connector.arbitration_reason}
            </p>
          </div>

          {/* Dual Crossroads Side-by-Side */}
          <div className="grid flex-1 min-h-0 grid-cols-1 gap-3 xl:grid-cols-2 xl:grid-rows-[minmax(0,1fr)]">
            <div className="flex h-full min-h-0 flex-col gap-2 min-w-0 overflow-hidden">
              <div className="flex-1 min-h-0 overflow-hidden">
                <IntersectionCanvas
                  junctionId="J1"
                  junctionTitle={j1.name}
                  signalState={j1.signal_state}
                  vehicles={j1.vehicles_sim}
                  cameraFeeds={j1.camera_feeds}
                  cameraDropSimulated={scenario.camera_drop_simulated}
                  videoSource={scenario.video_source}
                  showCameras={false}
                  compact={true}
                  linkedArm={connector.junction_1.arm}
                  isPriorityFirst={connector.effective_first === 'J1'}
                />
              </div>
              <div className="enterprise-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3.5 py-2 font-mono text-xs">
                <span className="text-slate-500">
                  J1 PCU: <strong className="text-slate-900">{j1.total_pcu.toFixed(1)}</strong> • Veh:{' '}
                  <strong className="text-slate-900">{j1.total_vehicles}</strong>
                </span>
                <span className="truncate font-semibold text-emerald-700">
                  {j1.decision.trigger || j1.decision.mode}: {j1.decision.last_decision.green_arm} (
                  {j1.decision.last_decision.duration_sec}s)
                </span>
              </div>
            </div>

            <div className="flex h-full min-h-0 flex-col gap-2 min-w-0 overflow-hidden">
              <div className="flex-1 min-h-0 overflow-hidden">
                <IntersectionCanvas
                  junctionId="J2"
                  junctionTitle={j2.name}
                  signalState={j2.signal_state}
                  vehicles={j2.vehicles_sim}
                  cameraFeeds={j2.camera_feeds}
                  cameraDropSimulated={false}
                  videoSource={scenario.video_source}
                  showCameras={false}
                  compact={true}
                  linkedArm={connector.junction_2.arm}
                  isPriorityFirst={connector.effective_first === 'J2'}
                />
              </div>
              <div className="enterprise-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3.5 py-2 font-mono text-xs">
                <span className="text-slate-500">
                  J2 PCU: <strong className="text-slate-900">{j2.total_pcu.toFixed(1)}</strong> • Veh:{' '}
                  <strong className="text-slate-900">{j2.total_vehicles}</strong>
                </span>
                <span className="truncate font-semibold text-emerald-700">
                  {j2.decision.trigger || j2.decision.mode}: {j2.decision.last_decision.green_arm} (
                  {j2.decision.last_decision.duration_sec}s)
                </span>
              </div>
            </div>
          </div>

          {/* Bottom Scenario Triggers Strip */}
          <div className="enterprise-card shrink-0 p-3">
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="h-4 w-4 text-amber-500" />
                <span className="text-xs font-semibold text-slate-900">
                  Corridor Demo Scenarios
                </span>
              </div>
              <span className="text-xs text-slate-500">Role: {activeRole}</span>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
              {SCENARIO_META.map((item) => {
                const isActive = scenario.active_scenario === item.id;
                const disabled = !permissions.can_trigger_scenario || pendingScenario !== null;
                return (
                  <button
                    key={item.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => onTriggerScenario(item.id)}
                    className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 text-left text-xs font-semibold transition ${
                      isActive
                        ? 'border-blue-300 bg-blue-50 text-blue-800'
                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-300 hover:bg-white'
                    } disabled:cursor-not-allowed disabled:opacity-55`}
                  >
                    <span className="truncate">{item.label}</span>
                    <Play className="h-3 w-3 shrink-0 opacity-60" />
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
