import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CameraOff,
  ClipboardList,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import {
  AuditLogEntry,
  AuditLogsResponse,
  DEFAULT_ROLE_PERMISSIONS,
  ROLE_META,
  RbacRole,
  RolePermissions,
  ScenarioId,
  TelemetryPayload,
  apiFetch,
} from '../types';

interface AuditFailoverViewProps {
  telemetry: TelemetryPayload;
  activeRole: RbacRole;
  permissions: RolePermissions;
  roleMatrix: Record<RbacRole, RolePermissions>;
  pendingScenario: ScenarioId | null;
  onTriggerScenario: (scenarioId: ScenarioId) => void;
}

export const AuditFailoverView: React.FC<AuditFailoverViewProps> = ({
  telemetry,
  activeRole,
  permissions,
  roleMatrix,
  pendingScenario,
  onTriggerScenario,
}) => {
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [roleFilter, setRoleFilter] = useState<string>('ALL');
  const [actionFilter, setActionFilter] = useState<string>('ALL');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAuditLogs = useCallback(async () => {
    setLoadingLogs(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<AuditLogsResponse>('/api/audit_logs');
      setAuditLogs(res.logs ?? []);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load SQLite audit logs');
    } finally {
      setLoadingLogs(false);
    }
  }, []);

  useEffect(() => {
    void loadAuditLogs();
  }, [loadAuditLogs]);

  const distinctRoles = useMemo(
    () => Array.from(new Set(auditLogs.map((l) => l.role).filter(Boolean))),
    [auditLogs]
  );

  const distinctActions = useMemo(
    () => Array.from(new Set(auditLogs.map((l) => l.action).filter(Boolean))),
    [auditLogs]
  );

  const filteredLogs = useMemo(() => {
    return auditLogs.filter((l) => {
      if (roleFilter !== 'ALL' && l.role !== roleFilter) return false;
      if (actionFilter !== 'ALL' && l.action !== actionFilter) return false;
      return true;
    });
  }, [auditLogs, roleFilter, actionFilter]);

  const effectiveMatrix =
    Object.keys(roleMatrix).length > 0 ? roleMatrix : DEFAULT_ROLE_PERMISSIONS;

  const { active_tier, scenario, hardware } = telemetry;

  return (
    <div className="space-y-4">
      {/* Live Failover Watchdog Cards */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
        <div className="enterprise-card p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">Tier 1 — Primary AI</span>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                active_tier === 'TIER_1'
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-slate-100 text-slate-500'
              }`}
            >
              {active_tier === 'TIER_1' ? 'Active' : 'Standby'}
            </span>
          </div>
          <div className="mt-2 text-sm font-bold text-slate-900">M4 NPU + Local MLX VLM</div>
          <p className="mt-1 text-xs text-slate-500">
            ANE: {hardware.npu_latency_ms.toFixed(1)} ms • 700ms VLM SLA watchdog armed
          </p>
        </div>

        <div className="enterprise-card p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">Tier 2 — VLM Fallback</span>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                active_tier === 'TIER_2'
                  ? 'bg-amber-50 text-amber-700 border border-amber-200'
                  : 'bg-slate-100 text-slate-500'
              }`}
            >
              {active_tier === 'TIER_2' ? 'Active' : 'Armed (<1s)'}
            </span>
          </div>
          <div className="mt-2 text-sm font-bold text-slate-900">Python PCU Density Engine</div>
          <div className="mt-2.5">
            <button
              type="button"
              disabled={!permissions.can_trigger_scenario || pendingScenario !== null}
              onClick={() =>
                onTriggerScenario(
                  scenario.vlm_stall_simulated ? 'NORMAL_BALANCED' : 'SIMULATE_VLM_STALL'
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
            >
              {scenario.vlm_stall_simulated ? (
                <>
                  <RotateCcw className="h-3.5 w-3.5" /> Restore Tier 1
                </>
              ) : (
                <>
                  <AlertTriangle className="h-3.5 w-3.5" /> Test Tier 2 Failover
                </>
              )}
            </button>
          </div>
        </div>

        <div className="enterprise-card p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">Tier 3 — Safety Timer</span>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                active_tier === 'TIER_3'
                  ? 'bg-rose-50 text-rose-700 border border-rose-200'
                  : 'bg-slate-100 text-slate-500'
              }`}
            >
              {active_tier === 'TIER_3' ? 'Active' : 'Armed (>3s)'}
            </span>
          </div>
          <div className="mt-2 text-sm font-bold text-slate-900">Local Fixed 30s ATC Timer</div>
          <div className="mt-2.5">
            <button
              type="button"
              disabled={!permissions.can_trigger_scenario || pendingScenario !== null}
              onClick={() =>
                onTriggerScenario(
                  scenario.camera_drop_simulated ? 'NORMAL_BALANCED' : 'SIMULATE_CAMERA_DROP'
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
            >
              {scenario.camera_drop_simulated ? (
                <>
                  <RotateCcw className="h-3.5 w-3.5" /> Restore Feeds
                </>
              ) : (
                <>
                  <CameraOff className="h-3.5 w-3.5" /> Test Tier 3 Failover
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* RBAC Permissions Matrix */}
      <div className="enterprise-card p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-blue-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              RBAC Authority Matrix (Active: {activeRole})
            </h3>
          </div>
          <span
            className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
              ROLE_META[activeRole].tone
            }`}
          >
            {ROLE_META[activeRole].badge}
          </span>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3.5 py-2.5">Role</th>
                <th className="px-3.5 py-2.5">Edit Config</th>
                <th className="px-3.5 py-2.5">Switch Profile</th>
                <th className="px-3.5 py-2.5">Force Green</th>
                <th className="px-3.5 py-2.5">Scenarios</th>
                <th className="px-3.5 py-2.5">Connectors</th>
                <th className="px-3.5 py-2.5">Audit Logs</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {(Object.keys(ROLE_META) as RbacRole[]).map((role) => {
                const p = effectiveMatrix[role] ?? DEFAULT_ROLE_PERMISSIONS[role];
                const isCur = role === activeRole;
                return (
                  <tr
                    key={role}
                    className={isCur ? 'bg-blue-50/60 text-slate-900' : 'text-slate-700'}
                  >
                    <td className="px-3.5 py-2.5 font-semibold whitespace-nowrap">
                      {role}{' '}
                      {isCur && (
                        <span className="ml-1.5 rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-bold text-blue-700">
                          ACTIVE
                        </span>
                      )}
                    </td>
                    {[
                      p.can_edit_config,
                      p.can_switch_profile,
                      p.can_force_override,
                      p.can_trigger_scenario,
                      p.can_manage_connector ?? p.can_trigger_scenario,
                      p.can_view_audit,
                    ].map((allowed, idx) => (
                      <td key={idx} className="px-3.5 py-2.5 font-mono text-[11px]">
                        {allowed ? (
                          <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 font-semibold text-emerald-700">
                            ALLOW
                          </span>
                        ) : (
                          <span className="rounded-full bg-rose-50 border border-rose-200 px-2 py-0.5 font-semibold text-rose-700">
                            DENY
                          </span>
                        )}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Filterable SQLite Audit & Failover Log Table */}
      <div className="enterprise-card p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ClipboardList className="h-4 w-4 text-emerald-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Governance Audit &amp; Failover Log (traffic_iccc.db)
            </h3>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter by role"
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-blue-500 focus:outline-none"
            >
              <option value="ALL">Role: All</option>
              {distinctRoles.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by action"
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-blue-500 focus:outline-none"
            >
              <option value="ALL">Action: All</option>
              {distinctActions.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => void loadAuditLogs()}
              disabled={loadingLogs}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingLogs ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {errorMsg}
          </div>
        )}

        <div className="max-h-80 overflow-auto rounded-lg border border-slate-200 bg-white">
          {filteredLogs.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500">
              {loadingLogs ? 'Loading audit logs...' : 'No audit entries matching filters.'}
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3.5 py-2.5">Timestamp</th>
                  <th className="px-3.5 py-2.5">Role</th>
                  <th className="px-3.5 py-2.5">Action</th>
                  <th className="px-3.5 py-2.5">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredLogs.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/70">
                    <td className="whitespace-nowrap px-3.5 py-2.5 font-mono text-xs text-slate-500">
                      {log.timestamp}
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-2.5 font-semibold text-slate-800">
                      {log.role}
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-2.5">
                      <span
                        className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-semibold ${
                          log.action.includes('DENIED') || log.action.includes('FAILOVER')
                            ? 'border-rose-200 bg-rose-50 text-rose-700'
                            : log.action.includes('OVERRIDE')
                              ? 'border-amber-200 bg-amber-50 text-amber-700'
                              : 'border-blue-200 bg-blue-50 text-blue-700'
                        }`}
                      >
                        {log.action}
                      </span>
                    </td>
                    <td className="px-3.5 py-2.5 text-xs text-slate-700">{log.details}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
};
