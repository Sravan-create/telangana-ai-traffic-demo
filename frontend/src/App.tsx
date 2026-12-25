import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  MapPin,
  Menu,
  Radio,
  ShieldCheck,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { ConnectorsView } from './components/ConnectorsView';
import { CustomizationView } from './components/CustomizationView';
import { FailoverBanner } from './components/FailoverBanner';
import { LlmsBrainView } from './components/LlmsBrainView';
import { OverviewView } from './components/OverviewView';
import { SidebarNav } from './components/SidebarNav';
import { YoloShowcaseView } from './components/YoloShowcaseView';
import {
  DEFAULT_ROLE_PERMISSIONS,
  INITIAL_TELEMETRY,
  NAV_BREADCRUMBS,
  NavViewId,
  ProfileId,
  RbacRole,
  RolePermissions,
  ScenarioId,
  TelemetryPayload,
  apiFetch,
  getWsUrlCandidates,
  normalizeTelemetry,
} from './types';

function formatIstClock(date: Date): string {
  return date.toLocaleTimeString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function isLaptopCompactWidth(): boolean {
  if (typeof window === 'undefined') return false;
  return window.innerWidth >= 1024 && window.innerWidth < 1280;
}

export function App() {
  const [telemetry, setTelemetry] = useState<TelemetryPayload>(INITIAL_TELEMETRY);
  const [wsConnected, setWsConnected] = useState(false);
  const [activeView, setActiveView] = useState<NavViewId>('overview');
  const [activeRole, setActiveRole] = useState<RbacRole>('Super Admin');
  const [roleMatrix, setRoleMatrix] =
    useState<Record<RbacRole, RolePermissions>>(DEFAULT_ROLE_PERMISSIONS);

  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => isLaptopCompactWidth());
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);

  const [pendingScenario, setPendingScenario] = useState<ScenarioId | null>(null);
  const [toast, setToast] = useState<{ type: 'error' | 'info'; message: string } | null>(null);

  const [clockText, setClockText] = useState(() => formatIstClock(new Date()));
  const wsCandidateIdxRef = useRef(0);
  const prevWidthRef = useRef<number>(typeof window !== 'undefined' ? window.innerWidth : 1440);

  // Auto-adjust sidebar collapse cleanly when crossing desktop/medium-laptop breakpoints
  useEffect(() => {
    const onResize = () => {
      const w = window.innerWidth;
      const prev = prevWidthRef.current;
      prevWidthRef.current = w;

      if (w >= 1024) {
        setMobileMenuOpen(false);
      }
      if (w >= 1024 && w < 1280 && (prev >= 1280 || prev < 1024)) {
        setSidebarCollapsed(true);
      } else if (w >= 1280 && prev < 1280) {
        setSidebarCollapsed(false);
      }
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Live IST Clock
  useEffect(() => {
    const timer = window.setInterval(() => {
      setClockText(formatIstClock(new Date()));
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  // Auto-dismiss transient toast
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 4000);
    return () => window.clearTimeout(t);
  }, [toast]);

  // Initial state & RBAC matrix hydration
  useEffect(() => {
    let cancelled = false;
    const hydrate = async () => {
      try {
        const stateData = await apiFetch<Partial<TelemetryPayload>>('/api/state');
        if (!cancelled && stateData) {
          setTelemetry(normalizeTelemetry(stateData));
        }
      } catch {
        // Backend may still be starting; WS will hydrate when up
      }

      try {
        const rbacData = await apiFetch<
          { roles?: Record<string, RolePermissions> } | Record<string, RolePermissions>
        >('/api/rbac/roles');
        if (!cancelled && rbacData) {
          const rolesObj =
            'roles' in rbacData && rbacData.roles
              ? rbacData.roles
              : (rbacData as Record<string, RolePermissions>);
          setRoleMatrix((prev) => ({
            ...prev,
            ...(rolesObj as Partial<Record<RbacRole, RolePermissions>>),
          }));
        }
      } catch {
        // Keep built-in DEFAULT_ROLE_PERMISSIONS
      }
    };
    void hydrate();
    return () => {
      cancelled = true;
    };
  }, []);

  // WebSocket 10 FPS Telemetry Stream with automatic fallback & reconnect
  useEffect(() => {
    let closedByEffect = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    const candidates = getWsUrlCandidates();

    const connect = () => {
      if (closedByEffect) return;
      const url = candidates[wsCandidateIdxRef.current % candidates.length];
      let opened = false;

      try {
        ws = new WebSocket(url);
      } catch {
        wsCandidateIdxRef.current += 1;
        reconnectTimer = window.setTimeout(connect, 1000);
        return;
      }

      ws.onopen = () => {
        opened = true;
        if (!closedByEffect) {
          setWsConnected(true);
        }
      };

      ws.onmessage = (event) => {
        if (closedByEffect) return;
        try {
          const parsed = JSON.parse(event.data as string) as Partial<TelemetryPayload>;
          setTelemetry(normalizeTelemetry(parsed));
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onerror = () => {
        if (!opened) {
          wsCandidateIdxRef.current += 1;
        }
      };

      ws.onclose = () => {
        if (closedByEffect) return;
        setWsConnected(false);
        if (!opened) {
          wsCandidateIdxRef.current += 1;
        }
        reconnectTimer = window.setTimeout(connect, 1200);
      };
    };

    connect();

    return () => {
      closedByEffect = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    };
  }, []);

  const permissions = useMemo<RolePermissions>(
    () => roleMatrix[activeRole] ?? DEFAULT_ROLE_PERMISSIONS[activeRole],
    [roleMatrix, activeRole]
  );

  const handleTriggerScenario = useCallback(
    async (scenarioId: ScenarioId) => {
      if (!permissions.can_trigger_scenario) {
        setToast({
          type: 'error',
          message: `Role "${activeRole}" does not have permission to trigger scenarios.`,
        });
        return;
      }
      setPendingScenario(scenarioId);
      try {
        await apiFetch(`/api/scenario/${scenarioId}`, {
          method: 'POST',
          body: JSON.stringify({ role: activeRole }),
        });
      } catch (err) {
        setToast({
          type: 'error',
          message: err instanceof Error ? err.message : `Failed to trigger ${scenarioId}`,
        });
      } finally {
        setPendingScenario(null);
      }
    },
    [activeRole, permissions.can_trigger_scenario]
  );

  const handleSelectProfile = useCallback(
    async (profileId: ProfileId) => {
      if (!permissions.can_switch_profile) {
        setToast({
          type: 'error',
          message: `Role "${activeRole}" cannot switch traffic profiles.`,
        });
        return;
      }
      try {
        await apiFetch('/api/profiles/select', {
          method: 'POST',
          body: JSON.stringify({ profile_id: profileId, role: activeRole }),
        });
      } catch (err) {
        setToast({
          type: 'error',
          message: err instanceof Error ? err.message : 'Failed to switch profile',
        });
      }
    },
    [activeRole, permissions.can_switch_profile]
  );

  const breadcrumb = NAV_BREADCRUMBS[activeView];

  const tierPillStyle =
    telemetry.active_tier === 'TIER_1'
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : telemetry.active_tier === 'TIER_2'
        ? 'border-amber-200 bg-amber-50 text-amber-700'
        : 'border-rose-200 bg-rose-50 text-rose-700';

  return (
    <div className="min-h-screen w-full overflow-x-hidden lg:h-screen lg:w-screen lg:overflow-hidden flex flex-col lg:flex-row enterprise-canvas-bg text-slate-900">
      {/* Grouped Left Sidebar (GMR Structure: Monitoring / Configuration / Administration) */}
      <SidebarNav
        activeView={activeView}
        onSelectView={setActiveView}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        connector={telemetry.connector}
        activeTier={telemetry.active_tier}
        activeRole={activeRole}
        onSelectRole={setActiveRole}
      />

      {/* Right Full-Screen Command Column */}
      <div className="flex flex-1 min-w-0 flex-col lg:h-screen lg:overflow-hidden">
        {/* Enterprise Breadcrumb Header Bar (h-14 on desktop) */}
        <header className="sticky top-0 z-30 shrink-0 border-b border-slate-200/80 bg-white/85 backdrop-blur-md px-3.5 sm:px-5 lg:h-14 flex flex-wrap lg:flex-nowrap items-center justify-between gap-2 py-2 lg:py-0">
          {/* Left: Mobile Drawer Button + Breadcrumb & Concise Subtitle */}
          <div className="flex w-full min-w-0 items-center gap-3 lg:w-auto lg:flex-1">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              data-testid="mobile-menu-button"
              aria-label="Open navigation menu"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-900">
                <span className="text-slate-400 font-medium">{breadcrumb.group}</span>
                <span className="text-slate-300">/</span>
                <span className="truncate font-bold text-slate-900">{breadcrumb.title}</span>
              </div>
              <p className="hidden sm:block truncate text-[11px] text-slate-500">
                {breadcrumb.subtitle}
              </p>
            </div>
          </div>

          {/* Right: Junction, LIVE 10 FPS, Tier Pill & IST Clock */}
          <div className="flex max-w-full shrink-0 flex-wrap items-center gap-2">
            <div className="hidden md:inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700">
              <MapPin className="h-3.5 w-3.5 text-blue-600" />
              <span className="max-w-[200px] truncate">
                {telemetry.connector.connected
                  ? 'J1 ↔ J2 Linked'
                  : telemetry.junction_name.split('(')[0].trim()}
              </span>
            </div>

            <div
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-xs font-semibold ${
                wsConnected
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : 'border-amber-200 bg-amber-50 text-amber-700'
              }`}
            >
              {wsConnected ? (
                <>
                  <Wifi className="h-3.5 w-3.5" />
                  <span>LIVE {Math.round(telemetry.fps || 10)} FPS</span>
                </>
              ) : (
                <>
                  <WifiOff className="h-3.5 w-3.5 animate-pulse" />
                  <span>SYNCING API</span>
                </>
              )}
            </div>

            <div
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-mono text-xs font-semibold ${tierPillStyle}`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>{telemetry.active_tier.replace('_', ' ')}</span>
            </div>

            <div className="hidden xl:flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-xs font-medium text-slate-700">
              <Radio className="h-3.5 w-3.5 text-emerald-600" />
              <span>{clockText} IST</span>
            </div>
          </div>
        </header>

        {/* Main Workspace Canvas */}
        <main className="flex flex-1 min-h-0 flex-col gap-3 p-3.5 overflow-y-auto xl:overflow-hidden">
          {toast && (
            <div
              className={`shrink-0 rounded-xl border px-3.5 py-2 text-xs font-semibold ${
                toast.type === 'error'
                  ? 'border-rose-200 bg-rose-50 text-rose-700'
                  : 'border-emerald-200 bg-emerald-50 text-emerald-700'
              }`}
            >
              {toast.message}
            </div>
          )}

          {/* Slim Status Strip / Degraded Failover Banner */}
          {(telemetry.active_tier !== 'TIER_1' ||
            telemetry.alerts.length > 0 ||
            telemetry.signal_state.vip_active ||
            telemetry.signal_state.intersection_blocked) && (
            <FailoverBanner
              activeTier={telemetry.active_tier}
              tierLabel={telemetry.tier_label}
              tierStatus={telemetry.tier_status}
              alerts={telemetry.alerts}
              vlmStallSimulated={telemetry.scenario.vlm_stall_simulated}
              cameraDropSimulated={telemetry.scenario.camera_drop_simulated}
              vipActive={Boolean(telemetry.signal_state.vip_active)}
              intersectionBlocked={Boolean(telemetry.signal_state.intersection_blocked)}
              canRecover={permissions.can_trigger_scenario}
              onRestoreNormal={() => void handleTriggerScenario('NORMAL_BALANCED')}
              recovering={pendingScenario === 'NORMAL_BALANCED'}
            />
          )}

          {/* Active View */}
          <div
            className={`min-w-0 flex-1 min-h-0 ${
              activeView === 'overview'
                ? 'xl:overflow-hidden overflow-y-auto'
                : 'overflow-y-auto pr-0.5'
            }`}
          >
            {activeView === 'overview' && (
              <OverviewView
                telemetry={telemetry}
                activeRole={activeRole}
                permissions={permissions}
                pendingScenario={pendingScenario}
                onTriggerScenario={(id) => void handleTriggerScenario(id)}
                onNavigate={setActiveView}
              />
            )}

            {activeView === 'decisions' && (
              <LlmsBrainView
                telemetry={telemetry}
                permissions={permissions}
                pendingScenario={pendingScenario}
                onTriggerScenario={(id) => void handleTriggerScenario(id)}
              />
            )}

            {activeView === 'connectors' && (
              <ConnectorsView
                telemetry={telemetry}
                activeRole={activeRole}
                permissions={permissions}
                pendingScenario={pendingScenario}
                onTriggerScenario={(id) => void handleTriggerScenario(id)}
              />
            )}

            {activeView === 'yolo_demo' && <YoloShowcaseView />}

            {activeView === 'policy' && (
              <CustomizationView
                telemetry={telemetry}
                activeRole={activeRole}
                permissions={permissions}
                onSelectProfile={handleSelectProfile}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
