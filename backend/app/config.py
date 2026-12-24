"""Configuration profiles, RBAC permissions, and constants for Telangana AI Traffic Management."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

JUNCTION_ID = "HYD-ICCC-04"
JUNCTION_NAME = "Gachibowli / Madhapur Junction (HYD-ICCC-04)"
JUNCTION_1_SHORT_NAME = "Gachibowli / Madhapur (HYD-ICCC-04)"
JUNCTION_2_ID = "HYD-ICCC-05"
JUNCTION_2_NAME = "Cyber Towers / HITEC (HYD-ICCC-05)"
ARMS: tuple[str, ...] = ("NORTH", "SOUTH", "EAST", "WEST")

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "traffic_iccc.db"
SAMPLE_VIDEOS_DIR = BASE_DIR / "sample_videos"

PCU_WEIGHTS: dict[str, float] = {
    "two_wheeler": 0.5,
    "auto_rickshaw": 1.0,
    "car": 1.0,
    "bus": 3.0,
    "ambulance": 2.0,
}

DEFAULT_PROFILE_ID = "IT_CORRIDOR_PEAK"

DEFAULT_PROFILES: dict[str, dict[str, Any]] = {
    "IT_CORRIDOR_PEAK": {
        "vlm_threshold": 5,
        "default_green": 25,
        "min_green": 10,
        "max_green": 35,
        "max_skips": 3,
        "yellow_sec": 3,
        "all_red_sec": 1,
        "yolo_poll_sec": 5,
        "lookahead_sec": 10,
        "ambulance_post_clear_sec": 5,
        "description": (
            "HITEC City / Gachibowli arterial peak profile: 25s standard green, "
            "5s YOLO polling, T-10s lookahead, and VLM tie-breaking on equal demand."
        ),
    },
    "WEEKEND_MALL_SURGE": {
        "vlm_threshold": 6,
        "default_green": 25,
        "min_green": 10,
        "max_green": 35,
        "max_skips": 3,
        "yellow_sec": 3,
        "all_red_sec": 1,
        "yolo_poll_sec": 5,
        "lookahead_sec": 10,
        "ambulance_post_clear_sec": 5,
        "description": (
            "Balanced commercial & mall surge profile: 25s green cycle with rapid "
            "5s empty-road cut-off and auto-rickshaw / 2-wheeler turnover."
        ),
    },
    "VIP_GREEN_WAVE": {
        "vlm_threshold": 4,
        "default_green": 25,
        "min_green": 10,
        "max_green": 35,
        "max_skips": 4,
        "yellow_sec": 3,
        "all_red_sec": 1,
        "yolo_poll_sec": 5,
        "lookahead_sec": 10,
        "ambulance_post_clear_sec": 5,
        "description": (
            "Corridor arterial green-wave profile with 25s standard cycles and "
            "accelerated emergency / VIP pre-emption + 5s post-crossing hold."
        ),
    },
    "NIGHT_LOW_VOLUME": {
        "vlm_threshold": 8,
        "default_green": 25,
        "min_green": 10,
        "max_green": 35,
        "max_skips": 2,
        "yellow_sec": 3,
        "all_red_sec": 1,
        "yolo_poll_sec": 5,
        "lookahead_sec": 10,
        "ambulance_post_clear_sec": 5,
        "description": (
            "Late-night adaptive profile maximizing 5s YOLO empty-road cut-off "
            "and local MLX VLM tie-breaking to eliminate ghost greens."
        ),
    },
}

RBAC_ROLES: dict[str, dict[str, Any]] = {
    "Super Admin": {
        "role": "Super Admin",
        "title": "ICCC Chief Systems Administrator",
        "can_edit_config": True,
        "can_switch_profile": True,
        "can_force_override": True,
        "can_trigger_scenario": True,
        "can_manage_connector": True,
        "can_view_audit": True,
        "description": "Unrestricted command authority over AI thresholds, profiles, overrides, connectors, and audit records.",
    },
    "Traffic DCP": {
        "role": "Traffic DCP",
        "title": "Deputy Commissioner of Police (Traffic)",
        "can_edit_config": True,
        "can_switch_profile": True,
        "can_force_override": True,
        "can_trigger_scenario": True,
        "can_manage_connector": True,
        "can_view_audit": True,
        "description": "Operational command authority for emergency corridor overrides, connectors, profiles, and timing tuning.",
    },
    "Zone Inspector": {
        "role": "Zone Inspector",
        "title": "Cyberabad Sector Signal Inspector",
        "can_edit_config": False,
        "can_switch_profile": True,
        "can_force_override": False,
        "can_trigger_scenario": True,
        "can_manage_connector": True,
        "can_view_audit": True,
        "description": "Field supervisor permitted to switch pre-approved profiles, manage corridor connectors, and run scenarios.",
    },
    "Auditor": {
        "role": "Auditor",
        "title": "Telangana Transport Compliance Auditor",
        "can_edit_config": False,
        "can_switch_profile": False,
        "can_force_override": False,
        "can_trigger_scenario": False,
        "can_manage_connector": False,
        "can_view_audit": True,
        "description": "Strict read-only oversight role with full access to live telemetry and SQLite audit logs.",
    },
}

OPPOSITE_ARM: dict[str, str] = {
    "NORTH": "SOUTH",
    "SOUTH": "NORTH",
    "EAST": "WEST",
    "WEST": "EAST",
}

SCENARIO_IDS: tuple[str, ...] = (
    "NORMAL_BALANCED",
    "IT_CORRIDOR_PEAK",
    "CONNECTORS_2_CROSSROADS",
    "EMERGENCY_AMBULANCE",
    "DUAL_AMBULANCE",
    "INTERSECTION_BLOCKED",
    "VIP_CORRIDOR",
    "EMPTY_ACTIVE_ROAD",
    "EQUAL_VOLUME_TIE",
    "LOW_VOLUME_VLM_EDGE",
    "SIMULATE_VLM_STALL",
    "SIMULATE_CAMERA_DROP",
)


def get_default_profiles_copy() -> dict[str, dict[str, Any]]:
    """Return a deep copy of built-in multi-config profiles."""
    return deepcopy(DEFAULT_PROFILES)


def get_role_permissions(role: str) -> dict[str, Any] | None:
    """Return RBAC capability dictionary for a role name, or None if unknown."""
    return deepcopy(RBAC_ROLES.get(role))
