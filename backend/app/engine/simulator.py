"""Virtual Junction Engine and Indian traffic synthetic/video frame generator."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import random
import time
from typing import Any

import cv2
import numpy as np

from app.config import ARMS, JUNCTION_ID, JUNCTION_NAME, PCU_WEIGHTS, SAMPLE_VIDEOS_DIR, SCENARIO_IDS

VEHICLE_TYPES: tuple[str, ...] = ("two_wheeler", "auto_rickshaw", "car", "bus", "ambulance")

CAR_PALETTE_BGR: tuple[tuple[int, int, int], ...] = (
    (225, 225, 230),  # White
    (175, 180, 188),  # Silver
    (85, 90, 98),     # Metallic Grey
    (170, 95, 45),    # Sedan Blue
    (58, 62, 165),    # Maroon Red
)

VEHICLE_BASE_SPEED: dict[str, float] = {
    "two_wheeler": 0.145,
    "auto_rickshaw": 0.115,
    "car": 0.130,
    "bus": 0.095,
    "ambulance": 0.175,
}

VEHICLE_MIN_GAP: dict[str, float] = {
    "two_wheeler": 0.042,
    "auto_rickshaw": 0.052,
    "car": 0.058,
    "bus": 0.084,
    "ambulance": 0.072,
}

STOP_LINE_PROGRESS = 0.44
QUEUE_STOP_PROGRESS = 0.432
JUNCTION_CLEAR_PROGRESS = 0.64


@dataclass
class SimVehicle:
    """Internal state of one simulated vehicle approaching or crossing the junction."""

    id: str
    arm: str
    vtype: str
    lane: int
    progress: float
    speed: float
    is_emergency: bool
    color_idx: int
    wait_sec: float = 0.0
    cleared: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize vehicle state for WebSocket telemetry."""
        return {
            "id": self.id,
            "arm": self.arm,
            "type": self.vtype,
            "lane": self.lane,
            "progress": round(self.progress, 4),
            "speed": round(self.speed, 4),
            "is_emergency": self.is_emergency,
        }


