import React, { useEffect, useState } from 'react';
import {
  AlertOctagon,
  AlertTriangle,
  Bell,
  CheckCircle2,
  Lock,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { AlertItem, TierId, TierStatus } from '../types';

interface FailoverBannerProps {
  activeTier: TierId;
  tierLabel: string;
  tierStatus: TierStatus;
  alerts: AlertItem[];
  vlmStallSimulated: boolean;
  cameraDropSimulated: boolean;
  vipActive?: boolean;
  intersectionBlocked?: boolean;
  canRecover: boolean;
  onRestoreNormal: () => void;
  recovering: boolean;
}

const TIER_STYLES: Record<
  TierId,
  {
    container: string;
    badge: string;
    dot: string;
    title: string;
    subtitle: string;
  }
> = {
  TIER_1: {
    container: 'bg-white/95 border-slate-200/90',
    badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    dot: 'bg-emerald-500',
    title: 'AI OPTIMAL — M4 NPU + MLX VLM',
    subtitle: '5s YOLO active-arm polling & 700ms VLM watchdog nominal',
  },
  TIER_2: {
    container: 'bg-amber-50/90 border-amber-200',
    badge: 'bg-amber-100 text-amber-800 border-amber-300',
    dot: 'bg-amber-500',
    title: 'PYTHON DENSITY FALLBACK',
    subtitle: 'VLM timeout (>700ms) — deterministic NPU PCU fallback active',
  },
  TIER_3: {
    container: 'bg-rose-50/95 border-rose-200',
    badge: 'bg-rose-100 text-rose-800 border-rose-300',
    dot: 'bg-rose-600',
    title: 'LOCAL ATC TIMER FALLBACK',
    subtitle: 'Camera feed drop (>3s) — 30s round-robin safety controller active',
  },
};

export const FailoverBanner: React.FC<FailoverBannerProps> = ({
  activeTier,
  tierLabel,
  tierStatus,
  alerts,
  vlmStallSimulated,
  cameraDropSimulated,
  vipActive = false,
  intersectionBlocked = false,
  canRecover,
  onRestoreNormal,
  recovering,
}) => {
  const [tickerIndex, setTickerIndex] = useState(0);
  const [showAllAlerts, setShowAllAlerts] = useState(false);

  useEffect(() => {
    setTickerIndex(0);
  }, [alerts.length, alerts[0]?.id]);

  useEffect(() => {
    if (alerts.length <= 1) return;
    const timer = window.setInterval(() => {
      setTickerIndex((prev) => (prev + 1) % Math.min(alerts.length, 6));
    }, 4500);
    return () => window.clearInterval(timer);
  }, [alerts.length]);

  const style = TIER_STYLES[activeTier] ?? TIER_STYLES.TIER_1;
  const displayLabel = tierLabel || style.title;
  const currentAlert = alerts[tickerIndex] ?? alerts[0] ?? null;

  const TierIcon =
    activeTier === 'TIER_1'
      ? ShieldCheck
      : activeTier === 'TIER_2'
        ? AlertTriangle
        : ShieldAlert;

  return (
    <div
      className={`relative shrink-0 rounded-xl border px-3.5 py-2 shadow-[0_1px_3px_rgba(15,23,42,0.04)] transition-all duration-300 ${style.container}`}
    >
      <div className="flex flex-col gap-2 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex items-center gap-2.5 min-w-0">
          <span
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${style.badge}`}
          >
            <TierIcon className="h-3.5 w-3.5" />
            <span>{activeTier.replace('_', ' ')}</span>
          </span>

          <div className="min-w-0 flex items-center flex-wrap gap-x-2 gap-y-1">
            <span className="truncate text-xs font-semibold text-slate-900">
              {displayLabel}
            </span>
            <span className="hidden md:inline truncate text-xs text-slate-500">
              — {style.subtitle} ({tierStatus})
            </span>
            {vipActive && (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-900 animate-pulse">
                <Lock className="h-3 w-3" />
                VIP CONVOY — ALL ARMS HELD RED
              </span>
            )}
            {intersectionBlocked && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800 animate-pulse">
                <AlertOctagon className="h-3 w-3" />
                INTERSECTION JAM — CLEARING MIDDLE (ALL RED)
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 xl:justify-end">
          <div className="relative min-w-0 flex-1 sm:flex-initial">
            <button
              type="button"
              onClick={() => setShowAllAlerts((v) => !v)}
              className="flex w-full sm:max-w-[380px] items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/90 px-2.5 py-1 text-left transition hover:border-slate-300 hover:bg-slate-100"
              title="Inspect system & failover events"
            >
              <Bell
                className={`h-3.5 w-3.5 shrink-0 ${
                  currentAlert?.severity === 'critical'
                    ? 'text-rose-600'
                    : currentAlert?.severity === 'warning'
                      ? 'text-amber-600'
                      : 'text-slate-500'
                }`}
              />
              <div className="min-w-0 flex-1 overflow-hidden">
                {currentAlert ? (
                  <div className="flex min-w-0 items-center gap-1.5 text-xs">
                    <span className="shrink-0 font-mono text-[11px] text-slate-400">
                      {currentAlert.ts.includes('T')
                        ? currentAlert.ts.slice(11, 19)
                        : currentAlert.ts.slice(0, 8)}
                    </span>
                    <span className="min-w-0 flex-1 truncate font-medium text-slate-700">
                      {currentAlert.message}
                    </span>
                  </div>
                ) : (
                  <span className="block truncate text-xs text-slate-500">
                    All telemetry streams nominal
                  </span>
                )}
              </div>
              {alerts.length > 0 && (
                <span className="shrink-0 rounded-full bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700">
                  {alerts.length}
                </span>
              )}
            </button>

            {showAllAlerts && alerts.length > 0 && (
              <div className="absolute right-0 top-full z-40 mt-2 w-80 sm:w-96 rounded-xl border border-slate-200 bg-white p-3.5 shadow-xl">
                <div className="mb-2 flex items-center justify-between border-b border-slate-100 pb-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Recent Failover &amp; Alert Events
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowAllAlerts(false)}
                    className="text-xs font-medium text-slate-500 hover:text-slate-900"
                  >
                    Close
                  </button>
                </div>
                <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                  {alerts.slice(0, 10).map((alert) => (
                    <div
                      key={alert.id}
                      className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-2 text-xs"
                    >
                      <div className="flex items-center justify-between font-mono text-[11px]">
                        <span
                          className={
                            alert.severity === 'critical'
                              ? 'text-rose-600 font-semibold'
                              : alert.severity === 'warning'
                                ? 'text-amber-600 font-semibold'
                                : 'text-emerald-600 font-semibold'
                          }
                        >
                          {alert.tier} • {alert.severity.toUpperCase()}
                        </span>
                        <span className="text-slate-400">{alert.ts}</span>
                      </div>
                      <p className="mt-0.5 text-slate-700 leading-snug">{alert.message}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {activeTier === 'TIER_1' ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Auto-Heal Armed
            </span>
          ) : (
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-slate-600">
                {cameraDropSimulated
                  ? 'Feed recovery pending'
                  : vlmStallSimulated
                    ? 'VLM stall active'
                    : 'Probing'}
              </span>
              {canRecover && (
                <button
                  type="button"
                  onClick={onRestoreNormal}
                  disabled={recovering}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
                >
                  <RotateCcw className={`h-3.5 w-3.5 ${recovering ? 'animate-spin' : ''}`} />
                  Restore Tier 1
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
