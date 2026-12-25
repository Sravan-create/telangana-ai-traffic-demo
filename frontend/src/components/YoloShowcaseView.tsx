import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  Car,
  Cpu,
  Eye,
  Lock,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
  Video,
} from 'lucide-react';
import { YoloShowcaseFrame, apiFetch } from '../types';

const CLASS_META: Array<{
  key: 'two_wheeler' | 'auto_rickshaw' | 'car' | 'bus' | 'ambulance';
  label: string;
  weight: string;
  barClass: string;
}> = [
  {
    key: 'two_wheeler',
    label: 'Two-Wheelers',
    weight: '0.5 PCU',
    barClass: 'bg-sky-500',
  },
  {
    key: 'auto_rickshaw',
    label: 'Auto-Rickshaws',
    weight: '1.0 PCU',
    barClass: 'bg-amber-500',
  },
  {
    key: 'car',
    label: 'Cars / SUVs',
    weight: '1.0 PCU',
    barClass: 'bg-blue-600',
  },
  {
    key: 'bus',
    label: 'Buses / Heavy',
    weight: '3.0 PCU',
    barClass: 'bg-indigo-600',
  },
  {
    key: 'ambulance',
    label: '108 Emergency',
    weight: 'Priority',
    barClass: 'bg-rose-500',
  },
];

