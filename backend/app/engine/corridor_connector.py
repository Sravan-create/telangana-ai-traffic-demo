"""2-Crossroad Corridor Connector coordinating Junction 1 (Gachibowli) and Junction 2 (Cyber Towers)."""

from __future__ import annotations

import time
from typing import Any

from app.config import ARMS, JUNCTION_1_SHORT_NAME, JUNCTION_2_NAME, OPPOSITE_ARM

PRIORITY_MODES: tuple[str, ...] = ("J1_FIRST", "J2_FIRST", "AI_AUTO")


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
        }
