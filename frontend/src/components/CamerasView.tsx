import React, { useState } from 'react';
import {
  AlertOctagon,
  Camera,
  CameraOff,
  Cpu,
  Lock,
  Maximize2,
  RotateCcw,
  Video,
  X,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  JunctionId,
  JunctionSnapshot,
  RolePermissions,
  ScenarioId,
  TelemetryPayload,
} from '../types';

interface CamerasViewProps {
  telemetry: TelemetryPayload;
  permissions: RolePermissions;
  pendingScenario: ScenarioId | null;
  onTriggerScenario: (scenarioId: ScenarioId) => void;
}

type CameraScope = 'J1' | 'J2' | 'ALL';

export const CamerasView: React.FC<CamerasViewProps> = ({
  telemetry,
  permissions,
  pendingScenario,
  onTriggerScenario,
}) => {
  const [scope, setScope] = useState<CameraScope>(
    telemetry.connector.connected ? 'ALL' : 'J1'
  );
  const [zoomFeed, setZoomFeed] = useState<{
    junctionId: JunctionId;
    junctionName: string;
    arm: ArmId;
  } | null>(null);

  const isCameraDropActive = telemetry.scenario.camera_drop_simulated;

  const junctionsToRender: JunctionId[] =
    scope === 'ALL' ? ['J1', 'J2'] : scope === 'J1' ? ['J1'] : ['J2'];

  const renderJunctionGrid = (jid: JunctionId) => {
    const node: JunctionSnapshot = telemetry.junctions[jid];
    const isAllRed = node.signal_state.phase === 'ALL_RED';
    const maxArmPcu = Math.max(8, ...ARMS.map((a) => node.signal_state.arms[a]?.pcu ?? 0));

    return (
      <div key={jid} className="enterprise-card p-4">
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md bg-blue-50 border border-blue-200 px-2 py-0.5 font-mono text-xs font-semibold text-blue-700">
              {jid}
            </span>
            <h3 className="text-sm font-semibold text-slate-900">{node.name}</h3>
            <span className="hidden sm:inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
              <Lock className="h-3 w-3" />
              DPDP Privacy Masked
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-slate-500">
            <span>
              Total PCU: <strong className="text-slate-900">{node.total_pcu.toFixed(1)}</strong>
            </span>
            <span className="text-slate-300">|</span>
            <span>
              Active: <strong className="text-emerald-700">{node.signal_state.active_arm}</strong> (
              {node.signal_state.phase})
            </span>
          </div>
        </div>

        <div
          className={`grid gap-3.5 ${
            scope === 'ALL'
              ? 'grid-cols-1 sm:grid-cols-2 xl:grid-cols-4'
              : 'grid-cols-1 md:grid-cols-2'
          }`}
        >
          {ARMS.map((arm) => {
            const armData = node.signal_state.arms[arm];
            const feedUrl = node.camera_feeds[arm];
            const cameraDropped =
              !armData.camera_ok || (jid === 'J1' && isCameraDropActive && !feedUrl);
            const effectiveColor = isAllRed ? 'RED' : armData.color;
            const pcuPct = Math.min(100, Math.round((armData.pcu / maxArmPcu) * 100));

            return (
              <div
                key={`${jid}-${arm}`}
                className={`group overflow-hidden rounded-xl border bg-white transition ${
                  armData.emergency
                    ? 'border-rose-300 ring-1 ring-rose-200'
                    : cameraDropped
                      ? 'border-rose-300'
                      : effectiveColor === 'GREEN'
                        ? 'border-emerald-300'
                        : 'border-slate-200 hover:border-slate-300'
                }`}
              >
                <div className="relative aspect-[16/10] w-full overflow-hidden bg-slate-900">
                  {feedUrl && !cameraDropped ? (
                    <img
                      src={feedUrl}
                      alt={`${jid} ${arm} DPDP privacy-masked feed`}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 bg-slate-800 p-3 text-center">
                      {cameraDropped ? (
                        <>
                          <CameraOff className="h-8 w-8 text-rose-400 animate-pulse" />
                          <span className="font-mono text-xs font-bold tracking-wider text-rose-200">
                            NO SIGNAL • CAMERA DROPPED
                          </span>
                          <span className="text-[11px] text-rose-200/80">
                            Watchdog Failover Armed (&gt;3s Local ATC)
                          </span>
                        </>
                      ) : (
                        <>
                          <Camera className="h-7 w-7 text-slate-400 animate-pulse" />
                          <span className="font-mono text-xs text-slate-300">
                            STREAMING NPU FEED...
                          </span>
                        </>
                      )}
                    </div>
                  )}

                  <div className="absolute inset-x-2 top-2 flex items-center justify-between gap-1.5">
                    <div className="flex min-w-0 items-center gap-1.5 rounded-lg bg-white/95 px-2 py-1 shadow-sm border border-slate-200/80">
                      <span
                        className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                          effectiveColor === 'GREEN'
                            ? 'bg-emerald-500'
                            : effectiveColor === 'YELLOW'
                              ? 'bg-amber-500'
                              : 'bg-rose-500'
                        }`}
                      />
                      <span className="truncate font-mono text-[11px] font-bold text-slate-900">
                        {jid} • {arm}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] font-semibold text-slate-500">
                        {Math.max(0, Math.ceil(armData.countdown_sec))}s
                      </span>
                    </div>

                    <div className="flex shrink-0 items-center gap-1">
                      {!cameraDropped && (
                        <span
                          title="DPDP Privacy Masked"
                          className="rounded-md bg-emerald-50/95 border border-emerald-200 px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-emerald-700"
                        >
                          {scope === 'ALL' ? 'DPDP' : 'Privacy Masked'}
                        </span>
                      )}
                      {feedUrl && !cameraDropped && (
                        <button
                          type="button"
                          onClick={() =>
                            setZoomFeed({ junctionId: jid, junctionName: node.name, arm })
                          }
                          className="rounded-md bg-white/95 border border-slate-200 p-1.5 text-slate-700 transition hover:bg-white hover:text-slate-900"
                          title={`Zoom ${jid} ${arm} camera`}
                        >
                          <Maximize2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="space-y-2 border-t border-slate-200/80 bg-slate-50/70 p-3">
                  <div className="flex items-center justify-between font-mono text-xs">
                    <div className="flex items-center gap-2">
                      <span className="text-slate-500">PCU:</span>
                      <strong className="text-slate-900">{armData.pcu.toFixed(1)}</strong>
                      <span className="text-slate-300">|</span>
                      <span className="text-slate-700">
                        Veh: <strong>{armData.queued_vehicles}</strong>
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] font-semibold text-amber-700">
                        Skips: {armData.skips}
                      </span>
                      {armData.emergency && (
                        <AlertOctagon className="h-3.5 w-3.5 text-rose-600 animate-pulse" />
                      )}
                    </div>
                  </div>

                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        armData.emergency
                          ? 'bg-rose-500'
                          : effectiveColor === 'GREEN'
                            ? 'bg-emerald-500'
                            : 'bg-blue-600'
                      }`}
                      style={{ width: `${Math.max(4, pcuPct)}%` }}
                    />
                  </div>

                  <div className="grid grid-cols-5 gap-1 font-mono text-[11px] text-center">
                    <div className="rounded border border-slate-200 bg-white py-0.5 text-slate-700">
                      2W: <strong>{armData.counts.two_wheeler}</strong>
                    </div>
                    <div className="rounded border border-amber-200 bg-amber-50 py-0.5 text-amber-700">
                      Auto: <strong>{armData.counts.auto_rickshaw}</strong>
                    </div>
                    <div className="rounded border border-slate-200 bg-white py-0.5 text-slate-700">
                      Car: <strong>{armData.counts.car}</strong>
                    </div>
                    <div className="rounded border border-blue-200 bg-blue-50 py-0.5 text-blue-700">
                      Bus: <strong>{armData.counts.bus}</strong>
                    </div>
                    <div className="rounded border border-rose-200 bg-rose-50 py-0.5 text-rose-700">
                      Amb: <strong>{armData.counts.ambulance}</strong>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  const zoomedNode = zoomFeed ? telemetry.junctions[zoomFeed.junctionId] : null;

  return (
    <div className="space-y-4">
      <div className="enterprise-card flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-600">
            <Video className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-bold text-slate-900">
              Edge CCTV Surveillance Wall (DPDP Privacy-Masked)
            </h2>
            <p className="truncate font-mono text-xs text-slate-500">
              Source: {telemetry.scenario.video_source || 'synthetic_indian_traffic'} •{' '}
              <span className="font-semibold text-emerald-700">
                {telemetry.hardware.npu_compute_unit}: {telemetry.hardware.npu_latency_ms.toFixed(1)} ms/frame
              </span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-slate-50 p-1">
            {(
              [
                { id: 'J1', label: 'Junction 1 (J1)' },
                { id: 'J2', label: 'Junction 2 (J2)' },
                { id: 'ALL', label: 'All 8 Feeds' },
              ] as Array<{ id: CameraScope; label: string }>
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setScope(opt.id)}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                  scope === opt.id
                    ? 'bg-white text-blue-700 shadow-xs border border-slate-200/80'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={!permissions.can_trigger_scenario || pendingScenario !== null}
            onClick={() =>
              onTriggerScenario(
                isCameraDropActive ? 'NORMAL_BALANCED' : 'SIMULATE_CAMERA_DROP'
              )
            }
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-xs font-semibold transition ${
              isCameraDropActive
                ? 'border-blue-600 bg-blue-600 text-white hover:bg-blue-700'
                : 'border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
            } disabled:cursor-not-allowed disabled:opacity-50`}
          >
            {isCameraDropActive ? (
              <>
                <RotateCcw className="h-3.5 w-3.5" />
                Restore Camera Feeds
              </>
            ) : (
              <>
                <CameraOff className="h-3.5 w-3.5" />
                Simulate Camera Drop
              </>
            )}
          </button>
        </div>
      </div>

      <div className="space-y-4">{junctionsToRender.map(renderJunctionGrid)}</div>

      <div className="enterprise-card flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <Cpu className="h-3.5 w-3.5 text-emerald-600" />
          Real-time OpenCV GaussianBlur applied on license plates &amp; driver faces before frame broadcast
        </span>
        <span className="font-semibold text-emerald-700">DPDP Act Compliant Edge Inference</span>
      </div>

      {zoomFeed && zoomedNode && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm"
          onClick={() => setZoomFeed(null)}
        >
          <div
            className="w-full max-w-3xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
              <div className="flex items-center gap-2">
                <Lock className="h-4 w-4 text-emerald-600" />
                <span className="text-sm font-semibold text-slate-900">
                  {zoomFeed.junctionId} ({zoomFeed.junctionName}) • {zoomFeed.arm} Arm
                </span>
              </div>
              <button
                type="button"
                onClick={() => setZoomFeed(null)}
                className="rounded-lg border border-slate-200 bg-slate-50 p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="bg-slate-950 p-2">
              {zoomedNode.camera_feeds[zoomFeed.arm] ? (
                <img
                  src={zoomedNode.camera_feeds[zoomFeed.arm]}
                  alt={`${zoomFeed.junctionId} ${zoomFeed.arm} zoomed feed`}
                  className="w-full rounded-lg object-contain"
                />
              ) : (
                <div className="flex h-64 items-center justify-center text-slate-300">
                  Camera feed unavailable
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-4 py-2.5 font-mono text-xs text-slate-700">
              <span>
                2W: {zoomedNode.signal_state.arms[zoomFeed.arm].counts.two_wheeler} • Auto:{' '}
                {zoomedNode.signal_state.arms[zoomFeed.arm].counts.auto_rickshaw} • Car:{' '}
                {zoomedNode.signal_state.arms[zoomFeed.arm].counts.car} • Bus:{' '}
                {zoomedNode.signal_state.arms[zoomFeed.arm].counts.bus} • Amb:{' '}
                {zoomedNode.signal_state.arms[zoomFeed.arm].counts.ambulance}
              </span>
              <span className="font-semibold text-emerald-700">
                PCU {zoomedNode.signal_state.arms[zoomFeed.arm].pcu.toFixed(1)} • DPDP Redaction Active
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