export const YoloShowcaseView: React.FC = () => {
  const [frame, setFrame] = useState<YoloShowcaseFrame | null>(null);
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fpsDisplay, setFpsDisplay] = useState<number>(0);
  const lastFrameAtRef = useRef<number>(performance.now());

  useEffect(() => {
    if (paused) return;

    let cancelled = false;
    let timerId: number | null = null;

    const pullNextFrame = async () => {
      try {
        const next = await apiFetch<YoloShowcaseFrame>('/api/yolo_showcase/frame');
        if (cancelled) return;
        const now = performance.now();
        const dtMs = now - lastFrameAtRef.current;
        lastFrameAtRef.current = now;
        if (dtMs > 0) {
          setFpsDisplay((prev) =>
            prev === 0 ? 1000 / dtMs : prev * 0.7 + (1000 / dtMs) * 0.3
          );
        }
        setFrame(next);
        setError(null);
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : 'Unable to stream YOLO showcase frames'
          );
        }
      } finally {
        if (!cancelled) {
          timerId = window.setTimeout(() => void pullNextFrame(), 105);
        }
      }
    };

    void pullNextFrame();

    return () => {
      cancelled = true;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
    };
  }, [paused]);

  const counts = frame?.counts_by_type ?? {};
  const totalClassCount = Math.max(
    1,
    CLASS_META.reduce((acc, item) => acc + Number(counts[item.key] ?? 0), 0)
  );

  return (
    <div className="space-y-4">
      {/* Top Showcase Control Bar */}
      <div className="enterprise-card flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-600">
            <Eye className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-bold text-slate-900">
                Real-World Indian CCTV • YOLOv11n M4 Neural Engine
              </h2>
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-700">
                <ShieldCheck className="h-3.5 w-3.5" />
                {frame?.compute_unit || 'M4 Apple Neural Engine (ANE)'}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                <Lock className="h-3 w-3 text-emerald-600" />
                DPDP GaussianBlur
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Dedicated CoreML inference showcase on{' '}
              <span className="font-mono font-semibold text-slate-700">
                {frame?.source || 'reference_video.mp4'}
              </span>{' '}
              (isolated from Operations Dashboard synthetic simulation).
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs font-semibold text-slate-700">
            Stream: {paused ? 'PAUSED' : `${fpsDisplay > 0 ? fpsDisplay.toFixed(1) : '8.0'} FPS`}
          </span>
          <button
            type="button"
            onClick={() => setPaused((v) => !v)}
            data-testid="yolo-showcase-toggle"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-semibold transition ${
              paused
                ? 'border-blue-600 bg-blue-600 text-white hover:bg-blue-700'
                : 'border-slate-200 bg-white text-slate-800 hover:bg-slate-50'
            }`}
          >
            {paused ? (
              <>
                <Play className="h-3.5 w-3.5" />
                Resume Stream
              </>
            ) : (
              <>
                <Pause className="h-3.5 w-3.5" />
                Pause Stream
              </>
            )}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-700">
          {error}
        </div>
      )}

      {/* Main Layout: Live Annotated CCTV Feed + M4 ANE Telemetry */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* Left: Annotated Live Video Frame */}
        <div className="xl:col-span-8 enterprise-card overflow-hidden p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Video className="h-4 w-4 text-blue-600" />
              <h3 className="text-xs font-semibold text-slate-900">
                Live YOLOv11n Bounding-Box &amp; DPDP Masked Feed
              </h3>
            </div>
            <div className="flex items-center gap-2 font-mono text-[11px] text-slate-600">
              <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 font-semibold text-blue-700">
                Frame {frame?.frame_index ?? 0} / {frame?.total_frames ?? 0}
              </span>
              <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-semibold text-emerald-700">
                {(frame?.inference_ms ?? 0).toFixed(2)} ms/frame
              </span>
            </div>
          </div>

          <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-slate-900 aspect-video flex items-center justify-center">
            {frame?.frame_b64 ? (
              <img
                src={frame.frame_b64}
                alt="Live YOLOv11n annotated Indian intersection CCTV frame"
                data-testid="yolo-showcase-image"
                className="h-full w-full object-contain"
              />
            ) : (
              <div className="flex flex-col items-center gap-2 text-slate-300">
                <RefreshCw className="h-6 w-6 animate-spin text-blue-400" />
                <span className="font-mono text-xs">
                  Warming up CoreML YOLOv11n on M4 Neural Engine...
                </span>
              </div>
            )}

            <div className="pointer-events-none absolute left-3 top-3 flex flex-wrap items-center gap-1.5">
              <span className="rounded-md bg-slate-950/75 px-2.5 py-1 font-mono text-[11px] font-bold text-emerald-300 backdrop-blur-sm">
                ANE: {(frame?.inference_ms ?? 0).toFixed(1)} ms
              </span>
              <span className="rounded-md bg-slate-950/75 px-2.5 py-1 font-mono text-[11px] font-bold text-white backdrop-blur-sm">
                {frame?.vehicle_count ?? 0} Vehicles • {(frame?.pcu_score ?? 0).toFixed(1)} PCU
              </span>
            </div>
          </div>
        </div>

        {/* Right: Live Per-Class Counts & Compute Metrics */}
        <div className="xl:col-span-4 flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3">
            <div className="enterprise-card p-3.5">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                <Car className="h-4 w-4 text-blue-600" />
                Vehicles Detected
              </div>
              <div
                data-testid="yolo-showcase-veh-count"
                className="mt-2 font-mono text-2xl font-extrabold text-slate-900 tabular-nums"
              >
                {frame?.vehicle_count ?? 0}
              </div>
              <div className="mt-0.5 font-mono text-[11px] text-emerald-600">
                {(frame?.pcu_score ?? 0).toFixed(1)} Weighted PCU
              </div>
            </div>

            <div className="enterprise-card p-3.5">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                <Cpu className="h-4 w-4 text-emerald-600" />
                M4 ANE Latency
              </div>
              <div
                data-testid="yolo-showcase-latency"
                className="mt-2 font-mono text-2xl font-extrabold text-emerald-700 tabular-nums"
              >
                {(frame?.inference_ms ?? 0).toFixed(1)}ms
              </div>
              <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                CPU_AND_NE CoreML
              </div>
            </div>
          </div>

          <div className="enterprise-card flex-1 p-4">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-blue-600" />
                <h3 className="text-xs font-semibold text-slate-900">
                  Live Per-Class Indian Traffic Breakdown
                </h3>
              </div>
            </div>

            <div className="space-y-3">
              {CLASS_META.map((cls) => {
                const count = Number(counts[cls.key] ?? 0);
                const pct = Math.round((count / totalClassCount) * 100);
                return (
                  <div key={cls.key} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-800">
                        {cls.label}{' '}
                        <span className="font-mono text-[10px] font-normal text-slate-400">
                          ({cls.weight})
                        </span>
                      </span>
                      <span className="font-mono font-bold text-slate-900 tabular-nums">
                        {count}
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full rounded-full transition-all duration-200 ${cls.barClass}`}
                        style={{ width: `${count > 0 ? Math.max(6, pct) : 0}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50/80 p-3 text-[11px] leading-relaxed text-slate-600">
              <strong className="text-slate-900">DPDP Privacy Compliance:</strong> License-plate
              and windshield regions are masked in memory on the edge NPU prior to JPEG stream
              encoding, leaving zero PII persisted to disk.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
