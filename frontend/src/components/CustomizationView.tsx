import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Lock,
  Radio,
  Save,
  Shield,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  JunctionId,
  PROFILE_META,
  ProfileConfig,
  ProfileId,
  ProfilesResponse,
  RbacRole,
  RolePermissions,
  TelemetryPayload,
  apiFetch,
} from '../types';

interface CustomizationViewProps {
  telemetry: TelemetryPayload;
  activeRole: RbacRole;
  permissions: RolePermissions;
  onSelectProfile: (profileId: ProfileId) => Promise<void>;
}

export const CustomizationView: React.FC<CustomizationViewProps> = ({
  telemetry,
  activeRole,
  permissions,
  onSelectProfile,
}) => {
  const activeProfile = telemetry.profile.active_profile;
  const currentConfig = telemetry.profile.config;

  const [profiles, setProfiles] = useState<Record<string, ProfileConfig>>({});
  const [vlmThreshold, setVlmThreshold] = useState<number>(currentConfig.vlm_threshold);
  const [defaultGreen, setDefaultGreen] = useState<number>(currentConfig.default_green ?? 25);
  const [minGreen, setMinGreen] = useState<number>(currentConfig.min_green);
  const [maxGreen, setMaxGreen] = useState<number>(currentConfig.max_green);
  const [maxSkips, setMaxSkips] = useState<number>(currentConfig.max_skips);

  const [overrideJunction, setOverrideJunction] = useState<JunctionId>('J1');
  const [overrideArm, setOverrideArm] = useState<ArmId>('NORTH');
  const [overrideDuration, setOverrideDuration] = useState<number>(25);

  const [saving, setSaving] = useState(false);
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; text: string } | null>(
    null
  );

  useEffect(() => {
    setVlmThreshold(currentConfig.vlm_threshold);
    setDefaultGreen(currentConfig.default_green ?? 25);
    setMinGreen(currentConfig.min_green);
    setMaxGreen(currentConfig.max_green);
    setMaxSkips(currentConfig.max_skips);
  }, [
    activeProfile,
    currentConfig.vlm_threshold,
    currentConfig.default_green,
    currentConfig.min_green,
    currentConfig.max_green,
    currentConfig.max_skips,
  ]);

  const loadProfiles = useCallback(async () => {
    try {
      const res = await apiFetch<ProfilesResponse>('/api/profiles');
      setProfiles(res.profiles);
    } catch {
      // Fallback gracefully if backend restarts
    }
  }, []);

  useEffect(() => {
    void loadProfiles();
  }, [loadProfiles]);

  const handleProfileSwitch = async (pid: ProfileId) => {
    if (!permissions.can_switch_profile) return;
    setSaving(true);
    setBanner(null);
    try {
      await onSelectProfile(pid);
      const selected = profiles[pid];
      if (selected) {
        setVlmThreshold(selected.vlm_threshold);
        setDefaultGreen(selected.default_green ?? 25);
        setMinGreen(selected.min_green);
        setMaxGreen(selected.max_green);
        setMaxSkips(selected.max_skips);
      }
      setBanner({
        type: 'success',
        text: `Activated policy profile "${pid}" under role "${activeRole}".`,
      });
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to switch policy profile',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!permissions.can_edit_config) return;
    if (minGreen >= maxGreen) {
      setBanner({
        type: 'error',
        text: 'Minimum green duration must be strictly less than maximum green duration.',
      });
      return;
    }

    setSaving(true);
    setBanner(null);
    try {
      await apiFetch('/api/config', {
        method: 'PUT',
        body: JSON.stringify({
          profile_id: activeProfile,
          vlm_threshold: Number(vlmThreshold),
          default_green: Number(defaultGreen),
          min_green: Number(minGreen),
          max_green: Number(maxGreen),
          max_skips: Number(maxSkips),
          role: activeRole,
        }),
      });
      setBanner({
        type: 'success',
        text: `Saved ${activeProfile} parameters (${defaultGreen}s default green) to SQLite under "${activeRole}".`,
      });
      void loadProfiles();
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to save configuration',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleForceGreen = async () => {
    if (!permissions.can_force_override) return;
    setSaving(true);
    setBanner(null);
    try {
      await apiFetch('/api/override/force_green', {
        method: 'POST',
        body: JSON.stringify({
          junction_id: overrideJunction,
          arm: overrideArm,
          duration_sec: Number(overrideDuration),
          role: activeRole,
        }),
      });
      setBanner({
        type: 'success',
        text: `Issued safe Force-Green override on ${overrideJunction} → ${overrideArm} (${overrideDuration}s).`,
      });
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Force-Green override rejected',
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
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

      {/* Top Row: Operational Policy Profiles + Threshold Sliders */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* 4 Operational Policy Profiles */}
        <div className="xl:col-span-5 enterprise-card p-4 sm:p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              1. Corridor Policy Profiles
            </h3>
            {!permissions.can_switch_profile && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-700">
                <Lock className="h-3 w-3" /> Read-Only ({activeRole})
              </span>
            )}
          </div>

          <div className="space-y-2.5">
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
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selected
                      ? 'border-blue-300 bg-blue-50/80 text-slate-900 shadow-xs'
                      : 'border-slate-200 bg-slate-50/60 text-slate-800 hover:border-slate-300 hover:bg-white'
                  } ${!permissions.can_switch_profile ? 'cursor-not-allowed opacity-60' : ''}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold">{meta.label}</span>
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-semibold ${
                        selected
                          ? 'border-blue-200 bg-white text-blue-700'
                          : 'border-slate-200 bg-white text-slate-500'
                      }`}
                    >
                      {pid}
                    </span>
                  </div>
                  <p className="mt-1 text-xs leading-snug text-slate-500">
                    {cfg?.description || 'Preset Telangana ICCC traffic policy timings'}
                  </p>
                </button>
              );
            })}
          </div>
        </div>

        {/* Hybrid NPU/VLM Threshold Tuning */}
        <form
          onSubmit={handleSaveConfig}
          className="xl:col-span-7 flex flex-col justify-between enterprise-card p-4 sm:p-5"
        >
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-900">
                2. Green Timers, Thresholds &amp; Fairness Guards
              </h3>
              {!permissions.can_edit_config && (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-700">
                  <Lock className="h-3 w-3" />
                  Requires Super Admin or Traffic DCP
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="custom-default-green" className="font-semibold text-slate-800">
                    Standard Default Green Duration (sec)
                  </label>
                  <span className="font-mono font-bold text-blue-700">{defaultGreen}s</span>
                </div>
                <input
                  id="custom-default-green"
                  type="range"
                  min={15}
                  max={45}
                  value={defaultGreen}
                  disabled={!permissions.can_edit_config}
                  onChange={(e) => setDefaultGreen(Number(e.target.value))}
                  className="mt-2 w-full accent-blue-600 disabled:opacity-50"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  Initial phase timer (25s standard) subject to 5s YOLO empty-arm cutoffs and T-10s lookahead scheduling.
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="custom-vlm-threshold" className="font-semibold text-slate-800">
                    VLM Routing Threshold (veh)
                  </label>
                  <span className="font-mono font-bold text-slate-900">{vlmThreshold}</span>
                </div>
                <input
                  id="custom-vlm-threshold"
                  type="range"
                  min={2}
                  max={25}
                  value={vlmThreshold}
                  disabled={!permissions.can_edit_config}
                  onChange={(e) => setVlmThreshold(Number(e.target.value))}
                  className="mt-2 w-full accent-blue-600 disabled:opacity-50"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  Equal ties or below-threshold scenes route through per-signal Local VLM endpoints.
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="custom-max-skips" className="font-semibold text-slate-800">
                    Anti-Starvation Max Skips
                  </label>
                  <span className="font-mono font-bold text-amber-700">{maxSkips}</span>
                </div>
                <input
                  id="custom-max-skips"
                  type="range"
                  min={1}
                  max={6}
                  value={maxSkips}
                  disabled={!permissions.can_edit_config}
                  onChange={(e) => setMaxSkips(Number(e.target.value))}
                  className="mt-2 w-full accent-amber-600 disabled:opacity-50"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  Forces green phase automatically if any arm is skipped this many cycles.
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="custom-min-green" className="font-semibold text-slate-800">
                    Minimum Green Time (sec)
                  </label>
                  <span className="font-mono font-bold text-emerald-700">{minGreen}s</span>
                </div>
                <input
                  id="custom-min-green"
                  type="range"
                  min={8}
                  max={30}
                  value={minGreen}
                  disabled={!permissions.can_edit_config}
                  onChange={(e) => setMinGreen(Number(e.target.value))}
                  className="mt-2 w-full accent-emerald-600 disabled:opacity-50"
                />
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="custom-max-green" className="font-semibold text-slate-800">
                    Maximum Green Time (sec)
                  </label>
                  <span className="font-mono font-bold text-emerald-700">{maxGreen}s</span>
                </div>
                <input
                  id="custom-max-green"
                  type="range"
                  min={25}
                  max={90}
                  value={maxGreen}
                  disabled={!permissions.can_edit_config}
                  onChange={(e) => setMaxGreen(Number(e.target.value))}
                  className="mt-2 w-full accent-emerald-600 disabled:opacity-50"
                />
              </div>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-2.5 text-xs">
            <div className="flex items-center gap-2 text-slate-800">
              <Shield className="h-4 w-4 text-emerald-600 shrink-0" />
              <span>
                <strong>Safety Interlock (Immutable):</strong> Yellow {currentConfig.yellow_sec}s •
                All-Red {currentConfig.all_red_sec}s
              </span>
            </div>
            <button
              type="submit"
              disabled={!permissions.can_edit_config || saving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? 'Saving...' : 'Save Config to DB'}
            </button>
          </div>
        </form>
      </div>

      {/* Bottom Row: Manual Force-Green Override (J1 / J2) */}
      <div className="enterprise-card p-4 sm:p-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              3. Manual Force-Green Override
            </h3>
            <p className="text-xs text-slate-500">
              Select target junction and arm. Enforces {currentConfig.yellow_sec}s YELLOW +{' '}
              {currentConfig.all_red_sec}s ALL-RED safety clearance before switching.
            </p>
          </div>
          {!permissions.can_force_override && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700">
              <Lock className="h-3.5 w-3.5" /> Locked ({activeRole})
            </span>
          )}
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-1">
            {(['J1', 'J2'] as JunctionId[]).map((jid) => (
              <button
                key={jid}
                type="button"
                disabled={!permissions.can_force_override}
                onClick={() => setOverrideJunction(jid)}
                className={`rounded-xl border px-3 py-2.5 text-left transition ${
                  overrideJunction === jid
                    ? 'border-blue-300 bg-blue-50 text-blue-900 shadow-xs'
                    : 'border-slate-200 bg-slate-50/70 text-slate-700 hover:border-slate-300 hover:bg-white'
                } disabled:cursor-not-allowed disabled:opacity-50`}
              >
                <div className="font-mono text-[11px] font-bold text-blue-600">{jid}</div>
                <div className="truncate text-xs font-semibold">
                  {telemetry.junctions[jid].name}
                </div>
              </button>
            ))}
          </div>

          <div className="lg:col-span-5 flex flex-col justify-between gap-3">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {ARMS.map((arm) => (
                <button
                  key={arm}
                  type="button"
                  disabled={!permissions.can_force_override}
                  onClick={() => setOverrideArm(arm)}
                  className={`rounded-xl border py-2.5 font-mono text-xs font-bold transition ${
                    overrideArm === arm
                      ? 'border-amber-300 bg-amber-50 text-amber-900'
                      : 'border-slate-200 bg-slate-50/70 text-slate-700 hover:border-slate-300 hover:bg-white'
                  } disabled:cursor-not-allowed disabled:opacity-50`}
                >
                  {arm}
                </button>
              ))}
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-800">Override Green Duration</span>
                <span className="font-mono font-bold text-amber-700">{overrideDuration}s</span>
              </div>
              <input
                type="range"
                min={15}
                max={60}
                value={overrideDuration}
                disabled={!permissions.can_force_override}
                onChange={(e) => setOverrideDuration(Number(e.target.value))}
                className="mt-1.5 w-full accent-amber-600 disabled:opacity-50"
              />
            </div>
          </div>

          <div className="lg:col-span-3 flex items-end">
            <button
              type="button"
              disabled={!permissions.can_force_override || saving}
              onClick={() => void handleForceGreen()}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-amber-600 px-4 py-3 font-mono text-xs font-bold text-white transition hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Radio className="h-4 w-4" />
              {saving
                ? 'Issuing...'
                : `FORCE ${overrideJunction} • ${overrideArm} (${overrideDuration}s)`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
