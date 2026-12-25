import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertOctagon,
  Camera,
  CameraOff,
  Lock,
  Maximize2,
  ShieldCheck,
  Siren,
  X,
} from 'lucide-react';
import {
  ARMS,
  ArmId,
  ArmState,
  BridgeVehicle,
  ConnectorState,
  JunctionSnapshot,
  SignalColor,
  SignalState,
  SimVehicle,
  VehicleType,
} from '../types';

interface IntersectionCanvasProps {
  junctionId?: string;
  junctionTitle?: string;
  signalState: SignalState;
  vehicles: SimVehicle[];
  cameraFeeds: Record<ArmId, string>;
  cameraDropSimulated: boolean;
  videoSource: string;
  showCameras?: boolean;
  compact?: boolean;
  linkedArm?: ArmId | null;
  isPriorityFirst?: boolean;
}

// SVG Coordinate System: 800 x 500
// Center junction box: cx = 400, cy = 250, halfRoad = 76 (road width = 152)
// Indian Left-Hand Traffic (LHT):
// - NORTH arm approaches from top heading SOUTH -> East side of vertical road (x > 400)
// - SOUTH arm approaches from bottom heading NORTH -> West side of vertical road (x < 400)
// - EAST arm approaches from right heading WEST -> South side of horizontal road (y > 250)
// - WEST arm approaches from left heading EAST -> North side of horizontal road (y < 250)

const CX = 400;
const CY = 250;
const HALF_ROAD = 76;
const CROSSWALK_DEPTH = 14;
const STOP_OFFSET = HALF_ROAD + CROSSWALK_DEPTH + 6; // 96px from center

function computeVehicleTransform(arm: ArmId, lane: number, progress: number): {
  x: number;
  y: number;
  angle: number;
} {
  const clampedP = Math.max(-0.04, Math.min(1.06, progress));
  const laneSlot = Math.abs(Math.round(lane)) % 2;
  const laneOffsets = [21, 54];
  const offset = laneOffsets[laneSlot] ?? 21;

  const stopFrac = 0.44;
  const lerpSegment = (start: number, stop: number, end: number): number => {
    if (clampedP <= stopFrac) {
      return start + (clampedP / stopFrac) * (stop - start);
    }
    return stop + ((clampedP - stopFrac) / (1 - stopFrac)) * (end - stop);
  };

  switch (arm) {
    case 'NORTH': {
      const y = lerpSegment(8, CY - STOP_OFFSET, 496);
      const x = CX + offset;
      return { x, y, angle: 90 };
    }
    case 'SOUTH': {
      const y = lerpSegment(492, CY + STOP_OFFSET, 4);
      const x = CX - offset;
      return { x, y, angle: -90 };
    }
    case 'WEST': {
      const x = lerpSegment(12, CX - STOP_OFFSET, 792);
      const y = CY - offset;
      return { x, y, angle: 0 };
    }
    case 'EAST': {
      const x = lerpSegment(788, CX + STOP_OFFSET, 8);
      const y = CY + offset;
      return { x, y, angle: 180 };
    }
  }
}

const VehicleGlyph: React.FC<{ type: VehicleType; isEmergency: boolean }> = ({
  type,
  isEmergency,
}) => {
  if (type === 'ambulance' || isEmergency) {
    return (
      <g>
        <ellipse cx="0" cy="0" rx="21" ry="12" fill="rgba(239,68,68,0.25)" className="animate-pulse" />
        <rect x="-15" y="-7.5" width="30" height="15" rx="3" fill="#f8fafc" stroke="#dc2626" strokeWidth="1.2" />
        <rect x="-13" y="-1.5" width="22" height="3" fill="#ef4444" opacity="0.85" />
        <rect x="-7" y="-4" width="2.2" height="8" fill="#dc2626" />
        <rect x="-10" y="-1.1" width="8.2" height="2.2" fill="#dc2626" />
        <polygon points="7,-5.5 12.5,-4.5 12.5,4.5 7,5.5" fill="#0f172a" />
        <rect x="2" y="-5" width="3" height="4.8" rx="1" fill="#ef4444" className="animate-siren" />
        <rect x="2" y="0.2" width="3" height="4.8" rx="1" fill="#3b82f6" className="animate-siren" />
        <polygon points="15,-5 27,-9 27,9 15,5" fill="rgba(254,240,138,0.25)" />
      </g>
    );
  }

  if (type === 'bus') {
    return (
      <g>
        <rect x="-19" y="-8" width="38" height="16" rx="3" fill="#0284c7" stroke="#bae6fd" strokeWidth="0.9" />
        <rect x="-17" y="-6.5" width="32" height="13" rx="2" fill="#0369a1" />
        <rect x="-17" y="-7.8" width="34" height="1.8" fill="#ef4444" />
        <rect x="-17" y="6" width="34" height="1.8" fill="#ef4444" />
        <rect x="-10" y="-4" width="7" height="8" rx="1" fill="#cbd5e1" opacity="0.7" />
        <rect x="1" y="-4" width="7" height="8" rx="1" fill="#cbd5e1" opacity="0.7" />
        <rect x="13" y="-6" width="4.5" height="12" rx="1" fill="#0f172a" />
        <polygon points="19,-5.5 29,-9 29,9 19,5.5" fill="rgba(253,224,71,0.16)" />
      </g>
    );
  }

  if (type === 'auto_rickshaw') {
    return (
      <g>
        <rect x="-9" y="-6" width="17" height="12" rx="3" fill="#15803d" stroke="#4ade80" strokeWidth="0.7" />
        <rect x="-8" y="-5" width="11" height="10" rx="2" fill="#facc15" />
        <polygon points="7,-4.5 11.5,-2 11.5,2 7,4.5" fill="#16a34a" />
        <rect x="4" y="-4.5" width="3" height="9" rx="0.8" fill="#0f172a" />
        <polygon points="11.5,-2.5 19,-5 19,5 11.5,2.5" fill="rgba(254,240,138,0.22)" />
      </g>
    );
  }

  if (type === 'two_wheeler') {
    return (
      <g>
        <rect x="-7" y="-2.8" width="14" height="5.6" rx="2.5" fill="#38bdf8" stroke="#e0f2fe" strokeWidth="0.6" />
        <circle cx="-1" cy="0" r="2.7" fill="#f8fafc" stroke="#0f172a" strokeWidth="0.7" />
        <polygon points="7,-1.5 15,-3.5 15,3.5 7,1.5" fill="rgba(254,249,195,0.28)" />
      </g>
    );
  }

  return (
    <g>
      <rect x="-12" y="-6.2" width="24" height="12.4" rx="3.2" fill="#94a3b8" stroke="#e2e8f0" strokeWidth="0.8" />
      <rect x="-7" y="-4.8" width="12" height="9.6" rx="2" fill="#334155" />
      <polygon points="4,-4.5 8,-3.8 8,3.8 4,4.5" fill="#0f172a" />
      <rect x="-10" y="-4.5" width="2.5" height="9" rx="0.6" fill="#0f172a" />
      <circle cx="11.2" cy="-3.8" r="1.1" fill="#fef08a" />
      <circle cx="11.2" cy="3.8" r="1.1" fill="#fef08a" />
      <polygon points="12,-4 22,-7 22,7 12,4" fill="rgba(254,240,138,0.16)" />
    </g>
  );
};

