"""FastAPI entrypoint, 10 FPS simulation/NPU loop, 500ms failover watchdog, REST APIs, and WebSocket telemetry."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import inspect
import json
import logging
import random
import time
from typing import Any

import cv2
from fastapi import Body, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.config import (
    ARMS,
    JUNCTION_2_ID,
    JUNCTION_2_NAME,
    JUNCTION_ID,
    JUNCTION_NAME,
    OPPOSITE_ARM,
    RBAC_ROLES,
    SAMPLE_VIDEOS_DIR,
    SCENARIO_IDS,
    get_role_permissions,
)
from app.db.database import (
    async_get_phase_decisions,
    async_log_audit,
    async_log_phase_decision,
    get_active_profile,
    get_audit_logs,
    init_db,
    load_profile_configs,
    log_audit,
    save_profile_config,
    set_active_profile,
)
from app.engine.corridor_connector import CorridorConnector
from app.engine.failover_manager import FailoverManager
from app.engine.signal_fsm import SignalFSM
from app.engine.simulator import TrafficSimulator
from app.ml.mlx_vlm_brain import MLXVLMBrain
from app.ml.npu_detector import NPUVehicleDetector

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("telangana.iccc")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _encode_jpeg_data_url(frame_bgr: Any) -> str:
    ok, buf = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
    if not ok:
        return ""
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _check_mlx_metal() -> bool:
    try:
        import mlx.core as mx  # type: ignore

        return bool(mx.metal.is_available())
    except Exception:
        return False


class ScenarioRequest(BaseModel):
    role: str | None = None
    arm: str | None = None
    junction: str | None = None


class ProfileSelectRequest(BaseModel):
    profile_id: str
    role: str | None = None


class ConfigUpdateRequest(BaseModel):
    vlm_threshold: int | None = Field(default=None, ge=1, le=50)
    default_green: int | None = Field(default=None, ge=10, le=45)
    min_green: int | None = Field(default=None, ge=5, le=45)
    max_green: int | None = Field(default=None, ge=10, le=60)
    max_skips: int | None = Field(default=None, ge=1, le=10)
    yellow_sec: int | None = Field(default=None, ge=2, le=10)
    all_red_sec: int | None = Field(default=None, ge=1, le=5)
    yolo_poll_sec: int | None = Field(default=None, ge=2, le=15)
    lookahead_sec: int | None = Field(default=None, ge=5, le=20)
    ambulance_post_clear_sec: int | None = Field(default=None, ge=2, le=15)
    profile_id: str | None = None
    role: str | None = None


class PerSignalDecideRequest(BaseModel):
    trigger: str = "MANUAL_VLM_QUERY"
    apply: bool = False
    simulate_stall: bool | None = None
    tied_arms: list[str] | None = None
    role: str | None = None


class ForceGreenRequest(BaseModel):
    arm: str
    duration_sec: int = Field(default=25, ge=5, le=120)
    junction_id: str = "J1"
    role: str | None = None


class ConnectorUpdateRequest(BaseModel):
    connected: bool | None = None
    j1_arm: str | None = None
    j2_arm: str | None = None
    priority_mode: str | None = None
    travel_offset_sec: int | None = Field(default=None, ge=3, le=60)
    green_wave_active: bool | None = None
    spillback_guard: bool | None = None
    role: str | None = None


class ConnectorAskLLMRequest(BaseModel):
    apply: bool = False
    role: str | None = None


class EngineRuntime:
    """Holds live runtime state shared across FastAPI endpoints and WebSocket broadcasters."""

    def __init__(self) -> None:
        self.profiles: dict[str, dict[str, Any]] = {}
        self.active_profile: str = "IT_CORRIDOR_PEAK"
        self.simulator: TrafficSimulator | None = None
        self.signal_fsm: SignalFSM | None = None
        self.simulator_j2: TrafficSimulator | None = None
        self.signal_fsm_j2: SignalFSM | None = None
        self.connector: CorridorConnector = CorridorConnector()
        self.failover_manager: FailoverManager | None = None
        self.detector: NPUVehicleDetector | None = None
        self.vlm_brain: MLXVLMBrain | None = None

        self.npu_compute_unit: str = "M4 Apple Neural Engine (ANE)"
        self.npu_latency_ms: float = 0.0
        self.mlx_metal_active: bool = False
        self.measured_fps: float = 10.0

        self.no_signal_data_urls: dict[str, str] = {}
        self.j2_no_signal_data_urls: dict[str, str] = {}
        self.latest_telemetry: dict[str, Any] = {}
        self.decision_history: deque[dict[str, Any]] = deque(maxlen=12)
        self._decision_seq: int = 1
        self._sim_tick_count: int = 0
        self._j1_last_arm_stats: dict[str, dict[str, Any]] = {}
        self._j2_last_arm_stats: dict[str, dict[str, Any]] = {}
        self._j1_last_frames_bgr: dict[str, Any] = {}
        self._j2_last_frames_bgr: dict[str, Any] = {}
        self._j2_last_camera_feeds: dict[str, str] = {}
        self._prev_vip_alert: bool = False
        self._prev_jam_alert: bool = False
        self._prev_spillback_alert: bool = False
        self._last_blocked_junction: str | None = None
        self._last_corridor_arb_at: float = 0.0
        self._handed_off_ambulance_ids: set[str] = set()
        self._ignored_non_corridor_amb_ids: set[str] = set()

        self._showcase_cap: Any = None
        self._showcase_frame_idx: int = 0
        self._showcase_total_frames: int = 0
        self._showcase_lock = asyncio.Lock()

        self.ws_clients: dict[WebSocket, asyncio.Queue[str]] = {}
        self._tasks: list[asyncio.Task[Any]] = []
        self._stop_event = asyncio.Event()
        self._state_lock = asyncio.Lock()

    def record_decision(self, entry: dict[str, Any]) -> None:
        """Append a phase decision from J1 or J2 into the bounded decision_history buffer."""
        item = dict(entry)
        item["id"] = f"DEC-{self._decision_seq:04d}"
        self._decision_seq += 1
        self.decision_history.appendleft(item)

    def resolve_role(self, body_role: str | None, header_role: str | None, default: str = "Super Admin") -> str:
        return (body_role or header_role or default).strip()

    def enforce_permission(self, role: str, perm_key: str, action_label: str) -> dict[str, Any]:
        perms = get_role_permissions(role)
        if perms is None:
            log_audit(role, f"DENIED_{action_label}", f"Unknown RBAC role '{role}'")
            raise HTTPException(status_code=403, detail=f"Unknown RBAC role: {role}")
        if not perms.get(perm_key, False):
            log_audit(role, f"DENIED_{action_label}", f"Role '{role}' lacks '{perm_key}'")
            raise HTTPException(
                status_code=403,
                detail=f"RBAC permission denied: role '{role}' does not have '{perm_key}'.",
            )
        return perms

    def _run_npu_batch(
        self,
        frames_bgr: dict[str, Any],
        hints_by_arm: dict[str, list[dict[str, Any]]],
    ) -> dict[str, dict[str, Any]]:
        assert self.detector is not None
        results: dict[str, dict[str, Any]] = {}
        for arm in ARMS:
            frame = frames_bgr.get(arm)
            if frame is None:
                continue
            hints = hints_by_arm.get(arm, [])
            results[arm] = self.detector.detect_and_mask(arm, frame, hints)
        return results

    @staticmethod
    def _assemble_arm_stats(
        det_results: dict[str, dict[str, Any]],
        camera_ok: dict[str, bool],
        sim_stats: dict[str, dict[str, Any]],
        no_signal_urls: dict[str, str],
    ) -> tuple[dict[str, dict[str, Any]], dict[str, str], list[float]]:
        arm_stats: dict[str, dict[str, Any]] = {}
        camera_feeds: dict[str, str] = {}
        latencies: list[float] = []

        for arm in ARMS:
            if not camera_ok[arm] or arm not in det_results:
                camera_feeds[arm] = no_signal_urls.get(arm, "")
                arm_stats[arm] = {
                    "queued_vehicles": 0,
                    "pcu": 0.0,
                    "counts": {
                        "two_wheeler": 0,
                        "auto_rickshaw": 0,
                        "car": 0,
                        "bus": 0,
                        "ambulance": 0,
                    },
                    "emergency": False,
                    "max_emergency_proximity": 0.0,
                    "detections": [],
                    "camera_ok": False,
                }
            else:
                det = det_results[arm]
                camera_feeds[arm] = det.get("masked_jpeg_b64", "")
                lat = float(det.get("inference_ms", 0.0))
                latencies.append(lat)
                sim_arm = sim_stats[arm]
                counts = det.get("counts_by_type") or sim_arm["counts"]
                vcount = int(det.get("vehicle_count", sim_arm["queued_vehicles"]))
                pcu = float(det.get("pcu_score", sim_arm["pcu"]))
                emerg = bool(det.get("emergency_detected", False) or sim_arm["emergency"])
                arm_stats[arm] = {
                    "queued_vehicles": vcount,
                    "pcu": round(pcu, 2),
                    "counts": counts,
                    "emergency": emerg,
                    "max_emergency_proximity": round(float(det.get("max_emergency_proximity", 0.0)), 4),
                    "detections": list(det.get("detections", [])),
                    "camera_ok": True,
                }
        return arm_stats, camera_feeds, latencies

    async def step_once(self, dt: float = 0.1) -> dict[str, Any]:
        """Run one 10Hz dual-junction simulation, M4 NPU detection/masking, FSM, connector, and telemetry cycle."""
        assert self.simulator is not None
        assert self.signal_fsm is not None
        assert self.simulator_j2 is not None
        assert self.signal_fsm_j2 is not None
        assert self.failover_manager is not None

        async with self._state_lock:
            tick_idx = self._sim_tick_count
            self._sim_tick_count += 1

            # --- Junction 1 (10 FPS NPU + FSM) ---
            arm_colors = self.signal_fsm.current_arm_colors()
            sim_out = self.simulator.step(dt=dt, signal_colors=arm_colors)
            frames_bgr = sim_out["frames_bgr"]
            hints_by_arm = sim_out["hints_by_arm"]
            camera_ok = sim_out["camera_ok"]
            sim_stats = sim_out["arm_queue_stats"]

            self.failover_manager.update_camera_heartbeat(camera_ok)

            # Fast-path camera drop (>3s) & recovery check so 10Hz telemetry updates right at 3.0-3.1s
            if (
                self.simulator.camera_drop_simulated
                and self.simulator.camera_drop_elapsed_sec > self.failover_manager.camera_drop_sec
                and self.failover_manager.active_tier != "TIER_3"
            ) or (
                not self.simulator.camera_drop_simulated
                and self.failover_manager.active_tier == "TIER_3"
            ):
                await self.failover_manager.evaluate(
                    simulator=self.simulator,
                    vlm_brain=self.vlm_brain,
                    signal_fsm=self.signal_fsm,
                    force_vlm_probe=False,
                )

            # Run CoreML ANE detection + DPDP privacy masking off the event loop
            det_results = await asyncio.to_thread(self._run_npu_batch, frames_bgr, hints_by_arm)
            for det in det_results.values():
                if det.get("compute_unit"):
                    self.npu_compute_unit = str(det["compute_unit"])
            arm_stats, camera_feeds, latencies = self._assemble_arm_stats(
                det_results, camera_ok, sim_stats, self.no_signal_data_urls
            )
            self._j1_last_arm_stats = arm_stats
            self._j1_last_frames_bgr = frames_bgr

            if latencies:
                self.npu_latency_ms = round(sum(latencies) / len(latencies), 2)

            vehicles_sim = self.simulator.sync_with_detections(arm_stats, arm_colors)

            anti_grid_ctrl = self.connector.anti_gridlock_controls() if self.connector.connected else {}
            j2_jam_pending = bool(self.signal_fsm_j2.intersection_blocked or self.simulator_j2.jam_active)
            j1_spillback_arm = (
                self.connector.j1_arm
                if (self.connector.connected and j2_jam_pending)
                else anti_grid_ctrl.get("j1_hold_arm")
            )
            j1_flush_arm = None if (j2_jam_pending or bool(sim_out.get("junction_blocked", False))) else anti_grid_ctrl.get("j1_flush_arm")
            fsm_out = await self.signal_fsm.step(
                dt=dt,
                arm_stats=arm_stats,
                frames_bgr=frames_bgr,
                active_tier=self.failover_manager.active_tier,
                vlm_brain=self.vlm_brain,
                vlm_stall_simulated=self.simulator.vlm_stall_simulated,
                failover_manager=self.failover_manager,
                active_scenario=self.simulator.active_scenario,
                ambulance_progress=sim_out.get("ambulance_progress"),
                vip_active=self.simulator.vip_corridor_active,
                junction_blocked=bool(sim_out.get("junction_blocked", False)),
                spillback_hold_arm=j1_spillback_arm,
                corridor_flush_arm=j1_flush_arm,
                jam_hold_remaining_sec=float(sim_out.get("jam_hold_remaining_sec", 0.0)),
                jam_clearing=bool(sim_out.get("jam_clearing", False)),
                jam_blocked_arm=sim_out.get("jam_blocked_arm"),
            )

            # Emit operational alerts for VIP Convoy Hold transitions
            vip_now = bool(self.signal_fsm.vip_active)
            if vip_now and not self._prev_vip_alert:
                self.failover_manager._add_alert(
                    tier=self.failover_manager.active_tier,
                    severity="critical",
                    message="VIP CONVOY PRIORITY — ALL 4 ARMS HELD RED",
                )
            elif not vip_now and self._prev_vip_alert:
                self.failover_manager._add_alert(
                    tier=self.failover_manager.active_tier,
                    severity="healthy",
                    message="VIP CONVOY HOLD CLEARED — AUTONOMOUS SIGNAL CONTROL RESUMED",
                )
            self._prev_vip_alert = vip_now

            # --- Corridor Ambulance Handoff Evaluation (J1 -> J2) ---
            handoff_triggered = False
            if self.connector.connected:
                for amb in sim_out.get("active_ambulances", []):
                    aid = str(amb.get("id", ""))
                    a_arm = str(amb.get("arm", ""))
                    a_prog = float(amb.get("progress", 0.0))
                    if self.connector.is_corridor_arm(a_arm):
                        if a_prog >= 0.56 and aid not in self._handed_off_ambulance_ids:
                            self._handed_off_ambulance_ids.add(aid)
                            handoff_triggered = True
                            self.simulator_j2.spawn_corridor_ambulance(
                                arm=self.connector.j2_arm,
                                progress=0.14,
                            )
                            _, handoff_msg = self.connector.evaluate_j1_ambulance_handoff(a_arm, aid)
                            logger.info(handoff_msg)
                            self.failover_manager._add_alert(
                                tier=self.failover_manager.active_tier,
                                severity="degraded",
                                message=handoff_msg,
                            )
                            try:
                                asyncio.get_running_loop().create_task(
                                    async_log_audit("Corridor Connector", "CORRIDOR_AMBULANCE_HANDOFF", handoff_msg)
                                )
                            except RuntimeError:
                                pass
                    else:
                        if aid not in self._ignored_non_corridor_amb_ids:
                            self._ignored_non_corridor_amb_ids.add(aid)
                            _, ignore_msg = self.connector.evaluate_j1_ambulance_handoff(a_arm, aid)
                            logger.info(ignore_msg)
                            self.failover_manager._add_alert(
                                tier=self.failover_manager.active_tier,
                                severity="healthy",
                                message=ignore_msg,
                            )
                            try:
                                asyncio.get_running_loop().create_task(
                                    async_log_audit("Corridor Connector", "NON_CORRIDOR_AMBULANCE_IGNORED", ignore_msg)
                                )
                            except RuntimeError:
                                pass

            # --- Junction 2 (10 FPS physics/FSM + 5 FPS M4 ANE NPU inference) ---
            j2_colors = self.signal_fsm_j2.current_arm_colors()
            j2_sim_out = self.simulator_j2.step(dt=dt, signal_colors=j2_colors)
            j2_frames_bgr = j2_sim_out["frames_bgr"]
            j2_hints = j2_sim_out["hints_by_arm"]
            j2_cam_ok = j2_sim_out["camera_ok"]
            j2_sim_stats = j2_sim_out["arm_queue_stats"]

            j2_emerg_changed = any(
                j2_sim_stats[a]["emergency"] != self._j2_last_arm_stats.get(a, {}).get("emergency", False)
                for a in ARMS
            )
            run_j2_npu = (tick_idx % 2 == 0) or (not self._j2_last_arm_stats) or handoff_triggered or j2_emerg_changed
            if run_j2_npu:
                j2_det_results = await asyncio.to_thread(self._run_npu_batch, j2_frames_bgr, j2_hints)
                j2_arm_stats, j2_camera_feeds, _ = self._assemble_arm_stats(
                    j2_det_results, j2_cam_ok, j2_sim_stats, self.j2_no_signal_data_urls
                )
                self._j2_last_arm_stats = j2_arm_stats
                self._j2_last_camera_feeds = j2_camera_feeds
            else:
                j2_arm_stats = {
                    arm: dict(self._j2_last_arm_stats[arm])
                    if j2_cam_ok[arm]
                    else {
                        "queued_vehicles": 0,
                        "pcu": 0.0,
                        "counts": {"two_wheeler": 0, "auto_rickshaw": 0, "car": 0, "bus": 0, "ambulance": 0},
                        "emergency": False,
                        "max_emergency_proximity": 0.0,
                        "detections": [],
                        "camera_ok": False,
                    }
                    for arm in ARMS
                }
                j2_camera_feeds = {
                    arm: self._j2_last_camera_feeds.get(arm, "")
                    if j2_cam_ok[arm]
                    else self.j2_no_signal_data_urls.get(arm, "")
                    for arm in ARMS
                }

            j2_vehicles_sim = self.simulator_j2.sync_with_detections(j2_arm_stats, j2_colors)
            self._j2_last_frames_bgr = j2_frames_bgr

            j1_jam_active_now = bool(self.signal_fsm.intersection_blocked)
            j2_jam_active_now = bool(j2_sim_out.get("junction_blocked", False))
            j2_spillback_arm = (
                self.connector.j2_arm
                if (self.connector.connected and j1_jam_active_now)
                else anti_grid_ctrl.get("j2_hold_arm")
            )
            j2_flush_arm = None if (j1_jam_active_now or j2_jam_active_now) else anti_grid_ctrl.get("j2_flush_arm")

            j2_fsm_out = await self.signal_fsm_j2.step(
                dt=dt,
                arm_stats=j2_arm_stats,
                frames_bgr=j2_frames_bgr,
                active_tier=self.failover_manager.active_tier,
                vlm_brain=self.vlm_brain,
                vlm_stall_simulated=self.simulator_j2.vlm_stall_simulated,
                failover_manager=None,
                active_scenario=self.simulator_j2.active_scenario,
                ambulance_progress=j2_sim_out.get("ambulance_progress"),
                vip_active=self.simulator_j2.vip_corridor_active,
                junction_blocked=j2_jam_active_now,
                spillback_hold_arm=j2_spillback_arm,
                corridor_flush_arm=j2_flush_arm,
                jam_hold_remaining_sec=float(j2_sim_out.get("jam_hold_remaining_sec", 0.0)),
                jam_clearing=bool(j2_sim_out.get("jam_clearing", False)),
                jam_blocked_arm=j2_sim_out.get("jam_blocked_arm"),
            )

            j1_jam_now = bool(self.signal_fsm.intersection_blocked)
            j2_jam_now = bool(self.signal_fsm_j2.intersection_blocked)
            jam_now = j1_jam_now or j2_jam_now
            if jam_now and not self._prev_jam_alert:
                blocked_label = "J1 & J2" if (j1_jam_now and j2_jam_now) else ("J2" if j2_jam_now else "J1")
                self.failover_manager._add_alert(
                    tier=self.failover_manager.active_tier,
                    severity="critical",
                    message=f"INTERSECTION JAM DETECTED — ALL-RED MIDDLE CLEARANCE ({blocked_label})",
                )
            elif not jam_now and self._prev_jam_alert:
                self.failover_manager._add_alert(
                    tier=self.failover_manager.active_tier,
                    severity="healthy",
                    message="INTERSECTION MIDDLE CLEARED — RESUMING AUTONOMOUS AI CONTROL",
                )
            self._prev_jam_alert = jam_now

            spillback_now = bool(
                self.connector.connected
                and (
                    (j1_jam_now and j2_spillback_arm is not None)
                    or (j2_jam_now and j1_spillback_arm is not None)
                )
            )
            if spillback_now and not self._prev_spillback_alert:
                if j1_jam_now:
                    sb_msg = (
                        f"CORRIDOR SPILLBACK HOLD: J1 jammed — holding J2.{j2_spillback_arm} RED "
                        "while serving J2 cross-traffic."
                    )
                else:
                    sb_msg = (
                        f"CORRIDOR SPILLBACK HOLD: J2 jammed — holding J1.{j1_spillback_arm} RED "
                        "while serving J1 cross-traffic."
                    )
                self.failover_manager._add_alert(
                    tier=self.failover_manager.active_tier,
                    severity="degraded",
                    message=sb_msg,
                )
            self._prev_spillback_alert = spillback_now

            failover_info = self.failover_manager.status_payload()
            kpis = self.signal_fsm.compute_kpis(
                simulator=self.simulator,
                active_tier=failover_info["active_tier"],
            )
            j2_kpis = self.signal_fsm_j2.compute_kpis(
                simulator=self.simulator_j2,
                active_tier=failover_info["active_tier"],
            )

            # Advance physical corridor bridge vehicles (J1.EAST <-> J2.WEST) before serializing connector
            self.connector.step_bridge_vehicles(
                dt=dt,
                j1_exited=sim_out.get("exited_by_arm"),
                j2_exited=j2_sim_out.get("exited_by_arm"),
                j1_jammed=j1_jam_now,
                j2_jammed=j2_jam_now,
                sim_j1=self.simulator,
                sim_j2=self.simulator_j2,
            )
            # Refresh vehicle snapshots after bridge arrival injection so J1/J2 seams have zero 1-tick gap
            vehicles_sim = self.simulator.get_vehicles_sim()
            j2_vehicles_sim = self.simulator_j2.get_vehicles_sim()

            # --- 2-Crossroad Corridor Connector Coordination + 8-Signal LLM Arbitration ---
            anti_flush_now = bool(
                self.connector.connected and (anti_grid_ctrl.get("j1_flush_arm") or anti_grid_ctrl.get("j2_flush_arm"))
            )
            now_mono = time.monotonic()
            need_arb = (
                self._last_corridor_arb_at == 0.0
                or (now_mono - self._last_corridor_arb_at) >= 1.0
                or handoff_triggered
                or j2_emerg_changed
                or (spillback_now or anti_flush_now) != (self.connector.sync_status == "SPILLBACK_HOLD")
            )
            if need_arb:
                await self.connector.arbitrate_8_signals(
                    j1_stats=arm_stats,
                    j2_stats=j2_arm_stats,
                    j1_last_5=list(self.signal_fsm.last_5_signals),
                    j2_last_5=list(self.signal_fsm_j2.last_5_signals),
                    j1_fsm=self.signal_fsm,
                    j2_fsm=self.signal_fsm_j2,
                    vlm_brain=self.vlm_brain,
                    current_timestamp=_utc_iso(),
                    simulate_stall=self.simulator.vlm_stall_simulated,
                )
                self._last_corridor_arb_at = now_mono

            connector_state = self.connector.step(
                j1_fsm=self.signal_fsm,
                j2_fsm=self.signal_fsm_j2,
                j1_stats=arm_stats,
                j2_stats=j2_arm_stats,
                active_tier=failover_info["active_tier"],
            )

            vlm_model = getattr(self.vlm_brain, "model_id", "mlx-community/Qwen3-VL-4B-Instruct-4bit")
            vlm_status = getattr(self.vlm_brain, "status", "initializing")

            j1_total_pcu = round(sum(float(arm_stats[a]["pcu"]) for a in ARMS), 2)
            j1_total_veh = sum(int(arm_stats[a]["queued_vehicles"]) for a in ARMS)
            j2_total_pcu = round(sum(float(j2_arm_stats[a]["pcu"]) for a in ARMS), 2)
            j2_total_veh = sum(int(j2_arm_stats[a]["queued_vehicles"]) for a in ARMS)

            junctions_payload = {
                "J1": {
                    "id": "J1",
                    "junction_id": "J1",
                    "junction_code": JUNCTION_ID,
                    "name": JUNCTION_NAME,
                    "junction_name": JUNCTION_NAME,
                    "signal_state": fsm_out["signal_state"],
                    "vehicles_sim": vehicles_sim,
                    "decision": fsm_out["decision"],
                    "per_signal_endpoints": self.signal_fsm.per_signal_endpoints,
                    "camera_feeds": camera_feeds,
                    "kpis": kpis,
                    "total_pcu": j1_total_pcu,
                    "total_vehicles": j1_total_veh,
                },
                "J2": {
                    "id": "J2",
                    "junction_id": "J2",
                    "junction_code": JUNCTION_2_ID,
                    "name": JUNCTION_2_NAME,
                    "junction_name": JUNCTION_2_NAME,
                    "signal_state": j2_fsm_out["signal_state"],
                    "vehicles_sim": j2_vehicles_sim,
                    "decision": j2_fsm_out["decision"],
                    "per_signal_endpoints": self.signal_fsm_j2.per_signal_endpoints,
                    "camera_feeds": j2_camera_feeds,
                    "kpis": j2_kpis,
                    "total_pcu": j2_total_pcu,
                    "total_vehicles": j2_total_veh,
                },
            }

            scenario_payload = self.simulator.scenario_state()
            j2_scenario_state = self.simulator_j2.scenario_state()
            if (
                j2_scenario_state.get("active_scenario") == "INTERSECTION_BLOCKED"
                and scenario_payload.get("active_scenario") != "INTERSECTION_BLOCKED"
            ):
                scenario_payload = {
                    **scenario_payload,
                    "active_scenario": "INTERSECTION_BLOCKED",
                    "jam_active": bool(j2_scenario_state.get("jam_active", False)),
                    "jam_clearing": bool(j2_scenario_state.get("jam_clearing", False)),
                    "jam_hold_remaining_sec": j2_scenario_state.get("jam_hold_remaining_sec", 0.0),
                    "jam_blocked_arm": j2_scenario_state.get("jam_blocked_arm"),
                    "jam_junction": "J2",
                }
            elif scenario_payload.get("active_scenario") == "INTERSECTION_BLOCKED":
                scenario_payload["jam_junction"] = "J1"

            payload: dict[str, Any] = {
                "timestamp": round(time.time(), 3),
                "fps": round(self.measured_fps, 1),
                "junction_name": JUNCTION_NAME,
                "active_tier": failover_info["active_tier"],
                "tier_label": failover_info["tier_label"],
                "tier_status": failover_info["tier_status"],
                "hardware": {
                    "npu_compute_unit": self.npu_compute_unit,
                    "npu_latency_ms": self.npu_latency_ms,
                    "vlm_model": vlm_model,
                    "vlm_status": vlm_status,
                    "vlm_latency_ms": self.failover_manager.last_vlm_latency_ms,
                    "mlx_metal_active": self.mlx_metal_active,
                },
                "signal_state": fsm_out["signal_state"],
                "vehicles_sim": vehicles_sim,
                "decision": fsm_out["decision"],
                "per_signal_endpoints": self.signal_fsm.per_signal_endpoints,
                "camera_feeds": camera_feeds,
                "scenario": scenario_payload,
                "profile": {
                    "active_profile": self.active_profile,
                    "config": dict(self.signal_fsm.config),
                },
                "kpis": kpis,
                "alerts": failover_info["alerts"],
                "connector": connector_state,
                "junctions": junctions_payload,
                "decision_history": list(self.decision_history),
            }
            self.latest_telemetry = payload
            return payload

    async def broadcast_telemetry(self, payload: dict[str, Any]) -> None:
        """Non-blocking broadcast using single-pass JSON serialization and drop-oldest per-client queues."""
        if not self.ws_clients:
            return
        encoded = json.dumps(payload, separators=(",", ":"))
        for queue in list(self.ws_clients.values()):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(encoded)
            except asyncio.QueueFull:
                pass

    async def sim_loop(self) -> None:
        """10 FPS (100ms) simulation, NPU inference, FSM, and WebSocket push loop."""
        target_dt = 0.1
        last_tick = time.perf_counter()
        fps_ema = 10.0

        while not self._stop_event.is_set():
            tick_start = time.perf_counter()
            dt = max(0.02, min(0.25, tick_start - last_tick))
            last_tick = tick_start

            inst_fps = 1.0 / dt if dt > 0 else 10.0
            fps_ema = 0.85 * fps_ema + 0.15 * min(12.0, inst_fps)
            self.measured_fps = fps_ema

            try:
                payload = await self.step_once(dt=dt)
                await self.broadcast_telemetry(payload)
            except Exception as exc:
                logger.exception("Error in 10Hz telemetry loop: %s", exc)

            elapsed = time.perf_counter() - tick_start
            sleep_for = max(0.005, target_dt - elapsed)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_for)
            except asyncio.TimeoutError:
                pass

    async def watchdog_loop(self) -> None:
        """500ms health watchdog loop driving Tier 1 <-> Tier 2 <-> Tier 3 failover."""
        assert self.simulator is not None
        assert self.vlm_brain is not None
        assert self.signal_fsm is not None
        assert self.failover_manager is not None

        while not self._stop_event.is_set():
            try:
                await self.failover_manager.evaluate(
                    simulator=self.simulator,
                    vlm_brain=self.vlm_brain,
                    signal_fsm=self.signal_fsm,
                    force_vlm_probe=False,
                )
            except Exception as exc:
                logger.exception("Error in 500ms failover watchdog: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass


runtime = EngineRuntime()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite, CoreML M4 ANE detector, MLX VLM brain, simulator, FSM, and background loops."""
    runtime._stop_event = asyncio.Event()
    runtime._state_lock = asyncio.Lock()
    runtime._showcase_lock = asyncio.Lock()
    init_db()
    runtime.profiles = load_profile_configs()
    runtime.active_profile = get_active_profile()
    if runtime.active_profile not in runtime.profiles:
        runtime.active_profile = next(iter(runtime.profiles))

    active_cfg = runtime.profiles[runtime.active_profile]

    runtime.detector = NPUVehicleDetector()
    det_info = await asyncio.to_thread(runtime.detector.load)
    runtime.npu_compute_unit = str(det_info.get("compute_unit", "M4 Apple Neural Engine (ANE)"))
    runtime.npu_latency_ms = float(det_info.get("warmup_ms", 0.0))
    logger.info("NPU Detector loaded: %s", det_info)

    runtime.vlm_brain = MLXVLMBrain()
    await runtime.vlm_brain.start_loading()
    runtime.mlx_metal_active = _check_mlx_metal()

    runtime.simulator = TrafficSimulator(
        seed=42,
        junction_id=JUNCTION_ID,
        junction_name=JUNCTION_NAME,
        video_frame_offset=0,
    )
    runtime.no_signal_data_urls = {
        arm: _encode_jpeg_data_url(runtime.simulator.get_no_signal_frame(arm))
        for arm in ARMS
    }
    runtime.signal_fsm = SignalFSM(
        active_cfg,
        initial_arm="NORTH",
        junction_id="J1",
        junction_code=JUNCTION_ID,
        junction_name=JUNCTION_NAME,
        on_decision=runtime.record_decision,
    )

    runtime.simulator_j2 = TrafficSimulator(
        seed=108,
        junction_id=JUNCTION_2_ID,
        junction_name=JUNCTION_2_NAME,
        video_frame_offset=40,
        arm_video_map={"NORTH": "WEST", "SOUTH": "SOUTH", "EAST": "NORTH", "WEST": "EAST"},
    )
    runtime.j2_no_signal_data_urls = {
        arm: _encode_jpeg_data_url(runtime.simulator_j2.get_no_signal_frame(arm))
        for arm in ARMS
    }
    runtime.signal_fsm_j2 = SignalFSM(
        active_cfg,
        initial_arm="EAST",
        junction_id="J2",
        junction_code=JUNCTION_2_ID,
        junction_name=JUNCTION_2_NAME,
        on_decision=runtime.record_decision,
    )
    runtime.connector = CorridorConnector()
    runtime.failover_manager = FailoverManager()

    # Seed initial decision_history entries for both junctions
    runtime.record_decision(
        {
            "junction_id": JUNCTION_2_ID,
            "junction_alias": "J2",
            "junction_name": JUNCTION_2_NAME,
            "green_arm": runtime.signal_fsm_j2.active_arm,
            "duration_sec": int(runtime.signal_fsm_j2.phase_duration_sec),
            "red_wait_sec": 0.0,
            "vehicle_count": 0,
            "mode": runtime.signal_fsm_j2.decision_mode,
            "trigger_reason": "STARTUP",
            "endpoint": f"/api/v1/signals/{JUNCTION_2_ID}/{runtime.signal_fsm_j2.active_arm.lower()}/decide",
            "reason": runtime.signal_fsm_j2.last_decision["reason"],
            "latency_ms": 0.5,
            "fairness_override": False,
            "emergency_override": False,
            "decided_at": runtime.signal_fsm_j2.decided_at,
            "timestamp": runtime.signal_fsm_j2.decided_at,
        }
    )
    runtime.record_decision(
        {
            "junction_id": JUNCTION_ID,
            "junction_alias": "J1",
            "junction_name": JUNCTION_NAME,
            "green_arm": runtime.signal_fsm.active_arm,
            "duration_sec": int(runtime.signal_fsm.phase_duration_sec),
            "red_wait_sec": 0.0,
            "vehicle_count": 0,
            "mode": runtime.signal_fsm.decision_mode,
            "trigger_reason": "STARTUP",
            "endpoint": f"/api/v1/signals/{JUNCTION_ID}/{runtime.signal_fsm.active_arm.lower()}/decide",
            "reason": runtime.signal_fsm.last_decision["reason"],
            "latency_ms": 0.5,
            "fairness_override": False,
            "emergency_override": False,
            "decided_at": runtime.signal_fsm.decided_at,
            "timestamp": runtime.signal_fsm.decided_at,
        }
    )

    log_audit(
        "System",
        "STARTUP",
        f"ICCC Dual-Junction Autonomous Signal Server booted (J1+J2, profile={runtime.active_profile})",
    )

    # Generate initial telemetry snapshot immediately so /api/state works from millisecond 0
    await runtime.step_once(dt=0.1)

    runtime._stop_event.clear()
    runtime._tasks = [
        asyncio.create_task(runtime.sim_loop(), name="iccc-sim-10fps"),
        asyncio.create_task(runtime.watchdog_loop(), name="iccc-watchdog-500ms"),
    ]

    try:
        yield
    finally:
        runtime._stop_event.set()
        for task in runtime._tasks:
            task.cancel()
        await asyncio.gather(*runtime._tasks, return_exceptions=True)
        if runtime.simulator is not None:
            runtime.simulator.close()
        if runtime.simulator_j2 is not None:
            runtime.simulator_j2.close()
        if runtime._showcase_cap is not None:
            runtime._showcase_cap.release()
            runtime._showcase_cap = None
        logger.info("ICCC Autonomous Signal Server shut down cleanly.")


