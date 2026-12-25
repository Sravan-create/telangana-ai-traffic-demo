"""2-Crossroad Corridor Connector coordinating Junction 1 (Gachibowli) and Junction 2 (Cyber Towers)."""

from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any

from app.config import ARMS, JUNCTION_1_SHORT_NAME, JUNCTION_2_NAME, OPPOSITE_ARM

PRIORITY_MODES: tuple[str, ...] = ("J1_FIRST", "J2_FIRST", "AI_AUTO")
BRIDGE_MIN_GAP: float = 0.14
BRIDGE_MAX_PER_DIR: int = 6
BRIDGE_ADMIT_CLEARANCE: float = 0.16
BRIDGE_FLUSH_HIGH: int = 4
BRIDGE_FLUSH_LOW: int = 1


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class CorridorConnector:
    """Coordinates green-wave progression, priority arbitration, and spillback guard across J1 <-> J2."""

    def __init__(self) -> None:
        self.connected: bool = False
        self.link_id: str = "CORRIDOR-HITEC-01"
        self.j1_arm: str = "EAST"
        self.j2_arm: str = "WEST"
        self.priority_mode: str = "AI_AUTO"
        self.effective_first: str = "J1"
        self.travel_offset_sec: int = 12
        self.green_wave_active: bool = True
        self.spillback_guard: bool = True
        self.sync_status: str = "IDLE"
        self.arbitration_reason: str = (
            "Corridor connector standby: Junction 1 and Junction 2 operating autonomously."
        )

        self._last_lead_green_started_at: float | None = None
        self._wave_dispatched_stamp: float | None = None
        self.bridge_vehicles: list[dict[str, Any]] = []
        self._bridge_seq: int = 1
        self._flush_j1_to_j2_active: bool = False
        self._flush_j2_to_j1_active: bool = False
        self.corridor_decision: dict[str, Any] = {
            "j1_green": "NORTH",
            "j2_green": "EAST",
            "red_arms": [
                "J1.SOUTH",
                "J1.EAST",
                "J1.WEST",
                "J2.NORTH",
                "J2.SOUTH",
                "J2.WEST",
            ],
            "timestamp": _utc_iso(),
            "all_8_counts": {
                f"{j}.{a}": {"vehicle_count": 0, "pcu": 0.0, "red_wait_sec": 0.0, "emergency": False}
                for j in ("J1", "J2")
                for a in ARMS
            },
            "reason": "Initialized 8-signal corridor arbitrator across J1 and J2.",
            "latency_ms": 0.2,
        }

    def configure(
        self,
        connected: bool | None = None,
        j1_arm: str | None = None,
        j2_arm: str | None = None,
        priority_mode: str | None = None,
        travel_offset_sec: int | None = None,
        green_wave_active: bool | None = None,
        spillback_guard: bool | None = None,
    ) -> dict[str, Any]:
        """Validate and update corridor connector configuration."""
        if connected is not None:
            self.connected = bool(connected)
        if j1_arm is not None:
            arm1 = j1_arm.upper().strip()
            if arm1 not in ARMS:
                raise ValueError(f"Invalid j1_arm '{j1_arm}'. Must be one of {ARMS}.")
            self.j1_arm = arm1
        if j2_arm is not None:
            arm2 = j2_arm.upper().strip()
            if arm2 not in ARMS:
                raise ValueError(f"Invalid j2_arm '{j2_arm}'. Must be one of {ARMS}.")
            self.j2_arm = arm2
        if priority_mode is not None:
            pm = priority_mode.upper().strip()
            if pm not in PRIORITY_MODES:
                raise ValueError(f"Invalid priority_mode '{priority_mode}'. Must be one of {PRIORITY_MODES}.")
            self.priority_mode = pm
        if travel_offset_sec is not None:
            self.travel_offset_sec = max(3, min(60, int(travel_offset_sec)))
        if green_wave_active is not None:
            self.green_wave_active = bool(green_wave_active)
        if spillback_guard is not None:
            self.spillback_guard = bool(spillback_guard)

        if self.priority_mode == "J1_FIRST":
            self.effective_first = "J1"
        elif self.priority_mode == "J2_FIRST":
            self.effective_first = "J2"

        if not self.connected:
            self.sync_status = "IDLE"
            self._last_lead_green_started_at = None
            self._wave_dispatched_stamp = None
            self.bridge_vehicles.clear()
            self._flush_j1_to_j2_active = False
            self._flush_j2_to_j1_active = False
            self.arbitration_reason = (
                "Corridor connector standby: Junction 1 and Junction 2 operating autonomously."
            )
        else:
            self.sync_status = "GREEN_WAVE_SYNCED" if self.green_wave_active else "IDLE"
            self.arbitration_reason = (
                f"Corridor link {self.link_id} active ({self.priority_mode}): "
                f"J1.{self.j1_arm} <-> J2.{self.j2_arm} ({self.travel_offset_sec}s offset)."
            )

        return self.to_dict()

    def is_corridor_arm(self, j1_arm: str) -> bool:
        """Return True if j1_arm lies on the corridor axis connecting J1 <-> J2 (j1_arm or opposite through-arm)."""
        arm_u = str(j1_arm or "").upper().strip()
        return arm_u in {self.j1_arm, OPPOSITE_ARM.get(self.j1_arm, self.j1_arm)}

    def evaluate_j1_ambulance_handoff(self, j1_amb_arm: str, amb_id: str = "") -> tuple[bool, str]:
        """Determine whether an ambulance on J1 feeds J2 along the connected corridor or is perpendicular."""
        if not self.connected:
            return False, ""
        arm_u = str(j1_amb_arm or "").upper().strip()
        if self.is_corridor_arm(arm_u):
            msg = (
                f"Corridor emergency handoff: J1.{arm_u} ambulance"
                f"{f' ({amb_id})' if amb_id else ''} feeding J2.{self.j2_arm} -> preempting J2 GREEN."
            )
            self.arbitration_reason = msg
            return True, msg
        msg = (
            f"Non-corridor ambulance on J1; J2 LLM ignoring "
            f"(J1.{arm_u} perpendicular to {self.j1_arm}<->{OPPOSITE_ARM.get(self.j1_arm)} -> J2.{self.j2_arm})."
        )
        self.arbitration_reason = msg
        return False, msg

    @staticmethod
    def _junction_totals(arm_stats: dict[str, dict[str, Any]]) -> tuple[float, int, bool]:
        total_pcu = round(sum(float(arm_stats.get(a, {}).get("pcu", 0.0)) for a in ARMS), 2)
        total_veh = sum(int(arm_stats.get(a, {}).get("queued_vehicles", 0)) for a in ARMS)
        has_emerg = any(bool(arm_stats.get(a, {}).get("emergency", False)) for a in ARMS)
        return total_pcu, total_veh, has_emerg

    def _arbitrate_first(
        self,
        j1_stats: dict[str, dict[str, Any]],
        j2_stats: dict[str, dict[str, Any]],
    ) -> tuple[str, float, float, str]:
        j1_pcu, j1_veh, j1_emerg = self._junction_totals(j1_stats)
        j2_pcu, j2_veh, j2_emerg = self._junction_totals(j2_stats)

        j1_link_pcu = float(j1_stats.get(self.j1_arm, {}).get("pcu", 0.0))
        j2_link_pcu = float(j2_stats.get(self.j2_arm, {}).get("pcu", 0.0))

        if j1_emerg and not j2_emerg:
            auto_pick = "J1"
            auto_reason = (
                f"AI recommends J1 (Gachibowli) first: active emergency ambulance priority on J1 "
                f"(J1 {j1_pcu:.1f} PCU / {j1_veh} veh vs J2 {j2_pcu:.1f} PCU / {j2_veh} veh)."
            )
        elif j2_emerg and not j1_emerg:
            auto_pick = "J2"
            auto_reason = (
                f"AI recommends J2 (Cyber Towers) first: active emergency ambulance priority on J2 "
                f"(J2 {j2_pcu:.1f} PCU / {j2_veh} veh vs J1 {j1_pcu:.1f} PCU / {j1_veh} veh)."
            )
        else:
            j1_score = j1_pcu + 0.5 * j1_link_pcu
            j2_score = j2_pcu + 0.5 * j2_link_pcu
            if j1_score >= j2_score:
                auto_pick = "J1"
                auto_reason = (
                    f"AI recommends J1 (Gachibowli) first: higher corridor load "
                    f"(J1 {j1_pcu:.1f} PCU / J1.{self.j1_arm} {j1_link_pcu:.1f} vs "
                    f"J2 {j2_pcu:.1f} PCU / J2.{self.j2_arm} {j2_link_pcu:.1f}); "
                    f"clearing J1.{self.j1_arm} feeds +{self.travel_offset_sec}s green wave into J2.{self.j2_arm}."
                )
            else:
                auto_pick = "J2"
                auto_reason = (
                    f"AI recommends J2 (Cyber Towers) first: higher corridor load "
                    f"(J2 {j2_pcu:.1f} PCU / J2.{self.j2_arm} {j2_link_pcu:.1f} vs "
                    f"J1 {j1_pcu:.1f} PCU / J1.{self.j1_arm} {j1_link_pcu:.1f}); "
                    f"clearing J2.{self.j2_arm} feeds +{self.travel_offset_sec}s green wave into J1.{self.j1_arm}."
                )

        if self.priority_mode == "J1_FIRST":
            chosen = "J1"
        elif self.priority_mode == "J2_FIRST":
            chosen = "J2"
        else:
            chosen = auto_pick

        return chosen, j1_pcu, j2_pcu, auto_reason

    def step(
        self,
        j1_fsm: Any,
        j2_fsm: Any,
        j1_stats: dict[str, dict[str, Any]],
        j2_stats: dict[str, dict[str, Any]],
        active_tier: str = "TIER_1",
    ) -> dict[str, Any]:
        """Evaluate corridor priority, spillback guard, and green-wave offset synchronization."""
        chosen_first, j1_pcu, j2_pcu, auto_reason = self._arbitrate_first(j1_stats, j2_stats)
        self.effective_first = chosen_first

        if not self.connected:
            self.sync_status = "IDLE"
            self._last_lead_green_started_at = None
            self._wave_dispatched_stamp = None
            self.arbitration_reason = auto_reason
            return self.to_dict()

        if active_tier == "TIER_3":
            self.sync_status = "IDLE"
            self.arbitration_reason = (
                f"Corridor link {self.link_id} paused under Tier 3 Local ATC fixed timer fallback."
            )
            return self.to_dict()

        if self.effective_first == "J1":
            lead_id, lead_fsm, lead_arm = "J1", j1_fsm, self.j1_arm
            follow_id, follow_fsm, follow_arm, follow_stats = "J2", j2_fsm, self.j2_arm, j2_stats
        else:
            lead_id, lead_fsm, lead_arm = "J2", j2_fsm, self.j2_arm
            follow_id, follow_fsm, follow_arm, follow_stats = "J1", j1_fsm, self.j1_arm, j1_stats

        follow_arm_info = follow_stats.get(follow_arm, {})
        follow_q = int(follow_arm_info.get("queued_vehicles", 0))
        follow_pcu = float(follow_arm_info.get("pcu", 0.0))
        follow_skips = int(follow_fsm.skips.get(follow_arm, 0))

        j1_jammed = bool(getattr(j1_fsm, "intersection_blocked", False))
        j2_jammed = bool(getattr(j2_fsm, "intersection_blocked", False))
        if j1_jammed or j2_jammed:
            self._last_lead_green_started_at = None
            self._wave_dispatched_stamp = None
            self.sync_status = "SPILLBACK_HOLD"
            if j1_jammed and j2_jammed:
                self.arbitration_reason = (
                    "SPILLBACK HOLD: J1 and J2 intersections jammed (ALL_RED) — holding corridor progression "
                    "while center boxes clear."
                )
            elif j1_jammed:
                self.arbitration_reason = (
                    f"SPILLBACK HOLD: J1 intersection jammed (ALL_RED) — holding J2.{self.j2_arm} RED "
                    "while serving J2 cross-traffic."
                )
            else:
                self.arbitration_reason = (
                    f"SPILLBACK HOLD: J2 intersection jammed (ALL_RED) — holding J1.{self.j1_arm} RED "
                    "while serving J1 cross-traffic."
                )
            return self.to_dict()

        ctrl = self.anti_gridlock_controls()
        j1_to_j2_cnt, j2_to_j1_cnt = self.bridge_load_counts()
        if ctrl["j2_flush_arm"] or ctrl["j1_flush_arm"]:
            self._last_lead_green_started_at = None
            self._wave_dispatched_stamp = None
            self.sync_status = "SPILLBACK_HOLD"
            parts: list[str] = []
            if ctrl["j2_flush_arm"]:
                parts.append(
                    f"J1->J2 heavy ({j1_to_j2_cnt} veh): holding J1.{ctrl['j1_hold_arm']} RED & flushing J2.{ctrl['j2_flush_arm']} GREEN"
                )
            if ctrl["j1_flush_arm"]:
                parts.append(
                    f"J2->J1 heavy ({j2_to_j1_cnt} veh): holding J2.{ctrl['j2_hold_arm']} RED & flushing J1.{ctrl['j1_flush_arm']} GREEN"
                )
            self.arbitration_reason = "CORRIDOR FLUSH ACTIVE: " + " | ".join(parts) + "."
            return self.to_dict()

        spillback_detected = self.spillback_guard and (
            follow_q >= 29
            or follow_pcu >= 32.0
            or (follow_skips >= 2 and follow_fsm.active_arm != follow_arm)
        )

        lead_arm_is_green = lead_fsm.active_arm == lead_arm and lead_fsm.phase == "GREEN"
        now = time.monotonic()

        j1_emerg_arms = [a for a in ARMS if bool(j1_stats.get(a, {}).get("emergency", False))]
        j1_corridor_emerg = any(self.is_corridor_arm(a) for a in j1_emerg_arms)
        j1_non_corridor_only = bool(j1_emerg_arms) and not j1_corridor_emerg

        if lead_arm_is_green:
            if self._last_lead_green_started_at is None:
                self._last_lead_green_started_at = now
                self._wave_dispatched_stamp = None

            elapsed_lead = now - self._last_lead_green_started_at
            effective_offset = min(
                float(self.travel_offset_sec),
                max(2.0, float(lead_fsm.phase_duration_sec) - 4.0),
            )

            if spillback_detected:
                self.sync_status = "SPILLBACK_HOLD"
                self.arbitration_reason = (
                    f"Spillback Guard engaged: {follow_id}.{follow_arm} congested "
                    f"({follow_q} veh / {follow_pcu:.1f} PCU) — clearing downstream queue before releasing wave."
                )
                if self._wave_dispatched_stamp != self._last_lead_green_started_at:
                    if follow_fsm.request_corridor_wave(
                        follow_arm,
                        duration_sec=max(int(follow_fsm.config.get("min_green", 15)), 30),
                        reason=f"Spillback relief triggered on {follow_id}.{follow_arm} by {self.link_id}.",
                    ):
                        self._wave_dispatched_stamp = self._last_lead_green_started_at
            elif self.green_wave_active:
                self.sync_status = "GREEN_WAVE_SYNCED"
                if (
                    elapsed_lead >= effective_offset
                    and self._wave_dispatched_stamp != self._last_lead_green_started_at
                ):
                    if follow_fsm.request_corridor_wave(
                        follow_arm,
                        duration_sec=max(int(follow_fsm.config.get("min_green", 15)), 28),
                        reason=(
                            f"Corridor Green-Wave synced {lead_id}.{lead_arm} -> "
                            f"{follow_id}.{follow_arm} (+{self.travel_offset_sec}s travel offset)."
                        ),
                    ):
                        self._wave_dispatched_stamp = self._last_lead_green_started_at

                self.arbitration_reason = (
                    f"{lead_id} leads ({self.priority_mode}): {lead_id}.{lead_arm} GREEN "
                    f"({elapsed_lead:.0f}s elapsed) -> green wave to {follow_id}.{follow_arm} "
                    f"at +{self.travel_offset_sec}s offset."
                )
            else:
                self.sync_status = "IDLE"
                self.arbitration_reason = (
                    f"{lead_id} leads ({self.priority_mode}); green-wave sync paused by operator."
                )
        else:
            self._last_lead_green_started_at = None
            self._wave_dispatched_stamp = None
            if spillback_detected:
                self.sync_status = "SPILLBACK_HOLD"
                self.arbitration_reason = (
                    f"Spillback Guard monitoring {follow_id}.{follow_arm} ({follow_q} veh / {follow_pcu:.1f} PCU)."
                )
            elif self.green_wave_active:
                self.sync_status = "GREEN_WAVE_SYNCED"
                if j1_non_corridor_only and not any(bool(j2_stats.get(a, {}).get("emergency", False)) for a in ARMS):
                    self.arbitration_reason = (
                        f"Non-corridor ambulance on J1; J2 LLM ignoring "
                        f"(J1.{j1_emerg_arms[0]} perpendicular to {self.j1_arm}->{self.j2_arm})."
                    )
                elif self.priority_mode == "AI_AUTO":
                    self.arbitration_reason = auto_reason
                else:
                    self.arbitration_reason = (
                        f"{lead_id} prioritized first ({self.priority_mode}): "
                        f"J1 {j1_pcu:.1f} PCU vs J2 {j2_pcu:.1f} PCU — awaiting {lead_id}.{lead_arm} GREEN "
                        f"to trigger +{self.travel_offset_sec}s wave to {follow_id}.{follow_arm}."
                    )
            else:
                self.sync_status = "IDLE"
                self.arbitration_reason = (
                    f"Corridor link {self.link_id} connected ({lead_id} first); green-wave offset disabled."
                )

        return self.to_dict()

    async def ask_llm(
        self,
        j1_stats: dict[str, dict[str, Any]],
        j2_stats: dict[str, dict[str, Any]],
        vlm_brain: Any,
        apply: bool = False,
    ) -> dict[str, Any]:
        """Evaluate J1 vs J2 congestion and optionally apply recommended first junction."""
        j1_pcu, j1_veh, j1_emerg = self._junction_totals(j1_stats)
        j2_pcu, j2_veh, j2_emerg = self._junction_totals(j2_stats)
        j1_link_pcu = float(j1_stats.get(self.j1_arm, {}).get("pcu", 0.0))
        j2_link_pcu = float(j2_stats.get(self.j2_arm, {}).get("pcu", 0.0))

        j1_emerg_arms = [a for a in ARMS if bool(j1_stats.get(a, {}).get("emergency", False))]
        j1_corridor_emerg = any(self.is_corridor_arm(a) for a in j1_emerg_arms)
        j1_non_corridor_only = bool(j1_emerg_arms) and not j1_corridor_emerg

        if j1_corridor_emerg and not j2_emerg:
            recommended = "J1"
            reason = (
                f"Local AI recommends J1 (Gachibowli) first: corridor ambulance detected on J1 "
                f"({', '.join(a for a in j1_emerg_arms if self.is_corridor_arm(a))}) heading into J2.{self.j2_arm} "
                f"(J1 {j1_pcu:.1f} PCU / {j1_veh} veh vs J2 {j2_pcu:.1f} PCU / {j2_veh} veh)."
            )
        elif j2_emerg and not j1_corridor_emerg:
            recommended = "J2"
            reason = (
                f"Local AI recommends J2 (Cyber Towers) first: active emergency ambulance detected on J2 "
                f"(J2 {j2_pcu:.1f} PCU / {j2_veh} veh vs J1 {j1_pcu:.1f} PCU / {j1_veh} veh)."
            )
        else:
            j1_score = j1_pcu + 0.5 * j1_link_pcu
            j2_score = j2_pcu + 0.5 * j2_link_pcu
            ignore_note = (
                f"Non-corridor ambulance on J1; J2 LLM ignoring (J1.{j1_emerg_arms[0]} does not feed J2.{self.j2_arm}). "
                if j1_non_corridor_only
                else ""
            )
            if j1_score >= j2_score:
                recommended = "J1"
                reason = (
                    f"{ignore_note}Local AI ({getattr(vlm_brain, 'model_id', 'MLX-VLM')}) recommends J1 (Gachibowli) first: "
                    f"higher arterial demand (J1 {j1_pcu:.1f} PCU / J1.{self.j1_arm} {j1_link_pcu:.1f} PCU vs "
                    f"J2 {j2_pcu:.1f} PCU / J2.{self.j2_arm} {j2_link_pcu:.1f} PCU). "
                    f"Releasing J1.{self.j1_arm} first enables a +{self.travel_offset_sec}s green wave into J2.{self.j2_arm}."
                )
            else:
                recommended = "J2"
                reason = (
                    f"{ignore_note}Local AI ({getattr(vlm_brain, 'model_id', 'MLX-VLM')}) recommends J2 (Cyber Towers) first: "
                    f"higher arterial demand (J2 {j2_pcu:.1f} PCU / J2.{self.j2_arm} {j2_link_pcu:.1f} PCU vs "
                    f"J1 {j1_pcu:.1f} PCU / J1.{self.j1_arm} {j1_link_pcu:.1f} PCU). "
                    f"Releasing J2.{self.j2_arm} first enables a +{self.travel_offset_sec}s green wave into J1.{self.j1_arm}."
                )

        if apply:
            self.connected = True
            self.priority_mode = "J1_FIRST" if recommended == "J1" else "J2_FIRST"
            self.effective_first = recommended
            self.sync_status = "GREEN_WAVE_SYNCED" if self.green_wave_active else "IDLE"
            self.arbitration_reason = reason

        return {
            "recommended_first": recommended,
            "reason": reason,
            "j1_pcu": j1_pcu,
            "j2_pcu": j2_pcu,
            "applied": bool(apply),
            "connector": self.to_dict(),
        }

    @staticmethod
    def _build_arm_snapshot(
        arm_stats: dict[str, dict[str, Any]],
        fsm: Any,
    ) -> dict[str, dict[str, Any]]:
        red_waits = getattr(fsm, "red_wait_sec", {}) if fsm is not None else {}
        return {
            arm: {
                "vehicle_count": int(arm_stats.get(arm, {}).get("queued_vehicles", 0)),
                "pcu": round(float(arm_stats.get(arm, {}).get("pcu", 0.0)), 2),
                "red_wait_sec": round(float(red_waits.get(arm, 0.0)), 1),
                "emergency": bool(arm_stats.get(arm, {}).get("emergency", False)),
                "counts": dict(arm_stats.get(arm, {}).get("counts", {})),
            }
            for arm in ARMS
        }

    async def arbitrate_8_signals(
        self,
        j1_stats: dict[str, dict[str, Any]],
        j2_stats: dict[str, dict[str, Any]],
        j1_last_5: list[dict[str, Any]],
        j2_last_5: list[dict[str, Any]],
        j1_fsm: Any = None,
        j2_fsm: Any = None,
        vlm_brain: Any = None,
        current_timestamp: str | None = None,
        simulate_stall: bool = False,
    ) -> dict[str, Any]:
        """Arbitrate all 8 signal sides (J1.NORTH..WEST + J2.NORTH..WEST) via MLXVLMBrain or deterministic fallback."""
        t0 = time.perf_counter()
        ts = current_timestamp or _utc_iso()
        j1_arms = self._build_arm_snapshot(j1_stats, j1_fsm)
        j2_arms = self._build_arm_snapshot(j2_stats, j2_fsm)
        j1_blocked = bool(getattr(j1_fsm, "intersection_blocked", False))
        j2_blocked = bool(getattr(j2_fsm, "intersection_blocked", False))

        all_8_counts: dict[str, dict[str, Any]] = {}
        for j_label, amap in (("J1", j1_arms), ("J2", j2_arms)):
            for arm in ARMS:
                entry = amap[arm]
                all_8_counts[f"{j_label}.{arm}"] = {
                    "vehicle_count": entry["vehicle_count"],
                    "pcu": entry["pcu"],
                    "red_wait_sec": entry["red_wait_sec"],
                    "emergency": entry["emergency"],
                    "timestamp": ts,
                }

        connector_cfg = {
            "connected": self.connected,
            "j1_arm": self.j1_arm,
            "j2_arm": self.j2_arm,
            "priority_mode": self.priority_mode,
            "travel_offset_sec": self.travel_offset_sec,
            "green_wave_active": self.green_wave_active,
            "spillback_guard": self.spillback_guard,
            "j1_intersection_blocked": j1_blocked,
            "j2_intersection_blocked": j2_blocked,
        }

        speed_by_type = {
            "two_wheeler": 0.34,
            "auto_rickshaw": 0.27,
            "car": 0.30,
            "bus": 0.22,
            "ambulance": 0.38,
        }

        def _pick_arm(arms_map: dict[str, dict[str, Any]], exclude: str | None = None) -> str:
            cands = [a for a in ARMS if a != exclude]
            emerg = [a for a in cands if arms_map[a]["emergency"]]
            if emerg:
                return emerg[0]
            return max(
                cands,
                key=lambda a: (arms_map[a]["pcu"], arms_map[a]["vehicle_count"], arms_map[a]["red_wait_sec"]),
            )

        ctrl = self.anti_gridlock_controls() if self.connected else {}
        j1_to_j2_cnt, j2_to_j1_cnt = self.bridge_load_counts()
        bridge_total = j1_to_j2_cnt + j2_to_j1_cnt
        feed_j1 = OPPOSITE_ARM.get(self.j1_arm, "WEST")
        feed_j2 = OPPOSITE_ARM.get(self.j2_arm, "EAST")

        def _apply_bridge_coordination(
            cand_j1: str,
            cand_j2: str,
            base_reason: str,
        ) -> tuple[str, str, list[str], str]:
            if j1_blocked or j2_blocked or not self.connected:
                reds = (
                    [f"{j}.{a}" for j in ("J1", "J2") for a in ARMS]
                    if (j1_blocked and j2_blocked)
                    else ([f"J1.{a}" for a in ARMS] + [f"J2.{a}" for a in ARMS if a != cand_j2])
                    if j1_blocked
                    else ([f"J1.{a}" for a in ARMS if a != cand_j1] + [f"J2.{a}" for a in ARMS])
                    if j2_blocked
                    else [f"J1.{a}" for a in ARMS if a != cand_j1] + [f"J2.{a}" for a in ARMS if a != cand_j2]
                )
                return cand_j1, cand_j2, reds, base_reason

            out_j1, out_j2 = cand_j1, cand_j2
            flush_note: str | None = None
            j1_flush = ctrl.get("j1_flush_arm")
            j2_flush = ctrl.get("j2_flush_arm")
            j1_hold = ctrl.get("j1_hold_arm")
            j2_hold = ctrl.get("j2_hold_arm")

            if j1_flush and j2_flush:
                out_j1, out_j2 = j1_flush, j2_flush
                flush_note = (
                    f"CORRIDOR FLUSH ACTIVE at {ts}: middle heavy (J1->J2={j1_to_j2_cnt}, J2->J1={j2_to_j1_cnt}) "
                    f"-> draining J1.{out_j1} GREEN & J2.{out_j2} GREEN while holding feeders RED."
                )
            elif j2_flush:
                out_j2 = j2_flush
                if out_j1 == j1_hold:
                    out_j1 = _pick_arm(j1_arms, exclude=j1_hold)
                flush_note = (
                    f"CORRIDOR FLUSH ACTIVE at {ts}: J1->J2 middle heavy ({j1_to_j2_cnt} veh) "
                    f"-> holding J1.{j1_hold} RED & flushing J2.{out_j2} GREEN."
                )
            elif j1_flush:
                out_j1 = j1_flush
                if out_j2 == j2_hold:
                    out_j2 = _pick_arm(j2_arms, exclude=j2_hold)
                flush_note = (
                    f"CORRIDOR FLUSH ACTIVE at {ts}: J2->J1 middle heavy ({j2_to_j1_cnt} veh) "
                    f"-> holding J2.{j2_hold} RED & flushing J1.{out_j1} GREEN."
                )
            elif bridge_total >= 3 and out_j1 == feed_j1 and out_j2 == feed_j2:
                if j1_to_j2_cnt >= j2_to_j1_cnt:
                    out_j2 = self.j2_arm
                else:
                    out_j1 = self.j1_arm
                flush_note = (
                    f"Anti-gridlock wave at {ts}: bridge={bridge_total} veh -> coordinated straight-through wave "
                    f"J1.{out_j1} + J2.{out_j2} (blocked inward-feeding {feed_j1}/{feed_j2} collision)."
                )

            reds = [f"J1.{a}" for a in ARMS if a != out_j1] + [f"J2.{a}" for a in ARMS if a != out_j2]
            return out_j1, out_j2, reds, (flush_note or base_reason)

        if vlm_brain is not None and hasattr(vlm_brain, "decide_corridor_8_signals"):
            res = await vlm_brain.decide_corridor_8_signals(
                j1_arms=j1_arms,
                j2_arms=j2_arms,
                j1_last_5=j1_last_5,
                j2_last_5=j2_last_5,
                connector_cfg=connector_cfg,
                current_timestamp=ts,
                simulate_stall=simulate_stall,
            )
            merged_8 = res.get("all_8_counts") or all_8_counts
            j1_green = str(res.get("j1_green", "NORTH"))
            j2_green = str(res.get("j2_green", "EAST"))
            red_arms = list(res.get("red_arms", []))
            reason = str(res.get("reason", "8-signal LLM arbitration completed."))

            if j1_blocked and j2_blocked:
                j1_green = "ALL_RED"
                j2_green = "ALL_RED"
                red_arms = [f"{j}.{a}" for j in ("J1", "J2") for a in ARMS]
                reason = f"SPILLBACK HOLD at {ts}: Both J1 & J2 jammed (ALL_RED) -> all 8 corridor arms RED."
            elif j2_blocked and j2_green != "ALL_RED":
                j2_green = "ALL_RED"
                if j1_green not in ARMS or j1_green == self.j1_arm:
                    j1_green = _pick_arm(j1_arms, exclude=self.j1_arm)
                red_arms = [f"J1.{a}" for a in ARMS if a != j1_green] + [f"J2.{a}" for a in ARMS]
                reason = (
                    f"SPILLBACK HOLD at {ts}: J2 jammed (ALL_RED) -> holding J1.{self.j1_arm} RED; "
                    f"serving J1 cross-traffic on J1.{j1_green}."
                )
            elif j1_blocked and j1_green != "ALL_RED":
                j1_green = "ALL_RED"
                if j2_green not in ARMS or j2_green == self.j2_arm:
                    j2_green = _pick_arm(j2_arms, exclude=self.j2_arm)
                red_arms = [f"J1.{a}" for a in ARMS] + [f"J2.{a}" for a in ARMS if a != j2_green]
                reason = (
                    f"SPILLBACK HOLD at {ts}: J1 jammed (ALL_RED) -> holding J2.{self.j2_arm} RED; "
                    f"serving J2 cross-traffic on J2.{j2_green}."
                )
            else:
                j1_green, j2_green, red_arms, reason = _apply_bridge_coordination(j1_green, j2_green, reason)

            self.corridor_decision = {
                "j1_green": j1_green,
                "j2_green": j2_green,
                "red_arms": red_arms,
                "timestamp": str(res.get("timestamp") or ts),
                "all_8_counts": merged_8,
                "reason": reason,
                "latency_ms": round(float(res.get("latency_ms", 0.5)), 2),
            }
            return self.corridor_decision

        # Deterministic 8-signal arbitration fallback (mirrors MLXVLMBrain rules)
        if j1_blocked and j2_blocked:
            j1_green = "ALL_RED"
            j2_green = "ALL_RED"
            red_arms = [f"{j}.{a}" for j in ("J1", "J2") for a in ARMS]
            reason = f"SPILLBACK HOLD at {ts}: Both J1 & J2 jammed (ALL_RED) -> all 8 corridor arms RED."
        elif j1_blocked:
            j1_green = "ALL_RED"
            j2_green = _pick_arm(j2_arms, exclude=self.j2_arm)
            red_arms = [f"J1.{a}" for a in ARMS] + [f"J2.{a}" for a in ARMS if a != j2_green]
            reason = (
                f"SPILLBACK HOLD at {ts}: J1 jammed (ALL_RED) -> holding J2.{self.j2_arm} RED; "
                f"serving J2 cross-traffic on J2.{j2_green}."
            )
        elif j2_blocked:
            j2_green = "ALL_RED"
            j1_green = _pick_arm(j1_arms, exclude=self.j1_arm)
            red_arms = [f"J1.{a}" for a in ARMS if a != j1_green] + [f"J2.{a}" for a in ARMS]
            reason = (
                f"SPILLBACK HOLD at {ts}: J2 jammed (ALL_RED) -> holding J1.{self.j1_arm} RED; "
                f"serving J1 cross-traffic on J1.{j1_green}."
            )
        else:
            j1_green = _pick_arm(j1_arms)
            if self.green_wave_active and self.connected and j1_green == self.j1_arm and not j2_arms[self.j2_arm]["emergency"]:
                j2_green = self.j2_arm
            else:
                j2_green = _pick_arm(j2_arms)
            base_r = (
                f"8-signal corridor arbitrage at {ts}: J1.{j1_green} GREEN ({j1_arms[j1_green]['vehicle_count']} veh) "
                f"& J2.{j2_green} GREEN ({j2_arms[j2_green]['vehicle_count']} veh)."
            )
            j1_green, j2_green, red_arms, reason = _apply_bridge_coordination(j1_green, j2_green, base_r)

        self.corridor_decision = {
            "j1_green": j1_green,
            "j2_green": j2_green,
            "red_arms": red_arms,
            "timestamp": ts,
            "all_8_counts": all_8_counts,
            "reason": reason,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
        return self.corridor_decision

    def bridge_load_counts(self) -> tuple[int, int]:
        """Return (J1_TO_J2_count, J2_TO_J1_count) currently on the connecting bridge."""
        j1_to_j2 = sum(1 for b in self.bridge_vehicles if b.get("dir") == "J1_TO_J2")
        j2_to_j1 = sum(1 for b in self.bridge_vehicles if b.get("dir") == "J2_TO_J1")
        return j1_to_j2, j2_to_j1

    def anti_gridlock_controls(self) -> dict[str, str | None]:
        """Compute hysteresis-aware feeder holds and outward draining flush arms for J1 and J2."""
        if not self.connected:
            self._flush_j1_to_j2_active = False
            self._flush_j2_to_j1_active = False
            return {
                "j1_hold_arm": None,
                "j1_flush_arm": None,
                "j2_hold_arm": None,
                "j2_flush_arm": None,
            }

        j1_to_j2, j2_to_j1 = self.bridge_load_counts()
        if j1_to_j2 >= BRIDGE_FLUSH_HIGH:
            self._flush_j1_to_j2_active = True
        elif j1_to_j2 <= BRIDGE_FLUSH_LOW:
            self._flush_j1_to_j2_active = False

        if j2_to_j1 >= BRIDGE_FLUSH_HIGH:
            self._flush_j2_to_j1_active = True
        elif j2_to_j1 <= BRIDGE_FLUSH_LOW:
            self._flush_j2_to_j1_active = False

        feed_j1 = OPPOSITE_ARM.get(self.j1_arm, "WEST")
        feed_j2 = OPPOSITE_ARM.get(self.j2_arm, "EAST")
        return {
            "j1_hold_arm": feed_j1 if self._flush_j1_to_j2_active else None,
            "j1_flush_arm": self.j1_arm if self._flush_j2_to_j1_active else None,
            "j2_hold_arm": feed_j2 if self._flush_j2_to_j1_active else None,
            "j2_flush_arm": self.j2_arm if self._flush_j1_to_j2_active else None,
        }

    def seed_corridor_peak_bridge(self) -> list[dict[str, Any]]:
        """Populate well-spaced bidirectional bridge platoons (4 per dir = 8 <= 12 cap) on connected IT_CORRIDOR_PEAK."""
        if not self.connected:
            self.bridge_vehicles.clear()
            return []
        self.bridge_vehicles.clear()
        specs = (
            ("J1_TO_J2", 0, 0.80, "bus"),
            ("J1_TO_J2", 1, 0.64, "car"),
            ("J1_TO_J2", 0, 0.44, "auto_rickshaw"),
            ("J1_TO_J2", 1, 0.28, "two_wheeler"),
            ("J2_TO_J1", 0, 0.78, "car"),
            ("J2_TO_J1", 1, 0.60, "bus"),
            ("J2_TO_J1", 0, 0.42, "two_wheeler"),
            ("J2_TO_J1", 1, 0.24, "auto_rickshaw"),
        )
        for direction, lane, prog, vt in specs:
            self._bridge_seq += 1
            self.bridge_vehicles.append(
                {
                    "id": f"BR-{direction[0]}{direction[-1]}-{self._bridge_seq:04d}",
                    "type": vt,
                    "dir": direction,
                    "progress": round(prog, 4),
                    "lane": lane,
                    "speed": 0.22,
                    "is_emergency": False,
                }
            )
        return list(self.bridge_vehicles)

    def step_bridge_vehicles(
        self,
        dt: float,
        j1_exited: dict[str, list[dict[str, Any]]] | None = None,
        j2_exited: dict[str, list[dict[str, Any]]] | None = None,
        j1_jammed: bool = False,
        j2_jammed: bool = False,
        sim_j1: Any = None,
        sim_j2: Any = None,
    ) -> list[dict[str, Any]]:
        """Advance bridge vehicles with strict car-following spacing (BRIDGE_MIN_GAP=0.14) and max 6/dir cap."""
        if not self.connected:
            self.bridge_vehicles.clear()
            return []

        dt = max(0.02, min(float(dt), 0.25))
        bridge_spd = 0.22

        remaining: list[dict[str, Any]] = []
        jam_by_dir = {"J1_TO_J2": bool(j2_jammed), "J2_TO_J1": bool(j1_jammed)}
        for direction, downstream_jammed, target_sim, entry_arm in (
            ("J1_TO_J2", jam_by_dir["J1_TO_J2"], sim_j2, self.j2_arm),
            ("J2_TO_J1", jam_by_dir["J2_TO_J1"], sim_j1, self.j1_arm),
        ):
            for lane in (0, 1):
                lane_items = sorted(
                    (b for b in self.bridge_vehicles if b["dir"] == direction and int(b["lane"]) == lane),
                    key=lambda b: float(b["progress"]),
                    reverse=True,
                )
                front_prog: float | None = None
                for bv in lane_items:
                    prog = float(bv["progress"])
                    vt = str(bv.get("type", "car"))
                    is_emerg = bool(bv.get("is_emergency", False))
                    spd = 0.26 if is_emerg else bridge_spd
                    max_by_front = (front_prog - BRIDGE_MIN_GAP) if front_prog is not None else 1.10
                    waiting_at_exit = prog >= 0.958 and float(bv.get("speed", 0.0)) <= 0.001

                    if downstream_jammed:
                        cap = min(0.88, max_by_front)
                        if prog < cap - 0.002:
                            new_prog = min(prog + spd * dt, cap)
                            actual_spd = max(0.0, (new_prog - prog) / dt)
                        else:
                            new_prog = max(0.0, min(prog, cap))
                            actual_spd = 0.0
                    else:
                        step_prog = prog + spd * dt
                        reached_seam = front_prog is None and (step_prog >= 1.0 or waiting_at_exit)
                        if reached_seam:
                            accepted = True
                            if target_sim is not None and hasattr(target_sim, "inject_bridge_arrival"):
                                accepted = bool(
                                    target_sim.inject_bridge_arrival(
                                        arm=entry_arm,
                                        vtype=vt,
                                        lane=lane,
                                        is_emergency=is_emerg,
                                    )
                                )
                            if accepted:
                                continue
                            # Downstream arm full: hold cleanly at progress=0.96 without disappearing
                            new_prog = 0.96
                            actual_spd = 0.0
                        else:
                            cap = min(1.0, max_by_front)
                            if prog < cap - 0.002:
                                new_prog = min(step_prog, cap)
                                actual_spd = max(0.0, (new_prog - prog) / dt)
                            else:
                                new_prog = max(0.0, min(prog, cap))
                                actual_spd = 0.0

                    bv["progress"] = round(new_prog, 4)
                    bv["speed"] = round(actual_spd, 4)
                    remaining.append(bv)
                    front_prog = new_prog

        # Admit exited vehicles ONLY if entry (progress < 0.16) is clear and direction count < cap (max 6/dir, 3 while downstream jammed)
        j1_feed_arm = OPPOSITE_ARM.get(self.j1_arm, "WEST")
        j2_feed_arm = OPPOSITE_ARM.get(self.j2_arm, "EAST")
        for direction, exited_list in (
            ("J1_TO_J2", (j1_exited or {}).get(j1_feed_arm, [])),
            ("J2_TO_J1", (j2_exited or {}).get(j2_feed_arm, [])),
        ):
            max_dir = 3 if jam_by_dir[direction] else BRIDGE_MAX_PER_DIR
            dir_items = [b for b in remaining if b["dir"] == direction]
            for item in exited_list:
                if len(dir_items) >= max_dir:
                    break
                pref_lane = 0 if int(item.get("lane", 0)) <= 0 else 1
                vt = str(item.get("type", "car"))
                is_emerg = bool(item.get("is_emergency", False) or vt == "ambulance")
                entry_blocked = any(
                    int(b["lane"]) == pref_lane and float(b["progress"]) < BRIDGE_ADMIT_CLEARANCE
                    for b in dir_items
                )
                chosen_lane: int | None = None if entry_blocked else pref_lane
                if chosen_lane is None and is_emerg:
                    alt_lane = 1 - pref_lane
                    if not any(
                        int(b["lane"]) == alt_lane and float(b["progress"]) < BRIDGE_ADMIT_CLEARANCE
                        for b in dir_items
                    ):
                        chosen_lane = alt_lane
                if chosen_lane is None:
                    continue

                self._bridge_seq += 1
                new_bv = {
                    "id": f"BR-{direction[0]}{direction[-1]}-{self._bridge_seq:04d}",
                    "type": vt,
                    "dir": direction,
                    "progress": 0.0,
                    "lane": chosen_lane,
                    "speed": 0.26 if is_emerg else bridge_spd,
                    "is_emergency": is_emerg,
                }
                remaining.append(new_bv)
                dir_items.append(new_bv)

        remaining.sort(key=lambda b: (b["dir"], int(b["lane"]), -float(b["progress"])))
        self.bridge_vehicles = remaining
        return list(self.bridge_vehicles)

    def to_dict(self) -> dict[str, Any]:
        """Serialize corridor connector state for REST and WebSocket payloads."""
        return {
            "connected": self.connected,
            "link_id": self.link_id,
            "junction_1": {
                "id": "J1",
                "name": JUNCTION_1_SHORT_NAME,
                "arm": self.j1_arm,
            },
            "junction_2": {
                "id": "J2",
                "name": JUNCTION_2_NAME,
                "arm": self.j2_arm,
            },
            "priority_mode": self.priority_mode,
            "effective_first": self.effective_first,
            "travel_offset_sec": self.travel_offset_sec,
            "green_wave_active": self.green_wave_active,
            "spillback_guard": self.spillback_guard,
            "sync_status": self.sync_status,
            "arbitration_reason": self.arbitration_reason,
            "corridor_decision": dict(self.corridor_decision),
            "bridge_vehicles": list(self.bridge_vehicles),
        }