interface SignalHousingSvgProps {
  arm: ArmId;
  x: number;
  y: number;
  armState: ArmState;
  isAllRed: boolean;
}

const SignalHousingSvg: React.FC<SignalHousingSvgProps> = ({
  arm,
  x,
  y,
  armState,
  isAllRed,
}) => {
  const effectiveColor: SignalColor = isAllRed ? 'RED' : armState.color;
  const countdown = Math.max(0, Math.ceil(armState.countdown_sec));
  const redWaitSec = Math.max(0, Math.round(armState.red_wait_sec ?? 0));

  const timerColor =
    effectiveColor === 'GREEN'
      ? '#059669'
      : effectiveColor === 'YELLOW'
        ? '#D97706'
        : '#DC2626';

  const borderStroke =
    effectiveColor === 'GREEN'
      ? '#059669'
      : effectiveColor === 'YELLOW'
        ? '#D97706'
        : '#DC2626';

  return (
    <g transform={`translate(${x}, ${y})`}>
      {/* Symmetrical White Bento Signal Card (154x78) cleanly inside corner block */}
      <rect
        x="-65"
        y="-39"
        width="154"
        height="78"
        rx="10"
        fill="#FFFFFF"
        stroke={borderStroke}
        strokeWidth="1.75"
      />
      {/* Soft Slate 3-Lamp Signal Pole Body */}
      <rect
        x="-56"
        y="-31"
        width="22"
        height="62"
        rx="6"
        fill="#1E293B"
        stroke="#475569"
        strokeWidth="1.1"
      />
      {/* RED Lens */}
      <circle
        cx="-45"
        cy="-19"
        r="5.8"
        fill={effectiveColor === 'RED' ? '#EF4444' : '#3F151B'}
        stroke={effectiveColor === 'RED' ? '#FCA5A5' : '#1F242B'}
        strokeWidth="0.9"
        style={
          effectiveColor === 'RED'
            ? { filter: 'drop-shadow(0 0 5px rgba(239, 68, 68, 0.9))' }
            : undefined
        }
      />
      {/* YELLOW Lens */}
      <circle
        cx="-45"
        cy="0"
        r="5.8"
        fill={effectiveColor === 'YELLOW' ? '#F59E0B' : '#3D2A09'}
        stroke={effectiveColor === 'YELLOW' ? '#FDE68A' : '#1F242B'}
        strokeWidth="0.9"
        style={
          effectiveColor === 'YELLOW'
            ? { filter: 'drop-shadow(0 0 5px rgba(245, 158, 11, 0.9))' }
            : undefined
        }
      />
      {/* GREEN Lens */}
      <circle
        cx="-45"
        cy="19"
        r="5.8"
        fill={effectiveColor === 'GREEN' ? '#10B981' : '#083324'}
        stroke={effectiveColor === 'GREEN' ? '#6EE7B7' : '#1F242B'}
        strokeWidth="0.9"
        style={
          effectiveColor === 'GREEN'
            ? { filter: 'drop-shadow(0 0 5px rgba(16, 185, 129, 0.9))' }
            : undefined
        }
      />

      {/* Arm Label + Red Wait Readout */}
      <text
        x="-26"
        y="-19"
        textAnchor="start"
        fill="#111315"
        fontSize="10.5"
        fontWeight="800"
        fontFamily="JetBrains Mono, monospace"
        letterSpacing="0.5"
      >
        {arm}
      </text>
      <text
        x="80"
        y="-19"
        textAnchor="end"
        fill={effectiveColor === 'GREEN' ? '#059669' : '#5B616A'}
        fontSize="9.5"
        fontWeight="700"
        fontFamily="JetBrains Mono, monospace"
      >
        {effectiveColor === 'GREEN' ? 'GO' : `W:${redWaitSec}s`}
      </text>

      {/* Bold Digital Countdown */}
      <text
        x="27"
        y="8"
        textAnchor="middle"
        fill={timerColor}
        fontSize="23"
        fontWeight="800"
        fontFamily="JetBrains Mono, monospace"
      >
        {String(countdown).padStart(2, '0')}s
      </text>

      {/* PCU & Queue Readout */}
      <text
        x="27"
        y="28"
        textAnchor="middle"
        fill="#111315"
        fontSize="10"
        fontWeight="700"
        fontFamily="JetBrains Mono, monospace"
      >
        PCU {armState.pcu.toFixed(1)} • Q:{armState.queued_vehicles}
      </text>

      {/* Emergency badge if active */}
      {armState.emergency && (
        <g transform="translate(12, -48)">
          <rect x="-40" y="-8" width="80" height="15" rx="4" fill="#DC2626" className="animate-pulse" />
          <text
            x="0"
            y="3"
            textAnchor="middle"
            fill="#FFFFFF"
            fontSize="8.5"
            fontWeight="800"
            fontFamily="JetBrains Mono, monospace"
          >
            AMBULANCE!
          </text>
        </g>
      )}
    </g>
  );
};

interface InterpVehicleState {
  displayProgress: number;
  targetProgress: number;
  arm: ArmId;
  lane: number;
  speed: number;
  lastUpdateMs: number;
}

function useVehicleInterpolation(vehicles: SimVehicle[], signalState: SignalState) {
  const vehicleNodeRefs = useRef<Map<string, SVGGElement>>(new Map());
  const interpStateRef = useRef<Map<string, InterpVehicleState>>(new Map());
  const signalRef = useRef<SignalState>(signalState);

  useEffect(() => {
    signalRef.current = signalState;
  }, [signalState]);

  useEffect(() => {
    const now = performance.now();
    const activeIds = new Set<string>();
    const map = interpStateRef.current;

    for (const v of vehicles) {
      activeIds.add(v.id);
      const existing = map.get(v.id);
      if (!existing) {
        map.set(v.id, {
          displayProgress: v.progress,
          targetProgress: v.progress,
          arm: v.arm,
          lane: v.lane,
          speed: v.speed,
          lastUpdateMs: now,
        });
      } else {
        if (v.progress < existing.displayProgress - 0.25) {
          existing.displayProgress = v.progress;
        }
        existing.targetProgress = v.progress;
        existing.arm = v.arm;
        existing.lane = v.lane;
        existing.speed = v.speed;
        existing.lastUpdateMs = now;
      }
    }

    for (const key of map.keys()) {
      if (!activeIds.has(key)) {
        map.delete(key);
      }
    }
  }, [vehicles]);

  useEffect(() => {
    let rafId = 0;
    let lastFrame = performance.now();

    const step = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastFrame) / 1000));
      lastFrame = now;

      const curSignal = signalRef.current;
      const map = interpStateRef.current;

      map.forEach((state, id) => {
        const el = vehicleNodeRefs.current.get(id);
        if (!el) return;

        const armColor = curSignal.arms[state.arm]?.color ?? 'RED';
        const isAllRed = curSignal.phase === 'ALL_RED';
        const canMove = !isAllRed && armColor === 'GREEN';

        let desired = state.targetProgress;
        const ageSec = Math.min(0.12, (now - state.lastUpdateMs) / 1000);
        if (canMove && state.speed > 0) {
          desired = Math.min(1.04, state.targetProgress + state.speed * ageSec * 0.45);
        } else if (!canMove && state.targetProgress <= 0.44) {
          desired = Math.min(0.44, state.targetProgress);
        }

        const alpha = 1 - Math.exp(-16 * dt);
        state.displayProgress += (desired - state.displayProgress) * alpha;

        const { x, y, angle } = computeVehicleTransform(
          state.arm,
          state.lane,
          state.displayProgress
        );
        el.setAttribute('transform', `translate(${x.toFixed(2)}, ${y.toFixed(2)}) rotate(${angle})`);
      });

      rafId = window.requestAnimationFrame(step);
    };

    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, []);

  return vehicleNodeRefs;
}

