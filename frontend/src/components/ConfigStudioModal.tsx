import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardList,
  Lock,
  Radio,
  RefreshCw,
  Save,
  Shield,
  Sliders,
  X,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  AuditLogEntry,
  AuditLogsResponse,
  DEFAULT_ROLE_PERMISSIONS,
  PROFILE_META,
  ProfileConfig,
  ProfileId,
  ProfilesResponse,
  RbacRole,
  ROLE_META,
  RolePermissions,
  apiFetch,
} from '../types';

interface ConfigStudioModalProps {
  isOpen: boolean;
  initialTab: 'config' | 'override' | 'audit';
  onClose: () => void;
  activeRole: RbacRole;
  permissions: RolePermissions;
  roleMatrix: Record<RbacRole, RolePermissions>;
  activeProfile: string;
  currentConfig: ProfileConfig;
  onSelectProfile: (profileId: ProfileId) => Promise<void>;
}

export const ConfigStudioModal: React.FC<ConfigStudioModalProps> = ({
  isOpen,
  initialTab,
  onClose,
  activeRole,
  permissions,
  roleMatrix,
  activeProfile,
  currentConfig,
  onSelectProfile,
}) => {
  const [tab, setTab] = useState<'config' | 'override' | 'audit'>(initialTab);
  const [profiles, setProfiles] = useState<Record<string, ProfileConfig>>({});
  const [vlmThreshold, setVlmThreshold] = useState<number>(currentConfig.vlm_threshold);
  const [minGreen, setMinGreen] = useState<number>(currentConfig.min_green);
  const [maxGreen, setMaxGreen] = useState<number>(currentConfig.max_green);
  const [maxSkips, setMaxSkips] = useState<number>(currentConfig.max_skips);

  const [overrideArm, setOverrideArm] = useState<ArmId>('NORTH');
  const [overrideDuration, setOverrideDuration] = useState<number>(30);

  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusBanner, setStatusBanner] = useState<{
    type: 'success' | 'error';
    text: string;
  } | null>(null);

  useEffect(() => {
    if (isOpen) {
      setTab(initialTab);
      setStatusBanner(null);
      setVlmThreshold(currentConfig.vlm_threshold);
      setMinGreen(currentConfig.min_green);
      setMaxGreen(currentConfig.max_green);
      setMaxSkips(currentConfig.max_skips);
    }
  }, [isOpen, initialTab, currentConfig]);

  const loadProfiles = useCallback(async () => {
    try {
      const res = await apiFetch<ProfilesResponse>('/api/profiles');
      setProfiles(res.profiles);
    } catch {
      // Keep graceful fallback if backend is restarting
    }
  }, []);

  const loadAuditLogs = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const res = await apiFetch<AuditLogsResponse>('/api/audit_logs');
      setAuditLogs(res.logs ?? []);
    } catch (err) {
      setStatusBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to fetch audit logs',
      });
    } finally {
      setLoadingLogs(false);
    }
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    void loadProfiles();
    void loadAuditLogs();
  }, [isOpen, loadProfiles, loadAuditLogs]);

  if (!isOpen) return null;

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!permissions.can_edit_config) return;
    if (minGreen >= maxGreen) {
      setStatusBanner({
        type: 'error',
        text: 'Min Green duration must be strictly less than Max Green duration.',
      });
      return;
    }

    setSaving(true);
    setStatusBanner(null);
    try {
      await apiFetch('/api/config', {
        method: 'PUT',
        body: JSON.stringify({
          profile_id: activeProfile,
          vlm_threshold: Number(vlmThreshold),
          min_green: Number(minGreen),
          max_green: Number(maxGreen),
          max_skips: Number(maxSkips),
          role: activeRole,
        }),
      });
      setStatusBanner({
        type: 'success',
        text: `Saved parameters under role "${activeRole}" and recorded in SQLite audit log.`,
      });
      void loadProfiles();
      void loadAuditLogs();
    } catch (err) {
      setStatusBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to update configuration',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleForceGreen = async () => {
    if (!permissions.can_force_override) return;
    setSaving(true);
    setStatusBanner(null);
    try {
      await apiFetch('/api/override/force_green', {
        method: 'POST',
        body: JSON.stringify({
          arm: overrideArm,
          duration_sec: Number(overrideDuration),
          role: activeRole,
        }),
      });
      setStatusBanner({
        type: 'success',
        text: `Force-Green command issued for ${overrideArm} (${overrideDuration}s) via safety interlock.`,
      });
      void loadAuditLogs();
    } catch (err) {
      setStatusBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Force-Green override rejected',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleProfileSwitch = async (pid: ProfileId) => {
    if (!permissions.can_switch_profile) return;
    setSaving(true);
    setStatusBanner(null);
    try {
      await onSelectProfile(pid);
      const selected = profiles[pid];
      if (selected) {
        setVlmThreshold(selected.vlm_threshold);
        setMinGreen(selected.min_green);
        setMaxGreen(selected.max_green);
        setMaxSkips(selected.max_skips);
      }
      setStatusBanner({
        type: 'success',
        text: `Switched active corridor profile to ${pid}.`,
      });
      void loadAuditLogs();
    } catch (err) {
      setStatusBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Profile switch failed',
      });
    } finally {
      setSaving(false);
    }
  };

  const effectiveMatrix = Object.keys(roleMatrix).length > 0 ? roleMatrix : DEFAULT_ROLE_PERMISSIONS;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-[#0b1220] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-950/70 px-5 py-3.5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-cyan-500/40 bg-cyan-500/15">
              <Sliders className="h-4.5 w-4.5 text-cyan-300" />
            </div>
            <div>
              <h2 className="text-sm font-bold tracking-wide text-white">
                ICCC Config Studio, Manual Override &amp; RBAC Audit
              </h2>
              <p className="font-mono text-[11px] text-slate-400">
                Active Role: <strong className="text-cyan-300">{activeRole}</strong> • Active Profile:{' '}
                <strong className="text-emerald-300">{activeProfile}</strong>
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-800 bg-slate-900 p-1.5 text-slate-400 hover:border-slate-600 hover:text-white"
            aria-label="Close Config Studio"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Modal Tabs */}
        <div className="flex border-b border-slate-800 bg-slate-950/40 px-5">
          <button
            type="button"
            onClick={() => setTab('config')}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
              tab === 'config'
                ? 'border-cyan-400 text-cyan-300'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Sliders className="h-3.5 w-3.5" />
            Profiles &amp; Thresholds
          </button>
          <button
            type="button"
            onClick={() => setTab('override')}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
              tab === 'override'
                ? 'border-amber-400 text-amber-300'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Radio className="h-3.5 w-3.5" />
            Force Green Override
          </button>
          <button
            type="button"
            onClick={() => setTab('audit')}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
              tab === 'audit'
                ? 'border-emerald-400 text-emerald-300'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <ClipboardList className="h-3.5 w-3.5" />
            RBAC Matrix &amp; SQLite Audit Logs
          </button>
        </div>

        {/* Status Feedback Banner */}
        {statusBanner && (
          <div
            className={`mx-5 mt-3 flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs ${
              statusBanner.type === 'success'
                ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200'
                : 'border-rose-500/50 bg-rose-500/15 text-rose-200'
            }`}
          >
            {statusBanner.type === 'success' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            )}
            <span>{statusBanner.text}</span>
          </div>
        )}

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {tab === 'config' && (
            <div className="space-y-5">
              {/* Profile Cards */}
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-slate-300">
                    1. Operational Policy Profile
                  </h3>
                  {!permissions.can_switch_profile && (
                    <span className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 font-mono text-[10px] text-rose-300">
                      <Lock className="h-3 w-3" /> Read-Only ({activeRole})
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {(Object.keys(PROFILE_META) as ProfileId[]).map((pid) => {
                    const meta = PROFILE_META[pid];
                    const cfg = profiles[pid];
                    const selected = activeProfile === pid;
                    return (
                      <button
                        key={pid}
                        type="button"
                        disabled={!permissions.can_switch_profile || saving}
                        onClick={() => void handleProfileSwitch(pid)}
                        className={`rounded-xl border p-3 text-left transition ${
                          selected
                            ? 'border-cyan-400 bg-cyan-500/15'
                            : 'border-slate-800 bg-slate-950/70 hover:border-slate-600'
                        } ${!permissions.can_switch_profile ? 'cursor-not-allowed opacity-60' : ''}`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-white">{meta.label}</span>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[9.5px] text-cyan-300">
                            {pid}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-400">
                          {cfg?.description || 'Preset Telangana ICCC traffic policy timings'}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Threshold Sliders */}
              <form onSubmit={handleSaveConfig} className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-slate-300">
                    2. Hybrid NPU/VLM Thresholds &amp; Fairness Guards
                  </h3>
                  {!permissions.can_edit_config && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 font-mono text-[10.5px] text-amber-200">
                      <Lock className="h-3.5 w-3.5" />
                      Threshold editing requires Super Admin or Traffic DCP role
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {/* VLM Threshold */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center justify-between text-xs">
                      <label htmlFor="vlm-threshold" className="font-semibold text-slate-200">
                        VLM Routing Threshold (vehicles)
                      </label>
                      <span className="font-mono font-bold text-cyan-300">{vlmThreshold}</span>
                    </div>
                    <input
                      id="vlm-threshold"
                      type="range"
                      min={2}
                      max={25}
                      value={vlmThreshold}
                      disabled={!permissions.can_edit_config}
                      onChange={(e) => setVlmThreshold(Number(e.target.value))}
                      className="mt-2 w-full accent-cyan-400 disabled:opacity-50"
                    />
                    <p className="mt-1 text-[11px] text-slate-400">
                      Above this crowded threshold (multi-arm congestion), Local LLM (MLX VLM) decides; clear/empty arms switch immediately via YOLO.
                    </p>
                  </div>

                  {/* Max Skips */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center justify-between text-xs">
                      <label htmlFor="max-skips" className="font-semibold text-slate-200">
                        Anti-Starvation Max Skips
                      </label>
                      <span className="font-mono font-bold text-amber-300">{maxSkips}</span>
                    </div>
                    <input
                      id="max-skips"
                      type="range"
                      min={1}
                      max={6}
                      value={maxSkips}
                      disabled={!permissions.can_edit_config}
                      onChange={(e) => setMaxSkips(Number(e.target.value))}
                      className="mt-2 w-full accent-amber-400 disabled:opacity-50"
                    />
                    <p className="mt-1 text-[11px] text-slate-400">
                      Forces green phase automatically if any arm is skipped this many cycles.
                    </p>
                  </div>

                  {/* Min Green */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center justify-between text-xs">
                      <label htmlFor="min-green" className="font-semibold text-slate-200">
                        Minimum Green Time (sec)
                      </label>
                      <span className="font-mono font-bold text-emerald-300">{minGreen}s</span>
                    </div>
                    <input
                      id="min-green"
                      type="range"
                      min={8}
                      max={30}
                      value={minGreen}
                      disabled={!permissions.can_edit_config}
                      onChange={(e) => setMinGreen(Number(e.target.value))}
                      className="mt-2 w-full accent-emerald-400 disabled:opacity-50"
                    />
                  </div>

                  {/* Max Green */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center justify-between text-xs">
                      <label htmlFor="max-green" className="font-semibold text-slate-200">
                        Maximum Green Time (sec)
                      </label>
                      <span className="font-mono font-bold text-emerald-300">{maxGreen}s</span>
                    </div>
                    <input
                      id="max-green"
                      type="range"
                      min={25}
                      max={90}
                      value={maxGreen}
                      disabled={!permissions.can_edit_config}
                      onChange={(e) => setMaxGreen(Number(e.target.value))}
                      className="mt-2 w-full accent-emerald-400 disabled:opacity-50"
                    />
                  </div>
                </div>

                {/* Hardware Interlock Immutable Constants */}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/25 bg-emerald-950/20 px-3.5 py-2.5 text-xs">
                  <div className="flex items-center gap-2 text-emerald-200">
                    <Shield className="h-4 w-4 text-emerald-400" />
                    <span>
                      <strong>Hardware Safety Interlock Constants (Immutable):</strong> Yellow{' '}
                      {currentConfig.yellow_sec}s • All-Red Clearance {currentConfig.all_red_sec}s
                    </span>
                  </div>
                  <button
                    type="submit"
                    disabled={!permissions.can_edit_config || saving}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-400/60 bg-cyan-500/20 px-4 py-1.5 font-mono text-xs font-bold text-cyan-100 transition hover:bg-cyan-500/30 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? 'Saving...' : 'Save Config to DB'}
                  </button>
                </div>
              </form>
            </div>
          )}

          {tab === 'override' && (
            <div className="space-y-4">
              {!permissions.can_force_override && (
                <div className="flex items-center gap-2 rounded-xl border border-amber-500/45 bg-amber-500/15 px-3.5 py-2.5 text-xs text-amber-200">
                  <Lock className="h-4 w-4 shrink-0 text-amber-400" />
                  <span>
                    Manual Force-Green Signal Override is locked for role{' '}
                    <strong>{activeRole}</strong>. Switch to <strong>Super Admin</strong> or{' '}
                    <strong>Traffic DCP</strong> to execute live phase overrides.
                  </span>
                </div>
              )}

              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4">
                <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-slate-200">
                  Select Target Arm for Immediate Safe Override
                </h3>
                <p className="mt-1 text-xs text-slate-400">
                  Enforces hardware safety interlock: active arm transitions through{' '}
                  {currentConfig.yellow_sec}s YELLOW + {currentConfig.all_red_sec}s ALL-RED before
                  granting green.
                </p>

                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {ARMS.map((arm) => (
                    <button
                      key={arm}
                      type="button"
                      disabled={!permissions.can_force_override}
                      onClick={() => setOverrideArm(arm)}
                      className={`rounded-xl border py-3 font-mono text-xs font-bold transition ${
                        overrideArm === arm
                          ? 'border-amber-400 bg-amber-500/20 text-amber-100'
                          : 'border-slate-800 bg-slate-900/70 text-slate-300 hover:border-slate-600'
                      } disabled:cursor-not-allowed disabled:opacity-50`}
                    >
                      {arm} ARM
                    </button>
                  ))}
                </div>

                <div className="mt-4">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-200">Override Green Duration</span>
                    <span className="font-mono font-bold text-amber-300">{overrideDuration}s</span>
                  </div>
                  <input
                    type="range"
                    min={15}
                    max={60}
                    value={overrideDuration}
                    disabled={!permissions.can_force_override}
                    onChange={(e) => setOverrideDuration(Number(e.target.value))}
                    className="mt-2 w-full accent-amber-400 disabled:opacity-50"
                  />
                </div>

                <div className="mt-4 flex justify-end">
                  <button
                    type="button"
                    disabled={!permissions.can_force_override || saving}
                    onClick={() => void handleForceGreen()}
                    className="inline-flex items-center gap-2 rounded-xl border border-amber-400/70 bg-amber-500/25 px-5 py-2.5 font-mono text-xs font-bold text-amber-100 transition hover:bg-amber-500/35 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Radio className="h-4 w-4" />
                    {saving ? 'Issuing Override...' : `FORCE GREEN: ${overrideArm} (${overrideDuration}s)`}
                  </button>
                </div>
              </div>
            </div>
          )}

          {tab === 'audit' && (
            <div className="space-y-4">
              {/* RBAC Permissions Matrix */}
              <div>
                <h3 className="mb-2 font-mono text-xs font-bold uppercase tracking-wider text-slate-300">
                  RBAC Authority Matrix (Active: {activeRole})
                </h3>
                <div className="overflow-x-auto rounded-xl border border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-950 font-mono text-[10px] uppercase text-slate-400">
                      <tr>
                        <th className="px-3 py-2">Role</th>
                        <th className="px-3 py-2">Edit Config</th>
                        <th className="px-3 py-2">Switch Profile</th>
                        <th className="px-3 py-2">Force Green</th>
                        <th className="px-3 py-2">Scenarios</th>
                        <th className="px-3 py-2">Audit Logs</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/80 bg-slate-950/50">
                      {(Object.keys(ROLE_META) as RbacRole[]).map((role) => {
                        const p = effectiveMatrix[role] ?? DEFAULT_ROLE_PERMISSIONS[role];
                        const isCur = role === activeRole;
                        return (
                          <tr
                            key={role}
                            className={isCur ? 'bg-cyan-500/10 text-white' : 'text-slate-300'}
                          >
                            <td className="px-3 py-2 font-semibold">
                              {role}{' '}
                              {isCur && (
                                <span className="ml-1 rounded bg-cyan-500/20 px-1.5 py-0.5 font-mono text-[9px] text-cyan-300">
                                  ACTIVE
                                </span>
                              )}
                            </td>
                            {[
                              p.can_edit_config,
                              p.can_switch_profile,
                              p.can_force_override,
                              p.can_trigger_scenario,
                              p.can_view_audit,
                            ].map((allowed, i) => (
                              <td key={i} className="px-3 py-2 font-mono text-[11px]">
                                {allowed ? (
                                  <span className="text-emerald-400">ALLOW</span>
                                ) : (
                                  <span className="text-rose-400">DENY</span>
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

              {/* SQLite Audit Logs */}
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-slate-300">
                    SQLite Governance Audit Trail (traffic_iccc.db)
                  </h3>
                  <button
                    type="button"
                    onClick={() => void loadAuditLogs()}
                    disabled={loadingLogs}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-[11px] text-slate-300 hover:border-slate-500 hover:text-white"
                  >
                    <RefreshCw className={`h-3 w-3 ${loadingLogs ? 'animate-spin' : ''}`} />
                    Refresh
                  </button>
                </div>

                <div className="max-h-60 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/75">
                  {auditLogs.length === 0 ? (
                    <div className="p-4 text-center font-mono text-xs text-slate-500">
                      {loadingLogs ? 'Loading SQLite audit records...' : 'No audit entries recorded yet.'}
                    </div>
                  ) : (
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 bg-slate-950 font-mono text-[10px] uppercase text-slate-400">
                        <tr>
                          <th className="px-3 py-2">Timestamp</th>
                          <th className="px-3 py-2">Role</th>
                          <th className="px-3 py-2">Action</th>
                          <th className="px-3 py-2">Details</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {auditLogs.map((log) => (
                          <tr key={log.id} className="hover:bg-slate-900/60">
                            <td className="whitespace-nowrap px-3 py-1.5 font-mono text-[10.5px] text-slate-400">
                              {log.timestamp}
                            </td>
                            <td className="whitespace-nowrap px-3 py-1.5 font-mono text-[10.5px] text-cyan-300">
                              {log.role}
                            </td>
                            <td className="whitespace-nowrap px-3 py-1.5 font-mono text-[10.5px] font-semibold text-amber-300">
                              {log.action}
                            </td>
                            <td className="px-3 py-1.5 text-[11px] text-slate-200">
                              {log.details}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
