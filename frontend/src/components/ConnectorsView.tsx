import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  ArrowLeftRight,
  ArrowRight,
  Brain,
  CheckCircle2,
  GitCompareArrows,
  Link2,
  Link2Off,
  Lock,
  Play,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  AskLlmResponse,
  ConnectorPriorityMode,
  ConnectorUpdateRequest,
  RbacRole,
  RolePermissions,
  ScenarioId,
  TelemetryPayload,
  apiFetch,
  formatShortTime,
} from '../types';

interface ConnectorsViewProps {
  telemetry: TelemetryPayload;
  activeRole: RbacRole;
  permissions: RolePermissions;
  pendingScenario?: ScenarioId | null;
  onTriggerScenario?: (scenarioId: ScenarioId) => void;
}

const CORRIDOR_SCENARIOS: Array<{
  id: ScenarioId;
  label: string;
  tag: string;
  tone: 'blue' | 'amber' | 'rose' | 'emerald';
}> = [
  { id: 'IT_CORRIDOR_PEAK', label: 'Peak Corridor Surge', tag: 'PEAK', tone: 'blue' },
  { id: 'INTERSECTION_BLOCKED', label: 'Block J1 (Spillback Hold)', tag: 'HOLD J2', tone: 'amber' },
  { id: 'EMERGENCY_AMBULANCE', label: 'Corridor Ambulance', tag: '108', tone: 'rose' },
  { id: 'NORMAL_BALANCED', label: 'Normal Corridor Flow', tag: 'DAILY', tone: 'emerald' },
];

