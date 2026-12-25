import React from 'react';
import {
  Eye,
  Globe,
  History,
  Lock,
  Play,
  ShieldAlert,
  Siren,
  Sparkles,
  Timer,
  Zap,
} from 'lucide-react';
import {
  ARM_SHORT,
  ARMS,
  ArmId,
  RbacRole,
  RolePermissions,
  SCENARIO_META,
  ScenarioId,
  TelemetryPayload,
  formatShortTime,
} from '../types';

interface TelemetryPanelProps {
  telemetry: TelemetryPayload;
  activeRole: RbacRole;
  permissions: RolePermissions;
  pendingScenario: ScenarioId | null;
  onTriggerScenario: (scenarioId: ScenarioId) => void;
  onOpenDecisionRuns?: () => void;
}

function getTriggerPillTone(trigger: string): string {
  const m = trigger.toUpperCase();
  if (m.includes('EMERGENCY') || m.includes('AMBULANCE') || m.includes('BLOCKED') || m.includes('JAM'))
    return 'border-rose-200 bg-rose-50 text-rose-700';
  if (m.includes('VIP'))
    return 'border-amber-300 bg-amber-100 text-amber-900';
  if (m.includes('ZERO_VEHICLE') || m.includes('CUTOFF') || m.includes('FAIRNESS') || m.includes('COOLDOWN'))
    return 'border-amber-200 bg-amber-50 text-amber-700';
  if (m.includes('FALLBACK') || m.includes('ATC'))
    return 'border-amber-200 bg-amber-50 text-amber-700';
  if (m.includes('VLM') || m.includes('TIE'))
    return 'border-blue-200 bg-blue-50 text-blue-700';
  return 'border-emerald-200 bg-emerald-50 text-emerald-700';
}

