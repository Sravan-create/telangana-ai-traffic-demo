import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Brain,
  Clock,
  Cpu,
  Filter,
  Globe,
  RotateCcw,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  RolePermissions,
  ScenarioId,
  TelemetryPayload,
  formatShortTime,
} from '../types';

interface LlmsBrainViewProps {
  telemetry: TelemetryPayload;
  permissions: RolePermissions;
  pendingScenario: ScenarioId | null;
  onTriggerScenario: (scenarioId: ScenarioId) => void;
}

function getStageLabelAndTone(trigger: string, mode: string): {
  label: string;
  pill: string;
  dot: string;
} {
  const t = (trigger || mode).toUpperCase();
  if (t.includes('EMERGENCY') || t.includes('AMBULANCE')) {
    return {
      label: 'Ambulance override',
      pill: 'bg-rose-50 text-rose-700 border-rose-200',
      dot: 'bg-rose-500',
    };
  }
  if (t.includes('ZERO_VEHICLE') || t.includes('CUTOFF')) {
    return {
      label: '0-veh cutoff',
      pill: 'bg-amber-50 text-amber-700 border-amber-200',
      dot: 'bg-amber-500',
    };
  }
  if (t.includes('VLM') || t.includes('TIE')) {
    return {
      label: 'VLM tie-break',
      pill: 'bg-emerald-50 text-emerald-700 border-emerald-200',
      dot: 'bg-emerald-500',
    };
  }
  if (t.includes('FAIRNESS')) {
    return {
      label: 'Fairness override',
      pill: 'bg-amber-50 text-amber-700 border-amber-200',
      dot: 'bg-amber-500',
    };
  }
  if (t.includes('FALLBACK') || t.includes('ATC')) {
    return {
      label: 'Failover fallback',
      pill: 'bg-slate-100 text-slate-700 border-slate-200',
      dot: 'bg-slate-500',
    };
  }
  return {
    label: 'Lookahead completed',
    pill: 'bg-blue-50 text-blue-700 border-blue-200',
    dot: 'bg-blue-500',
  };
}