class TrafficSimulator:
    """Simulates 4-arm Indian urban traffic at Gachibowli / Madhapur Junction."""

    def __init__(
        self,
        sample_videos_dir: Path | None = None,
        seed: int = 42,
        junction_id: str = JUNCTION_ID,
        junction_name: str = JUNCTION_NAME,
        video_frame_offset: int = 0,
        arm_video_map: dict[str, str] | None = None,
    ) -> None:
        self.junction_id = junction_id
        self.junction_name = junction_name
        self.sample_videos_dir = sample_videos_dir or SAMPLE_VIDEOS_DIR
        self._video_frame_offset = max(0, int(video_frame_offset))
        self._arm_video_map = {k.upper(): v.upper() for k, v in (arm_video_map or {}).items()}
        self._rng = random.Random(seed)
        self._tick = 0
        self._next_vehicle_seq = 1
        self._vehicles: dict[str, list[SimVehicle]] = {arm: [] for arm in ARMS}
        self._active_scenario = "NORMAL_BALANCED"
        self._vlm_stall_simulated = False
        self._camera_drop_simulated = False
        self._camera_drop_started_at: float | None = None
        self._last_dt: float = 0.1
        self._prev_signal_colors: dict[str, str] = {arm: "RED" for arm in ARMS}
        self._vip_corridor_active: bool = False
        self._jam_active: bool = False
        self._jam_clearing: bool = False
        self._jam_elapsed: float = 0.0
        self._jam_hold_duration: float = 5.0
        self._jam_hold_remaining_sec: float = 0.0
        self._jam_arm: str | None = None
        self._last_jam_arm: str | None = None
        self._jam_release_delays: dict[str, float] = {}
        self._jam_cleared: bool = False
        self._last_random_amb_arm: str | None = None
        self._dual_ambulance_arms: list[str] = []
        self._last_ambulance_spawn_at: float = 0.0
        self._forced_empty_arm: str | None = None
        self._tied_arms: set[str] = set()
        self._tie_frame_cache: np.ndarray | None = None

        # Cumulative simulation metrics used for live KPI calculations
        self.total_cleared_ai = 0
        self.total_wait_samples = 0
        self.cumulative_wait_sec = 0.0
        self.started_at = time.monotonic()

        # Pure real-time synthetic Indian traffic engine (sample_videos/*.mp4 disconnected)
        self._video_captures: dict[str, cv2.VideoCapture] = {}
        self._video_paths: dict[str, Path] = {}
        self._video_fps: dict[str, float] = {}
        self._video_accum: dict[str, float] = {}
        self._video_source = "synthetic_indian_simulation"
        self._init_video_captures()

        # Pre-render static road template for fast 10 FPS frame generation
        self._road_template = self._build_road_template()
        self._no_signal_template = self._build_no_signal_frame()

        # Seed initial balanced traffic across all 4 approaches
        self._seed_scenario_vehicles("NORMAL_BALANCED")

    def _init_video_captures(self) -> None:
        """Keep pure synthetic Indian simulation active with external .mp4 captures disconnected."""
        self._video_captures.clear()
        self._video_paths.clear()
        self._video_source = "synthetic_indian_simulation"

    def close(self) -> None:
        """Release any open OpenCV VideoCapture handles."""
        for cap in self._video_captures.values():
            cap.release()
        self._video_captures.clear()

    @property
    def active_scenario(self) -> str:
        return self._active_scenario

    @property
    def vlm_stall_simulated(self) -> bool:
        return self._vlm_stall_simulated

    @property
    def camera_drop_simulated(self) -> bool:
        return self._camera_drop_simulated

    @property
    def camera_drop_elapsed_sec(self) -> float:
        if not self._camera_drop_simulated or self._camera_drop_started_at is None:
            return 0.0
        return max(0.0, time.monotonic() - self._camera_drop_started_at)

    @property
    def video_source(self) -> str:
        return self._video_source

    @property
    def vip_corridor_active(self) -> bool:
        return self._vip_corridor_active

    @property
    def jam_active(self) -> bool:
        return self._jam_active

    def scenario_state(self) -> dict[str, Any]:
        """Return scenario block for telemetry payload."""
        return {
            "active_scenario": self._active_scenario,
            "vlm_stall_simulated": self._vlm_stall_simulated,
            "camera_drop_simulated": self._camera_drop_simulated,
            "vip_active": self._vip_corridor_active,
            "jam_active": self._jam_active,
            "jam_clearing": self._jam_clearing,
            "jam_hold_remaining_sec": round(self._jam_hold_remaining_sec, 1),
            "jam_blocked_arm": self._jam_arm,
            "video_source": self._video_source,
        }

    def set_scenario(
        self,
        scenario_id: str,
        signal_colors: dict[str, str] | None = None,
        primary_arm: str | None = None,
        corridor_arm: str | None = None,
        avoid_arm: str | None = None,
    ) -> dict[str, Any]:
        """Switch active simulation scenario and update fault/traffic injectors."""
        if scenario_id not in SCENARIO_IDS:
            raise ValueError(f"Unsupported scenario '{scenario_id}'. Valid: {SCENARIO_IDS}")

        self._active_scenario = scenario_id
        self._forced_empty_arm = None
        self._tied_arms.clear()
        self._tie_frame_cache = None
        self._vip_corridor_active = False
        self._jam_active = False
        self._jam_clearing = False
        self._jam_elapsed = 0.0
        self._jam_hold_remaining_sec = 0.0
        self._jam_arm = None
        self._jam_release_delays = {}
        self._jam_cleared = False
        self._dual_ambulance_arms = []
        for a in ARMS:
            self._vehicles[a] = [v for v in self._vehicles[a] if "-JM-" not in v.id and not v.is_emergency]

        if scenario_id == "SIMULATE_VLM_STALL":
            self._vlm_stall_simulated = True
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            # Keep low/moderate volume so VLM stall triggers immediate fallback
            self._seed_scenario_vehicles("LOW_VOLUME_VLM_EDGE")
        elif scenario_id == "SIMULATE_CAMERA_DROP":
            self._camera_drop_simulated = True
            self._vlm_stall_simulated = False
            if self._camera_drop_started_at is None:
                self._camera_drop_started_at = time.monotonic()
        elif scenario_id == "VIP_CORRIDOR":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._vip_corridor_active = True
            self._seed_scenario_vehicles("NORMAL_BALANCED")
        elif scenario_id == "INTERSECTION_BLOCKED":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._seed_scenario_vehicles("NORMAL_BALANCED")
            self._spawn_intersection_jam(jam_arm=primary_arm)
        elif scenario_id == "EMPTY_ACTIVE_ROAD":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._seed_scenario_vehicles("NORMAL_BALANCED")
            green_arm = next(
                (a for a in ARMS if signal_colors and signal_colors.get(a) == "GREEN"),
                "NORTH",
            )
            self._forced_empty_arm = green_arm
            self._vehicles[green_arm].clear()
        elif scenario_id == "EQUAL_VOLUME_TIE":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._seed_scenario_vehicles("NORMAL_BALANCED")
            tied = [
                a for a in ARMS
                if not signal_colors or signal_colors.get(a, "RED") != "GREEN"
            ]
            if len(tied) < 2:
                tied = list(ARMS)
            self._tied_arms = set(tied)
            # Seed identical 4-vehicle platoons on tied waiting arms
            for arm in tied:
                self._vehicles[arm].clear()
                for idx, vtype in enumerate(("car", "auto_rickshaw", "two_wheeler", "two_wheeler")):
                    self._spawn_vehicle(
                        arm=arm,
                        vtype=vtype,
                        lane=idx % 2,
                        progress=0.40 - (idx // 2) * 0.085,
                    )
        elif scenario_id == "EMERGENCY_AMBULANCE":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._spawn_random_single_ambulance(target_arm=primary_arm)
        elif scenario_id == "DUAL_AMBULANCE":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._spawn_dual_ambulances(
                signal_colors=signal_colors,
                primary_arm=primary_arm,
                corridor_arm=corridor_arm,
                avoid_arm=avoid_arm,
            )
        elif scenario_id == "CONNECTORS_2_CROSSROADS":
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._seed_scenario_vehicles("NORMAL_BALANCED")
        else:
            self._vlm_stall_simulated = False
            self._camera_drop_simulated = False
            self._camera_drop_started_at = None
            self._seed_scenario_vehicles(scenario_id, corridor_arm=corridor_arm)

        return self.scenario_state()

    def _next_id(self, arm: str, vtype: str) -> str:
        prefix = {
            "two_wheeler": "2W",
            "auto_rickshaw": "AU",
            "car": "CR",
            "bus": "BS",
            "ambulance": "AM",
        }.get(vtype, "VH")
        vid = f"{arm[0]}-{prefix}-{self._next_vehicle_seq:04d}"
        self._next_vehicle_seq += 1
        return vid

    def _pick_vehicle_type(self, scenario_id: str) -> str:
        if scenario_id == "IT_CORRIDOR_PEAK":
            weights = (0.34, 0.16, 0.36, 0.14)
        elif scenario_id == "LOW_VOLUME_VLM_EDGE":
            weights = (0.42, 0.25, 0.25, 0.08)
        else:
            weights = (0.38, 0.22, 0.28, 0.12)
        return self._rng.choices(
            ("two_wheeler", "auto_rickshaw", "car", "bus"),
            weights=weights,
            k=1,
        )[0]

    def _spawn_vehicle(
        self,
        arm: str,
        vtype: str | None = None,
        lane: int | None = None,
        progress: float = 0.02,
        is_emergency: bool | None = None,
    ) -> SimVehicle | None:
        chosen_type = vtype or self._pick_vehicle_type(self._active_scenario)
        chosen_lane = lane if lane is not None else self._rng.randint(0, 1)
        emergency_flag = bool(is_emergency) if is_emergency is not None else (chosen_type == "ambulance")

        # Prevent spawning directly on top of another vehicle near entry
        lane_vehicles = [v for v in self._vehicles[arm] if v.lane == chosen_lane]
        min_gap = VEHICLE_MIN_GAP[chosen_type]
        for existing in lane_vehicles:
            if abs(existing.progress - progress) < min_gap:
                # Try the alternate lane if entry is occupied
                alt_lane = 1 - chosen_lane
                alt_vehicles = [v for v in self._vehicles[arm] if v.lane == alt_lane]
                if all(abs(v.progress - progress) >= min_gap for v in alt_vehicles):
                    chosen_lane = alt_lane
                    break
                return None

        veh = SimVehicle(
            id=self._next_id(arm, chosen_type),
            arm=arm,
            vtype=chosen_type,
            lane=chosen_lane,
            progress=progress,
            speed=VEHICLE_BASE_SPEED[chosen_type],
            is_emergency=emergency_flag,
            color_idx=self._rng.randint(0, len(CAR_PALETTE_BGR) - 1),
        )
        self._vehicles[arm].append(veh)
        return veh

    def _seed_scenario_vehicles(
        self,
        scenario_id: str,
        corridor_arm: str | None = None,
    ) -> None:
        """Populate deterministic yet lively traffic queues tailored to the selected scenario."""
        for arm in ARMS:
            self._vehicles[arm].clear()

        if scenario_id == "IT_CORRIDOR_PEAK":
            target_counts = {"NORTH": 4, "SOUTH": 3, "EAST": 15, "WEST": 16}
            if corridor_arm and corridor_arm.upper() in ARMS:
                c_arm = corridor_arm.upper()
                opp = {"NORTH": "SOUTH", "SOUTH": "NORTH", "EAST": "WEST", "WEST": "EAST"}[c_arm]
                target_counts[c_arm] = max(target_counts[c_arm], 16)
                target_counts[opp] = max(target_counts[opp], 15)
        elif scenario_id == "LOW_VOLUME_VLM_EDGE":
            target_counts = {"NORTH": 2, "SOUTH": 1, "EAST": 2, "WEST": 1}
        else:  # NORMAL_BALANCED
            target_counts = {"NORTH": 4, "SOUTH": 3, "EAST": 5, "WEST": 4}

        for arm, count in target_counts.items():
            # Place vehicles in neat lanes back from the stop line without rejecting larger trailing types
            lane_cursor = [0.432, 0.422]
            prev_pos: list[float | None] = [None, None]
            prev_gap: list[float] = [0.0, 0.0]
            for idx in range(count):
                lane = idx % 2
                if scenario_id == "IT_CORRIDOR_PEAK" and arm in ("EAST", "WEST"):
                    if idx == 0 or (arm == "WEST" and idx == 1):
                        vtype = "bus"
                    elif idx >= 10:
                        vtype = "two_wheeler" if idx % 2 == 0 else "auto_rickshaw"
                    else:
                        vtype = self._pick_vehicle_type(scenario_id)
                        if vtype == "bus":
                            vtype = ("two_wheeler", "auto_rickshaw", "car")[idx % 3]
                elif scenario_id == "LOW_VOLUME_VLM_EDGE" and arm == "NORTH" and idx == 0:
                    vtype = "bus"
                else:
                    vtype = self._pick_vehicle_type(scenario_id)

                req_gap = VEHICLE_MIN_GAP[vtype]
                if prev_pos[lane] is None:
                    pos = lane_cursor[lane]
                else:
                    pos = min(lane_cursor[lane], prev_pos[lane] - max(prev_gap[lane], req_gap) - 0.002)
                if pos < 0.012:
                    continue
                spawned = self._spawn_vehicle(arm=arm, vtype=vtype, lane=lane, progress=pos)
                if spawned is not None:
                    prev_pos[spawned.lane] = spawned.progress
                    prev_gap[spawned.lane] = req_gap
                    lane_cursor[spawned.lane] = spawned.progress - req_gap - 0.002

    def _spawn_intersection_jam(self, jam_arm: str | None = None) -> None:
        """Randomly pick an arm/direction and inject stalled middle-box gridlock for 5s hold + slow gradual clear."""
        self._jam_active = True
        self._jam_clearing = False
        self._jam_cleared = False
        self._jam_elapsed = 0.0
        self._jam_hold_duration = 5.0
        self._jam_hold_remaining_sec = 5.0
        self._jam_release_delays = {}

        if jam_arm and jam_arm.upper() in ARMS:
            chosen_arm = jam_arm.upper()
        else:
            pool = [a for a in ARMS if a != self._last_jam_arm] or list(ARMS)
            chosen_arm = random.choice(pool)
        self._last_jam_arm = chosen_arm
        self._jam_arm = chosen_arm

        cross_arm = "EAST" if chosen_arm in ("NORTH", "SOUTH") else "NORTH"
        jam_specs = (
            (chosen_arm, "car", 0, 0.57, 0.0),
            (cross_arm, "bus", 1, 0.52, 0.5),
            (chosen_arm, "auto_rickshaw", 1, 0.48, 0.9),
        )
        for arm, vtype, lane, prog, rel_delay in jam_specs:
            vid = f"{arm[0]}-JM-{self._next_vehicle_seq:04d}"
            self._next_vehicle_seq += 1
            self._jam_release_delays[vid] = rel_delay
            self._vehicles[arm].append(
                SimVehicle(
                    id=vid,
                    arm=arm,
                    vtype=vtype,
                    lane=lane,
                    progress=prog,
                    speed=0.0,
                    is_emergency=False,
                    color_idx=self._rng.randint(0, len(CAR_PALETTE_BGR) - 1),
                )
            )

    def inject_bridge_arrival(
        self,
        arm: str,
        vtype: str,
        lane: int = 0,
        is_emergency: bool = False,
    ) -> bool:
        """Inject a bridge vehicle at progress=0.01 in its matching lane; return False if entry blocked so it waits cleanly at 0.96."""
        arm_u = arm.upper().strip()
        if arm_u not in ARMS or arm_u == self._forced_empty_arm:
            return False
        chosen_lane = 0 if int(lane) <= 0 else 1
        if is_emergency:
            if not any(v.is_emergency for v in self._vehicles[arm_u]):
                self.spawn_corridor_ambulance(arm=arm_u, progress=0.02, lane=chosen_lane)
            return True
        queued_cnt = sum(1 for v in self._vehicles[arm_u] if v.progress <= STOP_LINE_PROGRESS + 0.03)
        chosen_vt = vtype if vtype in VEHICLE_TYPES and vtype != "ambulance" else "car"
        gap = VEHICLE_MIN_GAP[chosen_vt]
        lane_vehs = [v for v in self._vehicles[arm_u] if v.lane == chosen_lane]
        if queued_cnt >= 18 or any(v.progress < gap + 0.015 for v in lane_vehs):
            return False
        self._vehicles[arm_u].append(
            SimVehicle(
                id=self._next_id(arm_u, chosen_vt),
                arm=arm_u,
                vtype=chosen_vt,
                lane=chosen_lane,
                progress=0.01,
                speed=VEHICLE_BASE_SPEED[chosen_vt],
                is_emergency=False,
                color_idx=self._rng.randint(0, len(CAR_PALETTE_BGR) - 1),
            )
        )
        return True

    def spawn_corridor_ambulance(
        self,
        arm: str,
        progress: float = 0.14,
        lane: int = 1,
    ) -> SimVehicle:
        """Spawn a single corridor-handed-off 108 Ambulance onto the target arm once."""
        arm_u = arm.upper().strip()
        if arm_u not in ARMS:
            raise ValueError(f"Invalid arm '{arm}'")
        self._vehicles[arm_u] = [
            v
            for v in self._vehicles[arm_u]
            if not v.is_emergency and not (v.lane == lane and abs(v.progress - progress) < VEHICLE_MIN_GAP["ambulance"])
        ]
        amb = SimVehicle(
            id=self._next_id(arm_u, "ambulance"),
            arm=arm_u,
            vtype="ambulance",
            lane=lane,
            progress=progress,
            speed=VEHICLE_BASE_SPEED["ambulance"],
            is_emergency=True,
            color_idx=0,
        )
        self._vehicles[arm_u].append(amb)
        self._last_ambulance_spawn_at = time.monotonic()
        return amb

    def _spawn_random_single_ambulance(self, target_arm: str | None = None) -> None:
        """Pick a random arm and spawn 1 ambulance ONCE at progress=0.14 (never respawns)."""
        for arm in ARMS:
            self._vehicles[arm] = [v for v in self._vehicles[arm] if not v.is_emergency]

        if target_arm and target_arm.upper() in ARMS:
            chosen = target_arm.upper()
        else:
            pool = [a for a in ARMS if a != self._last_random_amb_arm] or list(ARMS)
            chosen = random.choice(pool)
        self._last_random_amb_arm = chosen
        self._dual_ambulance_arms = [chosen]
        self.spawn_corridor_ambulance(arm=chosen, progress=0.14, lane=1)

    def _spawn_dual_ambulances(
        self,
        signal_colors: dict[str, str] | None = None,
        primary_arm: str | None = None,
        corridor_arm: str | None = None,
        avoid_arm: str | None = None,
    ) -> None:
        """Spawn Ambulance A near stop line (progress=0.32) and Ambulance B further back (progress=0.12)."""
        for arm in ARMS:
            self._vehicles[arm] = [v for v in self._vehicles[arm] if not v.is_emergency]

        if primary_arm and primary_arm.upper() in ARMS:
            arm_a = primary_arm.upper()
        elif corridor_arm and corridor_arm.upper() in ARMS:
            arm_a = corridor_arm.upper()
        else:
            arm_a = "WEST"

        non_a = [a for a in ARMS if a != arm_a]
        non_green_b = [a for a in non_a if not signal_colors or signal_colors.get(a, "RED") != "GREEN"]
        perp_axis = {"NORTH", "SOUTH"} if arm_a in ("EAST", "WEST") else {"EAST", "WEST"}
        perp_cands = [a for a in (non_green_b or non_a) if a in perp_axis]
        avoid_u = avoid_arm.upper() if avoid_arm else None
        preferred_perp = [a for a in perp_cands if a != avoid_u]
        preferred_any = [a for a in (non_green_b or non_a) if a != avoid_u]
        arm_b = (preferred_perp or perp_cands or preferred_any or non_green_b or non_a)[0]

        self._dual_ambulance_arms = [arm_a, arm_b]
        for target_arm, lane, pos in ((arm_a, 1, 0.32), (arm_b, 0, 0.12)):
            self._vehicles[target_arm] = [
                v
                for v in self._vehicles[target_arm]
                if not (v.lane == lane and abs(v.progress - pos) < VEHICLE_MIN_GAP["ambulance"])
            ]
            self._vehicles[target_arm].append(
                SimVehicle(
                    id=self._next_id(target_arm, "ambulance"),
                    arm=target_arm,
                    vtype="ambulance",
                    lane=lane,
                    progress=pos,
                    speed=VEHICLE_BASE_SPEED["ambulance"],
                    is_emergency=True,
                    color_idx=0,
                )
            )
        self._last_ambulance_spawn_at = time.monotonic()

    def _maybe_spawn_arrivals(self, dt: float, signal_colors: dict[str, str]) -> None:
        """Stochastically inject arriving vehicles matching active scenario flow profile."""
        # When live .mp4 video captures are active, sync_with_detections drives non-emergency spawning
        if not self._video_captures:
            if self._active_scenario == "IT_CORRIDOR_PEAK":
                rates = {"NORTH": 0.20, "SOUTH": 0.18, "EAST": 1.15, "WEST": 1.25}
                max_per_arm = {"NORTH": 6, "SOUTH": 5, "EAST": 18, "WEST": 18}
            elif self._active_scenario in ("LOW_VOLUME_VLM_EDGE", "SIMULATE_VLM_STALL"):
                rates = {"NORTH": 0.10, "SOUTH": 0.08, "EAST": 0.10, "WEST": 0.08}
                max_per_arm = {"NORTH": 3, "SOUTH": 3, "EAST": 3, "WEST": 3}
            else:
                rates = {"NORTH": 0.20, "SOUTH": 0.18, "EAST": 0.22, "WEST": 0.20}
                max_per_arm = {"NORTH": 5, "SOUTH": 5, "EAST": 6, "WEST": 5}

            for arm in ARMS:
                if arm == self._forced_empty_arm:
                    continue
                queued = sum(1 for v in self._vehicles[arm] if v.progress <= STOP_LINE_PROGRESS)
                if queued >= max_per_arm[arm]:
                    continue
                prob = rates[arm] * dt
                if self._rng.random() < prob:
                    self._spawn_vehicle(arm=arm, progress=0.02)

    def step(self, dt: float, signal_colors: dict[str, str]) -> dict[str, Any]:
        """Advance vehicle physics by dt seconds and return frames, hints, and telemetry."""
        self._tick += 1
        self._tie_frame_cache = None
        dt = max(0.02, min(dt, 0.25))
        self._last_dt = dt
        if self._jam_active:
            self._jam_elapsed += dt
            self._jam_hold_remaining_sec = round(max(0.0, self._jam_hold_duration - self._jam_elapsed), 2)
            self._jam_clearing = self._jam_hold_remaining_sec <= 0.0
        else:
            self._jam_hold_remaining_sec = 0.0
            self._jam_clearing = False
        jam_elapsed = self._jam_elapsed if self._jam_active else 0.0

        self._maybe_spawn_arrivals(dt, signal_colors)
        exited_by_arm: dict[str, list[dict[str, Any]]] = {arm: [] for arm in ARMS}

        for arm in ARMS:
            color = signal_colors.get(arm, "RED")
            # Process per lane front-to-back so following vehicles respect min gap
            next_list: list[SimVehicle] = []
            for lane in (0, 1):
                lane_vehs = [v for v in self._vehicles[arm] if v.lane == lane]
                lane_vehs.sort(key=lambda v: v.progress, reverse=True)

                front_progress: float | None = None
                for veh in lane_vehs:
                    is_jam_box = "-JM-" in veh.id
                    base_spd = 0.21 if veh.is_emergency else VEHICLE_BASE_SPEED[veh.vtype]
                    gap = VEHICLE_MIN_GAP[veh.vtype]
                    max_by_front = (front_progress - gap) if front_progress is not None else 1.2

                    if is_jam_box:
                        if self._jam_active and jam_elapsed < self._jam_hold_duration:
                            # Hold stalled gridlock completely stationary inside middle box [0.47..0.60] for 5.0s
                            veh.speed = 0.0
                        else:
                            clear_elapsed = max(0.0, jam_elapsed - self._jam_hold_duration)
                            rel_delay = self._jam_release_delays.get(veh.id, 0.0)
                            if clear_elapsed >= rel_delay:
                                desired_spd = 0.048
                                veh.progress = veh.progress + desired_spd * dt
                                veh.speed = desired_spd
                            else:
                                veh.speed = 0.0
                    elif veh.is_emergency:
                        # Priority 108 Ambulance has siren right-of-way (never trapped behind synced traffic)
                        if veh.progress > STOP_LINE_PROGRESS + 0.005 or color == "GREEN":
                            desired_spd = base_spd * (1.2 if veh.progress > STOP_LINE_PROGRESS + 0.005 else 1.0)
                            veh.progress = veh.progress + desired_spd * dt
                            veh.speed = desired_spd
                        else:
                            # Hold exact queued approach distance behind stop line while non-green
                            veh.progress = min(veh.progress, QUEUE_STOP_PROGRESS)
                            veh.speed = 0.0
                    elif veh.progress > STOP_LINE_PROGRESS + 0.005:
                        # Already inside or past stop line: clear intersection cleanly
                        desired_spd = base_spd * (1.2 if veh.is_emergency else 1.1)
                        new_prog = min(veh.progress + desired_spd * dt, max_by_front)
                        actual_spd = max(0.0, (new_prog - veh.progress) / dt)
                        veh.progress = new_prog
                        veh.speed = actual_spd
                    elif color == "GREEN":
                        desired_spd = base_spd
                        new_prog = min(veh.progress + desired_spd * dt, max_by_front)
                        actual_spd = max(0.0, (new_prog - veh.progress) / dt)
                        veh.progress = new_prog
                        veh.speed = actual_spd
                    elif color == "YELLOW":
                        # Slow down smoothly and hold before stop line
                        dist_to_stop = max(0.0, QUEUE_STOP_PROGRESS - veh.progress)
                        desired_spd = min(base_spd * 0.45, dist_to_stop * 1.6) if dist_to_stop > 0.004 else 0.0
                        cap = min(QUEUE_STOP_PROGRESS, max_by_front)
                        new_prog = min(veh.progress + desired_spd * dt, cap)
                        actual_spd = max(0.0, (new_prog - veh.progress) / dt)
                        veh.progress = new_prog
                        veh.speed = actual_spd
                    else:
                        # RED or ALL_RED: creep smoothly to back of queue and wait behind stop line
                        cap = min(QUEUE_STOP_PROGRESS, max_by_front)
                        if veh.progress < cap - 0.002:
                            dist = cap - veh.progress
                            desired_spd = min(base_spd * 0.85, dist * 2.2)
                            new_prog = min(veh.progress + desired_spd * dt, cap)
                            actual_spd = max(0.0, (new_prog - veh.progress) / dt)
                        else:
                            new_prog = min(veh.progress, cap)
                            actual_spd = 0.0
                        veh.progress = new_prog
                        veh.speed = actual_spd

                    if veh.progress <= STOP_LINE_PROGRESS + 0.005 and veh.speed < 0.015:
                        veh.wait_sec += dt
                        self.cumulative_wait_sec += dt
                        self.total_wait_samples += 1

                    exit_threshold = 0.99 if veh.is_emergency else 1.0
                    if veh.progress < exit_threshold:
                        next_list.append(veh)
                        front_progress = veh.progress
                    else:
                        self.total_cleared_ai += 1
                        exited_by_arm[arm].append(
                            {
                                "id": veh.id,
                                "type": veh.vtype,
                                "lane": veh.lane,
                                "is_emergency": veh.is_emergency,
                            }
                        )

            self._vehicles[arm] = next_list

        box_jam_present = any(
            0.45 <= v.progress <= 0.64
            for a in ARMS
            for v in self._vehicles[a]
            if "-JM-" in v.id
        )
        if self._jam_active and not box_jam_present:
            self._jam_active = False
            self._jam_clearing = False
            self._jam_hold_remaining_sec = 0.0
            self._jam_arm = None
            self._jam_cleared = True
            if self._active_scenario == "INTERSECTION_BLOCKED":
                self._active_scenario = "NORMAL_BALANCED"

        organic_jam = any(
            0.45 <= v.progress <= 0.64
            and v.speed <= 0.02
            and signal_colors.get(a, "RED") != "GREEN"
            and "-JM-" not in v.id
            for a in ARMS
            for v in self._vehicles[a]
        )
        junction_blocked = box_jam_present or organic_jam

        # Generate per-arm frames + synthetic_hints
        frames_bgr: dict[str, np.ndarray | None] = {}
        hints_by_arm: dict[str, list[dict[str, Any]]] = {}
        camera_ok: dict[str, bool] = {}

        for arm in ARMS:
            if self._camera_drop_simulated:
                camera_ok[arm] = False
                frames_bgr[arm] = None
                hints_by_arm[arm] = []
            else:
                frame, hints = self._acquire_arm_frame(arm, signal_colors.get(arm, "RED"), dt=dt)
                camera_ok[arm] = True
                frames_bgr[arm] = frame
                hints_by_arm[arm] = hints

        ambulance_progress: dict[str, float | None] = {}
        active_ambulances: list[dict[str, Any]] = []
        for arm in ARMS:
            amb_vehs = [v for v in self._vehicles[arm] if v.is_emergency]
            ambulance_progress[arm] = round(max(v.progress for v in amb_vehs), 4) if amb_vehs else None
            for v in amb_vehs:
                active_ambulances.append({"id": v.id, "arm": v.arm, "progress": round(v.progress, 4)})

        return {
            "frames_bgr": frames_bgr,
            "hints_by_arm": hints_by_arm,
            "camera_ok": camera_ok,
            "vehicles_sim": self.get_vehicles_sim(),
            "arm_queue_stats": self.get_arm_queue_stats(),
            "ambulance_progress": ambulance_progress,
            "active_ambulances": active_ambulances,
            "exited_by_arm": exited_by_arm,
            "junction_blocked": junction_blocked,
            "jam_hold_remaining_sec": round(self._jam_hold_remaining_sec, 1),
            "jam_clearing": self._jam_clearing,
            "jam_blocked_arm": self._jam_arm,
        }

    def _pick_detected_vehicle_type(self, counts_by_type: dict[str, int]) -> str:
        """Sample a vehicle type matching live NPU detections (excluding emergency ambulances)."""
        pool: list[str] = []
        weights: list[int] = []
        for vt in ("two_wheeler", "auto_rickshaw", "car", "bus"):
            cnt = int(counts_by_type.get(vt, 0))
            if cnt > 0:
                pool.append(vt)
                weights.append(cnt)
        if not pool:
            return self._pick_vehicle_type(self._active_scenario)
        return self._rng.choices(pool, weights=weights, k=1)[0]

    @staticmethod
    def _extract_det_spatial(det: dict[str, Any]) -> tuple[str, int, float, bool]:
        """Extract (vtype, lane, bottom_y_norm, is_emergency) defensively from a detection dict."""
        raw_t = str(det.get("type", "car")).lower().strip()
        vtype = raw_t if raw_t in VEHICLE_TYPES else "car"
        is_emerg = bool(det.get("is_emergency", False) or vtype == "ambulance")
        bbox = det.get("bbox", [0, 0, 0, 0])
        if "bottom_y_norm" in det:
            by_norm = float(det["bottom_y_norm"])
        elif len(bbox) == 4:
            by_norm = float(bbox[3]) / 480.0
        else:
            by_norm = 0.5
        by_norm = max(0.0, min(1.0, by_norm))

        if "lane_idx" in det:
            lane = 0 if int(det["lane_idx"]) <= 0 else 1
        else:
            if "x_center_norm" in det:
                xc = float(det["x_center_norm"])
            elif len(bbox) == 4:
                xc = ((float(bbox[0]) + float(bbox[2])) * 0.5) / 640.0
            else:
                xc = 0.5
            lane = 0 if xc < 0.5 else 1
        return vtype, lane, by_norm, is_emerg

    @staticmethod
    def _deoverlap_lane_positions(vehicles: list[SimVehicle], min_prog: float, max_prog: float) -> None:
        """Maintain gentle visual separation within a lane without exceeding [min_prog, max_prog]."""
        for lane in (0, 1):
            lane_vehs = sorted(
                (v for v in vehicles if v.lane == lane and min_prog <= v.progress <= max_prog),
                key=lambda v: v.progress,
                reverse=True,
            )
            for idx in range(1, len(lane_vehs)):
                ahead = lane_vehs[idx - 1]
                cur = lane_vehs[idx]
                if ahead.progress - cur.progress < 0.032:
                    cur.progress = round(max(min_prog, ahead.progress - 0.032), 4)

    @staticmethod
    def _unique_sync_id(arm: str, idx: int, vtype: str, assigned_ids: set[str]) -> str:
        """Mint a collision-free SimVehicle id within the current arm sync pass."""
        base = f"{arm[0]}-{idx:02d}-{vtype[:2].upper()}"
        cand = base
        suffix = 1
        while cand in assigned_ids:
            cand = f"{base}-{suffix}"
            suffix += 1
        assigned_ids.add(cand)
        return cand

    def sync_with_detections(
        self,
        arm_detections: dict[str, dict[str, Any]],
        signal_colors: dict[str, str],
    ) -> list[dict[str, Any]]:
        """Sync vehicles_sim cleanly; in pure synthetic mode physics ground truth is already 100% locked."""
        if self._camera_drop_simulated:
            return self.get_vehicles_sim()
        if not self._video_captures:
            if self._forced_empty_arm:
                self._vehicles[self._forced_empty_arm].clear()
            return self.get_vehicles_sim()

        dt = max(0.02, min(0.25, self._last_dt))

        for arm in ARMS:
            if arm == self._forced_empty_arm:
                self._vehicles[arm].clear()
                self._prev_signal_colors[arm] = signal_colors.get(arm, "RED")
                continue

            det = arm_detections.get(arm, {})
            if det.get("camera_ok") is False:
                self._vehicles[arm].clear()
                self._prev_signal_colors[arm] = signal_colors.get(arm, "RED")
                continue

            raw_dets = det.get("detections")
            if raw_dets is None:
                self._prev_signal_colors[arm] = signal_colors.get(arm, "RED")
                continue

            color = signal_colors.get(arm, "RED")
            capped_dets = list(raw_dets)
            if len(capped_dets) > 24:
                capped_dets = sorted(
                    capped_dets,
                    key=lambda d: (
                        1 if (d.get("is_emergency") or d.get("type") == "ambulance") else 0,
                        1 if "-JM-" in str(d.get("id", "")) else 0,
                        float(d.get("bottom_y_norm", 0.0)),
                    ),
                    reverse=True,
                )[:24]

            if not capped_dets:
                self._vehicles[arm].clear()
                self._prev_signal_colors[arm] = color
                continue

            prev_vehs = list(self._vehicles[arm])
            prev_by_id = {v.id: v for v in prev_vehs}
            prev_regular = [v for v in prev_vehs if not v.is_emergency and "-JM-" not in v.id]
            used_prev_ids: set[str] = set()
            assigned_ids: set[str] = set()
            synced: list[SimVehicle] = []

            # Pass 1: Reserve tracked emergency/jam IDs first so later regular indices cannot collide
            regular_entries: list[tuple[int, dict[str, Any], str, int, float, bool, float]] = []
            for idx, d in enumerate(capped_dets):
                vtype, lane, by_norm, is_emerg = self._extract_det_spatial(d)
                did = str(d.get("id", ""))
                base_spd = 0.21 if is_emerg else VEHICLE_BASE_SPEED[vtype]
                if did in prev_by_id and (is_emerg or "-JM-" in did) and did not in assigned_ids:
                    pv = prev_by_id[did]
                    used_prev_ids.add(pv.id)
                    assigned_ids.add(pv.id)
                    synced.append(pv)
                else:
                    regular_entries.append((idx, d, vtype, lane, by_norm, is_emerg, base_spd))

            # Pass 2: Match prior moving IDs on GREEN/YELLOW first so unmatched fallback IDs stay collision-free
            deferred_fallbacks: list[tuple[int, str, int, float, bool, float]] = []
            for idx, _d, vtype, lane, by_norm, is_emerg, base_spd in regular_entries:
                if color == "GREEN":
                    candidates = [
                        v for v in prev_regular
                        if v.id not in used_prev_ids and v.id not in assigned_ids and v.vtype == vtype and v.lane == lane
                    ]
                    if not candidates:
                        candidates = [
                            v for v in prev_regular
                            if v.id not in used_prev_ids and v.id not in assigned_ids and v.lane == lane
                        ]
                    if not candidates:
                        candidates = [
                            v for v in prev_regular
                            if v.id not in used_prev_ids and v.id not in assigned_ids
                        ]
                    if candidates:
                        target_red_p = 0.06 + by_norm * 0.38
                        pv = min(candidates, key=lambda v: abs(v.progress - target_red_p))
                        used_prev_ids.add(pv.id)
                        assigned_ids.add(pv.id)
                        new_p = pv.progress + base_spd * dt
                        if new_p > 0.92:
                            self.total_cleared_ai += 1
                            new_p = 0.06 + by_norm * 0.24
                        synced.append(
                            SimVehicle(
                                id=pv.id,
                                arm=arm,
                                vtype=vtype,
                                lane=lane,
                                progress=round(max(0.06, min(0.92, new_p)), 4),
                                speed=round(base_spd, 4),
                                is_emergency=is_emerg,
                                color_idx=pv.color_idx,
                            )
                        )
                    else:
                        deferred_fallbacks.append((idx, vtype, lane, by_norm, is_emerg, base_spd))
                elif color == "YELLOW":
                    crossing_cands = [
                        v for v in prev_regular
                        if v.id not in used_prev_ids and v.id not in assigned_ids and v.progress > 0.445 and v.lane == lane
                    ]
                    if crossing_cands:
                        pv = max(crossing_cands, key=lambda v: v.progress)
                        used_prev_ids.add(pv.id)
                        assigned_ids.add(pv.id)
                        new_p = min(0.92, pv.progress + base_spd * 1.15 * dt)
                        synced.append(
                            SimVehicle(
                                id=pv.id,
                                arm=arm,
                                vtype=vtype,
                                lane=lane,
                                progress=round(new_p, 4),
                                speed=round(base_spd * 1.15, 4),
                                is_emergency=is_emerg,
                                color_idx=pv.color_idx,
                            )
                        )
                    else:
                        deferred_fallbacks.append((idx, vtype, lane, by_norm, is_emerg, base_spd))
                else:
                    deferred_fallbacks.append((idx, vtype, lane, by_norm, is_emerg, base_spd))

            # Pass 3: Assign guaranteed-unique IDs to remaining detections (after all reused pv.ids are reserved!)
            for idx, vtype, lane, by_norm, is_emerg, base_spd in deferred_fallbacks:
                uid = self._unique_sync_id(arm, idx, vtype, assigned_ids)
                if color == "GREEN":
                    if by_norm >= 0.48:
                        init_p = 0.45 + ((by_norm - 0.48) / 0.52) * 0.43
                    else:
                        init_p = 0.08 + (by_norm / 0.48) * 0.36
                    spd = base_spd
                else:
                    init_p = 0.06 + by_norm * 0.38
                    spd = 0.0
                synced.append(
                    SimVehicle(
                        id=uid,
                        arm=arm,
                        vtype=vtype,
                        lane=lane,
                        progress=round(max(0.06, min(0.92, init_p)), 4),
                        speed=round(spd, 4),
                        is_emergency=is_emerg,
                        color_idx=(idx + len(arm)) % len(CAR_PALETTE_BGR),
                    )
                )

            if color in ("RED", "ALL_RED"):
                self._deoverlap_lane_positions(synced, 0.06, 0.44)

            self._vehicles[arm] = synced
            self._prev_signal_colors[arm] = color

        return self.get_vehicles_sim()

    def get_vehicles_sim(self) -> list[dict[str, Any]]:
        """Return serialized list of all active vehicles across all 4 arms."""
        items: list[dict[str, Any]] = []
        for arm in ARMS:
            for veh in self._vehicles[arm]:
                items.append(veh.to_dict())
        return items

    def get_arm_queue_stats(self) -> dict[str, dict[str, Any]]:
        """Return ground-truth queue statistics per arm for fallback/KPI accounting."""
        stats: dict[str, dict[str, Any]] = {}
        for arm in ARMS:
            queued = [v for v in self._vehicles[arm] if v.progress <= STOP_LINE_PROGRESS + 0.03]
            counts = {vt: 0 for vt in VEHICLE_TYPES}
            pcu = 0.0
            emergency = False
            for veh in queued:
                counts[veh.vtype] += 1
                pcu += PCU_WEIGHTS[veh.vtype]
                if veh.is_emergency and veh.progress <= 0.64:
                    emergency = True
            if not emergency:
                # Include approaching/crossing ambulance inside center box [0.47..0.64] before switchover
                emergency = any(v.is_emergency and v.progress <= 0.64 for v in self._vehicles[arm])
            stats[arm] = {
                "queued_vehicles": len(queued),
                "pcu": round(pcu, 2),
                "counts": counts,
                "emergency": emergency,
            }
        return stats

    def get_no_signal_frame(self, arm: str) -> np.ndarray:
        """Return a CCTV no-signal frame for dropped camera visualization."""
        frame = self._no_signal_template.copy()
        cv2.putText(
            frame,
            f"CAM-{arm[0]} ({arm}) | {self.junction_id}",
            (22, 36),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (180, 190, 210),
            2,
            cv2.LINE_AA,
        )
        return frame

    @staticmethod
    def _project_video_sprite_bbox(veh: SimVehicle) -> tuple[int, int, int, int]:
        """Project approach/crossing progress of injected ambulance or jam vehicle onto 640x480 video frame."""
        p = max(0.05, min(0.90, veh.progress))
        if p <= 0.44:
            t = (p - 0.05) / 0.39
            y2 = int(175 + t * 270)
            w = int(42 + t * 56)
            h = int(58 + t * 72)
        else:
            y2 = int(445 + ((p - 0.44) / 0.46) * 28)
            w, h = 98, 130
        cx = 235 if veh.lane == 0 else 455
        x1 = max(8, cx - w // 2)
        x2 = min(632, cx + w // 2)
        y1 = max(36, y2 - h)
        y2 = min(476, y2)
        return x1, y1, x2, y2

    def _acquire_arm_frame(
        self,
        arm: str,
        signal_color: str,
        dt: float = 0.1,
    ) -> tuple[np.ndarray, list[dict[str, Any]]]:
        """Read next frame from optional MP4 or render synthetic Indian traffic CCTV frame."""
        if self._active_scenario == "EMPTY_ACTIVE_ROAD" and arm == self._forced_empty_arm:
            return self._render_synthetic_frame(arm, signal_color)

        if self._active_scenario == "EQUAL_VOLUME_TIE" and arm in self._tied_arms and self._video_captures:
            if self._tie_frame_cache is None:
                ref_arm = "SOUTH" if "SOUTH" in self._video_captures else next(iter(self._video_captures))
                ref_cap = self._video_captures[ref_arm]
                ok, ref_frame = ref_cap.read()
                if not ok or ref_frame is None:
                    ref_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, ref_frame = ref_cap.read()
                if ok and ref_frame is not None:
                    self._tie_frame_cache = (
                        cv2.resize(ref_frame, (640, 480))
                        if ref_frame.shape[:2] != (480, 640)
                        else ref_frame.copy()
                    )
            if self._tie_frame_cache is not None:
                frame = self._tie_frame_cache.copy()
                sig_bgr = {
                    "GREEN": (80, 220, 90),
                    "YELLOW": (40, 200, 255),
                    "RED": (65, 70, 245),
                }.get(signal_color, (65, 70, 245))
                cv2.rectangle(frame, (496, 8), (632, 30), (12, 16, 24), -1)
                cv2.rectangle(frame, (496, 8), (632, 30), (55, 72, 98), 1)
                cv2.circle(frame, (620, 19), 5, sig_bgr, -1)
                cv2.putText(
                    frame,
                    f"LIVE {arm[:1]} | {signal_color}",
                    (503, 23),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.38,
                    (210, 225, 245),
                    1,
                    cv2.LINE_AA,
                )
                return frame, []

        cap = self._video_captures.get(arm)
        if cap is not None:
            vid_fps = self._video_fps.get(arm, 10.0)
            if vid_fps > 12.5:
                self._video_accum[arm] = self._video_accum.get(arm, 0.0) + vid_fps * dt
                steps = max(1, int(self._video_accum[arm]))
                self._video_accum[arm] -= steps
                for _ in range(steps - 1):
                    if not cap.grab():
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        cap.grab()
            ok, vid_frame = cap.read()
            if not ok or vid_frame is None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, vid_frame = cap.read()
            if ok and vid_frame is not None:
                if vid_frame.shape[0] != 480 or vid_frame.shape[1] != 640:
                    frame = cv2.resize(vid_frame, (640, 480))
                else:
                    frame = vid_frame.copy()

                if self._active_scenario == "LOW_VOLUME_VLM_EDGE":
                    # Single-lane zoomed ROI keeps real traffic feed while demonstrating low-volume VLM edge routing
                    frame = cv2.resize(frame[260:480, 390:640], (640, 480))

                hints: list[dict[str, Any]] = []
                # Inject priority 108 Ambulance(s) & intersection-jam sprites dynamically with distance-scaled bbox
                injected_vehs = [
                    v
                    for v in self._vehicles[arm]
                    if (v.is_emergency or "-JM-" in v.id) and v.progress <= 0.90
                ]
                injected_vehs.sort(key=lambda v: v.progress)
                for veh in injected_vehs:
                    ax1, ay1, ax2, ay2 = self._project_video_sprite_bbox(veh)
                    self._draw_vehicle(frame, veh, ax1, ay1, ax2, ay2)
                    hints.append(
                        {
                            "id": veh.id,
                            "type": veh.vtype,
                            "bbox": [ax1, ay1, ax2, ay2],
                            "confidence": 0.97 if veh.is_emergency else 0.93,
                            "is_emergency": veh.is_emergency,
                        }
                    )

                # Compact top-right live CCTV signal badge (leaves top-left DPDP badge clear)
                sig_bgr = {
                    "GREEN": (80, 220, 90),
                    "YELLOW": (40, 200, 255),
                    "RED": (65, 70, 245),
                }.get(signal_color, (65, 70, 245))
                cv2.rectangle(frame, (496, 8), (632, 30), (12, 16, 24), -1)
                cv2.rectangle(frame, (496, 8), (632, 30), (55, 72, 98), 1)
                cv2.circle(frame, (620, 19), 5, sig_bgr, -1)
                cv2.putText(
                    frame,
                    f"LIVE {arm[:1]} | {signal_color}",
                    (503, 23),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.38,
                    (210, 225, 245),
                    1,
                    cv2.LINE_AA,
                )
                return frame, hints

        return self._render_synthetic_frame(arm, signal_color)

    @staticmethod
    def _build_no_signal_frame() -> np.ndarray:
        frame = np.full((480, 640, 3), (18, 22, 32), dtype=np.uint8)
        # Subtle scanlines
        frame[::6, :] = (24, 29, 42)
        cv2.rectangle(frame, (120, 185), (520, 295), (30, 35, 95), -1)
        cv2.rectangle(frame, (120, 185), (520, 295), (75, 85, 235), 2)
        cv2.putText(
            frame,
            "VIDEO FEED LOST - NO SIGNAL",
            (152, 234),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.72,
            (140, 160, 255),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            frame,
            "WATCHDOG FAILOVER MONITORING ACTIVE",
            (168, 268),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (180, 195, 220),
            1,
            cv2.LINE_AA,
        )
        return frame

    @staticmethod
    def _build_road_template() -> np.ndarray:
        """Pre-render 640x480 perspective road template with Indian curb & lane markings."""
        canvas = np.full((480, 640, 3), (24, 30, 36), dtype=np.uint8)

        # Perspective road polygon
        road_poly = np.array([[210, 58], [430, 58], [560, 480], [80, 480]], dtype=np.int32)
        cv2.fillPoly(canvas, [road_poly], (44, 47, 52))

        # Concrete footpaths / curb shoulders
        left_curb = np.array([[192, 58], [210, 58], [80, 480], [52, 480]], dtype=np.int32)
        right_curb = np.array([[430, 58], [448, 58], [588, 480], [560, 480]], dtype=np.int32)
        cv2.fillPoly(canvas, [left_curb], (92, 96, 102))
        cv2.fillPoly(canvas, [right_curb], (92, 96, 102))

        # Yellow & black curb warning blocks
        for step in range(10):
            t0 = step / 10.0
            t1 = (step + 0.5) / 10.0
            y0 = int(58 + t0 * 422)
            y1 = int(58 + t1 * 422)
            lx0 = int(206 - t0 * 130)
            lx1 = int(206 - t1 * 130)
            rx0 = int(434 + t0 * 130)
            rx1 = int(434 + t1 * 130)
            col = (0, 195, 240) if step % 2 == 0 else (28, 30, 34)
            cv2.line(canvas, (lx0, y0), (lx1, y1), col, 4)
            cv2.line(canvas, (rx0, y0), (rx1, y1), col, 4)

        # Center dashed lane divider
        for step in range(0, 14, 2):
            y0 = int(70 + (step / 14.0) * 310)
            y1 = int(70 + ((step + 1) / 14.0) * 310)
            cv2.line(canvas, (320, y0), (320, y1), (205, 210, 215), 2)

        # Crisp white stop line at y=386 (corresponding to progress=0.44)
        cv2.line(canvas, (112, 386), (528, 386), (235, 240, 245), 5)

        # Zebra crosswalk bars ahead of stop line (y=398..430)
        for zx in range(125, 515, 36):
            cv2.rectangle(canvas, (zx, 398), (zx + 18, 428), (210, 215, 220), -1)

        # Top CCTV dark header strip
        cv2.rectangle(canvas, (0, 0), (640, 34), (12, 16, 24), -1)
        cv2.line(canvas, (0, 34), (640, 34), (48, 65, 92), 1)
        return canvas

    def _project_vehicle_bbox(self, veh: SimVehicle) -> tuple[int, int, int, int, float]:
        """Project normalized (lane, progress) to 640x480 perspective pixel bbox."""
        # Map progress 0.0..0.56 -> y 76..456
        clamped_p = max(0.0, min(0.56, veh.progress))
        t_y = clamped_p / 0.44  # 1.0 at stop line (y=386)
        cy = int(76 + t_y * (386 - 76))
        scale = 0.50 + 0.56 * min(1.25, t_y)

        # Road left/right edges at cy
        t_road = (cy - 58) / (480 - 58)
        left_x = 210 - t_road * (210 - 80)
        right_x = 430 + t_road * (560 - 430)
        road_w = right_x - left_x

        lane_center_frac = 0.27 if veh.lane == 0 else 0.73
        cx = int(left_x + lane_center_frac * road_w)

        dims = {
            "two_wheeler": (26, 42),
            "auto_rickshaw": (40, 56),
            "car": (48, 70),
            "bus": (60, 102),
            "ambulance": (52, 84),
        }
        base_w, base_h = dims[veh.vtype]
        w = max(16, int(base_w * scale))
        h = max(24, int(base_h * scale))

        x1 = max(8, cx - w // 2)
        y1 = max(38, cy - h)
        x2 = min(632, cx + w // 2)
        y2 = min(476, cy)
        return x1, y1, x2, y2, scale

    def _draw_vehicle(self, frame: np.ndarray, veh: SimVehicle, x1: int, y1: int, x2: int, y2: int) -> None:
        """Render stylized Indian traffic vehicle inside (x1, y1, x2, y2)."""
        w = max(12, x2 - x1)
        h = max(18, y2 - y1)
        cx = (x1 + x2) // 2

        if veh.vtype == "two_wheeler":
            # Motorcycle/scooter + rider helmet
            cv2.rectangle(frame, (x1 + 3, y1 + 4), (x2 - 3, y2 - 2), (55, 65, 85), -1)
            cv2.rectangle(frame, (x1 + 3, y1 + 4), (x2 - 3, y2 - 2), (165, 175, 190), 1)
            # Helmet
            cv2.circle(frame, (cx, y1 + h // 3), max(4, w // 3), (30, 140, 235), -1)
            # Headlight glow
            cv2.circle(frame, (cx, y2 - 4), max(2, w // 6), (200, 250, 255), -1)

        elif veh.vtype == "auto_rickshaw":
            # Iconic Hyderabad forest-green body + bright yellow canopy
            cv2.rectangle(frame, (x1, y1), (x2, y2), (38, 130, 32), -1)
            canopy_y2 = y1 + int(h * 0.62)
            cv2.rectangle(frame, (x1 + 2, y1 + 2), (x2 - 2, canopy_y2), (0, 210, 248), -1)
            # Windshield
            cv2.rectangle(frame, (x1 + 4, canopy_y2 + 2), (x2 - 4, y2 - 6), (30, 36, 44), -1)
            # Single center headlight
            cv2.circle(frame, (cx, y2 - 3), max(2, w // 9), (220, 250, 255), -1)

        elif veh.vtype == "car":
            body_col = CAR_PALETTE_BGR[veh.color_idx % len(CAR_PALETTE_BGR)]
            cv2.rectangle(frame, (x1, y1), (x2, y2), body_col, -1)
            cv2.rectangle(frame, (x1, y1), (x2, y2), (35, 40, 48), 1)
            # Cabin roof & windshield
            cv2.rectangle(frame, (x1 + 4, y1 + int(h * 0.22)), (x2 - 4, y1 + int(h * 0.68)), (32, 38, 48), -1)
            # Dual headlights
            cv2.circle(frame, (x1 + 6, y2 - 4), max(2, w // 10), (210, 245, 255), -1)
            cv2.circle(frame, (x2 - 6, y2 - 4), max(2, w // 10), (210, 245, 255), -1)

        elif veh.vtype == "bus":
            # TSRTC red & cream city bus
            cv2.rectangle(frame, (x1, y1), (x2, y2), (48, 48, 196), -1)
            cv2.rectangle(frame, (x1 + 2, y1 + int(h * 0.12)), (x2 - 2, y1 + int(h * 0.72)), (225, 232, 240), 2)
            # Roof AC units
            cv2.rectangle(frame, (x1 + 7, y1 + int(h * 0.20)), (x2 - 7, y1 + int(h * 0.36)), (180, 185, 195), -1)
            cv2.rectangle(frame, (x1 + 7, y1 + int(h * 0.45)), (x2 - 7, y1 + int(h * 0.62)), (180, 185, 195), -1)
            # Front windshield
            cv2.rectangle(frame, (x1 + 4, y2 - int(h * 0.24)), (x2 - 4, y2 - 7), (28, 34, 46), -1)

        elif veh.vtype == "ambulance":
            # White 108 ambulance with red cross & alternating flashing siren bar
            cv2.rectangle(frame, (x1, y1), (x2, y2), (242, 246, 250), -1)
            cv2.rectangle(frame, (x1, y1), (x2, y2), (55, 65, 230), 2)
            # Red roof cross
            cross_cy = y1 + int(h * 0.36)
            arm_len = max(5, w // 4)
            cv2.line(frame, (cx - arm_len, cross_cy), (cx + arm_len, cross_cy), (40, 40, 225), 3)
            cv2.line(frame, (cx, cross_cy - arm_len), (cx, cross_cy + arm_len), (40, 40, 225), 3)
            # Flashing emergency lightbar
            flash_red = (self._tick // 3) % 2 == 0
            bar_col = (40, 40, 255) if flash_red else (255, 120, 30)
            cv2.rectangle(frame, (x1 + 5, y1 + int(h * 0.62)), (x2 - 5, y1 + int(h * 0.72)), bar_col, -1)
            # Windshield
            cv2.rectangle(frame, (x1 + 4, y2 - int(h * 0.22)), (x2 - 4, y2 - 6), (30, 36, 48), -1)

    def _render_synthetic_frame(
        self,
        arm: str,
        signal_color: str,
    ) -> tuple[np.ndarray, list[dict[str, Any]]]:
        """Render one 640x480 synthetic approach frame and collect vehicle bounding box hints."""
        frame = self._road_template.copy()
        hints: list[dict[str, Any]] = []

        # Stop line signal indicator dot on top-right of CCTV frame
        sig_bgr = {
            "GREEN": (80, 220, 90),
            "YELLOW": (40, 200, 255),
            "RED": (65, 70, 245),
        }.get(signal_color, (65, 70, 245))
        cv2.circle(frame, (618, 17), 7, sig_bgr, -1)
        cv2.putText(
            frame,
            f"CAM-{arm[0]} {arm} | {self.junction_id} | SIG:{signal_color}",
            (12, 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (205, 220, 240),
            1,
            cv2.LINE_AA,
        )

        # Draw far-to-near (ascending progress) for natural painter's order
        visible = [
            v
            for v in self._vehicles[arm]
            if 0.0 <= v.progress <= (0.64 if v.is_emergency else (0.90 if "-JM-" in v.id else 0.56))
        ]
        visible.sort(key=lambda v: v.progress)

        for veh in visible:
            x1, y1, x2, y2, _ = self._project_vehicle_bbox(veh)
            self._draw_vehicle(frame, veh, x1, y1, x2, y2)
            # Only vehicles approaching or queued near stop line count toward queue hints
            hints.append(
                {
                    "id": veh.id,
                    "type": veh.vtype,
                    "bbox": [int(x1), int(y1), int(x2), int(y2)],
                    "confidence": 0.94 if veh.is_emergency else 0.91,
                    "is_emergency": veh.is_emergency,
                }
            )

        return frame, hints