export const TelemetryPanel: React.FC<TelemetryPanelProps> = ({
  telemetry,
  activeRole,
  permissions,
  pendingScenario,
  onTriggerScenario,
  onOpenDecisionRuns,
}) => {
  const { hardware, decision, signal_state, scenario, profile } = telemetry;

  const maxPcu = Math.max(10, ...ARMS.map((arm) => signal_state.arms[arm]?.pcu ?? 0));
  const pollInterval = signal_state.yolo_poll_interval_sec || 5;
  const pollRemaining = Math.max(0, signal_state.yolo_next_check_sec ?? pollInterval);
  const ambulanceHoldSec = Math.max(0, signal_state.ambulance_post_clear_sec ?? 0);
  const activeEndpoint =
    decision.endpoint ||
    `/api/v1/signals/HYD-ICCC-04/${(signal_state.active_arm || 'NORTH').toLowerCase()}/decide`;

  return (
    <div className="flex h-full min-h-0 flex-col justify-between gap-3">
      {/* 1. Demo Scenario Triggers */}
      <div className="enterprise-card shrink-0 p-3.5">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Zap className="h-4 w-4 text-amber-500" />
            <h2 className="text-[13px] font-semibold text-slate-900">
              Demo Scenario Triggers
            </h2>
          </div>
          {!permissions.can_trigger_scenario && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
              <Lock className="h-3 w-3" />
              Read-Only ({activeRole})
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
          {SCENARIO_META.map((item) => {
            const isActive = scenario.active_scenario === item.id;
            const isLoading = pendingScenario === item.id;
            const disabled = !permissions.can_trigger_scenario || pendingScenario !== null;

            const activeClasses =
              item.accent === 'amber'
                ? 'border-amber-300 bg-amber-50 text-amber-900'
                : item.accent === 'rose'
                  ? 'border-rose-300 bg-rose-50 text-rose-900'
                  : 'border-blue-300 bg-blue-50 text-blue-900 shadow-xs';

            return (
              <button
                key={item.id}
                type="button"
                disabled={disabled}
                onClick={() => onTriggerScenario(item.id)}
                title={
                  permissions.can_trigger_scenario
                    ? item.description
                    : `Requires Super Admin, Traffic DCP, or Zone Inspector role (current: ${activeRole})`
                }
                className={`group flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition ${
                  isActive
                    ? activeClasses
                    : 'border-slate-200 bg-slate-50/70 text-slate-700 hover:border-slate-300 hover:bg-white hover:text-slate-900'
                } ${disabled && !isLoading ? 'cursor-not-allowed opacity-60' : ''}`}
              >
                <span className="truncate text-xs font-semibold">
                  {isLoading ? 'Applying...' : item.label}
                </span>
                <div className="flex shrink-0 items-center gap-1.5">
                  <span className="rounded bg-white/80 border border-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-500">
                    {item.shortTag}
                  </span>
                  <Play
                    className={`h-3 w-3 shrink-0 ${
                      isActive ? 'text-blue-600' : 'text-slate-400 group-hover:text-slate-700'
                    }`}
                  />
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* 2. AI Decision & Per-Signal Endpoint Telemetry */}
      <div className="enterprise-card flex flex-1 min-h-0 flex-col justify-between overflow-y-auto p-3.5">
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-blue-600" />
              <h2 className="text-[13px] font-semibold text-slate-900">
                AI Decision &amp; Per-Signal Endpoint Telemetry
              </h2>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {decision.emergency_override && (
                <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 animate-pulse">
                  <ShieldAlert className="h-3 w-3" />
                  Emergency
                </span>
              )}
              <span
                className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${getTriggerPillTone(
                  decision.trigger || decision.mode
                )}`}
              >
                {decision.trigger || decision.mode}
              </span>
            </div>
          </div>

          {/* 5s YOLO Poll + T-10 Lookahead + Post-Cross Hold Pill Row */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-[11px] font-semibold text-slate-700">
              <Timer className="h-3.5 w-3.5 text-emerald-600" />
              YOLO Poll: <strong className="text-slate-900">{pollRemaining.toFixed(1)}s</strong>/{pollInterval}s
            </span>

            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-mono text-[11px] font-semibold ${
                signal_state.lookahead_active
                  ? 'border-blue-200 bg-blue-50 text-blue-700'
                  : 'border-slate-200 bg-slate-50 text-slate-500'
              }`}
            >
              <Eye className="h-3.5 w-3.5" />
              {signal_state.lookahead_active ? 'T-10 Lookahead Active' : 'T-10 Lookahead Armed'}
            </span>

            {ambulanceHoldSec > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 font-mono text-[11px] font-bold text-rose-700 animate-pulse">
                <Siren className="h-3.5 w-3.5" />
                POST-CROSS HOLD: {ambulanceHoldSec.toFixed(1)}s
              </span>
            )}

            {(signal_state.dual_ambulance_queue?.length ?? 0) > 1 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 font-mono text-[11px] font-bold text-rose-700">
                <Siren className="h-3.5 w-3.5" />
                DUAL AMB: {signal_state.dual_ambulance_queue?.join(' → ')}
              </span>
            )}

            {signal_state.vip_active && (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-1 font-mono text-[11px] font-bold text-amber-900 animate-pulse">
                <Lock className="h-3.5 w-3.5" />
                VIP ALL-RED HOLD
              </span>
            )}

            {signal_state.intersection_blocked && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-1 font-mono text-[11px] font-bold text-rose-800 animate-pulse">
                <ShieldAlert className="h-3.5 w-3.5" />
                MIDDLE JAM FLUSH
              </span>
            )}
          </div>

          {/* Live Active Endpoint Path Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50/90 px-3 py-1.5 font-mono text-xs">
            <div className="flex min-w-0 items-center gap-1.5">
              <Globe className="h-3.5 w-3.5 shrink-0 text-blue-600" />
              <span className="truncate font-semibold text-slate-800">{activeEndpoint}</span>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                {decision.http_status || 200} OK
              </span>
              <span className="text-[11px] text-slate-500">
                {(decision.latency_ms ?? 0).toFixed(1)} ms
              </span>
            </div>
          </div>

          {/* Reasoning + Soft-Slate JSON Output */}
          <div className="grid grid-cols-1 gap-2 xl:grid-cols-12">
            <div className="xl:col-span-7 flex flex-col justify-between rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
              <div>
                <div className="mb-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                  <span className="truncate font-medium">
                    {hardware.vlm_model.split('/').pop()}
                  </span>
                  <span className="shrink-0 font-mono font-semibold text-slate-700">
                    {decision.decided_at || 'LIVE'}
                  </span>
                </div>
                <p className="line-clamp-2 text-xs leading-relaxed text-slate-700">
                  {decision.last_decision.reason}
                </p>
              </div>

              <div className="mt-2 space-y-1.5 border-t border-slate-200/80 pt-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
                    <History className="h-3.5 w-3.5" />
                    <span>Last 4:</span>
                  </div>
                  <div className="flex items-center gap-1">
                    {decision.last_4_greens.slice(-4).map((arm, idx, arr) => {
                      const short = ARM_SHORT[arm as ArmId] ?? arm.slice(0, 1);
                      const isLatest = idx === arr.length - 1;
                      return (
                        <span
                          key={`${arm}-${idx}`}
                          className={`inline-flex h-5 min-w-5 items-center justify-center rounded border px-1.5 font-mono text-[11px] font-bold ${
                            isLatest
                              ? 'border-blue-200 bg-blue-50 text-blue-700'
                              : 'border-slate-200 bg-white text-slate-600'
                          }`}
                        >
                          {short}
                        </span>
                      );
                    })}
                  </div>
                </div>

                {(decision.last_5_signals?.length ?? 0) > 0 && (
                  <div
                    data-testid="last-5-signals-strip"
                    className="flex flex-wrap items-center gap-1 pt-0.5"
                  >
                    <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                      Last 5:
                    </span>
                    {decision.last_5_signals?.slice(-5).map((entry, idx) => {
                      const short = ARM_SHORT[entry.arm as ArmId] ?? entry.arm.slice(0, 1);
                      return (
                        <span
                          key={`${entry.arm}-${entry.timestamp}-${idx}`}
                          className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700"
                        >
                          <strong className="text-blue-700">{short}</strong>
                          <span>• {entry.vehicle_count}v •</span>
                          <span className="text-slate-500">{formatShortTime(entry.timestamp)}</span>
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>

            <div className="xl:col-span-5 rounded-lg border border-slate-200 bg-slate-50 p-2.5 font-mono text-[11px]">
              <div className="mb-1 flex items-center justify-between text-[10px] font-semibold text-slate-500">
                <span>PAYLOAD</span>
                {onOpenDecisionRuns && (
                  <button
                    type="button"
                    onClick={onOpenDecisionRuns}
                    className="text-blue-600 hover:text-blue-800"
                  >
                    Runs →
                  </button>
                )}
              </div>
              <pre className="overflow-x-auto whitespace-pre-wrap break-words text-slate-800 leading-snug">
                {JSON.stringify(
                  {
                    green_arm: decision.last_decision.green_arm,
                    duration_sec: decision.last_decision.duration_sec,
                    trigger: decision.trigger || decision.mode,
                  },
                  null,
                  2
                )}
              </pre>
            </div>
          </div>
        </div>
      </div>

      {/* 3. PCU Distribution Bars */}
      <div className="enterprise-card shrink-0 p-3.5">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-[13px] font-semibold text-slate-900">
            PCU Distribution &amp; Red Wait
          </h3>
          <span className="font-mono text-[11px] text-slate-500">
            Profile: <strong className="text-slate-700">{profile.active_profile}</strong>
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {ARMS.map((arm) => {
            const armData = signal_state.arms[arm];
            const pct = Math.min(100, Math.round((armData.pcu / maxPcu) * 100));
            const maxSkips = Math.max(1, profile.config.max_skips || 3);
            const isGreen = signal_state.phase !== 'ALL_RED' && armData.color === 'GREEN';
            const isCooldown =
              (signal_state.halted_arms ?? []).some((h) => h.toUpperCase() === arm) ||
              decision.last_4_greens.filter((g) => g.toUpperCase() === arm).length >= 2;

            return (
              <div
                key={arm}
                className={`rounded-lg border p-2 ${
                  armData.emergency
                    ? 'border-rose-200 bg-rose-50/70'
                    : isGreen
                      ? 'border-emerald-200 bg-emerald-50/70'
                      : isCooldown
                        ? 'border-amber-200 bg-amber-50/60'
                        : 'border-slate-200 bg-slate-50/70'
                }`}
              >
                <div className="flex items-center justify-between font-mono text-xs">
                  <span className="font-bold text-slate-800">{arm}</span>
                  <span className={`font-bold ${isGreen ? 'text-emerald-700' : 'text-slate-900'}`}>
                    {armData.pcu.toFixed(1)}
                  </span>
                </div>

                {isCooldown && (
                  <div className="mt-1">
                    <span className="inline-flex items-center rounded border border-amber-300 bg-amber-100 px-1.5 py-0.5 font-mono text-[9.5px] font-bold text-amber-900">
                      COOLDOWN (2x GREEN)
                    </span>
                  </div>
                )}

                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      armData.emergency
                        ? 'bg-rose-500'
                        : isGreen
                          ? 'bg-emerald-500'
                          : 'bg-blue-600'
                    }`}
                    style={{ width: `${Math.max(4, pct)}%` }}
                  />
                </div>

                <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-slate-500">
                  <span>W:{Math.round(armData.red_wait_sec ?? 0)}s</span>
                  <span>
                    S:{armData.skips}/{maxSkips}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