export const LlmsBrainView: React.FC<LlmsBrainViewProps> = ({
  telemetry,
  permissions,
  pendingScenario,
  onTriggerScenario,
}) => {
  const [triggerFilter, setTriggerFilter] = useState<string>('ALL');
  const [junctionFilter, setJunctionFilter] = useState<string>('ALL');
  const [armFilter, setArmFilter] = useState<string>('ALL');

  const {
    hardware,
    active_tier,
    decision_history,
    scenario,
    per_signal_endpoints,
    signal_state,
  } = telemetry;

  const isStallActive = scenario.vlm_stall_simulated || active_tier === 'TIER_2';

  const triggerOptions = useMemo(() => {
    const base = [
      'T-10_LOOKAHEAD',
      'ZERO_VEHICLE_CUTOFF',
      'VLM_TIE_BREAK',
      'AMBULANCE_OVERRIDE',
      'FAIRNESS_OVERRIDE',
      'MANUAL_OVERRIDE',
    ];
    const fromData = decision_history
      .map((d) => d.trigger_reason || d.mode)
      .filter(Boolean);
    return Array.from(new Set([...base, ...fromData]));
  }, [decision_history]);

  const filteredRuns = useMemo(() => {
    return decision_history.filter((item) => {
      const itemTrigger = (item.trigger_reason || item.mode || '').toUpperCase();
      if (triggerFilter !== 'ALL' && itemTrigger !== triggerFilter.toUpperCase()) {
        return false;
      }
      if (junctionFilter !== 'ALL') {
        const id = (item.junction_id || '').toUpperCase();
        const alias = (item.junction_alias || '').toUpperCase();
        const name = (item.junction_name || '').toUpperCase();
        if (junctionFilter === 'J1') {
          const isJ1 =
            id === 'J1' ||
            alias === 'J1' ||
            id === 'HYD-ICCC-04' ||
            name.includes('HYD-ICCC-04') ||
            name.includes('GACHIBOWLI');
          if (!isJ1) return false;
        } else if (junctionFilter === 'J2') {
          const isJ2 =
            id === 'J2' ||
            alias === 'J2' ||
            id === 'HYD-ICCC-05' ||
            name.includes('HYD-ICCC-05') ||
            name.includes('CYBER TOWERS');
          if (!isJ2) return false;
        } else if (id !== junctionFilter.toUpperCase()) {
          return false;
        }
      }
      if (armFilter !== 'ALL' && item.green_arm.toUpperCase() !== armFilter.toUpperCase()) {
        return false;
      }
      return true;
    });
  }, [decision_history, triggerFilter, junctionFilter, armFilter]);

  return (
    <div className="space-y-4">
      {/* Top Row: Hardware Status Strip + Quick VLM Stall Test */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
        <div className="enterprise-card flex items-center justify-between gap-3 p-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-600">
              <Cpu className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-medium text-slate-500">
                Edge Vision Engine • 5s Active Polling
              </div>
              <div className="truncate text-sm font-bold text-slate-900">
                {hardware.npu_compute_unit}
              </div>
            </div>
          </div>
          <span className="shrink-0 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 font-mono text-xs font-bold text-emerald-700">
            {hardware.npu_latency_ms.toFixed(2)} ms
          </span>
        </div>

        <div className="enterprise-card flex flex-wrap items-center justify-between gap-3 p-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-indigo-100 bg-indigo-50 text-indigo-600">
              <Brain className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-medium text-slate-500">
                Local MLX VLM • 700 ms SLA
              </div>
              <div className="truncate text-sm font-bold text-slate-900">
                {hardware.vlm_model.split('/').pop()}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`rounded-full border px-2.5 py-1 font-mono text-xs font-semibold ${
                hardware.mlx_metal_active
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : 'border-amber-200 bg-amber-50 text-amber-700'
              }`}
            >
              {hardware.mlx_metal_active ? 'Metal GPU' : hardware.vlm_status}
            </span>
            <button
              type="button"
              disabled={!permissions.can_trigger_scenario || pendingScenario !== null}
              onClick={() =>
                onTriggerScenario(isStallActive ? 'NORMAL_BALANCED' : 'SIMULATE_VLM_STALL')
              }
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                isStallActive
                  ? 'border-blue-600 bg-blue-600 text-white hover:bg-blue-700'
                  : 'border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100'
              } disabled:cursor-not-allowed disabled:opacity-50`}
            >
              {isStallActive ? (
                <>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Recover VLM
                </>
              ) : (
                <>
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Simulate VLM Stall
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Last-5 Timestamped Signal History Window Sent to MLX VLM */}
      <div className="enterprise-card p-4">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-blue-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              Last-5 Timestamped Signal History (LLM Context Window)
            </h2>
          </div>
          <span className="font-mono text-xs text-slate-500">
            Last 4 Greens: {telemetry.decision.last_4_greens.join(' → ')}
          </span>
        </div>

        {(telemetry.decision.last_5_signals?.length ?? 0) > 0 ? (
          <div
            data-testid="llms-last-5-history"
            className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5"
          >
            {telemetry.decision.last_5_signals?.slice(-5).map((entry, idx) => (
              <div
                key={`${entry.arm}-${entry.timestamp}-${idx}`}
                className="rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 font-mono text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-blue-700">{entry.arm}</span>
                  <span className="text-[11px] text-slate-500">
                    {formatShortTime(entry.timestamp)}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-slate-700">
                  <span className="font-semibold">{entry.vehicle_count} veh</span>
                  <span>{typeof entry.pcu === 'number' ? `${entry.pcu.toFixed(1)} PCU` : '—'}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/60 px-3 py-2 text-xs text-slate-500">
            Waiting for live signal cycles to populate Last-5 timestamped entries.
          </div>
        )}
      </div>

      {/* 4 Live Per-Signal VLM Endpoints */}
      <div className="enterprise-card p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 text-blue-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              Per-Signal VLM Decision Endpoints (HYD-ICCC-04)
            </h2>
          </div>
          <span className="text-xs text-slate-500">
            Path-specific prompts breaking ties via longest red-wait &amp; fairness
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {ARMS.map((arm: ArmId) => {
            const ep = per_signal_endpoints[arm];
            const isActiveSignal = signal_state.active_arm === arm;
            const isErr = (ep.http_status || 200) >= 400 || ep.status?.includes('ERR');
            const statusText =
              ep.status && /^\d{3}\b/.test(ep.status)
                ? ep.status
                : `${ep.http_status || 200} ${ep.status || 'READY'}`;

            return (
              <div
                key={arm}
                className={`flex flex-col justify-between rounded-xl border p-3 transition ${
                  isActiveSignal
                    ? 'border-blue-300 bg-blue-50/40'
                    : 'border-slate-200 bg-slate-50/60'
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold text-slate-900">{arm}</span>
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-semibold ${
                        isErr
                          ? 'border-rose-200 bg-rose-50 text-rose-700'
                          : 'border-emerald-200 bg-emerald-50 text-emerald-700'
                      }`}
                    >
                      {statusText}
                    </span>
                  </div>

                  <div className="mt-1.5 truncate font-mono text-[11px] font-semibold text-blue-700">
                    {ep.endpoint}
                  </div>

                  <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-500">
                    <span>Latency: {(ep.latency_ms ?? 0).toFixed(1)} ms</span>
                    <span>Calls: {ep.calls ?? 0}</span>
                  </div>

                  {ep.trigger && (
                    <div className="mt-1.5">
                      <span className="inline-block rounded-full border border-slate-200 bg-white px-2 py-0.5 font-mono text-[10.5px] font-semibold text-slate-700">
                        {ep.trigger}
                      </span>
                    </div>
                  )}
                </div>

                <div className="mt-2.5 rounded-lg border border-slate-200 bg-white p-2 font-mono text-[11px]">
                  <pre className="max-h-24 overflow-auto whitespace-pre-wrap break-words text-slate-700 leading-snug">
                    {ep.last_payload
                      ? JSON.stringify(ep.last_payload, null, 2)
                      : JSON.stringify(
                          {
                            endpoint: ep.endpoint,
                            status: ep.status || 'READY',
                            active_arm: arm,
                          },
                          null,
                          2
                        )}
                  </pre>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Pipeline-Style Filter Bar (Modeled directly on GMR Pipeline Runs Image 2) */}
      <div className="enterprise-card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Filter className="h-3.5 w-3.5" />
            <label htmlFor="filter-trigger" className="font-medium">
              Trigger:
            </label>
            <select
              id="filter-trigger"
              data-testid="filter-trigger"
              value={triggerFilter}
              onChange={(e) => setTriggerFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-blue-500 focus:outline-none"
            >
              <option value="ALL">All triggers</option>
              {triggerOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-500">
            <label htmlFor="filter-junction" className="font-medium">
              Junction:
            </label>
            <select
              id="filter-junction"
              data-testid="filter-junction"
              value={junctionFilter}
              onChange={(e) => setJunctionFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-blue-500 focus:outline-none"
            >
              <option value="ALL">All junctions</option>
              <option value="J1">J1 (Gachibowli)</option>
              <option value="J2">J2 (Cyber Towers)</option>
            </select>
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-500">
            <label htmlFor="filter-arm" className="font-medium">
              Arm:
            </label>
            <select
              id="filter-arm"
              data-testid="filter-arm"
              value={armFilter}
              onChange={(e) => setArmFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:border-blue-500 focus:outline-none"
            >
              <option value="ALL">All arms</option>
              {ARMS.map((arm) => (
                <option key={arm} value={arm}>
                  {arm}
                </option>
              ))}
            </select>
          </div>
        </div>

        <span className="font-mono text-xs text-slate-500">
          Showing <strong className="text-slate-900">{filteredRuns.length}</strong> of{' '}
          {decision_history.length} runs
        </span>
      </div>

      {/* Pipeline-Style AI Decision Runs Table */}
      <div className="enterprise-card overflow-hidden">
        <div className="overflow-x-auto">
          {filteredRuns.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              No AI decision runs match the selected filters yet.
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200/80 bg-slate-50/70 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">Junction / Arm</th>
                  <th className="px-4 py-3">Trigger</th>
                  <th className="px-4 py-3">Endpoint / Model</th>
                  <th className="px-4 py-3">Stage Reached</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3">Red Wait</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {filteredRuns.map((item) => {
                  const trig = item.trigger_reason || item.mode;
                  const stage = getStageLabelAndTone(trig, item.mode);
                  return (
                    <tr key={item.id} className="transition hover:bg-slate-50/80">
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-xs text-slate-500">
                        {item.decided_at}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <div className="font-semibold text-slate-900">
                          {item.junction_alias
                            ? `${item.junction_alias} (${item.junction_id})`
                            : item.junction_id}{' '}
                          • {item.green_arm}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400">
                          {typeof item.vehicle_count === 'number'
                            ? `${item.vehicle_count} vehicles`
                            : item.junction_name}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <span className="inline-flex items-center gap-1.5 font-mono text-xs font-medium text-slate-700">
                          <span className={`h-2 w-2 rounded-full ${stage.dot}`} />
                          {trig}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-xs font-medium text-slate-800">
                          {item.endpoint || `/api/v1/signals/${item.junction_id}/${item.green_arm.toLowerCase()}/decide`}
                        </div>
                        <div className="max-w-md truncate text-[11px] text-slate-500">
                          {item.mode} — {item.reason}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${stage.pill}`}
                        >
                          {stage.label}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-xs font-semibold text-slate-900 tabular-nums">
                        {item.duration_sec}s
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-xs text-slate-600 tabular-nums">
                        {typeof item.red_wait_sec === 'number'
                          ? `${Math.round(item.red_wait_sec)}s`
                          : '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
};
