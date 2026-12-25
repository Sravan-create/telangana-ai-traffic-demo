"""MLX VLM Cognitive Brain for low-volume & tie-break traffic signal reasoning."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

ARMS = ("NORTH", "SOUTH", "EAST", "WEST")
ARM_SHORT_MAP: dict[str, str] = {
    "N": "NORTH",
    "S": "SOUTH",
    "E": "EAST",
    "W": "WEST",
    "NORTH": "NORTH",
    "SOUTH": "SOUTH",
    "EAST": "EAST",
    "WEST": "WEST",
}
BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_MODELS_DIR = BACKEND_DIR / "models"

CORRIDOR_TOPOLOGY: dict[str, dict[str, dict[str, str]]] = {
    "HYD-ICCC-04": {
        "NORTH": {
            "corridor": "Kondapur / Botanical Garden Rd -> Gachibowli Junction (Southbound)",
            "cross_axis": "EAST/WEST",
        },
        "SOUTH": {
            "corridor": "ORR / Biodiversity Park -> Gachibowli Junction (Northbound)",
            "cross_axis": "EAST/WEST",
        },
        "EAST": {
            "corridor": "HITEC City / Shilparamam -> Madhapur-Gachibowli (Westbound)",
            "cross_axis": "NORTH/SOUTH",
        },
        "WEST": {
            "corridor": "Financial District / IIIT -> Gachibowli Junction (Eastbound)",
            "cross_axis": "NORTH/SOUTH",
        },
    },
    "HYD-ICCC-05": {
        "NORTH": {
            "corridor": "KPHB / Kukatpally Flyover -> Cyber Towers Junction (Southbound)",
            "cross_axis": "EAST/WEST",
        },
        "SOUTH": {
            "corridor": "Jubilee Hills / Madhapur Main -> Cyber Towers Junction (Northbound)",
            "cross_axis": "EAST/WEST",
        },
        "EAST": {
            "corridor": "Mindspace / Raheja IT Park -> Cyber Towers Junction (Westbound)",
            "cross_axis": "NORTH/SOUTH",
        },
        "WEST": {
            "corridor": "Raidurg / Durgam Cheruvu -> Cyber Towers Junction (Eastbound)",
            "cross_axis": "NORTH/SOUTH",
        },
    },
}


def _check_mlx_metal_available() -> bool:
    try:
        import mlx.core as mx

        return bool(mx.metal.is_available())
    except Exception:
        return False


def _hf_cache_root() -> Path:
    env_cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if env_cache:
        return Path(env_cache).expanduser()
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home).expanduser() / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def _is_hf_model_cached(repo_id: str) -> bool:
    """Check local Hugging Face cache synchronously without making network requests."""
    if not repo_id:
        return False
    local_dir = Path(repo_id)
    if local_dir.is_dir() and (local_dir / "config.json").exists():
        return True

    repo_dir_name = "models--" + repo_id.replace("/", "--")
    snapshots_dir = _hf_cache_root() / repo_dir_name / "snapshots"
    if not snapshots_dir.is_dir():
        return False
    for snap in snapshots_dir.iterdir():
        if not snap.is_dir():
            continue
        has_config = (snap / "config.json").exists()
        has_weights = any(snap.glob("*.safetensors")) or (snap / "model.safetensors.index.json").exists()
        if has_config and has_weights:
            return True
    return False


def _find_local_gguf() -> Path | None:
    env_path = os.environ.get("TRAFFIC_VLM_GGUF_PATH")
    if env_path:
        p = Path(env_path).expanduser()
        if p.is_file():
            return p
    if DEFAULT_MODELS_DIR.is_dir():
        ggufs = sorted(DEFAULT_MODELS_DIR.glob("*.gguf"))
        if ggufs:
            return ggufs[0]
    return None


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from model output text."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{[^{}]*\}", cleaned, flags=re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _safe_int(val: Any, default: int) -> int:
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class MLXVLMBrain:
    """Tier-1 cognitive VLM coordinator powered by MLX on Apple Silicon Metal.

    Enforces a strict 700ms SLA timeout and safely falls back to local GGUF or
    deterministic visual-mosaic reasoning if HF weights are not cached locally.
    """

    def __init__(
        self,
        model_id: str = "mlx-community/Qwen3-VL-4B-Instruct-4bit",
        fallback_model_id: str = "mlx-community/Qwen2.5-VL-7B-Instruct-4bit",
        timeout_ms: int = 700,
        auto_download: bool | None = None,
    ) -> None:
        self.requested_model_id = model_id
        self.model_id = model_id
        self.fallback_model_id = fallback_model_id
        self.timeout_ms = int(timeout_ms)
        self.auto_download = (
            auto_download
            if auto_download is not None
            else os.environ.get("TRAFFIC_VLM_AUTO_DOWNLOAD", "0") == "1"
        )

        self._status: str = "initializing"
        self._mlx_model: Any = None
        self._mlx_processor: Any = None
        self._mlx_config: Any = None
        self._gguf_model: Any = None
        self._load_task: asyncio.Task[None] | None = None
        self._metal_available: bool = _check_mlx_metal_available()
        self._last_error: str | None = None

    @property
    def status(self) -> str:
        """Current model readiness: initializing | downloading | ready | fallback_gguf | fallback_heuristic."""
        return self._status

    @property
    def mlx_metal_active(self) -> bool:
        """True when MLX Metal runtime is available and actively initialized."""
        return self._metal_available and self._status in {"ready", "fallback_heuristic", "downloading"}

    async def start_loading(self) -> str:
        """Non-blocking startup check: loads cached MLX VLM or GGUF, or sets fast heuristic fallback."""
        if self._status in {"ready", "fallback_gguf"}:
            return self._status

        self._metal_available = _check_mlx_metal_available()

        # 1. Check local HF cache for primary or fallback MLX VLM weights (zero network wait).
        cached_id: str | None = None
        for candidate in (self.requested_model_id, self.fallback_model_id):
            if _is_hf_model_cached(candidate):
                cached_id = candidate
                break

        if cached_id is not None:
            self.model_id = cached_id
            self._status = "initializing"
            if self._load_task is None or self._load_task.done():
                self._load_task = asyncio.create_task(
                    self._load_mlx_weights(cached_id),
                    name="mlx-vlm-load",
                )
            return self._status

        # 2. Check optional local GGUF model + llama-cpp-python Metal hook.
        gguf_path = _find_local_gguf()
        if gguf_path is not None:
            loaded_gguf = await self._try_load_gguf(gguf_path)
            if loaded_gguf:
                return self._status

        # 3. Optional non-blocking background download if explicitly enabled.
        if self.auto_download:
            self._status = "downloading"
            if self._load_task is None or self._load_task.done():
                self._load_task = asyncio.create_task(
                    self._download_and_load_mlx(self.requested_model_id),
                    name="mlx-vlm-download",
                )
            return self._status

        # 4. Immediate non-blocking visual heuristic mode so server startup never stalls.
        self._status = "fallback_heuristic"
        logger.info(
            "MLX VLM weights not cached locally (%s); visual mosaic edge-case engine active (Metal=%s).",
            self.model_id,
            self._metal_available,
        )
        return self._status

    async def trigger_download(self, repo_id: str | None = None) -> str:
        """Explicitly pre-warm/download an MLX VLM model asynchronously without blocking."""
        target = repo_id or self.requested_model_id
        if self._status == "ready" and self.model_id == target:
            return self._status
        if self._load_task is None or self._load_task.done():
            self._status = "downloading"
            self._load_task = asyncio.create_task(
                self._download_and_load_mlx(target),
                name="mlx-vlm-prewarm",
            )
        return self._status

    async def _load_mlx_weights(self, repo_id: str) -> None:
        loop = asyncio.get_running_loop()
        try:
            def _load_sync():
                from mlx_vlm import load
                from mlx_vlm.utils import load_config

                model, processor = load(repo_id)
                cfg = load_config(repo_id)
                return model, processor, cfg

            model, processor, cfg = await loop.run_in_executor(None, _load_sync)
            self._mlx_model = model
            self._mlx_processor = processor
            self._mlx_config = cfg
            self.model_id = repo_id
            self._status = "ready"
            self._last_error = None
            logger.info("MLX VLM loaded and ready on Apple Metal: %s", repo_id)
        except Exception as exc:
            self._last_error = str(exc)
            logger.warning("Failed to load MLX VLM %s (%s); using heuristic fallback.", repo_id, exc)
            self._status = "fallback_heuristic"

    async def _download_and_load_mlx(self, repo_id: str) -> None:
        loop = asyncio.get_running_loop()
        try:
            def _download_sync() -> str:
                from huggingface_hub import snapshot_download

                return snapshot_download(repo_id=repo_id)

            await loop.run_in_executor(None, _download_sync)
            self._status = "initializing"
            await self._load_mlx_weights(repo_id)
        except Exception as exc:
            self._last_error = str(exc)
            logger.warning("Background MLX VLM download failed (%s); staying on fallback_heuristic.", exc)
            self._status = "fallback_heuristic"

    async def _try_load_gguf(self, gguf_path: Path) -> bool:
        loop = asyncio.get_running_loop()
        try:
            def _load_gguf_sync():
                from llama_cpp import Llama

                return Llama(
                    model_path=str(gguf_path),
                    n_gpu_layers=-1,
                    n_ctx=2048,
                    verbose=False,
                )

            self._gguf_model = await loop.run_in_executor(None, _load_gguf_sync)
            self.model_id = gguf_path.name
            self._status = "fallback_gguf"
            logger.info("Loaded GGUF fallback on Apple Metal (n_gpu_layers=-1): %s", gguf_path)
            return True
        except Exception as exc:
            logger.info("GGUF fallback unavailable (%s); continuing without llama_cpp.", exc)
            return False

    def _build_mosaic_image(
        self,
        frames_bgr: dict[str, np.ndarray | None],
        arm_summaries: dict[str, dict[str, Any]],
    ) -> tuple[Image.Image, dict[str, float]]:
        """Assemble a labeled 2x2 RGB mosaic (640x480) and measure per-arm visual density."""
        quad_w, quad_h = 320, 240
        mosaic_bgr = np.full((quad_h * 2, quad_w * 2, 3), (14, 20, 32), dtype=np.uint8)
        visual_energy: dict[str, float] = {}

        placements = {
            "NORTH": (0, 0),
            "EAST": (quad_w, 0),
            "SOUTH": (0, quad_h),
            "WEST": (quad_w, quad_h),
        }

        for arm, (ox, oy) in placements.items():
            frame = frames_bgr.get(arm)
            summary = arm_summaries.get(arm, {})
            veh = _safe_int(summary.get("vehicle_count", summary.get("queued_vehicles", 0)), 0)
            pcu = _safe_float(summary.get("pcu_score", summary.get("pcu", 0.0)), 0.0)

            if isinstance(frame, np.ndarray) and frame.size > 0:
                tile = cv2.resize(frame, (quad_w, quad_h), interpolation=cv2.INTER_AREA)
                # Measure stop-zone visual edge energy as a lightweight visual signal
                roi = tile[int(quad_h * 0.25) : int(quad_h * 0.85), int(quad_w * 0.15) : int(quad_w * 0.85)]
                gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                edges = cv2.Laplacian(gray, cv2.CV_32F)
                visual_energy[arm] = round(float(np.mean(np.abs(edges))), 2)
            else:
                tile = np.full((quad_h, quad_w, 3), (18, 24, 38), dtype=np.uint8)
                cv2.putText(
                    tile,
                    f"{arm} TELEMETRY SUMMARY",
                    (46, 118),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (140, 175, 220),
                    1,
                    cv2.LINE_AA,
                )
                visual_energy[arm] = 0.0

            cv2.rectangle(tile, (6, 6), (quad_w - 6, 30), (10, 14, 24), -1)
            cv2.putText(
                tile,
                f"{arm} | VEH:{veh} PCU:{pcu:.1f}",
                (12, 23),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (110, 235, 255),
                1,
                cv2.LINE_AA,
            )
            mosaic_bgr[oy : oy + quad_h, ox : ox + quad_w] = tile

        # Crisp quadrant divider lines
        cv2.line(mosaic_bgr, (quad_w, 0), (quad_w, quad_h * 2), (70, 95, 130), 2)
        cv2.line(mosaic_bgr, (0, quad_h), (quad_w * 2, quad_h), (70, 95, 130), 2)

        mosaic_rgb = cv2.cvtColor(mosaic_bgr, cv2.COLOR_BGR2RGB)
        return Image.fromarray(mosaic_rgb), visual_energy

    @staticmethod
    def _signal_path_context(junction_id: str, active_arm: str) -> dict[str, str]:
        jid = str(junction_id or "HYD-ICCC-04").upper().strip()
        if jid == "J1":
            jid = "HYD-ICCC-04"
        elif jid == "J2":
            jid = "HYD-ICCC-05"
        arm = active_arm if active_arm in ARMS else "NORTH"
        junction_map = CORRIDOR_TOPOLOGY.get(jid)
        if junction_map and arm in junction_map:
            return junction_map[arm]
        cross_axis = "EAST/WEST" if arm in ("NORTH", "SOUTH") else "NORTH/SOUTH"
        return {
            "corridor": f"{jid} {arm} Arterial Approach",
            "cross_axis": cross_axis,
        }

    @staticmethod
    def _extract_arm_metrics(
        arm_summaries: dict[str, dict[str, Any]],
        red_wait_sec: dict[str, float] | None,
    ) -> dict[str, dict[str, Any]]:
        metrics: dict[str, dict[str, Any]] = {}
        waits = red_wait_sec or {}
        for arm in ARMS:
            info = arm_summaries.get(arm, {}) or {}
            counts = info.get("counts_by_type", info.get("counts", {})) or {}
            veh = _safe_int(info.get("vehicle_count", info.get("queued_vehicles", 0)), 0)
            pcu = _safe_float(info.get("pcu_score", info.get("pcu", 0.0)), 0.0)
            emerg = bool(info.get("emergency_detected", info.get("emergency", False))) or (
                _safe_int(counts.get("ambulance", 0), 0) > 0
            )
            skips = _safe_int(info.get("skips", 0), 0)
            rwait = _safe_float(waits.get(arm, info.get("red_wait_sec", 0.0)), 0.0)
            metrics[arm] = {
                "vehicles": veh,
                "pcu": pcu,
                "counts": counts,
                "emergency": emerg,
                "skips": skips,
                "red_wait_sec": round(max(0.0, rwait), 2),
            }
        return metrics

    @staticmethod
    def _normalize_recent_greens(last_4_greens: list[str] | None) -> list[str]:
        normalized: list[str] = []
        for raw in (last_4_greens or [])[-4:]:
            mapped = ARM_SHORT_MAP.get(str(raw or "").upper().strip())
            if mapped in ARMS:
                normalized.append(mapped)
        return normalized

    @staticmethod
    def _normalize_last_5_signals(
        last_5_signals: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in (last_5_signals or [])[-5:]:
            if not isinstance(item, dict):
                continue
            arm = ARM_SHORT_MAP.get(str(item.get("arm", "")).upper().strip(), "")
            if arm not in ARMS:
                continue
            normalized.append(
                {
                    "arm": arm,
                    "vehicle_count": _safe_int(item.get("vehicle_count", item.get("vehicles", 0)), 0),
                    "pcu": round(_safe_float(item.get("pcu", item.get("pcu_score", 0.0)), 0.0), 2),
                    "timestamp": str(item.get("timestamp", "") or ""),
                    "duration_sec": _safe_int(item.get("duration_sec", 25), 25),
                    "red_wait_sec": round(_safe_float(item.get("red_wait_sec", 0.0), 0.0), 2),
                }
            )
        return normalized

    @staticmethod
    def _last_served_timestamps(norm_last_5: list[dict[str, Any]]) -> dict[str, str]:
        timestamps = {arm: "" for arm in ARMS}
        for entry in norm_last_5:
            arm = entry["arm"]
            ts = entry.get("timestamp", "")
            if arm in timestamps and ts:
                timestamps[arm] = ts
        return timestamps

    @staticmethod
    def _resolve_eligible_arms(
        norm_active: str,
        tied_arms: list[str] | None,
        metrics: dict[str, dict[str, Any]],
        norm_last_4: list[str],
    ) -> tuple[list[str], list[str], dict[str, int]]:
        """Select eligible non-empty waiting arms applying >=2-green cooldown halt rules."""
        green_counts = {arm: norm_last_4.count(arm) for arm in ARMS}
        halted_arms = [arm for arm in ARMS if green_counts[arm] >= 2]
        halted_set = set(halted_arms)

        non_empty = [
            arm
            for arm in ARMS
            if metrics[arm]["vehicles"] > 0 or metrics[arm]["pcu"] > 0.0 or metrics[arm]["emergency"]
        ]
        waiting_others = [arm for arm in non_empty if arm != norm_active]

        cleaned_tied: list[str] = []
        for raw_arm in tied_arms or []:
            cand = ARM_SHORT_MAP.get(str(raw_arm or "").upper().strip(), "")
            if cand in ARMS and cand not in cleaned_tied:
                cleaned_tied.append(cand)

        if cleaned_tied:
            tied_non_empty = [
                arm
                for arm in cleaned_tied
                if arm in non_empty and (arm != norm_active or not waiting_others)
            ]
            tied_not_halted = [arm for arm in tied_non_empty if arm not in halted_set]
            if tied_not_halted:
                return tied_not_halted, halted_arms, green_counts

            waiting_not_halted = [arm for arm in waiting_others if arm not in halted_set]
            if waiting_not_halted:
                return waiting_not_halted, halted_arms, green_counts
            if tied_non_empty:
                return tied_non_empty, halted_arms, green_counts

        waiting_not_halted = [arm for arm in waiting_others if arm not in halted_set]
        if waiting_not_halted:
            return waiting_not_halted, halted_arms, green_counts
        if waiting_others:
            return waiting_others, halted_arms, green_counts

        non_empty_not_halted = [arm for arm in non_empty if arm not in halted_set]
        if non_empty_not_halted:
            return non_empty_not_halted, halted_arms, green_counts
        if non_empty:
            return non_empty, halted_arms, green_counts

        fallback = [arm for arm in ARMS if arm != norm_active]
        return (fallback or list(ARMS)), halted_arms, green_counts

    def _build_signal_prompt(
        self,
        junction_id: str,
        active_arm: str,
        tied_arms: list[str],
        eligible_arms: list[str],
        halted_arms: list[str],
        green_counts: dict[str, int],
        metrics: dict[str, dict[str, Any]],
        norm_last_4: list[str],
        norm_last_5: list[dict[str, Any]],
        current_timestamp: str,
        min_green: int,
        max_green: int,
        trigger: str,
    ) -> str:
        path_ctx = self._signal_path_context(junction_id, active_arm)
        last_ts = self._last_served_timestamps(norm_last_5)
        compact_summary: dict[str, Any] = {}
        for arm in ARMS:
            m = metrics[arm]
            compact_summary[arm] = {
                "vehicles": m["vehicles"],
                "pcu": round(m["pcu"], 2),
                "counts": m["counts"],
                "emergency": m["emergency"],
                "skips": m["skips"],
                "red_wait_sec": m["red_wait_sec"],
                "greens_in_last_4": green_counts.get(arm, 0),
                "halted_cooldown": arm in halted_arms,
                "last_green_timestamp": last_ts.get(arm, ""),
            }

        active_label = active_arm if active_arm in ARMS else "NONE"
        return (
            f"SYSTEM: You are the dedicated per-signal MLX VLM controller for "
            f"Junction {junction_id}, active path {active_label} ({path_ctx['corridor']}). "
            f"Conflicting perpendicular cross-axis: {path_ctx['cross_axis']}.\n"
            f"Current Timestamp: {current_timestamp}\n"
            f"Trigger: {trigger} | Tied Arms: {json.dumps(tied_arms)} | "
            f"Eligible Non-Empty Arms: {json.dumps(eligible_arms)} | "
            f"Halted (>=2x in last_4_greens): {json.dumps(halted_arms)}\n"
            "Inspect the 2x2 junction camera mosaic (NORTH top-left, EAST top-right, "
            "SOUTH bottom-left, WEST bottom-right) and per-arm YOLO telemetry below.\n"
            f"Current Arm Telemetry: {json.dumps(compact_summary)}\n"
            f"Last-5 History (counts & timestamps): {json.dumps(norm_last_5)}\n"
            f"Recent greens (last 4): {json.dumps(norm_last_4)} (counts={json.dumps(green_counts)})\n"
            f"Allowed duration_sec range: [{min_green}, {max_green}].\n"
            "Strict Decision Rules:\n"
            "1) Prioritize any emergency ambulance arm immediately (overrides cooldown).\n"
            "2) Cooldown Halt: Any arm with >=2 greens in last_4_greens is HALTED on cooldown "
            "and excluded unless all waiting arms are on cooldown or it is the sole busy arm.\n"
            f"3) Pick green_arm ONLY from eligible non-empty waiting arms {json.dumps(eligible_arms)} "
            f"(never select an empty 0-vehicle arm or {active_label} while waiting arms have traffic).\n"
            "4) Prioritize the HEAVIEST volume/jammed arm (pcu, vehicles); when waiting arms are "
            "close or both low/light, prevent starvation by picking the arm with LONGEST red_wait_sec, "
            "OLDEST last_green_timestamp, and FEWEST recent greens, scaling duration_sec toward "
            f"{max_green}s for heavy jams.\n"
            'Respond ONLY with a single JSON object: '
            '{"green_arm": "NORTH"|"SOUTH"|"EAST"|"WEST", "duration_sec": <int>, "reason": "<short reason>"}'
        )

    @staticmethod
    def _scaled_green_duration(
        chosen_veh: int,
        chosen_pcu: float,
        min_green: int,
        default_green: int,
        max_green: int,
    ) -> int:
        if chosen_veh <= 0 and chosen_pcu <= 0.0:
            return min_green
        if chosen_pcu <= 6.0 and chosen_veh <= 5:
            ratio = max(0.35, chosen_pcu / 6.0)
            return max(min_green, min(max_green, int(round(min_green + (default_green - min_green) * ratio))))
        jam_ratio = min(1.0, max((chosen_pcu - 6.0) / 14.0, (chosen_veh - 5) / 13.0))
        return max(min_green, min(max_green, int(round(default_green + (max_green - default_green) * jam_ratio))))

    def _heuristic_decide_for_signal(
        self,
        junction_id: str,
        norm_active: str,
        tied_arms: list[str],
        eligible_arms: list[str],
        halted_arms: list[str],
        green_counts: dict[str, int],
        metrics: dict[str, dict[str, Any]],
        visual_energy: dict[str, float],
        norm_last_4: list[str],
        norm_last_5: list[dict[str, Any]],
        current_timestamp: str,
        config: dict[str, Any],
        trigger: str,
        source_tag: str = "mlx_visual_fallback",
    ) -> dict[str, Any]:
        """Deterministic high-volume fairness decision with 2-green halt, anti-starvation, and tie-breaking."""
        min_green = max(5, _safe_int(config.get("min_green", 10), 10))
        max_green = max(min_green, _safe_int(config.get("max_green", 35), 35))
        default_green = max(min_green, min(max_green, _safe_int(config.get("default_green", 25), 25)))
        max_skips = max(1, _safe_int(config.get("max_skips", 3), 3))
        vlm_threshold = max(2, _safe_int(config.get("vlm_threshold", 6), 6))
        last_ts = self._last_served_timestamps(norm_last_5)
        ts_order = sorted({ts for ts in last_ts.values() if ts})

        def _oldest_ts_rank(arm: str) -> int:
            ts = last_ts.get(arm, "")
            if not ts:
                return len(ts_order) + 1  # Never served in last-5 -> highest priority (oldest)
            return len(ts_order) - ts_order.index(ts)

        # 1. Emergency ambulance priority overrides cooldown across all non-empty arms
        for pool in (eligible_arms, list(ARMS)):
            for arm in pool:
                if metrics[arm]["emergency"]:
                    dur = max(min_green, min(max_green, default_green))
                    return {
                        "green_arm": arm,
                        "duration_sec": dur,
                        "reason": (
                            f"Emergency ambulance priority on {junction_id}/{arm} "
                            f"({metrics[arm]['vehicles']} veh, {metrics[arm]['pcu']:.1f} PCU; "
                            f"last_4_count={green_counts[arm]}/4 @ {current_timestamp})."
                        ),
                        "source": source_tag,
                    }

        # 2. Starvation fairness check within eligible (non-halted) waiting arms
        starved = [
            (arm, metrics[arm]["skips"], metrics[arm]["red_wait_sec"])
            for arm in eligible_arms
            if metrics[arm]["skips"] >= max_skips and metrics[arm]["vehicles"] > 0
        ]
        if starved:
            starved.sort(key=lambda x: (x[1], x[2]), reverse=True)
            chosen_arm, skip_cnt, rwait = starved[0]
            m = metrics[chosen_arm]
            dur = self._scaled_green_duration(m["vehicles"], m["pcu"], min_green, default_green, max_green)
            halted_desc = ",".join(halted_arms) if halted_arms else "none"
            return {
                "green_arm": chosen_arm,
                "duration_sec": dur,
                "reason": (
                    f"Starvation fairness guard selected {chosen_arm} after {skip_cnt} skips "
                    f"(red_wait={rwait:.1f}s, {m['pcu']:.1f} PCU, recent_greens={green_counts[chosen_arm]}/4, "
                    f"halted=[{halted_desc}] @ {current_timestamp}) for {dur}s."
                ),
                "source": source_tag,
            }

        last_arm = norm_last_4[-1] if norm_last_4 else None
        waiting_eligible = [arm for arm in eligible_arms if metrics[arm]["vehicles"] > 0]

        if not waiting_eligible:
            idx = (ARMS.index(last_arm) + 1) % len(ARMS) if last_arm in ARMS else 0
            chosen_arm = ARMS[idx]
            if chosen_arm not in eligible_arms:
                chosen_arm = eligible_arms[0]
            return {
                "green_arm": chosen_arm,
                "duration_sec": min_green,
                "reason": f"All approaches clear at {junction_id}; allocating minimum {min_green}s cycle to {chosen_arm} @ {current_timestamp}.",
                "source": source_tag,
            }

        # 3. Prioritize heaviest volume/jammed eligible arm; prevent starvation when multiple waiting arms are low/light
        best_vol_arm = max(
            waiting_eligible,
            key=lambda a: (metrics[a]["pcu"], metrics[a]["vehicles"]),
        )
        ref_pcu = metrics[best_vol_arm]["pcu"]
        ref_veh = metrics[best_vol_arm]["vehicles"]

        is_low_light_multi = (
            len(waiting_eligible) >= 2
            and ref_veh <= vlm_threshold
            and ref_pcu <= float(vlm_threshold) + 1.5
            and any(
                metrics[a]["red_wait_sec"] > 0.0 or last_ts.get(a, "") != last_ts.get(best_vol_arm, "")
                for a in waiting_eligible
            )
        )
        if is_low_light_multi:
            contenders = list(waiting_eligible)
        else:
            contenders = [
                arm
                for arm in waiting_eligible
                if (ref_pcu - metrics[arm]["pcu"] <= 1.5 and abs(ref_veh - metrics[arm]["vehicles"]) <= 1)
            ]

        def _contender_rank(arm: str) -> tuple[float, int, int, int, float, int]:
            m = metrics[arm]
            vis = visual_energy.get(arm, 0.0)
            return (
                round(m["red_wait_sec"], 2),
                _oldest_ts_rank(arm),
                -green_counts[arm],
                0 if arm == last_arm else 1,
                round(m["pcu"] + min(1.5, vis * 0.03) + m["skips"] * 0.5, 3),
                m["vehicles"],
            )

        ranked = sorted(contenders, key=_contender_rank, reverse=True)
        chosen_arm = ranked[0]
        m = metrics[chosen_arm]
        dur = self._scaled_green_duration(m["vehicles"], m["pcu"], min_green, default_green, max_green)
        halted_desc = ",".join(halted_arms) if halted_arms else "none"

        counts = m["counts"]
        buses = _safe_int(counts.get("bus", 0), 0)
        autos = _safe_int(counts.get("auto_rickshaw", 0), 0)
        tw = _safe_int(counts.get("two_wheeler", 0), 0)
        mix_parts = []
        if buses:
            mix_parts.append(f"{buses} bus")
        if autos:
            mix_parts.append(f"{autos} auto")
        if tw:
            mix_parts.append(f"{tw} 2W")
        mix_desc = f" ({', '.join(mix_parts)})" if mix_parts else ""

        if len(contenders) >= 2 or bool(tied_arms) or trigger == "VLM_TIE_BREAK":
            tied_label = "/".join(tied_arms) if tied_arms else "/".join(contenders)
            reason = (
                f"Per-signal VLM fairness tie-break ({norm_active or 'JUNCTION'} -> {chosen_arm}) "
                f"among [{tied_label}]: selected {chosen_arm} ({m['vehicles']} veh / {m['pcu']:.1f} PCU{mix_desc}, "
                f"red_wait={m['red_wait_sec']:.1f}s, last_4_greens={green_counts[chosen_arm]}/4, "
                f"halted=[{halted_desc}] @ {current_timestamp}) for {dur}s."
            )
        else:
            reason = (
                f"High-volume jam clearance selected {chosen_arm}: {m['vehicles']} veh / {m['pcu']:.1f} PCU{mix_desc} "
                f"(red_wait={m['red_wait_sec']:.1f}s, last_4_greens={green_counts[chosen_arm]}/4, "
                f"halted=[{halted_desc}] @ {current_timestamp}) scaled to {dur}s."
            )
        return {
            "green_arm": chosen_arm,
            "duration_sec": dur,
            "reason": reason,
            "source": source_tag,
        }

    def _run_mlx_vlm_sync(self, mosaic_pil: Image.Image, prompt: str) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        formatted = apply_chat_template(
            self._mlx_processor,
            self._mlx_config,
            prompt,
            num_images=1,
        )
        output = generate(
            self._mlx_model,
            self._mlx_processor,
            formatted,
            image=mosaic_pil,
            max_tokens=140,
            temp=0.1,
            verbose=False,
        )
        if hasattr(output, "text"):
            return str(output.text)
        return str(output)

    def _run_gguf_sync(self, prompt: str) -> str:
        resp = self._gguf_model.create_chat_completion(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=140,
            temperature=0.1,
        )
        return str(resp["choices"][0]["message"]["content"])

    @staticmethod
    async def _simulated_stall_wait() -> None:
        await asyncio.sleep(2.0)

    def _validate_model_json(
        self,
        raw_text: str,
        min_green: int,
        max_green: int,
        fallback_decision: dict[str, Any],
        source_name: str,
        eligible_arms: list[str] | None = None,
    ) -> dict[str, Any] | None:
        parsed = _extract_json_object(raw_text)
        if not parsed:
            return None
        arm = str(parsed.get("green_arm", "")).upper().strip()
        allowed = set(eligible_arms) if eligible_arms else set(ARMS)
        if arm not in ARMS or arm not in allowed:
            return None
        dur = _safe_int(parsed.get("duration_sec", fallback_decision["duration_sec"]), fallback_decision["duration_sec"])
        dur = max(min_green, min(max_green, dur))
        reason = str(parsed.get("reason") or f"MLX VLM selected {arm} for {dur}s based on 4-cam mosaic.").strip()
        return {
            "green_arm": arm,
            "duration_sec": dur,
            "reason": reason,
            "source": source_name,
        }

    async def decide_for_signal(
        self,
        junction_id: str,
        active_arm: str,
        tied_arms: list[str],
        arm_summaries: dict[str, dict[str, Any]],
        frames_bgr: dict[str, np.ndarray | None],
        red_wait_sec: dict[str, float],
        last_4_greens: list[str],
        config: dict[str, Any],
        trigger: str = "VLM_TIE_BREAK",
        simulate_stall: bool = False,
        last_5_signals: list[dict[str, Any]] | None = None,
        current_timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Path-specific MLX VLM signal decision enforcing 700ms SLA, 2-green halt, and last-5 history."""
        t0 = time.perf_counter()
        jid = str(junction_id or "HYD-ICCC-04").strip()
        norm_active = str(active_arm or "").upper().strip()
        display_active = norm_active if norm_active in ARMS else "NORTH"
        endpoint = f"/api/v1/signals/{jid}/{display_active.lower()}/decide"
        current_ts = str(current_timestamp or "").strip() or _utc_iso_now()

        min_green = max(5, _safe_int(config.get("min_green", 10), 10))
        max_green = max(min_green, _safe_int(config.get("max_green", 35), 35))
        timeout_sec = max(0.05, self.timeout_ms / 1000.0)

        metrics = self._extract_arm_metrics(arm_summaries, red_wait_sec)
        norm_last_5 = self._normalize_last_5_signals(last_5_signals)
        effective_last_4 = last_4_greens if last_4_greens else [item["arm"] for item in norm_last_5[-4:]]
        norm_last_4 = self._normalize_recent_greens(effective_last_4)
        eligible_arms, halted_arms, green_counts = self._resolve_eligible_arms(
            norm_active, tied_arms, metrics, norm_last_4
        )
        mosaic_pil, visual_energy = self._build_mosaic_image(frames_bgr, arm_summaries)

        fallback_decision = self._heuristic_decide_for_signal(
            junction_id=jid,
            norm_active=norm_active,
            tied_arms=tied_arms,
            eligible_arms=eligible_arms,
            halted_arms=halted_arms,
            green_counts=green_counts,
            metrics=metrics,
            visual_energy=visual_energy,
            norm_last_4=norm_last_4,
            norm_last_5=norm_last_5,
            current_timestamp=current_ts,
            config=config,
            trigger=trigger,
        )

        def _format_result(
            decision_dict: dict[str, Any],
            latency_ms: float,
            timed_out: bool = False,
            error: str | None = None,
        ) -> dict[str, Any]:
            return {
                "endpoint": endpoint,
                "active_arm": display_active,
                "recommended_next_green": decision_dict["green_arm"],
                "duration_sec": decision_dict["duration_sec"],
                "trigger": trigger,
                "latency_ms": latency_ms,
                "reason": decision_dict["reason"],
                "source": decision_dict["source"],
                "timed_out": timed_out,
                "error": error,
                "last_5_signals": norm_last_5,
                "current_timestamp": current_ts,
            }

        # Simulated VLM stall path: exercises hard 700ms timeout guard within <1s wall time.
        if simulate_stall:
            try:
                await asyncio.wait_for(self._simulated_stall_wait(), timeout=timeout_sec)
            except asyncio.TimeoutError:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return _format_result(
                    {**fallback_decision, "source": "vlm_timeout_fallback"},
                    latency_ms=max(elapsed_ms, float(self.timeout_ms) + 1.0),
                    timed_out=True,
                    error="Simulated VLM stall (>700ms)",
                )

        # Active MLX VLM model on Apple Silicon Metal
        if self._status == "ready" and self._mlx_model is not None and self._mlx_processor is not None:
            prompt = self._build_signal_prompt(
                junction_id=jid,
                active_arm=display_active,
                tied_arms=tied_arms,
                eligible_arms=eligible_arms,
                halted_arms=halted_arms,
                green_counts=green_counts,
                metrics=metrics,
                norm_last_4=norm_last_4,
                norm_last_5=norm_last_5,
                current_timestamp=current_ts,
                min_green=min_green,
                max_green=max_green,
                trigger=trigger,
            )
            loop = asyncio.get_running_loop()
            try:
                raw_text = await asyncio.wait_for(
                    loop.run_in_executor(None, self._run_mlx_vlm_sync, mosaic_pil, prompt),
                    timeout=timeout_sec,
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                validated = self._validate_model_json(
                    raw_text,
                    min_green,
                    max_green,
                    fallback_decision,
                    source_name="mlx_vlm",
                    eligible_arms=eligible_arms,
                )
                if validated is not None:
                    return _format_result(validated, latency_ms=elapsed_ms)
                return _format_result(
                    {**fallback_decision, "source": "mlx_vlm_json_fallback"},
                    latency_ms=elapsed_ms,
                )
            except asyncio.TimeoutError:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return _format_result(
                    {**fallback_decision, "source": "vlm_timeout_fallback"},
                    latency_ms=max(elapsed_ms, float(self.timeout_ms) + 1.0),
                    timed_out=True,
                    error=f"MLX VLM inference exceeded {self.timeout_ms}ms SLA",
                )
            except Exception as exc:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return _format_result(
                    {**fallback_decision, "source": "vlm_error_fallback"},
                    latency_ms=elapsed_ms,
                    error=str(exc),
                )

        # Optional GGUF Metal fallback
        if self._status == "fallback_gguf" and self._gguf_model is not None:
            prompt = self._build_signal_prompt(
                junction_id=jid,
                active_arm=display_active,
                tied_arms=tied_arms,
                eligible_arms=eligible_arms,
                halted_arms=halted_arms,
                green_counts=green_counts,
                metrics=metrics,
                norm_last_4=norm_last_4,
                norm_last_5=norm_last_5,
                current_timestamp=current_ts,
                min_green=min_green,
                max_green=max_green,
                trigger=trigger,
            )
            loop = asyncio.get_running_loop()
            try:
                raw_text = await asyncio.wait_for(
                    loop.run_in_executor(None, self._run_gguf_sync, prompt),
                    timeout=timeout_sec,
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                validated = self._validate_model_json(
                    raw_text,
                    min_green,
                    max_green,
                    fallback_decision,
                    source_name="llama_cpp_metal",
                    eligible_arms=eligible_arms,
                )
                if validated is not None:
                    return _format_result(validated, latency_ms=elapsed_ms)
            except asyncio.TimeoutError:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return _format_result(
                    {**fallback_decision, "source": "gguf_timeout_fallback"},
                    latency_ms=max(elapsed_ms, float(self.timeout_ms) + 1.0),
                    timed_out=True,
                    error=f"GGUF inference exceeded {self.timeout_ms}ms SLA",
                )
            except Exception as exc:
                logger.warning("GGUF inference failed (%s); falling back to visual heuristic.", exc)

        # Deterministic visual-mosaic fallback when HF weights are not cached locally
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return _format_result(fallback_decision, latency_ms=elapsed_ms)

    def _build_corridor_8_prompt(
        self,
        all_8_counts: dict[str, dict[str, Any]],
        j1_last_5: list[dict[str, Any]],
        j2_last_5: list[dict[str, Any]],
        connector_cfg: dict[str, Any],
        current_ts: str,
        j1_blocked: bool,
        j2_link_arm: str,
        j1_link_arm: str,
    ) -> str:
        return (
            "SYSTEM: You are the 8-Signal Dual-Crossroad Corridor AI Arbitrator for "
            "J1 (HYD-ICCC-04 Gachibowli) <-> J2 (HYD-ICCC-05 Cyber Towers).\n"
            f"Current Timestamp: {current_ts}\n"
            f"Corridor Link: J1.{j1_link_arm} <-> J2.{j2_link_arm} | "
            f"priority_mode={connector_cfg.get('priority_mode', 'AI_AUTO')} | "
            f"green_wave_active={bool(connector_cfg.get('green_wave_active', True))} | "
            f"spillback_guard={bool(connector_cfg.get('spillback_guard', True))} | "
            f"j1_blocked={j1_blocked}\n"
            f"All 8 Signals (J1.NORTH..WEST, J2.NORTH..WEST): {json.dumps(all_8_counts)}\n"
            f"J1 Last-5 History: {json.dumps(j1_last_5)}\n"
            f"J2 Last-5 History: {json.dumps(j2_last_5)}\n"
            "Rules: 1) If j1_blocked is true, set j1_green='ALL_RED' and NEVER choose j2_link_arm on J2 "
            "(spillback guard). 2) Otherwise choose 1 GREEN arm for J1 and 1 GREEN arm for J2, honoring "
            "emergencies, >=2-green cooldowns, heaviest volume, longest red_wait_sec, and green-wave sync.\n"
            'Respond ONLY with JSON: {"j1_green": "<ARM|ALL_RED>", "j2_green": "<ARM>", "reason": "<short reason>"}'
        )

    def _select_best_arm_from_last5(
        self,
        metrics: dict[str, dict[str, Any]],
        norm_last_5: list[dict[str, Any]],
        excluded_arms: set[str] | None = None,
    ) -> tuple[str, list[str]]:
        excluded = excluded_arms or set()
        recent_4 = [item["arm"] for item in norm_last_5[-4:]]
        green_counts = {arm: recent_4.count(arm) for arm in ARMS}
        halted = {arm for arm in ARMS if green_counts[arm] >= 2}
        last_ts = self._last_served_timestamps(norm_last_5)
        ts_order = sorted({ts for ts in last_ts.values() if ts})

        def _ts_rank(arm: str) -> int:
            ts = last_ts.get(arm, "")
            return (len(ts_order) + 1) if not ts else (len(ts_order) - ts_order.index(ts))

        candidates = [arm for arm in ARMS if arm not in excluded]
        if not candidates:
            candidates = list(ARMS)

        # Emergency priority first (respecting excluded spillback arms unless no other choice)
        for arm in candidates:
            if metrics[arm]["emergency"]:
                return arm, sorted(halted)

        waiting = [arm for arm in candidates if metrics[arm]["vehicles"] > 0 or metrics[arm]["pcu"] > 0.0]
        if not waiting:
            chosen = max(candidates, key=lambda a: (metrics[a]["red_wait_sec"], _ts_rank(a), -green_counts[a]))
            return chosen, sorted(halted)

        non_halted = [arm for arm in waiting if arm not in halted]
        pool = non_halted if non_halted else waiting
        best_vol = max(pool, key=lambda a: (metrics[a]["pcu"], metrics[a]["vehicles"]))
        ref_pcu = metrics[best_vol]["pcu"]
        ref_veh = metrics[best_vol]["vehicles"]

        if ref_veh <= 6 and ref_pcu <= 7.5 and len(pool) >= 2:
            contenders = pool
        else:
            contenders = [
                arm
                for arm in pool
                if ref_pcu - metrics[arm]["pcu"] <= 1.5 and abs(ref_veh - metrics[arm]["vehicles"]) <= 1
            ]

        chosen = max(
            contenders,
            key=lambda a: (
                round(metrics[a]["red_wait_sec"], 2),
                _ts_rank(a),
                -green_counts[a],
                round(metrics[a]["pcu"], 2),
                metrics[a]["vehicles"],
            ),
        )
        return chosen, sorted(halted)

    async def decide_corridor_8_signals(
        self,
        j1_arms: dict[str, dict[str, Any]],
        j2_arms: dict[str, dict[str, Any]],
        j1_last_5: list[dict[str, Any]],
        j2_last_5: list[dict[str, Any]],
        connector_cfg: dict[str, Any],
        current_timestamp: str,
        simulate_stall: bool = False,
    ) -> dict[str, Any]:
        """Jointly arbitrate all 8 signal sides (J1.NORTH..WEST & J2.NORTH..WEST) with spillback & green-wave guards."""
        t0 = time.perf_counter()
        current_ts = str(current_timestamp or "").strip() or _utc_iso_now()
        timeout_sec = max(0.05, self.timeout_ms / 1000.0)

        j1_metrics = self._extract_arm_metrics(j1_arms, None)
        j2_metrics = self._extract_arm_metrics(j2_arms, None)
        norm_j1_last_5 = self._normalize_last_5_signals(j1_last_5)
        norm_j2_last_5 = self._normalize_last_5_signals(j2_last_5)

        all_8_counts: dict[str, dict[str, Any]] = {}
        for jid_key, metrics in (("J1", j1_metrics), ("J2", j2_metrics)):
            for arm in ARMS:
                m = metrics[arm]
                all_8_counts[f"{jid_key}.{arm}"] = {
                    "vehicle_count": m["vehicles"],
                    "pcu": round(m["pcu"], 2),
                    "red_wait_sec": m["red_wait_sec"],
                    "emergency": m["emergency"],
                }

        cfg = connector_cfg or {}
        j1_link_arm = ARM_SHORT_MAP.get(
            str(cfg.get("j1_arm") or (cfg.get("junction_1") or {}).get("arm", "EAST")).upper().strip(),
            "EAST",
        )
        j2_link_arm = ARM_SHORT_MAP.get(
            str(cfg.get("j2_arm") or (cfg.get("junction_2") or {}).get("arm", "WEST")).upper().strip(),
            "WEST",
        )
        j1_blocked = bool(
            cfg.get("intersection_blocked")
            or cfg.get("j1_intersection_blocked")
            or cfg.get("j1_blocked")
        )
        spillback_guard = bool(cfg.get("spillback_guard", True))
        green_wave_active = bool(cfg.get("green_wave_active", True)) and bool(cfg.get("connected", True))
        priority_mode = str(cfg.get("priority_mode", "AI_AUTO")).upper().strip()

        if j1_blocked:
            j1_green = "ALL_RED"
            excluded_j2 = {j2_link_arm} if spillback_guard else set()
            j2_green, j2_halted = self._select_best_arm_from_last5(
                j2_metrics, norm_j2_last_5, excluded_arms=excluded_j2
            )
            j1_halted = []
            reason = (
                f"J1 intersection jam detected at {current_ts}: holding J1 ALL_RED and enforcing "
                f"spillback guard on J2.{j2_link_arm}; serving J2.{j2_green} cross-traffic "
                f"({j2_metrics[j2_green]['vehicles']} veh / {j2_metrics[j2_green]['pcu']:.1f} PCU, "
                f"halted={j2_halted or ['none']})."
            )
        else:
            j1_green, j1_halted = self._select_best_arm_from_last5(j1_metrics, norm_j1_last_5)
            j2_green, j2_halted = self._select_best_arm_from_last5(j2_metrics, norm_j2_last_5)

            j1_has_emerg = any(j1_metrics[a]["emergency"] for a in ARMS)
            j2_has_emerg = any(j2_metrics[a]["emergency"] for a in ARMS)
            if green_wave_active and not j1_has_emerg and not j2_has_emerg:
                j1_link_m = j1_metrics[j1_link_arm]
                j2_link_m = j2_metrics[j2_link_arm]
                j1_max_pcu = max(j1_metrics[a]["pcu"] for a in ARMS)
                j2_max_pcu = max(j2_metrics[a]["pcu"] for a in ARMS)
                # Coordinate corridor link arms when green-wave is competitive and neither link arm is halted/empty
                if (
                    j1_green == j1_link_arm
                    and j2_link_m["vehicles"] > 0
                    and j2_link_arm not in j2_halted
                    and j2_link_m["pcu"] >= j2_max_pcu * 0.75
                ):
                    j2_green = j2_link_arm
                elif (
                    j2_green == j2_link_arm
                    and j1_link_m["vehicles"] > 0
                    and j1_link_arm not in j1_halted
                    and j1_link_m["pcu"] >= j1_max_pcu * 0.75
                ):
                    j1_green = j1_link_arm

            j1_m = j1_metrics[j1_green]
            j2_m = j2_metrics[j2_green]
            wave_note = (
                f"green-wave synced ({j1_link_arm}->{j2_link_arm})"
                if (green_wave_active and j1_green == j1_link_arm and j2_green == j2_link_arm)
                else f"mode={priority_mode}"
            )
            reason = (
                f"8-signal corridor arbitration ({wave_note} @ {current_ts}): "
                f"J1.{j1_green} ({j1_m['vehicles']} veh/{j1_m['pcu']:.1f} PCU, wait={j1_m['red_wait_sec']:.1f}s) "
                f"+ J2.{j2_green} ({j2_m['vehicles']} veh/{j2_m['pcu']:.1f} PCU, wait={j2_m['red_wait_sec']:.1f}s); "
                f"6 remaining sides held RED."
            )

        def _build_red_arms(sel_j1: str, sel_j2: str) -> list[str]:
            reds: list[str] = []
            for arm in ARMS:
                if sel_j1 == "ALL_RED" or arm != sel_j1:
                    reds.append(f"J1.{arm}")
            for arm in ARMS:
                if sel_j2 == "ALL_RED" or arm != sel_j2:
                    reds.append(f"J2.{arm}")
            return reds

        timed_out = False
        error: str | None = None

        if simulate_stall:
            try:
                await asyncio.wait_for(self._simulated_stall_wait(), timeout=timeout_sec)
            except asyncio.TimeoutError:
                timed_out = True
                error = "Simulated VLM stall (>700ms)"

        elif self._status == "ready" and self._mlx_model is not None and self._mlx_processor is not None:
            prompt = self._build_corridor_8_prompt(
                all_8_counts=all_8_counts,
                j1_last_5=norm_j1_last_5,
                j2_last_5=norm_j2_last_5,
                connector_cfg=cfg,
                current_ts=current_ts,
                j1_blocked=j1_blocked,
                j2_link_arm=j2_link_arm,
                j1_link_arm=j1_link_arm,
            )
            mosaic_pil, _ = self._build_mosaic_image({}, j1_arms)
            loop = asyncio.get_running_loop()
            try:
                raw_text = await asyncio.wait_for(
                    loop.run_in_executor(None, self._run_mlx_vlm_sync, mosaic_pil, prompt),
                    timeout=timeout_sec,
                )
                parsed = _extract_json_object(raw_text)
                if parsed:
                    cand_j1 = str(parsed.get("j1_green", "")).upper().strip()
                    cand_j2 = str(parsed.get("j2_green", "")).upper().strip()
                    if j1_blocked:
                        cand_j1 = "ALL_RED"
                    valid_j1 = (cand_j1 == "ALL_RED" and j1_blocked) or (
                        cand_j1 in ARMS and not j1_blocked and j1_metrics[cand_j1]["vehicles"] >= 0
                    )
                    valid_j2 = cand_j2 in ARMS and not (j1_blocked and spillback_guard and cand_j2 == j2_link_arm)
                    if valid_j1 and valid_j2:
                        j1_green = cand_j1
                        j2_green = cand_j2
                        if parsed.get("reason"):
                            reason = str(parsed["reason"]).strip()
            except asyncio.TimeoutError:
                timed_out = True
                error = f"MLX VLM 8-signal inference exceeded {self.timeout_ms}ms SLA"
            except Exception as exc:
                error = str(exc)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if timed_out:
            elapsed_ms = max(elapsed_ms, float(self.timeout_ms) + 1.0)

        return {
            "j1_green": j1_green,
            "j2_green": j2_green,
            "red_arms": _build_red_arms(j1_green, j2_green),
            "timestamp": current_ts,
            "latency_ms": elapsed_ms,
            "reason": reason,
            "all_8_counts": all_8_counts,
            "timed_out": timed_out,
            "error": error,
        }

    async def decide(
        self,
        arm_summaries: dict[str, dict[str, Any]],
        frames_bgr: dict[str, np.ndarray | None],
        last_4_greens: list[str],
        config: dict[str, Any],
        simulate_stall: bool = False,
    ) -> dict[str, Any]:
        """Make a bounded (<=700ms) signal phase decision using MLX VLM or deterministic visual fallback."""
        red_wait_map = {
            arm: _safe_float((arm_summaries.get(arm, {}) or {}).get("red_wait_sec", 0.0), 0.0)
            for arm in ARMS
        }
        res = await self.decide_for_signal(
            junction_id=str(config.get("junction_id", "HYD-ICCC-04")),
            active_arm=str(config.get("active_arm", "")),
            tied_arms=[],
            arm_summaries=arm_summaries,
            frames_bgr=frames_bgr,
            red_wait_sec=red_wait_map,
            last_4_greens=last_4_greens,
            config=config,
            trigger=str(config.get("trigger", "VLM_DECIDE")),
            simulate_stall=simulate_stall,
        )
        return {
            "green_arm": res["recommended_next_green"],
            "duration_sec": res["duration_sec"],
            "reason": res["reason"],
            "latency_ms": res["latency_ms"],
            "source": res["source"],
            "timed_out": res["timed_out"],
            "error": res["error"],
        }
