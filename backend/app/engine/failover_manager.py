"""3-Tier Failover & Auto-Recovery Watchdog Manager (500ms loop)."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import logging
import time
from typing import Any

from app.config import ARMS
from app.db.database import async_log_audit, async_log_failover_event

logger = logging.getLogger(__name__)

TIER_META: dict[str, tuple[str, str]] = {
    "TIER_1": ("AI OPTIMAL — M4 NPU + MLX VLM", "healthy"),
    "TIER_2": ("PYTHON DENSITY FALLBACK", "degraded"),
    "TIER_3": ("LOCAL ATC TIMER FALLBACK", "critical"),
}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class FailoverManager:
    """Monitors VLM latency/errors and camera frame liveness to drive Tier 1 <-> Tier 2 <-> Tier 3 failover."""

    def __init__(self, vlm_timeout_ms: float = 700.0, camera_drop_sec: float = 3.0) -> None:
        self.vlm_timeout_ms = vlm_timeout_ms
        self.camera_drop_sec = camera_drop_sec

        self.active_tier: str = "TIER_1"
        self.tier_label, self.tier_status = TIER_META["TIER_1"]

        now = time.monotonic()
        self._last_camera_ok_at: dict[str, float] = {arm: now for arm in ARMS}
        self._camera_ok: dict[str, bool] = {arm: True for arm in ARMS}

        self.last_vlm_latency_ms: float = 120.0
        self.last_vlm_error: str | None = None
        self.last_vlm_timed_out: bool = False
        self._last_probe_at: float = 0.0

        self._alert_seq: int = 1
        self.alerts: deque[dict[str, Any]] = deque(maxlen=25)
        self._add_alert(
            tier="TIER_1",
            severity="healthy",
            message="ICCC Watchdog online: Tier 1 M4 ANE + MLX VLM active.",
        )

        self._lock = asyncio.Lock()

    def _add_alert(self, tier: str, severity: str, message: str) -> None:
        self.alerts.appendleft(
            {
                "id": f"ALT-{self._alert_seq:04d}",
                "ts": _utc_iso(),
                "tier": tier,
                "severity": severity,
                "message": message,
            }
        )
        self._alert_seq += 1

    def update_camera_heartbeat(self, camera_ok_map: dict[str, bool]) -> None:
        """Called every simulation tick to update per-arm camera liveness timestamps."""
        now = time.monotonic()
        for arm in ARMS:
            ok = bool(camera_ok_map.get(arm, False))
            self._camera_ok[arm] = ok
            if ok:
                self._last_camera_ok_at[arm] = now

    async def record_vlm_result(
        self,
        latency_ms: float,
        timed_out: bool,
        error: str | None,
    ) -> None:
        """Record latest VLM decision latency/error and evaluate immediate Tier 1 <-> Tier 2 transition."""
        async with self._lock:
            self.last_vlm_latency_ms = round(float(latency_ms), 1)
            self.last_vlm_timed_out = bool(timed_out)
            self.last_vlm_error = str(error) if error else None

    async def _transition(self, target_tier: str, reason: str) -> None:
        if target_tier == self.active_tier:
            return
        prev_tier = self.active_tier
        self.active_tier = target_tier
        self.tier_label, self.tier_status = TIER_META[target_tier]
        self._add_alert(tier=target_tier, severity=self.tier_status, message=reason)
        logger.warning("Failover transition %s -> %s: %s", prev_tier, target_tier, reason)

        await async_log_failover_event(prev_tier, target_tier, reason)
        await async_log_audit("System Watchdog", f"FAILOVER_{target_tier}", f"{prev_tier} -> {target_tier}: {reason}")

    async def probe_vlm(
        self,
        simulator: Any,
        vlm_brain: Any,
        config: dict[str, Any],
        last_4_greens: list[str],
        skips: dict[str, int],
    ) -> None:
        """Execute a bounded VLM probe to detect stalls or verify recovery back to Tier 1."""
        stats = simulator.get_arm_queue_stats()
        arm_summaries = {
            arm: {
                "vehicle_count": stats[arm]["queued_vehicles"],
                "queued_vehicles": stats[arm]["queued_vehicles"],
                "pcu_score": stats[arm]["pcu"],
                "pcu": stats[arm]["pcu"],
                "counts_by_type": stats[arm]["counts"],
                "counts": stats[arm]["counts"],
                "emergency_detected": stats[arm]["emergency"],
                "emergency": stats[arm]["emergency"],
                "skips": skips.get(arm, 0),
            }
            for arm in ARMS
        }
        frames_bgr = {arm: None for arm in ARMS}
        try:
            res = await asyncio.wait_for(
                vlm_brain.decide(
                    arm_summaries=arm_summaries,
                    frames_bgr=frames_bgr,
                    last_4_greens=last_4_greens,
                    config=config,
                    simulate_stall=simulator.vlm_stall_simulated,
                ),
                timeout=0.78,
            )
            self.last_vlm_latency_ms = round(float(res.get("latency_ms", 0.0)), 1)
            self.last_vlm_timed_out = bool(res.get("timed_out", False))
            self.last_vlm_error = str(res["error"]) if res.get("error") else None
        except asyncio.TimeoutError:
            self.last_vlm_latency_ms = 750.0
            self.last_vlm_timed_out = True
            self.last_vlm_error = "VLM watchdog probe timed out (>700ms)"
        except Exception as exc:
            self.last_vlm_latency_ms = 720.0
            self.last_vlm_timed_out = True
            self.last_vlm_error = str(exc)
        self._last_probe_at = time.monotonic()

    async def evaluate(
        self,
        simulator: Any,
        vlm_brain: Any,
        signal_fsm: Any,
        force_vlm_probe: bool = False,
    ) -> str:
        """Evaluate camera feeds and VLM health every 500ms (or immediately on scenario change)."""
        async with self._lock:
            now = time.monotonic()

            # 1. Check Camera Drop (> 3.0s -> TIER_3)
            max_missing_sec = max(
                (now - self._last_camera_ok_at[arm] if not self._camera_ok[arm] else 0.0)
                for arm in ARMS
            )
            if simulator.camera_drop_simulated:
                max_missing_sec = max(max_missing_sec, simulator.camera_drop_elapsed_sec)

            if max_missing_sec > self.camera_drop_sec:
                await self._transition(
                    "TIER_3",
                    f"Camera telemetry lost for {max_missing_sec:.1f}s (>3.0s) — switching to Local Fixed 30s ATC Timer.",
                )
                return self.active_tier

            # 2. Check VLM stall / recovery probe
            should_probe = force_vlm_probe or (
                self.active_tier == "TIER_2"
                and not simulator.vlm_stall_simulated
                and (now - self._last_probe_at) >= 0.8
            )
            if should_probe:
                await self.probe_vlm(
                    simulator=simulator,
                    vlm_brain=vlm_brain,
                    config=signal_fsm.config,
                    last_4_greens=list(signal_fsm.last_4_greens),
                    skips=signal_fsm.skips,
                )

            vlm_unhealthy = (
                simulator.vlm_stall_simulated
                or self.last_vlm_timed_out
                or self.last_vlm_error is not None
                or self.last_vlm_latency_ms > self.vlm_timeout_ms
            )

            if vlm_unhealthy:
                reason = (
                    self.last_vlm_error
                    or f"MLX VLM latency {self.last_vlm_latency_ms:.0f}ms exceeded 700ms SLA"
                )
                await self._transition(
                    "TIER_2",
                    f"{reason} — engaging Python PCU Density Fallback.",
                )
            else:
                if self.active_tier != "TIER_1":
                    await self._transition(
                        "TIER_1",
                        "Camera feeds & MLX VLM healthy — auto-recovered to Tier 1 AI Optimal.",
                    )

            return self.active_tier

    def status_payload(self) -> dict[str, Any]:
        """Return tier state and recent alert ticker items for telemetry."""
        return {
            "active_tier": self.active_tier,
            "tier_label": self.tier_label,
            "tier_status": self.tier_status,
            "alerts": list(self.alerts),
        }