interface CrossroadSvgContentProps {
  junctionId: string;
  signalState: SignalState;
  vehicles: SimVehicle[];
  vehicleNodeRefs: React.MutableRefObject<Map<string, SVGGElement>>;
  linkedArm?: ArmId | null;
  hideRoadLinkPill?: boolean;
  sectorLabels?: [string, string, string, string];
}

const DEFAULT_SECTORS: [string, string, string, string] = [
  'SECTOR NW • MINDSPACE',
  'SECTOR NE • CYBER TOWERS',
  'SECTOR SW • GACHIBOWLI ORR',
  'SECTOR SE • BIODIVERSITY',
];

const CrossroadSvgContent: React.FC<CrossroadSvgContentProps> = ({
  junctionId,
  signalState,
  vehicles,
  vehicleNodeRefs,
  linkedArm = null,
  hideRoadLinkPill = false,
  sectorLabels = DEFAULT_SECTORS,
}) => {
  const isAllRed = signalState.phase === 'ALL_RED';
  const vipActive = Boolean(signalState.vip_active);
  const intersectionBlocked = Boolean(signalState.intersection_blocked);

  return (
    <>
      <defs>
        <linearGradient id={`asphaltV-${junctionId}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#334155" />
          <stop offset="50%" stopColor="#3B495E" />
          <stop offset="100%" stopColor="#334155" />
        </linearGradient>
        <linearGradient id={`asphaltH-${junctionId}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#334155" />
          <stop offset="50%" stopColor="#3B495E" />
          <stop offset="100%" stopColor="#334155" />
        </linearGradient>
        <pattern
          id={`junctionBox-${junctionId}`}
          width="14"
          height="14"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <line x1="0" y1="0" x2="0" y2="14" stroke="rgba(251, 191, 36, 0.14)" strokeWidth="1.5" />
        </pattern>
      </defs>

      {/* Clean enterprise soft-slate urban sector blocks */}
      <rect x="16" y="16" width="292" height="142" rx="12" fill="#FFFFFF" stroke="#E2E8F0" strokeWidth="1.1" />
      <rect x="492" y="16" width="292" height="142" rx="12" fill="#FFFFFF" stroke="#E2E8F0" strokeWidth="1.1" />
      <rect x="16" y="342" width="292" height="142" rx="12" fill="#FFFFFF" stroke="#E2E8F0" strokeWidth="1.1" />
      <rect x="492" y="342" width="292" height="142" rx="12" fill="#FFFFFF" stroke="#E2E8F0" strokeWidth="1.1" />

      {/* Subtle Cyberabad sector labels */}
      <text x="28" y="36" fill="#94A3B8" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
        {sectorLabels[0]}
      </text>
      <text x="772" y="36" textAnchor="end" fill="#94A3B8" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
        {sectorLabels[1]}
      </text>
      <text x="28" y="472" fill="#94A3B8" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
        {sectorLabels[2]}
      </text>
      <text x="772" y="472" textAnchor="end" fill="#94A3B8" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
        {sectorLabels[3]}
      </text>

      {/* Outer Road Curbs */}
      <rect x={CX - HALF_ROAD - 4} y="0" width={HALF_ROAD * 2 + 8} height="500" fill="#475569" />
      <rect x="0" y={CY - HALF_ROAD - 4} width="800" height={HALF_ROAD * 2 + 8} fill="#475569" />

      {/* Asphalt Roads */}
      <rect x={CX - HALF_ROAD} y="0" width={HALF_ROAD * 2} height="500" fill={`url(#asphaltV-${junctionId})`} />
      <rect x="0" y={CY - HALF_ROAD} width="800" height={HALF_ROAD * 2} fill={`url(#asphaltH-${junctionId})`} />

      {/* Central Junction Box */}
      <rect
        x={CX - HALF_ROAD}
        y={CY - HALF_ROAD}
        width={HALF_ROAD * 2}
        height={HALF_ROAD * 2}
        fill="#2B3544"
        stroke="rgba(251, 191, 36, 0.2)"
        strokeWidth="1.1"
      />
      <rect
        x={CX - HALF_ROAD + 8}
        y={CY - HALF_ROAD + 8}
        width={HALF_ROAD * 2 - 16}
        height={HALF_ROAD * 2 - 16}
        fill={`url(#junctionBox-${junctionId})`}
        stroke="rgba(251, 191, 36, 0.16)"
        strokeWidth="1"
      />

      {/* Double Amber Center Median Lines */}
      <line x1={CX - 2} y1="0" x2={CX - 2} y2={CY - STOP_OFFSET} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1={CX + 2} y1="0" x2={CX + 2} y2={CY - STOP_OFFSET} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1={CX - 2} y1={CY + STOP_OFFSET} x2={CX - 2} y2="500" stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1={CX + 2} y1={CY + STOP_OFFSET} x2={CX + 2} y2="500" stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1="0" y1={CY - 2} x2={CX - STOP_OFFSET} y2={CY - 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1="0" y1={CY + 2} x2={CX - STOP_OFFSET} y2={CY + 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1={CX + STOP_OFFSET} y1={CY - 2} x2="800" y2={CY - 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
      <line x1={CX + STOP_OFFSET} y1={CY + 2} x2="800" y2={CY + 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />

      {/* White Dashed Lane Dividers */}
      <g stroke="#E2E8F0" strokeWidth="1.2" strokeDasharray="10 10" opacity="0.75">
        <line x1={CX + 38} y1="0" x2={CX + 38} y2={CY - STOP_OFFSET - 4} />
        <line x1={CX - 38} y1="0" x2={CX - 38} y2={CY - STOP_OFFSET - 4} />
        <line x1={CX + 38} y1={CY + STOP_OFFSET + 4} x2={CX + 38} y2="500" />
        <line x1={CX - 38} y1={CY + STOP_OFFSET + 4} x2={CX - 38} y2="500" />

        <line x1="0" y1={CY - 38} x2={CX - STOP_OFFSET - 4} y2={CY - 38} />
        <line x1="0" y1={CY + 38} x2={CX - STOP_OFFSET - 4} y2={CY + 38} />
        <line x1={CX + STOP_OFFSET + 4} y1={CY - 38} x2="800" y2={CY - 38} />
        <line x1={CX + STOP_OFFSET + 4} y1={CY + 38} x2="800" y2={CY + 38} />
      </g>

      {/* Zebra Crosswalks */}
      <g fill="#e2e8f0" opacity="0.68">
        {[-66, -48, -30, -12, 6, 24, 42, 60].map((dx) => (
          <React.Fragment key={`cw-v-${dx}`}>
            <rect x={CX + dx} y={CY - HALF_ROAD - CROSSWALK_DEPTH - 2} width="8" height={CROSSWALK_DEPTH} rx="1" />
            <rect x={CX + dx} y={CY + HALF_ROAD + 2} width="8" height={CROSSWALK_DEPTH} rx="1" />
          </React.Fragment>
        ))}
        {[-66, -48, -30, -12, 6, 24, 42, 60].map((dy) => (
          <React.Fragment key={`cw-h-${dy}`}>
            <rect x={CX - HALF_ROAD - CROSSWALK_DEPTH - 2} y={CY + dy} width={CROSSWALK_DEPTH} height="8" rx="1" />
            <rect x={CX + HALF_ROAD + 2} y={CY + dy} width={CROSSWALK_DEPTH} height="8" rx="1" />
          </React.Fragment>
        ))}
      </g>

      {/* Stop Lines */}
      <line
        x1={CX + 2}
        y1={CY - STOP_OFFSET}
        x2={CX + HALF_ROAD - 2}
        y2={CY - STOP_OFFSET}
        stroke={
          !isAllRed && signalState.arms.NORTH.color === 'GREEN'
            ? '#10b981'
            : !isAllRed && signalState.arms.NORTH.color === 'YELLOW'
              ? '#f59e0b'
              : '#f8fafc'
        }
        strokeWidth="3.5"
      />
      <line
        x1={CX - HALF_ROAD + 2}
        y1={CY + STOP_OFFSET}
        x2={CX - 2}
        y2={CY + STOP_OFFSET}
        stroke={
          !isAllRed && signalState.arms.SOUTH.color === 'GREEN'
            ? '#10b981'
            : !isAllRed && signalState.arms.SOUTH.color === 'YELLOW'
              ? '#f59e0b'
              : '#f8fafc'
        }
        strokeWidth="3.5"
      />
      <line
        x1={CX - STOP_OFFSET}
        y1={CY - HALF_ROAD + 2}
        x2={CX - STOP_OFFSET}
        y2={CY - 2}
        stroke={
          !isAllRed && signalState.arms.WEST.color === 'GREEN'
            ? '#10b981'
            : !isAllRed && signalState.arms.WEST.color === 'YELLOW'
              ? '#f59e0b'
              : '#f8fafc'
        }
        strokeWidth="3.5"
      />
      <line
        x1={CX + STOP_OFFSET}
        y1={CY + 2}
        x2={CX + STOP_OFFSET}
        y2={CY + HALF_ROAD - 2}
        stroke={
          !isAllRed && signalState.arms.EAST.color === 'GREEN'
            ? '#10b981'
            : !isAllRed && signalState.arms.EAST.color === 'YELLOW'
              ? '#f59e0b'
              : '#f8fafc'
        }
        strokeWidth="3.5"
      />

      {/* Directional Flow Arrows */}
      <g fill="rgba(226, 232, 240, 0.28)" fontSize="14" fontWeight="700" textAnchor="middle">
        <text x={CX + 38} y={CY - STOP_OFFSET - 14}>↓</text>
        <text x={CX - 38} y={CY + STOP_OFFSET + 22}>↑</text>
        <text x={CX - STOP_OFFSET - 18} y={CY - 33}>→</text>
        <text x={CX + STOP_OFFSET + 18} y={CY + 42}>←</text>
      </g>

      {/* Active Green Corridor Glow */}
      {!isAllRed && signalState.arms.NORTH.color === 'GREEN' && (
        <rect x={CX + 4} y="0" width={HALF_ROAD - 6} height="500" fill="rgba(16, 185, 129, 0.08)" />
      )}
      {!isAllRed && signalState.arms.SOUTH.color === 'GREEN' && (
        <rect x={CX - HALF_ROAD + 2} y="0" width={HALF_ROAD - 6} height="500" fill="rgba(16, 185, 129, 0.08)" />
      )}
      {!isAllRed && signalState.arms.WEST.color === 'GREEN' && (
        <rect x="0" y={CY - HALF_ROAD + 2} width="800" height={HALF_ROAD - 6} fill="rgba(16, 185, 129, 0.08)" />
      )}
      {!isAllRed && signalState.arms.EAST.color === 'GREEN' && (
        <rect x="0" y={CY + 4} width="800" height={HALF_ROAD - 6} fill="rgba(16, 185, 129, 0.08)" />
      )}

      {/* Live Vehicles Layer (60 FPS interpolated via refs) */}
      <g>
        {vehicles.map((v) => {
          const init = computeVehicleTransform(v.arm, v.lane, v.progress);
          return (
            <g
              key={v.id}
              ref={(el) => {
                if (el) vehicleNodeRefs.current.set(v.id, el);
                else vehicleNodeRefs.current.delete(v.id);
              }}
              transform={`translate(${init.x.toFixed(2)}, ${init.y.toFixed(2)}) rotate(${init.angle})`}
            >
              <VehicleGlyph type={v.type} isEmergency={v.is_emergency} />
            </g>
          );
        })}
      </g>

      {/* Center Junction Status Medallion */}
      <g transform={`translate(${CX}, ${CY})`}>
        <rect
          x="-72"
          y="-23"
          width="144"
          height="46"
          rx="9"
          fill={intersectionBlocked ? '#FFF1F2' : vipActive ? '#FEF3C7' : '#FFFFFF'}
          stroke={
            vipActive
              ? '#D97706'
              : isAllRed
                ? '#DC2626'
                : signalState.phase === 'YELLOW'
                  ? '#D97706'
                  : '#059669'
          }
          strokeWidth="1.6"
        />
        <text
          x="0"
          y="-4"
          textAnchor="middle"
          fill={intersectionBlocked ? '#9F1239' : vipActive ? '#92400E' : '#5B616A'}
          fontSize="8.5"
          fontWeight="700"
          fontFamily="JetBrains Mono, monospace"
        >
          {vipActive
            ? 'VIP CONVOY — ALL RED'
            : intersectionBlocked
              ? 'JAM — CLEARING MIDDLE'
              : isAllRed
                ? 'ALL-RED CLEARANCE'
                : `${junctionId} • ${signalState.active_arm}`}
        </text>
        <text
          x="0"
          y="14"
          textAnchor="middle"
          fill={
            vipActive
              ? '#B45309'
              : isAllRed
                ? '#DC2626'
                : signalState.phase === 'YELLOW'
                  ? '#D97706'
                  : '#059669'
          }
          fontSize="13.5"
          fontWeight="800"
          fontFamily="JetBrains Mono, monospace"
        >
          {signalState.phase} • {Math.max(0, Math.ceil(signalState.remaining_sec))}s
        </text>
      </g>

      {/* 4 Symmetrically Placed Signal Cards inside Corner Blocks (zero road/vehicle overlap) */}
      <SignalHousingSvg arm="WEST" x={216} y={94} armState={signalState.arms.WEST} isAllRed={isAllRed} />
      <SignalHousingSvg arm="NORTH" x={560} y={94} armState={signalState.arms.NORTH} isAllRed={isAllRed} />
      <SignalHousingSvg arm="SOUTH" x={216} y={406} armState={signalState.arms.SOUTH} isAllRed={isAllRed} />
      <SignalHousingSvg arm="EAST" x={560} y={406} armState={signalState.arms.EAST} isAllRed={isAllRed} />

      {/* Corridor Link Highlight Ring on Linked Arm (standalone mode) */}
      {linkedArm && !hideRoadLinkPill && (
        <g>
          {linkedArm === 'EAST' && (
            <g transform="translate(734, 250)">
              <rect x="-54" y="-12" width="108" height="24" rx="6" fill="#EFF6FF" stroke="#60A5FA" strokeWidth="1.2" />
              <text x="0" y="3.5" textAnchor="middle" fill="#1D4ED8" fontSize="9" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                CORRIDOR LINK
              </text>
            </g>
          )}
          {linkedArm === 'WEST' && (
            <g transform="translate(66, 250)">
              <rect x="-54" y="-12" width="108" height="24" rx="6" fill="#EFF6FF" stroke="#60A5FA" strokeWidth="1.2" />
              <text x="0" y="3.5" textAnchor="middle" fill="#1D4ED8" fontSize="9" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                CORRIDOR LINK
              </text>
            </g>
          )}
          {linkedArm === 'NORTH' && (
            <g transform="translate(400, 24)">
              <rect x="-54" y="-12" width="108" height="24" rx="6" fill="#EFF6FF" stroke="#60A5FA" strokeWidth="1.2" />
              <text x="0" y="3.5" textAnchor="middle" fill="#1D4ED8" fontSize="9" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                CORRIDOR LINK
              </text>
            </g>
          )}
          {linkedArm === 'SOUTH' && (
            <g transform="translate(400, 476)">
              <rect x="-54" y="-12" width="108" height="24" rx="6" fill="#EFF6FF" stroke="#60A5FA" strokeWidth="1.2" />
              <text x="0" y="3.5" textAnchor="middle" fill="#1D4ED8" fontSize="9" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                CORRIDOR LINK
              </text>
            </g>
          )}
        </g>
      )}
    </>
  );
};

interface InterpBridgeState {
  displayProgress: number;
  targetProgress: number;
  dir: 'J1_TO_J2' | 'J2_TO_J1';
  lane?: number;
  speed: number;
  lastUpdateMs: number;
}

function computeBridgeVehicleTransform(
  id: string,
  dir: 'J1_TO_J2' | 'J2_TO_J1',
  lane: number | undefined,
  progress: number
): { x: number; y: number; angle: number } {
  const clamped = Math.max(0.0, Math.min(1.0, progress));
  const laneSlot =
    typeof lane === 'number'
      ? Math.abs(Math.round(lane)) % 2
      : id.split('').reduce((acc, ch) => acc + ch.charCodeAt(0), 0) % 2;
  const offset = [21, 54][laneSlot] ?? 21;

  if (dir === 'J1_TO_J2') {
    return {
      x: 800 + clamped * 180,
      y: CY - offset,
      angle: 0,
    };
  }
  return {
    x: 980 - clamped * 180,
    y: CY + offset,
    angle: 180,
  };
}

function useBridgeVehicleInterpolation(bridgeVehicles: BridgeVehicle[]) {
  const bridgeNodeRefs = useRef<Map<string, SVGGElement>>(new Map());
  const interpRef = useRef<Map<string, InterpBridgeState>>(new Map());

  useEffect(() => {
    const now = performance.now();
    const activeIds = new Set<string>();
    const map = interpRef.current;

    for (const v of bridgeVehicles) {
      activeIds.add(v.id);
      const existing = map.get(v.id);
      if (!existing) {
        map.set(v.id, {
          displayProgress: v.progress,
          targetProgress: v.progress,
          dir: v.dir,
          lane: v.lane,
          speed: v.speed ?? 0.22,
          lastUpdateMs: now,
        });
      } else {
        if (v.progress < existing.displayProgress - 0.25) {
          existing.displayProgress = v.progress;
        }
        existing.targetProgress = v.progress;
        existing.dir = v.dir;
        existing.lane = v.lane;
        existing.speed = v.speed ?? 0.22;
        existing.lastUpdateMs = now;
      }
    }

    for (const key of map.keys()) {
      if (!activeIds.has(key)) {
        map.delete(key);
      }
    }
  }, [bridgeVehicles]);

  useEffect(() => {
    let rafId = 0;
    let lastFrame = performance.now();

    const step = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastFrame) / 1000));
      lastFrame = now;

      interpRef.current.forEach((state, id) => {
        const el = bridgeNodeRefs.current.get(id);
        if (!el) return;

        const ageSec = Math.min(0.12, (now - state.lastUpdateMs) / 1000);
        const desired =
          state.speed > 0
            ? Math.min(1.0, Math.max(0.0, state.targetProgress + state.speed * ageSec))
            : Math.min(1.0, Math.max(0.0, state.targetProgress));
        const alpha = 1 - Math.exp(-16 * dt);
        state.displayProgress += (desired - state.displayProgress) * alpha;

        const { x, y, angle } = computeBridgeVehicleTransform(
          id,
          state.dir,
          state.lane,
          state.displayProgress
        );
        el.setAttribute('transform', `translate(${x.toFixed(2)}, ${y.toFixed(2)}) rotate(${angle})`);
      });

      rafId = window.requestAnimationFrame(step);
    };

    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, []);

  return bridgeNodeRefs;
}

export interface UnifiedCorridorCanvasProps {
  j1: JunctionSnapshot;
  j2: JunctionSnapshot;
  connector: ConnectorState;
}

export const UnifiedCorridorCanvas: React.FC<UnifiedCorridorCanvasProps> = ({
  j1,
  j2,
  connector,
}) => {
  const j1VehicleRefs = useVehicleInterpolation(j1.vehicles_sim, j1.signal_state);
  const j2VehicleRefs = useVehicleInterpolation(j2.vehicles_sim, j2.signal_state);
  const bridgeVehicles = connector.bridge_vehicles ?? [];
  const bridgeVehicleRefs = useBridgeVehicleInterpolation(bridgeVehicles);

  const isSpillback =
    connector.sync_status === 'SPILLBACK_HOLD' ||
    Boolean(j1.signal_state.intersection_blocked);
  const flushActive = connector.sync_status === 'SPILLBACK_HOLD' || bridgeVehicles.length >= 6;
  const anyVip = Boolean(j1.signal_state.vip_active || j2.signal_state.vip_active);
  const anyBlocked = Boolean(
    j1.signal_state.intersection_blocked || j2.signal_state.intersection_blocked
  );
  const j1Emerg = ARMS.filter((a) => j1.signal_state.arms[a]?.emergency);
  const j2Emerg = ARMS.filter((a) => j2.signal_state.arms[a]?.emergency);

  const j1Greens = ARMS.filter(
    (a) => j1.signal_state.phase !== 'ALL_RED' && j1.signal_state.arms[a]?.color === 'GREEN'
  ).length;
  const j2Greens = ARMS.filter(
    (a) => j2.signal_state.phase !== 'ALL_RED' && j2.signal_state.arms[a]?.color === 'GREEN'
  ).length;
  const interlockSafe =
    j1.signal_state.interlock_verified &&
    j2.signal_state.interlock_verified &&
    j1Greens <= 1 &&
    j2Greens <= 1;

  const cd = connector.corridor_decision;
  const j1GreenLabel = cd?.j1_green || j1.signal_state.active_arm;
  const j2GreenLabel = cd?.j2_green || j2.signal_state.active_arm;
  const redCount = cd?.red_arms?.length ?? 6;

  return (
    <div
      data-testid="unified-corridor-card"
      className="flex h-full min-h-0 flex-col overflow-hidden enterprise-card"
    >
      {/* Top Unified Header */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 bg-white px-3.5 py-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
          <span className="shrink-0 rounded-md bg-blue-50 border border-blue-200/80 px-2 py-0.5 font-mono text-[11px] font-semibold text-blue-700">
            J1 ↔ J2 CORRIDOR
          </span>
          <h2 className="truncate text-[13px] font-semibold text-slate-900">
            Unified 2-Crossroad Straight Corridor Digital Twin ({connector.link_id})
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {anyVip && (
            <span
              data-testid="vip-convoy-badge"
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-900 animate-pulse"
            >
              <Lock className="h-3.5 w-3.5" />
              VIP CONVOY — ALL ARMS HELD RED
            </span>
          )}
          {anyBlocked && (
            <span
              data-testid="intersection-jam-badge"
              className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800 animate-pulse"
            >
              <AlertOctagon className="h-3.5 w-3.5" />
              INTERSECTION JAM — CLEARING MIDDLE (ALL RED)
            </span>
          )}
          {flushActive && (
            <span
              data-testid="corridor-flush-pill"
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 font-mono text-[11px] font-bold text-amber-900 animate-pulse"
            >
              CORRIDOR FLUSH ACTIVE
            </span>
          )}
          {isSpillback && (
            <span
              data-testid="spillback-hold-badge"
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-900"
            >
              SPILLBACK HOLD (
              {j2.signal_state.intersection_blocked && !j1.signal_state.intersection_blocked
                ? `J1.${connector.junction_1.arm}`
                : `J2.${connector.junction_2.arm}`}
              )
            </span>
          )}
          {(j1Emerg.length > 0 || j2Emerg.length > 0) && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 animate-pulse">
              <Siren className="h-3.5 w-3.5" />
              Priority:{' '}
              {[
                ...j1Emerg.map((a) => `J1.${a}`),
                ...j2Emerg.map((a) => `J2.${a}`),
              ].join(', ')}
            </span>
          )}
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
              interlockSafe
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-rose-200 bg-rose-50 text-rose-700'
            }`}
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            {interlockSafe ? 'Interlock OK' : 'Interlock Fault'}
          </span>
        </div>
      </div>

      {/* Continuous Unified Straight-Road SVG (J1 + Continuous Road + J2) */}
      <div className="relative flex flex-1 min-h-0 items-center justify-center overflow-hidden iccc-blueprint-bg p-2">
        <svg
          viewBox="0 0 1780 500"
          preserveAspectRatio="xMidYMid meet"
          data-testid="unified-corridor-svg"
          className="w-full h-full min-h-0 max-h-[385px] select-none rounded-xl border border-slate-200/80 bg-[#F8FAFC]"
          role="img"
          aria-label="Unified J1 and J2 Connected Straight-Road Corridor Digital Twin"
        >
          <defs>
            <clipPath id="clip-j1-corridor">
              <rect x="0" y="0" width="800" height="500" />
            </clipPath>
            <clipPath id="clip-bridge-corridor">
              <rect x="800" y="0" width="180" height="500" />
            </clipPath>
            <clipPath id="clip-j2-corridor">
              <rect x="0" y="0" width="800" height="500" />
            </clipPath>
          </defs>

          {/* Left Crossroad: J1 (Gachibowli) clipped strictly to x = 0..800 */}
          <g transform="translate(0, 0)" clipPath="url(#clip-j1-corridor)">
            <CrossroadSvgContent
              junctionId="J1"
              signalState={j1.signal_state}
              vehicles={j1.vehicles_sim}
              vehicleNodeRefs={j1VehicleRefs}
              linkedArm={connector.junction_1.arm}
              hideRoadLinkPill={true}
            />
          </g>

          {/* Right Crossroad: J2 (Cyber Towers) clipped strictly to x = 980..1780 */}
          <g transform="translate(980, 0)" clipPath="url(#clip-j2-corridor)">
            <CrossroadSvgContent
              junctionId="J2"
              signalState={j2.signal_state}
              vehicles={j2.vehicles_sim}
              vehicleNodeRefs={j2VehicleRefs}
              linkedArm={connector.junction_2.arm}
              hideRoadLinkPill={true}
              sectorLabels={[
                'SECTOR NW • CYBER TOWERS',
                'SECTOR NE • HITEC HUB',
                'SECTOR SW • MADHAPUR',
                'SECTOR SE • RAHEJA IT',
              ]}
            />
          </g>

          {/* Seamless Continuous Connecting Road Corridor clipped strictly to x = 800..980 */}
          <g data-testid="continuous-connecting-road" clipPath="url(#clip-bridge-corridor)">
            {/* Road Shoulders / Curbs */}
            <rect x="800" y={CY - HALF_ROAD - 4} width="180" height={HALF_ROAD * 2 + 8} fill="#475569" />
            {/* Continuous Medium-Slate Asphalt */}
            <rect x="800" y={CY - HALF_ROAD} width="180" height={HALF_ROAD * 2} fill="#334155" />

            {/* Subtle Corridor Flow Tint */}
            <rect
              x="800"
              y={CY - HALF_ROAD + 2}
              width="180"
              height={HALF_ROAD * 2 - 4}
              fill={isSpillback ? 'rgba(245, 158, 11, 0.08)' : 'rgba(16, 185, 129, 0.06)'}
            />

            {/* Continuous Double Yellow Median */}
            <line x1="800" y1={CY - 2} x2="980" y2={CY - 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />
            <line x1="800" y1={CY + 2} x2="980" y2={CY + 2} stroke="#FBBF24" strokeWidth="1.6" opacity="0.75" />

            {/* Continuous Dashed Lane Dividers */}
            <g stroke="#E2E8F0" strokeWidth="1.2" strokeDasharray="10 10" opacity="0.75">
              <line x1="800" y1={CY - 38} x2="980" y2={CY - 38} />
              <line x1="800" y1={CY + 38} x2="980" y2={CY + 38} />
            </g>

            {/* Bidirectional Flow Arrows on Connecting Road */}
            <g fill="rgba(226, 232, 240, 0.38)" fontSize="14" fontWeight="700" textAnchor="middle">
              <text x="890" y={CY - 33}>→</text>
              <text x="890" y={CY + 42}>←</text>
            </g>

            {/* Top Corridor Link Margin Card */}
            <g transform="translate(806, 16)">
              <rect
                x="0"
                y="0"
                width="168"
                height="142"
                rx="12"
                fill="#FFFFFF"
                stroke={isSpillback ? '#F59E0B' : '#CBD5E1'}
                strokeWidth="1.2"
              />
              <text x="84" y="28" textAnchor="middle" fill="#64748B" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
                CORRIDOR ARTERIAL
              </text>
              <text x="84" y="54" textAnchor="middle" fill="#0F172A" fontSize="12" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                J1.{connector.junction_1.arm} ⇄ J2.{connector.junction_2.arm}
              </text>
              <rect
                x="10"
                y="70"
                width="148"
                height="24"
                rx="12"
                fill={flushActive ? '#FEF3C7' : '#ECFDF5'}
                stroke={flushActive ? '#F59E0B' : '#6EE7B7'}
                strokeWidth="1"
              />
              <text
                x="84"
                y="86"
                textAnchor="middle"
                fill={flushActive ? '#92400E' : '#047857'}
                fontSize="9"
                fontWeight="800"
                fontFamily="JetBrains Mono, monospace"
              >
                {flushActive ? 'CORRIDOR FLUSH ACTIVE' : 'GREEN WAVE SYNCED'}
              </text>
              <text x="84" y="118" textAnchor="middle" fill="#475569" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
                OFFSET: {connector.travel_offset_sec}s • {connector.effective_first} FIRST
              </text>
            </g>

            {/* Bottom 8-Signal Corridor Telemetry Margin Card */}
            <g transform="translate(806, 342)">
              <rect x="0" y="0" width="168" height="142" rx="12" fill="#FFFFFF" stroke="#CBD5E1" strokeWidth="1.2" />
              <text x="84" y="28" textAnchor="middle" fill="#64748B" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
                8-SIGNAL AI ARBITRATION
              </text>
              <text x="84" y="54" textAnchor="middle" fill="#059669" fontSize="12" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                J1:{j1GreenLabel} | J2:{j2GreenLabel}
              </text>
              <text x="84" y="78" textAnchor="middle" fill="#DC2626" fontSize="10" fontWeight="700" fontFamily="JetBrains Mono, monospace">
                {redCount} ARMS HELD RED
              </text>
              <rect x="14" y="94" width="140" height="24" rx="8" fill="#F1F5F9" stroke="#CBD5E1" strokeWidth="1" />
              <text x="84" y="110" textAnchor="middle" fill="#1E293B" fontSize="9.5" fontWeight="800" fontFamily="JetBrains Mono, monospace">
                LINK VEHICLES: {bridgeVehicles.length}
              </text>
            </g>
          </g>

          {/* Live 60 FPS Bridge Vehicles Driving Seamlessly Across x=800..980 (unclipped seam) */}
          <g data-testid="bridge-vehicles-layer">
            {bridgeVehicles.map((bv) => {
              const init = computeBridgeVehicleTransform(
                bv.id,
                bv.dir,
                bv.lane,
                bv.progress
              );
              return (
                <g
                  key={bv.id}
                  ref={(el) => {
                    if (el) bridgeVehicleRefs.current.set(bv.id, el);
                    else bridgeVehicleRefs.current.delete(bv.id);
                  }}
                  transform={`translate(${init.x.toFixed(2)}, ${init.y.toFixed(2)}) rotate(${init.angle})`}
                >
                  <VehicleGlyph type={bv.type} isEmergency={bv.is_emergency} />
                </g>
              );
            })}
          </g>
        </svg>
      </div>

      {/* Unified Footer Strip: J1 & J2 Live Phase + Bridge Flow Summary */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-slate-50/80 px-3.5 py-1.5 font-mono text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-500">
            <strong className="text-blue-700">J1</strong> PCU:{' '}
            <strong className="text-slate-900">{j1.total_pcu.toFixed(1)}</strong> • Veh:{' '}
            <strong className="text-slate-900">{j1.total_vehicles}</strong>
          </span>
          <span className="font-semibold text-emerald-700">
            ({j1.decision.trigger || j1.decision.mode}: {j1.decision.last_decision.green_arm}{' '}
            {j1.decision.last_decision.duration_sec}s)
          </span>
        </div>

        <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-semibold text-blue-700">
          Connecting Road: {bridgeVehicles.length} active vehicles
        </span>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-500">
            <strong className="text-indigo-700">J2</strong> PCU:{' '}
            <strong className="text-slate-900">{j2.total_pcu.toFixed(1)}</strong> • Veh:{' '}
            <strong className="text-slate-900">{j2.total_vehicles}</strong>
          </span>
          <span className="font-semibold text-emerald-700">
            ({j2.decision.trigger || j2.decision.mode}: {j2.decision.last_decision.green_arm}{' '}
            {j2.decision.last_decision.duration_sec}s)
          </span>
        </div>
      </div>
    </div>
  );
};

export const IntersectionCanvas: React.FC<IntersectionCanvasProps> = ({
  junctionId = 'J1',
  junctionTitle,
  signalState,
  vehicles,
  cameraFeeds,
  cameraDropSimulated,
  videoSource,
  showCameras = true,
  compact = false,
  linkedArm = null,
  isPriorityFirst = false,
}) => {
  const [expandedArm, setExpandedArm] = useState<ArmId | null>(null);
  const vehicleNodeRefs = useVehicleInterpolation(vehicles, signalState);

  const greenArmsCount = useMemo(
    () =>
      ARMS.filter((arm) => signalState.phase !== 'ALL_RED' && signalState.arms[arm]?.color === 'GREEN')
        .length,
    [signalState]
  );
  const interlockSafe = signalState.interlock_verified && greenArmsCount <= 1;
  const isAllRed = signalState.phase === 'ALL_RED';
  const vipActive = Boolean(signalState.vip_active);
  const intersectionBlocked = Boolean(signalState.intersection_blocked);
  const dualAmbulanceQueue = useMemo(
    () => (signalState.dual_ambulance_queue ?? []).filter(Boolean),
    [signalState.dual_ambulance_queue]
  );

  const emergencyArms = useMemo(
    () => ARMS.filter((arm) => signalState.arms[arm]?.emergency),
    [signalState]
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      {/* Top 4-Way Crossroad Panel */}
      <div className="relative flex flex-1 min-h-0 flex-col overflow-hidden enterprise-card">
        {/* Top Overlay Bar inside Crossroad */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 bg-white px-3.5 py-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
            <span className="shrink-0 rounded-md bg-blue-50 border border-blue-200/80 px-2 py-0.5 font-mono text-[11px] font-semibold text-blue-700">
              {junctionId}
            </span>
            <h2 className="truncate text-[13px] font-semibold text-slate-900">
              {junctionTitle || 'Live 4-Way Crossroad Digital Twin'}
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {vipActive && (
              <span
                data-testid="vip-convoy-badge"
                className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-900 animate-pulse"
              >
                <Lock className="h-3.5 w-3.5" />
                VIP CONVOY — ALL ARMS HELD RED
              </span>
            )}
            {intersectionBlocked && (
              <span
                data-testid="intersection-jam-badge"
                className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800 animate-pulse"
              >
                <AlertOctagon className="h-3.5 w-3.5" />
                INTERSECTION JAM — CLEARING MIDDLE (ALL RED)
              </span>
            )}
            {isPriorityFirst && (
              <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                First Priority
              </span>
            )}
            {linkedArm && (
              <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700">
                Link: {linkedArm}
              </span>
            )}
            {emergencyArms.length > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 animate-pulse">
                <Siren className="h-3.5 w-3.5" />
                Priority: {emergencyArms.join(', ')}
              </span>
            )}
            {dualAmbulanceQueue.length > 1 && (
              <span
                data-testid="dual-ambulance-badge"
                className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-rose-700"
              >
                Dual Amb: {dualAmbulanceQueue.map((a) => a.slice(0, 1)).join(' → ')}
              </span>
            )}
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                interlockSafe
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : 'border-rose-200 bg-rose-50 text-rose-700'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {interlockSafe ? 'Interlock OK' : 'Interlock Fault'}
            </span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
              Next: <strong className="text-slate-900">{signalState.next_planned_arm || 'AUTO'}</strong>
            </span>
          </div>
        </div>

        {/* SVG Crossroad Canvas */}
        <div
          className={`relative flex flex-1 min-h-0 items-center justify-center overflow-hidden iccc-blueprint-bg ${
            compact ? 'p-1.5' : 'p-2.5'
          }`}
        >
          <svg
            viewBox="0 0 800 500"
            preserveAspectRatio="xMidYMid meet"
            className={`w-full h-full min-h-0 ${
              compact ? 'max-h-[275px]' : showCameras ? 'max-h-[430px]' : 'max-h-[600px]'
            } select-none rounded-xl border border-slate-200/80 bg-[#F8FAFC]`}
            role="img"
            aria-label={`${junctionId} 4-Way Traffic Intersection Live Digital Twin`}
          >
            <CrossroadSvgContent
              junctionId={junctionId}
              signalState={signalState}
              vehicles={vehicles}
              vehicleNodeRefs={vehicleNodeRefs}
              linkedArm={linkedArm}
            />
          </svg>
        </div>
      </div>

      {/* Bottom: 4-Column Edge CCTV Feeds Strip (evenly aligned under crossroad) */}
      {showCameras && (
        <div className="shrink-0 enterprise-card p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Camera className="h-4 w-4 text-slate-700" />
              <h3 className="text-xs font-semibold text-slate-900">
                DPDP CCTV Thumbnails
              </h3>
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                <Lock className="h-3 w-3" />
                DPDP Masked
              </span>
            </div>
            <span className="font-mono text-[11px] text-slate-500">
              {videoSource || 'synthetic_indian_traffic'}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
            {ARMS.map((arm) => {
              const armData = signalState.arms[arm];
              const feedUrl = cameraFeeds[arm];
              const cameraDropped = !armData.camera_ok || (cameraDropSimulated && !feedUrl);
              const effectiveColor = isAllRed ? 'RED' : armData.color;

              return (
                <div
                  key={arm}
                  className={`group relative overflow-hidden rounded-xl border bg-white transition ${
                    armData.emergency
                      ? 'border-rose-300 shadow-sm'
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
                        alt={`${arm} arm privacy-masked camera feed`}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full w-full flex-col items-center justify-center gap-1 bg-slate-800 p-2 text-center">
                        {cameraDropped ? (
                          <>
                            <CameraOff className="h-5 w-5 text-rose-400 animate-pulse" />
                            <span className="font-mono text-[11px] font-bold tracking-wider text-rose-200">
                              NO SIGNAL
                            </span>
                          </>
                        ) : (
                          <>
                            <Camera className="h-5 w-5 text-slate-400 animate-pulse" />
                            <span className="font-mono text-[11px] text-slate-300">
                              SYNCING...
                            </span>
                          </>
                        )}
                      </div>
                    )}

                    {/* Top Overlay Row */}
                    <div className="absolute inset-x-1.5 top-1.5 flex items-center justify-between gap-1">
                      <div className="flex min-w-0 items-center gap-1 rounded-md bg-white/95 px-1.5 py-0.5 shadow-sm">
                        <span
                          className={`h-2 w-2 shrink-0 rounded-full ${
                            effectiveColor === 'GREEN'
                              ? 'bg-emerald-500'
                              : effectiveColor === 'YELLOW'
                                ? 'bg-amber-500'
                                : 'bg-rose-500'
                          }`}
                        />
                        <span className="truncate font-mono text-[11px] font-bold text-slate-900">
                          {arm}
                        </span>
                      </div>

                      <div className="flex shrink-0 items-center gap-1">
                        {!cameraDropped && (
                          <span
                            title="DPDP Privacy Masked"
                            className="rounded bg-emerald-50/95 border border-emerald-200 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-700"
                          >
                            DPDP
                          </span>
                        )}
                        {feedUrl && !cameraDropped && (
                          <button
                            type="button"
                            onClick={() => setExpandedArm(arm)}
                            className="rounded bg-white/90 p-1 text-slate-700 opacity-90 transition hover:bg-white hover:text-slate-900 group-hover:opacity-100"
                            title={`Inspect ${arm} privacy-masked camera feed`}
                          >
                            <Maximize2 className="h-3 w-3" />
                          </button>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Legible Bottom Metrics Bar */}
                  <div className="flex items-center justify-between border-t border-slate-200/80 bg-slate-50 px-2.5 py-1.5 font-mono text-xs">
                    <div className="flex items-center gap-1.5">
                      <span className="text-slate-500">PCU</span>
                      <span className="font-bold text-slate-900">{armData.pcu.toFixed(1)}</span>
                      <span className="text-slate-300">|</span>
                      <span className="font-semibold text-slate-900">Q:{armData.queued_vehicles}</span>
                    </div>
                    <div className="flex items-center gap-1">
                      {armData.skips > 0 && (
                        <span className="rounded bg-amber-50 border border-amber-200 px-1 text-[10px] font-bold text-amber-700">
                          S:{armData.skips}
                        </span>
                      )}
                      {armData.emergency && (
                        <AlertOctagon className="h-3.5 w-3.5 text-rose-600 animate-pulse" />
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Lightbox Modal to inspect Privacy-Masked Camera Frame up close */}
      {expandedArm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm"
          onClick={() => setExpandedArm(null)}
        >
          <div
            className="w-full max-w-2xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
              <div className="flex items-center gap-2">
                <Lock className="h-4 w-4 text-emerald-600" />
                <span className="text-sm font-semibold text-slate-900">
                  {expandedArm} Arm — DPDP Privacy-Masked Feed
                </span>
              </div>
              <button
                type="button"
                onClick={() => setExpandedArm(null)}
                className="rounded-lg border border-slate-200 bg-slate-50 p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="bg-slate-950 p-2">
              {cameraFeeds[expandedArm] ? (
                <img
                  src={cameraFeeds[expandedArm]}
                  alt={`${expandedArm} expanded feed`}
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
                2W: {signalState.arms[expandedArm].counts.two_wheeler} • Auto:{' '}
                {signalState.arms[expandedArm].counts.auto_rickshaw} • Car:{' '}
                {signalState.arms[expandedArm].counts.car} • Bus:{' '}
                {signalState.arms[expandedArm].counts.bus} • Amb:{' '}
                {signalState.arms[expandedArm].counts.ambulance}
              </span>
              <span className="font-semibold text-emerald-700">
                GaussianBlur Plate/Face Redaction Active
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