app = FastAPI(
    title="Telangana ICCC AI Autonomous Traffic Signal Management API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def get_health() -> dict[str, Any]:
    """Return server, NPU, VLM, and active failover health status."""
    return {
        "status": "ok",
        "junction_name": JUNCTION_NAME,
        "active_tier": runtime.failover_manager.active_tier if runtime.failover_manager else "TIER_1",
        "tier_label": runtime.failover_manager.tier_label if runtime.failover_manager else "",
        "npu_compute_unit": runtime.npu_compute_unit,
        "npu_latency_ms": runtime.npu_latency_ms,
        "vlm_model": getattr(runtime.vlm_brain, "model_id", ""),
        "vlm_status": getattr(runtime.vlm_brain, "status", "unknown"),
        "mlx_metal_active": runtime.mlx_metal_active,
        "fps": round(runtime.measured_fps, 1),
    }


@app.get("/api/state")
async def get_state() -> dict[str, Any]:
    """Return latest complete telemetry frame."""
    if not runtime.latest_telemetry:
        return await runtime.step_once(dt=0.1)
    return runtime.latest_telemetry


@app.post("/api/scenario/{scenario_id}")
async def trigger_scenario(
    scenario_id: str,
    body: ScenarioRequest | None = Body(default=None),
    role: str | None = Query(default=None),
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Activate one of the 6 demo/fault scenarios with immediate watchdog evaluation."""
    effective_role = runtime.resolve_role(body.role if body else role, x_role)
    runtime.enforce_permission(effective_role, "can_trigger_scenario", f"SCENARIO_{scenario_id}")

    if scenario_id not in SCENARIO_IDS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown scenario '{scenario_id}'. Valid scenarios: {list(SCENARIO_IDS)}",
        )

    assert runtime.simulator is not None
    assert runtime.signal_fsm is not None
    assert runtime.failover_manager is not None
    assert runtime.vlm_brain is not None

    async with runtime._state_lock:
        runtime._handed_off_ambulance_ids.clear()
        runtime._ignored_non_corridor_amb_ids.clear()
        runtime._j2_last_arm_stats.clear()
        runtime._last_corridor_arb_at = 0.0
        if scenario_id == "CONNECTORS_2_CROSSROADS":
            runtime.connector.configure(connected=True)
            runtime._last_blocked_junction = None

        colors = runtime.signal_fsm.current_arm_colors()
        corridor_entry_arm = OPPOSITE_ARM.get(runtime.connector.j1_arm, "WEST")
        req_arm = body.arm.upper().strip() if (body and body.arm) else None
        req_junction = body.junction.upper().strip() if (body and body.junction) else None

        j1_scenario = scenario_id
        j2_scenario = (
            "NORMAL_BALANCED"
            if scenario_id in (
                "CONNECTORS_2_CROSSROADS",
                "EMERGENCY_AMBULANCE",
                "DUAL_AMBULANCE",
                "EMPTY_ACTIVE_ROAD",
                "VIP_CORRIDOR",
                "INTERSECTION_BLOCKED",
            )
            else scenario_id
        )
        j1_primary_arm = req_arm
        j2_primary_arm: str | None = None

        if scenario_id == "INTERSECTION_BLOCKED" and runtime.connector.connected:
            if req_junction in ("J1", "J2"):
                blocked_junction = req_junction
            elif runtime._last_blocked_junction is None:
                blocked_junction = "J1"
            else:
                blocked_junction = random.choice(["J1", "J2"])
            runtime._last_blocked_junction = blocked_junction
            if blocked_junction == "J2":
                j1_scenario = "NORMAL_BALANCED"
                j2_scenario = "INTERSECTION_BLOCKED"
                j1_primary_arm = None
                j2_primary_arm = req_arm
            else:
                j1_scenario = "INTERSECTION_BLOCKED"
                j2_scenario = "NORMAL_BALANCED"

        scenario_state = runtime.simulator.set_scenario(
            j1_scenario,
            signal_colors=colors,
            primary_arm=j1_primary_arm,
            corridor_arm=corridor_entry_arm,
            avoid_arm=runtime.signal_fsm.next_planned_arm,
        )

        if runtime.simulator_j2 is not None and runtime.signal_fsm_j2 is not None:
            j2_colors = runtime.signal_fsm_j2.current_arm_colors()
            j2_scen_state = runtime.simulator_j2.set_scenario(
                j2_scenario,
                signal_colors=j2_colors,
                primary_arm=j2_primary_arm,
                corridor_arm=runtime.connector.j2_arm if runtime.connector.connected else None,
            )
            if j2_scenario == "INTERSECTION_BLOCKED":
                scenario_state = {
                    **j2_scen_state,
                    "active_scenario": "INTERSECTION_BLOCKED",
                    "jam_junction": "J2",
                }
            elif j1_scenario == "INTERSECTION_BLOCKED":
                scenario_state["jam_junction"] = "J1"
            if j2_scenario in ("NORMAL_BALANCED", "IT_CORRIDOR_PEAK", "LOW_VOLUME_VLM_EDGE", "EQUAL_VOLUME_TIE", "INTERSECTION_BLOCKED"):
                runtime.signal_fsm_j2.reset_fairness_state()
            if j2_scenario in ("LOW_VOLUME_VLM_EDGE", "IT_CORRIDOR_PEAK", "EQUAL_VOLUME_TIE") and runtime.signal_fsm_j2.phase == "GREEN":
                runtime.signal_fsm_j2.remaining_sec = min(runtime.signal_fsm_j2.remaining_sec, 4.0)

        if scenario_id == "IT_CORRIDOR_PEAK" and runtime.connector.connected:
            runtime.connector.seed_corridor_peak_bridge()

        if scenario_id != "SIMULATE_CAMERA_DROP":
            runtime.failover_manager.update_camera_heartbeat({arm: True for arm in ARMS})

        # Reset fairness skip / emergency state when switching scenarios so prior timers don't carry over
        if scenario_id in (
            "NORMAL_BALANCED",
            "IT_CORRIDOR_PEAK",
            "CONNECTORS_2_CROSSROADS",
            "EMERGENCY_AMBULANCE",
            "DUAL_AMBULANCE",
            "INTERSECTION_BLOCKED",
            "LOW_VOLUME_VLM_EDGE",
            "EQUAL_VOLUME_TIE",
            "EMPTY_ACTIVE_ROAD",
        ):
            runtime.signal_fsm.reset_fairness_state()

        # Shorten remaining green slightly when switching traffic scenarios so T-10 lookahead / VLM evaluates promptly
        if scenario_id in ("LOW_VOLUME_VLM_EDGE", "IT_CORRIDOR_PEAK", "EQUAL_VOLUME_TIE") and runtime.signal_fsm.phase == "GREEN":
            runtime.signal_fsm.remaining_sec = min(runtime.signal_fsm.remaining_sec, 4.0)

    force_probe = scenario_id in ("SIMULATE_VLM_STALL", "NORMAL_BALANCED") or (
        runtime.failover_manager.active_tier == "TIER_2" and not runtime.simulator.vlm_stall_simulated
    )
    active_tier = await runtime.failover_manager.evaluate(
        simulator=runtime.simulator,
        vlm_brain=runtime.vlm_brain,
        signal_fsm=runtime.signal_fsm,
        force_vlm_probe=force_probe,
    )

    # Step once immediately so telemetry & emergency overrides reflect right away
    runtime._last_corridor_arb_at = 0.0
    latest = await runtime.step_once(dt=0.1)
    await runtime.broadcast_telemetry(latest)

    await async_log_audit(
        effective_role,
        "TRIGGER_SCENARIO",
        f"Activated scenario '{scenario_id}' (active_tier={active_tier})",
    )

    return {
        "status": "ok",
        "scenario": scenario_state,
        "active_tier": active_tier,
        "tier_label": runtime.failover_manager.tier_label,
        "signal_state": latest["signal_state"],
    }


@app.get("/api/profiles")
async def get_profiles() -> dict[str, Any]:
    """List all traffic signal configuration profiles and the active profile ID."""
    runtime.profiles = load_profile_configs()
    return {
        "active_profile": runtime.active_profile,
        "profiles": runtime.profiles,
    }


@app.post("/api/profiles/select")
async def select_profile(
    req: ProfileSelectRequest,
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Switch the active configuration profile subject to RBAC permissions."""
    effective_role = runtime.resolve_role(req.role, x_role)
    runtime.enforce_permission(effective_role, "can_switch_profile", "SELECT_PROFILE")

    runtime.profiles = load_profile_configs()
    if req.profile_id not in runtime.profiles:
        raise HTTPException(status_code=404, detail=f"Profile '{req.profile_id}' not found.")

    runtime.active_profile = req.profile_id
    set_active_profile(req.profile_id)
    new_cfg = runtime.profiles[req.profile_id]

    assert runtime.signal_fsm is not None
    runtime.signal_fsm.update_config(new_cfg)
    if runtime.signal_fsm_j2 is not None:
        runtime.signal_fsm_j2.update_config(new_cfg)

    await async_log_audit(
        effective_role,
        "SWITCH_PROFILE",
        f"Switched active profile to '{req.profile_id}'",
    )

    return {
        "status": "ok",
        "active_profile": runtime.active_profile,
        "config": new_cfg,
    }


@app.put("/api/config")
async def update_config(
    req: ConfigUpdateRequest,
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Tune active or specified profile thresholds subject to RBAC permissions."""
    effective_role = runtime.resolve_role(req.role, x_role)
    runtime.enforce_permission(effective_role, "can_edit_config", "EDIT_CONFIG")

    target_profile = req.profile_id or runtime.active_profile
    runtime.profiles = load_profile_configs()
    existing = runtime.profiles.get(target_profile, {})

    vlm_threshold = req.vlm_threshold if req.vlm_threshold is not None else int(existing.get("vlm_threshold", 5))
    min_green = req.min_green if req.min_green is not None else int(existing.get("min_green", 10))
    max_green = req.max_green if req.max_green is not None else int(existing.get("max_green", 35))
    default_green = req.default_green if req.default_green is not None else int(existing.get("default_green", 25))
    max_skips = req.max_skips if req.max_skips is not None else int(existing.get("max_skips", 3))

    if min_green > max_green:
        raise HTTPException(status_code=400, detail="min_green cannot exceed max_green.")
    default_green = max(min_green, min(max_green, default_green))

    updated = save_profile_config(
        target_profile,
        {
            "vlm_threshold": vlm_threshold,
            "default_green": default_green,
            "min_green": min_green,
            "max_green": max_green,
            "max_skips": max_skips,
            "yellow_sec": req.yellow_sec if req.yellow_sec is not None else existing.get("yellow_sec", 3),
            "all_red_sec": req.all_red_sec if req.all_red_sec is not None else existing.get("all_red_sec", 1),
            "yolo_poll_sec": req.yolo_poll_sec if req.yolo_poll_sec is not None else existing.get("yolo_poll_sec", 5),
            "lookahead_sec": req.lookahead_sec if req.lookahead_sec is not None else existing.get("lookahead_sec", 10),
            "ambulance_post_clear_sec": (
                req.ambulance_post_clear_sec
                if req.ambulance_post_clear_sec is not None
                else existing.get("ambulance_post_clear_sec", 5)
            ),
            "description": existing.get("description", ""),
        },
    )
    runtime.profiles[target_profile] = updated

    if target_profile == runtime.active_profile and runtime.signal_fsm is not None:
        runtime.signal_fsm.update_config(updated)
        if runtime.signal_fsm_j2 is not None:
            runtime.signal_fsm_j2.update_config(updated)

    await async_log_audit(
        effective_role,
        "UPDATE_CONFIG",
        (
            f"Updated {target_profile}: vlm_threshold={vlm_threshold}, default_green={default_green}, "
            f"min_green={min_green}, max_green={max_green}, max_skips={max_skips}"
        ),
    )

    return {
        "status": "ok",
        "profile_id": target_profile,
        "config": updated,
    }


@app.post("/api/override/force_green")
async def force_green_override(
    req: ForceGreenRequest,
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Force immediate safe signal transition to target arm on J1 or J2 subject to RBAC permissions."""
    effective_role = runtime.resolve_role(req.role, x_role)
    runtime.enforce_permission(effective_role, "can_force_override", "FORCE_GREEN")

    arm_upper = req.arm.upper()
    if arm_upper not in ARMS:
        raise HTTPException(status_code=400, detail=f"Invalid arm '{req.arm}'. Must be one of {ARMS}.")

    jid = (req.junction_id or "J1").upper().strip()
    if jid not in ("J1", "J2"):
        raise HTTPException(status_code=400, detail=f"Invalid junction_id '{req.junction_id}'. Must be 'J1' or 'J2'.")

    target_fsm = runtime.signal_fsm if jid == "J1" else runtime.signal_fsm_j2
    assert target_fsm is not None
    result = target_fsm.request_force_green(arm_upper, req.duration_sec, effective_role)
    result["junction_id"] = jid

    await async_log_audit(
        effective_role,
        "FORCE_GREEN_OVERRIDE",
        f"Forced GREEN on {jid}.{arm_upper} for {result['duration_sec']}s",
    )

    return {
        "status": "ok",
        "override": result,
    }


@app.get("/api/connector")
async def get_connector() -> dict[str, Any]:
    """Return current 2-crossroad corridor connector state."""
    return runtime.connector.to_dict()


@app.put("/api/connector")
async def update_connector(
    req: ConnectorUpdateRequest,
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Configure 2-crossroad corridor connector (J1 <-> J2) subject to RBAC permissions."""
    effective_role = runtime.resolve_role(req.role, x_role)
    runtime.enforce_permission(effective_role, "can_manage_connector", "UPDATE_CONNECTOR")

    try:
        updated = runtime.connector.configure(
            connected=req.connected,
            j1_arm=req.j1_arm,
            j2_arm=req.j2_arm,
            priority_mode=req.priority_mode,
            travel_offset_sec=req.travel_offset_sec,
            green_wave_active=req.green_wave_active,
            spillback_guard=req.spillback_guard,
        )
        if req.connected is not None:
            runtime._last_blocked_junction = None
            if req.connected and runtime.simulator is not None and runtime.simulator.active_scenario == "IT_CORRIDOR_PEAK":
                runtime.connector.seed_corridor_peak_bridge()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if runtime.signal_fsm is not None and runtime.signal_fsm_j2 is not None:
        updated = runtime.connector.step(
            j1_fsm=runtime.signal_fsm,
            j2_fsm=runtime.signal_fsm_j2,
            j1_stats=runtime._j1_last_arm_stats,
            j2_stats=runtime._j2_last_arm_stats,
            active_tier=runtime.failover_manager.active_tier if runtime.failover_manager else "TIER_1",
        )

    runtime._last_corridor_arb_at = 0.0
    latest = await runtime.step_once(dt=0.1)
    await runtime.broadcast_telemetry(latest)

    await async_log_audit(
        effective_role,
        "UPDATE_CONNECTOR",
        (
            f"Connector connected={updated['connected']} mode={updated['priority_mode']} "
            f"J1.{updated['junction_1']['arm']}<->J2.{updated['junction_2']['arm']} "
            f"offset={updated['travel_offset_sec']}s"
        ),
    )
    return updated


@app.post("/api/connector/ask_llm")
async def ask_connector_llm(
    req: ConnectorAskLLMRequest = Body(default=ConnectorAskLLMRequest()),
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Arbitrate whether J1 or J2 should go first based on live PCU, emergency, and corridor flow."""
    effective_role = runtime.resolve_role(req.role, x_role)
    if req.apply:
        runtime.enforce_permission(effective_role, "can_manage_connector", "APPLY_CONNECTOR_AI")

    res = await runtime.connector.ask_llm(
        j1_stats=runtime._j1_last_arm_stats,
        j2_stats=runtime._j2_last_arm_stats,
        vlm_brain=runtime.vlm_brain,
        apply=req.apply,
    )

    if req.apply:
        latest = await runtime.step_once(dt=0.1)
        await runtime.broadcast_telemetry(latest)
        await async_log_audit(
            effective_role,
            "CONNECTOR_ASK_LLM",
            f"Applied Local AI connector recommendation: {res['recommended_first']} first ({res['j1_pcu']} vs {res['j2_pcu']} PCU)",
        )

    return res


@app.post("/api/v1/signals/{junction_id}/{arm}/decide")
async def per_signal_vlm_decide(
    junction_id: str,
    arm: str,
    req: PerSignalDecideRequest | None = Body(default=None),
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Path-specific Local VLM decision endpoint for /north|south|east|west/decide."""
    body = req or PerSignalDecideRequest()
    effective_role = runtime.resolve_role(body.role, x_role)
    if body.apply:
        runtime.enforce_permission(effective_role, "can_force_override", "SIGNAL_DECIDE_APPLY")

    arm_upper = arm.upper().strip()
    if arm_upper not in ARMS:
        raise HTTPException(status_code=404, detail=f"Unknown signal arm '{arm}'. Must be one of {ARMS}.")

    jid_norm = junction_id.upper().strip()
    if jid_norm in ("J1", JUNCTION_ID):
        target_fsm = runtime.signal_fsm
        target_sim = runtime.simulator
        canon_jid = JUNCTION_ID
        arm_stats = runtime._j1_last_arm_stats
        frames_bgr = runtime._j1_last_frames_bgr
    elif jid_norm in ("J2", JUNCTION_2_ID):
        target_fsm = runtime.signal_fsm_j2
        target_sim = runtime.simulator_j2
        canon_jid = JUNCTION_2_ID
        arm_stats = runtime._j2_last_arm_stats
        frames_bgr = runtime._j2_last_frames_bgr
    else:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown junction_id '{junction_id}'. Must be '{JUNCTION_ID}', '{JUNCTION_2_ID}', 'J1', or 'J2'.",
        )

    assert target_fsm is not None
    assert target_sim is not None
    assert runtime.vlm_brain is not None

    if not arm_stats:
        arm_stats = target_sim.get_arm_queue_stats()

    arm_summaries = {
        a: {
            "vehicle_count": int(arm_stats.get(a, {}).get("queued_vehicles", 0)),
            "queued_vehicles": int(arm_stats.get(a, {}).get("queued_vehicles", 0)),
            "pcu_score": float(arm_stats.get(a, {}).get("pcu", 0.0)),
            "pcu": float(arm_stats.get(a, {}).get("pcu", 0.0)),
            "counts_by_type": arm_stats.get(a, {}).get("counts", {}),
            "counts": arm_stats.get(a, {}).get("counts", {}),
            "emergency_detected": bool(arm_stats.get(a, {}).get("emergency", False)),
            "emergency": bool(arm_stats.get(a, {}).get("emergency", False)),
            "skips": int(target_fsm.skips.get(a, 0)),
            "red_wait_sec": round(float(target_fsm.red_wait_sec.get(a, 0.0)), 2),
        }
        for a in ARMS
    }

    if body.tied_arms:
        tied_arms = [a.upper().strip() for a in body.tied_arms if a.upper().strip() in ARMS]
    else:
        tied_arms = [
            a for a in ARMS
            if a != arm_upper and arm_summaries[a]["queued_vehicles"] > 0
        ]
        if not tied_arms:
            tied_arms = [a for a in ARMS if a != arm_upper]

    sim_stall = (
        bool(body.simulate_stall)
        if body.simulate_stall is not None
        else target_sim.vlm_stall_simulated
    )

    if hasattr(runtime.vlm_brain, "decide_for_signal"):
        vlm_kwargs: dict[str, Any] = {
            "junction_id": canon_jid,
            "active_arm": arm_upper,
            "tied_arms": tied_arms,
            "arm_summaries": arm_summaries,
            "frames_bgr": frames_bgr,
            "red_wait_sec": {a: round(float(target_fsm.red_wait_sec.get(a, 0.0)), 2) for a in ARMS},
            "last_4_greens": list(target_fsm.last_4_greens),
            "config": target_fsm.config,
            "trigger": body.trigger,
            "simulate_stall": sim_stall,
        }
        sig_params = inspect.signature(runtime.vlm_brain.decide_for_signal).parameters
        if "last_5_signals" in sig_params:
            vlm_kwargs["last_5_signals"] = list(target_fsm.last_5_signals)
        if "current_timestamp" in sig_params:
            vlm_kwargs["current_timestamp"] = _utc_iso()
        res = await runtime.vlm_brain.decide_for_signal(**vlm_kwargs)
    else:
        legacy = await runtime.vlm_brain.decide(
            arm_summaries=arm_summaries,
            frames_bgr=frames_bgr,
            last_4_greens=list(target_fsm.last_4_greens),
            config=target_fsm.config,
            simulate_stall=sim_stall,
        )
        res = {
            "endpoint": f"/api/v1/signals/{canon_jid}/{arm_upper.lower()}/decide",
            "active_arm": arm_upper,
            "recommended_next_green": legacy.get("green_arm", tied_arms[0]),
            "duration_sec": int(legacy.get("duration_sec", 25)),
            "trigger": body.trigger,
            "latency_ms": float(legacy.get("latency_ms", 0.0)),
            "reason": legacy.get("reason", ""),
            "source": legacy.get("source", "mlx_visual_fallback"),
            "timed_out": bool(legacy.get("timed_out", False)),
            "error": legacy.get("error"),
        }

    latency_ms = float(res.get("latency_ms", 0.0))
    timed_out = bool(res.get("timed_out", False))
    error = res.get("error")
    http_status = 504 if (timed_out or error) else 200

    if runtime.failover_manager is not None:
        await runtime.failover_manager.record_vlm_result(
            latency_ms=latency_ms,
            timed_out=timed_out,
            error=error,
        )

    out_payload = {
        "endpoint": str(res.get("endpoint") or f"/api/v1/signals/{canon_jid}/{arm_upper.lower()}/decide"),
        "active_arm": arm_upper,
        "recommended_next_green": str(res.get("recommended_next_green", tied_arms[0])),
        "duration_sec": int(res.get("duration_sec", 25)),
        "trigger": str(res.get("trigger", body.trigger)),
        "latency_ms": round(latency_ms, 2),
        "reason": str(res.get("reason", "")),
        "source": str(res.get("source", "")),
        "timed_out": timed_out,
        "error": error,
        "http_status": http_status,
    }

    target_fsm.record_endpoint_invocation(
        arm=arm_upper,
        payload=out_payload,
        http_status=http_status,
        latency_ms=latency_ms,
        trigger=out_payload["trigger"],
    )

    rec_arm = out_payload["recommended_next_green"]
    rec_wait = float(target_fsm.red_wait_sec.get(rec_arm, 0.0))
    rec_cnt = int(arm_summaries.get(rec_arm, {}).get("queued_vehicles", 0))
    await async_log_phase_decision(
        green_arm=rec_arm,
        duration_sec=out_payload["duration_sec"],
        mode="HYBRID_VLM",
        reason=out_payload["reason"],
        latency_ms=out_payload["latency_ms"],
        junction_id=canon_jid,
        red_wait_sec=rec_wait,
        vehicle_count=rec_cnt,
        trigger_reason=out_payload["trigger"],
        endpoint=out_payload["endpoint"],
    )

    if body.apply and rec_arm in ARMS:
        target_fsm.request_force_green(rec_arm, out_payload["duration_sec"], effective_role)

    await async_log_audit(
        effective_role,
        "PER_SIGNAL_VLM_DECIDE",
        f"{out_payload['endpoint']} -> {rec_arm} ({out_payload['duration_sec']}s, trigger={out_payload['trigger']})",
    )
    return out_payload


@app.get("/api/yolo_showcase/frame")
async def get_yolo_showcase_frame() -> dict[str, Any]:
    """Stream one frame from Gemini reference_video.mp4 with live M4 ANE YOLOv11n detections & DPDP blur."""
    if runtime.detector is None:
        raise HTTPException(status_code=503, detail="NPUVehicleDetector not initialized.")

    ref_path = SAMPLE_VIDEOS_DIR / "reference_video.mp4"
    if not ref_path.exists():
        raise HTTPException(status_code=404, detail=f"Reference video not found: {ref_path}")

    async with runtime._showcase_lock:
        if runtime._showcase_cap is None or not runtime._showcase_cap.isOpened():
            cap = cv2.VideoCapture(str(ref_path))
            if not cap.isOpened():
                raise HTTPException(status_code=500, detail=f"Failed to open reference video: {ref_path}")
            runtime._showcase_cap = cap
            runtime._showcase_total_frames = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1))
            runtime._showcase_frame_idx = 0

        cap = runtime._showcase_cap
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            runtime._showcase_frame_idx = 0
            ok, frame = cap.read()
            if not ok or frame is None:
                raise HTTPException(status_code=500, detail="Failed to decode reference_video.mp4 frame.")

        current_idx = runtime._showcase_frame_idx
        total_frames = runtime._showcase_total_frames
        runtime._showcase_frame_idx = (runtime._showcase_frame_idx + 1) % max(1, total_frames)

    if frame.shape[0] != 480 or frame.shape[1] != 854:
        frame = cv2.resize(frame, (854, 480))

    det = await asyncio.to_thread(runtime.detector.detect_and_mask, "SHOWCASE", frame, None)
    return {
        "frame_b64": det["masked_jpeg_b64"],
        "vehicle_count": int(det["vehicle_count"]),
        "pcu_score": float(det["pcu_score"]),
        "counts_by_type": det["counts_by_type"],
        "inference_ms": float(det["inference_ms"]),
        "compute_unit": str(det["compute_unit"]),
        "frame_index": int(current_idx),
        "total_frames": int(total_frames),
        "source": "reference_video.mp4",
    }


@app.get("/api/decisions")
async def read_phase_decisions(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    """Retrieve persisted SQLite phase switch decisions with wait times, counts, triggers, and endpoints."""
    decisions = await async_get_phase_decisions(limit=limit)
    return {"decisions": decisions}


@app.get("/api/audit_logs")
async def read_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    role: str | None = Query(default=None),
    x_role: str | None = Header(default=None),
) -> dict[str, Any]:
    """Return SQLite RBAC & operational audit trail."""
    if role or x_role:
        effective_role = runtime.resolve_role(role, x_role)
        runtime.enforce_permission(effective_role, "can_view_audit", "VIEW_AUDIT")
    return {"logs": get_audit_logs(limit=limit)}


@app.get("/api/rbac/roles")
async def list_rbac_roles() -> dict[str, Any]:
    """Return defined RBAC roles and explicit permission flags."""
    return {"roles": RBAC_ROLES}


@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket) -> None:
    """Stream 10 FPS live junction telemetry JSON with per-client coalescing queue (zero backpressure stall)."""
    await websocket.accept()
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=1)
    runtime.ws_clients[websocket] = queue

    if runtime.latest_telemetry:
        try:
            queue.put_nowait(json.dumps(runtime.latest_telemetry, separators=(",", ":")))
        except asyncio.QueueFull:
            pass

    async def _writer() -> None:
        try:
            while True:
                msg = await queue.get()
                await asyncio.wait_for(websocket.send_text(msg), timeout=2.0)
        except (WebSocketDisconnect, asyncio.TimeoutError, asyncio.CancelledError):
            return
        except Exception:
            return

    async def _reader() -> None:
        try:
            while True:
                try:
                    await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                except asyncio.TimeoutError:
                    continue
        except (WebSocketDisconnect, asyncio.CancelledError):
            return
        except Exception:
            return

    writer_task = asyncio.create_task(_writer())
    reader_task = asyncio.create_task(_reader())
    try:
        _, pending = await asyncio.wait(
            {writer_task, reader_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    except (WebSocketDisconnect, asyncio.TimeoutError, asyncio.CancelledError):
        pass
    except Exception as exc:
        logger.debug("WebSocket client closed: %s", exc)
    finally:
        runtime.ws_clients.pop(websocket, None)
        for task in (writer_task, reader_task):
            if not task.done():
                task.cancel()