export const ConnectorsView: React.FC<ConnectorsViewProps> = ({
  telemetry,
  activeRole,
  permissions,
  pendingScenario = null,
  onTriggerScenario,
}) => {
  const { connector, junctions } = telemetry;
  const j1 = junctions.J1;
  const j2 = junctions.J2;

  const canModify = permissions.can_manage_connector ?? permissions.can_trigger_scenario;

  const [j1Arm, setJ1Arm] = useState<ArmId>(connector.junction_1.arm);
  const [j2Arm, setJ2Arm] = useState<ArmId>(connector.junction_2.arm);
  const [priorityMode, setPriorityMode] = useState<ConnectorPriorityMode>(
    connector.priority_mode
  );
  const [travelOffset, setTravelOffset] = useState<number>(connector.travel_offset_sec);
  const [greenWaveActive, setGreenWaveActive] = useState<boolean>(connector.green_wave_active);
  const [spillbackGuard, setSpillbackGuard] = useState<boolean>(connector.spillback_guard);

  const [saving, setSaving] = useState(false);
  const [askingLlm, setAskingLlm] = useState(false);
  const [aiRecommendation, setAiRecommendation] = useState<AskLlmResponse | null>(null);
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; text: string } | null>(
    null
  );

  useEffect(() => {
    setJ1Arm(connector.junction_1.arm);
    setJ2Arm(connector.junction_2.arm);
    setPriorityMode(connector.priority_mode);
    setTravelOffset(connector.travel_offset_sec);
    setGreenWaveActive(connector.green_wave_active);
    setSpillbackGuard(connector.spillback_guard);
  }, [
    connector.junction_1.arm,
    connector.junction_2.arm,
    connector.priority_mode,
    connector.travel_offset_sec,
    connector.green_wave_active,
    connector.spillback_guard,
  ]);

  const submitConnectorUpdate = async (overrides?: Partial<ConnectorUpdateRequest>) => {
    if (!canModify) return;
    setSaving(true);
    setBanner(null);
    try {
      const payload: ConnectorUpdateRequest = {
        connected: overrides?.connected ?? connector.connected,
        j1_arm: overrides?.j1_arm ?? j1Arm,
        j2_arm: overrides?.j2_arm ?? j2Arm,
        priority_mode: overrides?.priority_mode ?? priorityMode,
        travel_offset_sec: overrides?.travel_offset_sec ?? travelOffset,
        green_wave_active: overrides?.green_wave_active ?? greenWaveActive,
        spillback_guard: overrides?.spillback_guard ?? spillbackGuard,
        role: activeRole,
      };
      await apiFetch('/api/connector', {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
      setBanner({
        type: 'success',
        text: payload.connected
          ? `Corridor link ${connector.link_id} updated (${payload.j1_arm} ↔ ${payload.j2_arm}, ${payload.priority_mode}).`
          : `Corridor link disconnected; junctions operating independently.`,
      });
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to update corridor connector',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleAskAi = async (applyDecision: boolean) => {
    if (!canModify) return;
    setAskingLlm(true);
    setBanner(null);
    try {
      const res = await apiFetch<AskLlmResponse>('/api/connector/ask_llm', {
        method: 'POST',
        body: JSON.stringify({
          apply: applyDecision,
          role: activeRole,
        }),
      });
      setAiRecommendation(res);
      setBanner({
        type: 'success',
        text: res.applied
          ? `Local AI recommended ${res.recommended_first} first and applied priority to corridor link.`
          : `Local AI recommends ${res.recommended_first} goes first (J1 ${res.j1_pcu.toFixed(1)} PCU vs J2 ${res.j2_pcu.toFixed(1)} PCU).`,
      });
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Corridor AI arbitration request failed',
      });
    } finally {
      setAskingLlm(false);
    }
  };

  const syncStatusBadge =
    connector.sync_status === 'GREEN_WAVE_SYNCED'
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : connector.sync_status === 'SPILLBACK_HOLD'
        ? 'border-amber-200 bg-amber-50 text-amber-700'
        : 'border-slate-200 bg-slate-100 text-slate-600';

  return (
    <div className="space-y-4">
      {/* Top Connector Header & Connect Toggle */}
      <div className="enterprise-card flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
        <div className="flex items-center gap-3 min-w-0">
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border ${
              connector.connected
                ? 'border-emerald-200 bg-emerald-50 text-emerald-600'
                : 'border-blue-100 bg-blue-50 text-blue-600'
            }`}
          >
            <GitCompareArrows className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-bold text-slate-900">
                2-Crossroad Corridor Connector ({connector.link_id})
              </h2>
              <span
                className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${syncStatusBadge}`}
              >
                {connector.sync_status}
              </span>
            </div>
            <p className="text-xs text-slate-500">
              Synchronize green-wave offsets, spillback protection, and AI priority arbitration between J1 and J2.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!canModify && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700">
              <Lock className="h-3.5 w-3.5" /> Read-Only ({activeRole})
            </span>
          )}
          <button
            type="button"
            disabled={!canModify || saving}
            onClick={() => void submitConnectorUpdate({ connected: !connector.connected })}
            className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-xs font-semibold transition ${
              connector.connected
                ? 'border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
                : 'border-blue-600 bg-blue-600 text-white hover:bg-blue-700'
            } disabled:cursor-not-allowed disabled:opacity-50`}
          >
            {connector.connected ? (
              <>
                <Link2Off className="h-4 w-4" />
                Disconnect Crossroads
              </>
            ) : (
              <>
                <Link2 className="h-4 w-4" />
                Connect Crossroads (J1 ↔ J2)
              </>
            )}
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs font-medium ${
            banner.type === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
              : 'border-rose-200 bg-rose-50 text-rose-700'
          }`}
        >
          {banner.type === 'success' ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      {/* Visual Topology: J1 <-> Link Bridge <-> J2 */}
      <div className="enterprise-card p-4 sm:p-5">
        <div className="grid grid-cols-1 items-center gap-4 lg:grid-cols-11">
          {/* Junction 1 Card */}
          <div
            className={`lg:col-span-4 rounded-xl border p-4 transition ${
              connector.connected && connector.effective_first === 'J1'
                ? 'border-emerald-300 bg-emerald-50/50'
                : 'border-slate-200 bg-slate-50/60'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="rounded-md bg-blue-50 border border-blue-200 px-2 py-0.5 font-mono text-[11px] font-semibold text-blue-700">
                JUNCTION 1 (J1)
              </span>
              {connector.connected && connector.effective_first === 'J1' && (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-700">
                  GOES FIRST
                </span>
              )}
            </div>
            <h3 className="mt-2 text-sm font-bold text-slate-900">{j1.name}</h3>
            <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-xs">
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">TOTAL PCU</div>
                <div className="font-bold text-slate-900">{j1.total_pcu.toFixed(1)}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">ACTIVE</div>
                <div className="font-bold text-emerald-700">
                  {j1.signal_state.active_arm} ({Math.ceil(j1.signal_state.remaining_sec)}s)
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">LINK ARM</div>
                <div className="font-bold text-slate-900">{j1Arm}</div>
              </div>
            </div>
          </div>

          {/* Center Animated Corridor Bridge */}
          <div
            className={`lg:col-span-3 flex flex-col items-center justify-center rounded-xl border p-4 text-center ${
              connector.connected
                ? 'border-blue-200 bg-blue-50/70'
                : 'border-slate-200 bg-slate-50'
            }`}
          >
            <div className="flex items-center gap-2 font-mono text-xs font-bold text-slate-900">
              <span>J1.{j1Arm}</span>
              {connector.connected ? (
                connector.effective_first === 'J1' ? (
                  <ArrowRight className="h-4 w-4 text-emerald-600 animate-pulse" />
                ) : (
                  <ArrowRight className="h-4 w-4 rotate-180 text-emerald-600 animate-pulse" />
                )
              ) : (
                <ArrowLeftRight className="h-4 w-4 text-slate-400" />
              )}
              <span>J2.{j2Arm}</span>
            </div>

            <div className="mt-2 font-mono text-xs">
              {connector.connected ? (
                <span className="font-bold text-emerald-700">
                  LINK ACTIVE • OFFSET {travelOffset}s
                </span>
              ) : (
                <span className="font-semibold text-slate-500">LINK DISCONNECTED</span>
              )}
            </div>

            <p className="mt-2 text-xs leading-snug text-slate-600">
              {connector.arbitration_reason}
            </p>
          </div>

          {/* Junction 2 Card */}
          <div
            className={`lg:col-span-4 rounded-xl border p-4 transition ${
              connector.connected && connector.effective_first === 'J2'
                ? 'border-emerald-300 bg-emerald-50/50'
                : 'border-slate-200 bg-slate-50/60'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="rounded-md bg-indigo-50 border border-indigo-200 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-700">
                JUNCTION 2 (J2)
              </span>
              {connector.connected && connector.effective_first === 'J2' && (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-700">
                  GOES FIRST
                </span>
              )}
            </div>
            <h3 className="mt-2 text-sm font-bold text-slate-900">{j2.name}</h3>
            <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-xs">
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">TOTAL PCU</div>
                <div className="font-bold text-slate-900">{j2.total_pcu.toFixed(1)}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">ACTIVE</div>
                <div className="font-bold text-emerald-700">
                  {j2.signal_state.active_arm} ({Math.ceil(j2.signal_state.remaining_sec)}s)
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-2">
                <div className="text-[11px] text-slate-500">LINK ARM</div>
                <div className="font-bold text-slate-900">{j2Arm}</div>
              </div>
            </div>
          </div>
        </div>

        {/* 8-Signal LLM Corridor Decision Summary + Corridor Simulation Triggers */}
        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-100 pt-4 xl:grid-cols-12">
          <div className="xl:col-span-7 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            {(() => {
              const cd = connector.corridor_decision;
              const j1Green = cd?.j1_green || j1.signal_state.active_arm;
              const j2Green = cd?.j2_green || j2.signal_state.active_arm;
              const redArms = cd?.red_arms ?? [];
              const countsMap = cd?.all_8_counts ?? {};
              return (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Sparkles className="h-4 w-4 text-blue-600" />
                      <span className="text-xs font-bold text-slate-900">
                        8-Signal LLM Corridor Decision
                      </span>
                      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-700">
                        J1 GREEN: {j1Green}
                      </span>
                      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-700">
                        J2 GREEN: {j2Green}
                      </span>
                      <span className="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 font-mono text-[11px] font-bold text-rose-700">
                        {redArms.length || 6} ARMS RED
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-slate-500">
                      {cd?.timestamp ? `${formatShortTime(cd.timestamp)} • ` : ''}
                      {(cd?.latency_ms ?? 0).toFixed(1)} ms
                    </span>
                  </div>

                  {cd?.reason && (
                    <p className="mt-1.5 text-xs text-slate-600">{cd.reason}</p>
                  )}

                  <div className="mt-2.5 grid grid-cols-4 gap-1.5 sm:grid-cols-8 font-mono text-[11px]">
                    {(['J1', 'J2'] as const).flatMap((jId) =>
                      ARMS.map((arm) => {
                        const key = `${jId}.${arm}`;
                        const rawEntry = countsMap[key];
                        const node = jId === 'J1' ? j1 : j2;
                        const cnt =
                          typeof rawEntry === 'number'
                            ? rawEntry
                            : (rawEntry?.vehicle_count ?? node.signal_state.arms[arm]?.queued_vehicles ?? 0);
                        const isGreen =
                          (jId === 'J1' ? j1Green : j2Green).toUpperCase() === arm &&
                          !(jId === 'J1' && node.signal_state.intersection_blocked);
                        return (
                          <div
                            key={key}
                            className={`rounded-lg border px-2 py-1 text-center ${
                              isGreen
                                ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                                : 'border-slate-200 bg-white text-slate-700'
                            }`}
                          >
                            <div className="text-[10px] font-bold">{key}</div>
                            <div className="font-extrabold">{cnt} veh</div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </>
              );
            })()}
          </div>

          <div className="xl:col-span-5 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <Zap className="h-4 w-4 text-amber-500" />
                <span className="text-xs font-bold text-slate-900">
                  Corridor Simulation Triggers
                </span>
              </div>
              <span className="font-mono text-[11px] text-slate-500">
                Active: {telemetry.scenario.active_scenario}
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {CORRIDOR_SCENARIOS.map((sc) => {
                const isActive = telemetry.scenario.active_scenario === sc.id;
                const isLoading = pendingScenario === sc.id;
                const disabled =
                  !onTriggerScenario || !permissions.can_trigger_scenario || pendingScenario !== null;
                return (
                  <button
                    key={sc.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => onTriggerScenario?.(sc.id)}
                    className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left text-xs font-semibold transition ${
                      isActive
                        ? 'border-blue-300 bg-blue-50 text-blue-900'
                        : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                    } disabled:cursor-not-allowed disabled:opacity-55`}
                  >
                    <span className="truncate">{isLoading ? 'Applying...' : sc.label}</span>
                    <div className="flex shrink-0 items-center gap-1">
                      <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[9.5px] font-bold text-slate-600">
                        {sc.tag}
                      </span>
                      <Play className="h-3 w-3 text-slate-400" />
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Controls & AI Arbitration Grid */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* Left: Corridor Configuration Controls */}
        <div className="xl:col-span-7 space-y-4 enterprise-card p-4 sm:p-5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            1. Arm-to-Arm Link &amp; Green-Wave Controls
          </h3>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
              <label htmlFor="j1-link-arm" className="text-xs font-semibold text-slate-700">
                Junction 1 Link Arm (Gachibowli)
              </label>
              <select
                id="j1-link-arm"
                value={j1Arm}
                disabled={!canModify}
                onChange={(e) => setJ1Arm(e.target.value as ArmId)}
                className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs font-semibold text-slate-900 focus:border-blue-500 focus:outline-none disabled:opacity-50"
              >
                {ARMS.map((a) => (
                  <option key={a} value={a}>
                    {a} ARM
                  </option>
                ))}
              </select>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
              <label htmlFor="j2-link-arm" className="text-xs font-semibold text-slate-700">
                Junction 2 Link Arm (Cyber Towers)
              </label>
              <select
                id="j2-link-arm"
                value={j2Arm}
                disabled={!canModify}
                onChange={(e) => setJ2Arm(e.target.value as ArmId)}
                className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs font-semibold text-slate-900 focus:border-blue-500 focus:outline-none disabled:opacity-50"
              >
                {ARMS.map((a) => (
                  <option key={a} value={a}>
                    {a} ARM
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Which Crossroad Goes First?
            </span>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  {
                    id: 'J1_FIRST',
                    title: 'J1 First',
                    desc: 'Gachibowli leads corridor green wave',
                  },
                  {
                    id: 'J2_FIRST',
                    title: 'J2 First',
                    desc: 'Cyber Towers leads corridor green wave',
                  },
                  {
                    id: 'AI_AUTO',
                    title: 'AI Auto-Arbitrate',
                    desc: 'Dynamic PCU & emergency priority',
                  },
                ] as Array<{ id: ConnectorPriorityMode; title: string; desc: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  disabled={!canModify}
                  onClick={() => setPriorityMode(opt.id)}
                  className={`rounded-xl border p-3 text-left transition ${
                    priorityMode === opt.id
                      ? 'border-blue-300 bg-blue-50 text-blue-900 shadow-xs'
                      : 'border-slate-200 bg-slate-50/70 text-slate-700 hover:border-slate-300 hover:bg-white'
                  } disabled:cursor-not-allowed disabled:opacity-50`}
                >
                  <div className="text-xs font-bold">{opt.title}</div>
                  <div className="mt-0.5 text-[11px] text-slate-500">{opt.desc}</div>
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center justify-between text-xs">
                <label htmlFor="travel-offset-slider" className="font-semibold text-slate-800">
                  Green-Wave Travel Offset
                </label>
                <span className="font-mono font-bold text-emerald-700">{travelOffset}s</span>
              </div>
              <input
                id="travel-offset-slider"
                type="range"
                min={5}
                max={30}
                value={travelOffset}
                disabled={!canModify}
                onChange={(e) => setTravelOffset(Number(e.target.value))}
                className="mt-2 w-full accent-blue-600 disabled:opacity-50"
              />
              <p className="mt-1 text-[11px] text-slate-500">
                Platoon travel lag between J1.{j1Arm} and J2.{j2Arm}.
              </p>
            </div>

            <div className="flex flex-col justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs">
              <label className="flex items-center justify-between gap-2 cursor-pointer">
                <span className="font-semibold text-slate-800">Green-Wave Coordination</span>
                <input
                  type="checkbox"
                  checked={greenWaveActive}
                  disabled={!canModify}
                  onChange={(e) => setGreenWaveActive(e.target.checked)}
                  className="h-4 w-4 accent-blue-600"
                />
              </label>

              <label className="flex items-center justify-between gap-2 cursor-pointer">
                <span className="font-semibold text-slate-800">Anti-Spillback Guard</span>
                <input
                  type="checkbox"
                  checked={spillbackGuard}
                  disabled={!canModify}
                  onChange={(e) => setSpillbackGuard(e.target.checked)}
                  className="h-4 w-4 accent-blue-600"
                />
              </label>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
              <ShieldCheck className="h-4 w-4" />
              Safety interlocks &amp; 0-veh cutoffs remain enforced on both junctions
            </span>
            <button
              type="button"
              disabled={!canModify || saving}
              onClick={() => void submitConnectorUpdate({ connected: true })}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? 'Applying...' : 'Apply Connector Settings'}
            </button>
          </div>
        </div>

        {/* Right: Ask Local AI Which Crossroad Goes First */}
        <div className="xl:col-span-5 flex flex-col justify-between enterprise-card p-4 sm:p-5">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-indigo-100 bg-indigo-50 text-indigo-600">
                <Brain className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-slate-900">Ask Local AI Which Goes First</h3>
                <p className="text-xs text-slate-500">
                  Evaluates live J1 vs J2 PCU, emergencies &amp; spillback risk
                </p>
              </div>
            </div>

            <div className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 font-mono text-xs">
              <div>
                <div className="flex justify-between">
                  <span className="font-bold text-blue-700">J1 (Gachibowli)</span>
                  <span className="font-bold text-slate-900">
                    {j1.total_pcu.toFixed(1)} PCU • {j1.total_vehicles} veh
                  </span>
                </div>
                <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-blue-600 transition-all duration-300"
                    style={{
                      width: `${Math.min(
                        100,
                        Math.max(
                          8,
                          (j1.total_pcu / Math.max(10, j1.total_pcu + j2.total_pcu)) * 100
                        )
                      )}%`,
                    }}
                  />
                </div>
              </div>

              <div>
                <div className="flex justify-between">
                  <span className="font-bold text-indigo-700">J2 (Cyber Towers)</span>
                  <span className="font-bold text-slate-900">
                    {j2.total_pcu.toFixed(1)} PCU • {j2.total_vehicles} veh
                  </span>
                </div>
                <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-indigo-500 transition-all duration-300"
                    style={{
                      width: `${Math.min(
                        100,
                        Math.max(
                          8,
                          (j2.total_pcu / Math.max(10, j1.total_pcu + j2.total_pcu)) * 100
                        )
                      )}%`,
                    }}
                  />
                </div>
              </div>
            </div>

            {aiRecommendation && (
              <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5">
                <div className="flex items-center justify-between font-mono text-xs">
                  <span className="inline-flex items-center gap-1.5 font-bold text-emerald-800">
                    <Sparkles className="h-3.5 w-3.5" />
                    Recommended First: {aiRecommendation.recommended_first}
                  </span>
                  <span className="rounded-full bg-white border border-emerald-200 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                    {aiRecommendation.applied ? 'Applied' : 'Advisory'}
                  </span>
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-700">
                  {aiRecommendation.reason}
                </p>
              </div>
            )}
          </div>

          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              disabled={!canModify || askingLlm}
              onClick={() => void handleAskAi(false)}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-semibold text-slate-800 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5 text-blue-600" />
              {askingLlm ? 'Querying AI...' : 'Ask Local AI'}
            </button>

            <button
              type="button"
              disabled={!canModify || askingLlm}
              onClick={() => void handleAskAi(true)}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Brain className="h-3.5 w-3.5" />
              Ask &amp; Apply Priority
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
