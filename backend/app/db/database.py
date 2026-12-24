"""SQLite persistence layer for traffic profiles, RBAC audit logs, failover events, and phase decisions."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Any

from app.config import DB_PATH, DEFAULT_PROFILE_ID, DEFAULT_PROFILES, JUNCTION_ID

_DB_LOCK = threading.RLock()


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path is not None else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(r["name"]) for r in rows}


def init_db(db_path: Path | None = None) -> None:
    """Initialize SQLite schema, migrate legacy columns safely, and seed defaults."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS profile_configs (
                    profile_id TEXT PRIMARY KEY,
                    vlm_threshold INTEGER NOT NULL,
                    default_green INTEGER NOT NULL DEFAULT 25,
                    min_green INTEGER NOT NULL,
                    max_green INTEGER NOT NULL,
                    max_skips INTEGER NOT NULL,
                    yellow_sec INTEGER NOT NULL DEFAULT 3,
                    all_red_sec INTEGER NOT NULL DEFAULT 1,
                    yolo_poll_sec INTEGER NOT NULL DEFAULT 5,
                    lookahead_sec INTEGER NOT NULL DEFAULT 10,
                    ambulance_post_clear_sec INTEGER NOT NULL DEFAULT 5,
                    description TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS failover_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    from_tier TEXT NOT NULL,
                    to_tier TEXT NOT NULL,
                    reason TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS phase_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    junction_id TEXT NOT NULL DEFAULT 'HYD-ICCC-04',
                    green_arm TEXT NOT NULL,
                    duration_sec INTEGER NOT NULL,
                    red_wait_sec REAL NOT NULL DEFAULT 0.0,
                    vehicle_count INTEGER NOT NULL DEFAULT 0,
                    mode TEXT NOT NULL,
                    trigger_reason TEXT NOT NULL DEFAULT '',
                    endpoint TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL,
                    latency_ms REAL NOT NULL DEFAULT 0.0,
                    fairness_override INTEGER NOT NULL DEFAULT 0,
                    emergency_override INTEGER NOT NULL DEFAULT 0
                );
                """
            )

            # Safe schema migrations for existing SQLite DBs created before this upgrade
            prof_cols = _table_columns(conn, "profile_configs")
            migrated_profile_schema = False
            for col_name, col_def in (
                ("default_green", "INTEGER NOT NULL DEFAULT 25"),
                ("yolo_poll_sec", "INTEGER NOT NULL DEFAULT 5"),
                ("lookahead_sec", "INTEGER NOT NULL DEFAULT 10"),
                ("ambulance_post_clear_sec", "INTEGER NOT NULL DEFAULT 5"),
            ):
                if col_name not in prof_cols:
                    conn.execute(f"ALTER TABLE profile_configs ADD COLUMN {col_name} {col_def}")
                    migrated_profile_schema = True

            if migrated_profile_schema:
                # Reset legacy 55s-60s defaults cleanly to 25s standard policy
                for profile_id, cfg in DEFAULT_PROFILES.items():
                    conn.execute(
                        """
                        UPDATE profile_configs
                        SET default_green = ?, min_green = ?, max_green = ?,
                            yolo_poll_sec = ?, lookahead_sec = ?, ambulance_post_clear_sec = ?,
                            description = ?
                        WHERE profile_id = ?
                        """,
                        (
                            int(cfg["default_green"]),
                            int(cfg["min_green"]),
                            int(cfg["max_green"]),
                            int(cfg["yolo_poll_sec"]),
                            int(cfg["lookahead_sec"]),
                            int(cfg["ambulance_post_clear_sec"]),
                            str(cfg["description"]),
                            profile_id,
                        ),
                    )

            dec_cols = _table_columns(conn, "phase_decisions")
            for col_name, col_def in (
                ("junction_id", "TEXT NOT NULL DEFAULT 'HYD-ICCC-04'"),
                ("red_wait_sec", "REAL NOT NULL DEFAULT 0.0"),
                ("vehicle_count", "INTEGER NOT NULL DEFAULT 0"),
                ("trigger_reason", "TEXT NOT NULL DEFAULT ''"),
                ("endpoint", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in dec_cols:
                    conn.execute(f"ALTER TABLE phase_decisions ADD COLUMN {col_name} {col_def}")

            now = _utc_iso()
            for profile_id, cfg in DEFAULT_PROFILES.items():
                conn.execute(
                    """
                    INSERT OR IGNORE INTO profile_configs (
                        profile_id, vlm_threshold, default_green, min_green, max_green, max_skips,
                        yellow_sec, all_red_sec, yolo_poll_sec, lookahead_sec,
                        ambulance_post_clear_sec, description, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        profile_id,
                        int(cfg["vlm_threshold"]),
                        int(cfg["default_green"]),
                        int(cfg["min_green"]),
                        int(cfg["max_green"]),
                        int(cfg["max_skips"]),
                        int(cfg["yellow_sec"]),
                        int(cfg["all_red_sec"]),
                        int(cfg["yolo_poll_sec"]),
                        int(cfg["lookahead_sec"]),
                        int(cfg["ambulance_post_clear_sec"]),
                        str(cfg["description"]),
                        now,
                    ),
                )

            conn.execute(
                """
                INSERT OR IGNORE INTO app_state (key, value, updated_at)
                VALUES ('active_profile', ?, ?)
                """,
                (DEFAULT_PROFILE_ID, now),
            )
            conn.commit()
        finally:
            conn.close()


def save_profile_config(
    profile_id: str,
    config_dict: dict[str, Any],
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist or update a named configuration profile in SQLite."""
    now = _utc_iso()
    merged = {
        "vlm_threshold": int(config_dict["vlm_threshold"]),
        "default_green": int(config_dict.get("default_green", 25)),
        "min_green": int(config_dict["min_green"]),
        "max_green": int(config_dict["max_green"]),
        "max_skips": int(config_dict["max_skips"]),
        "yellow_sec": int(config_dict.get("yellow_sec", 3)),
        "all_red_sec": int(config_dict.get("all_red_sec", 1)),
        "yolo_poll_sec": int(config_dict.get("yolo_poll_sec", 5)),
        "lookahead_sec": int(config_dict.get("lookahead_sec", 10)),
        "ambulance_post_clear_sec": int(config_dict.get("ambulance_post_clear_sec", 5)),
        "description": str(config_dict.get("description", "")),
    }
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO profile_configs (
                    profile_id, vlm_threshold, default_green, min_green, max_green, max_skips,
                    yellow_sec, all_red_sec, yolo_poll_sec, lookahead_sec,
                    ambulance_post_clear_sec, description, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    vlm_threshold = excluded.vlm_threshold,
                    default_green = excluded.default_green,
                    min_green = excluded.min_green,
                    max_green = excluded.max_green,
                    max_skips = excluded.max_skips,
                    yellow_sec = excluded.yellow_sec,
                    all_red_sec = excluded.all_red_sec,
                    yolo_poll_sec = excluded.yolo_poll_sec,
                    lookahead_sec = excluded.lookahead_sec,
                    ambulance_post_clear_sec = excluded.ambulance_post_clear_sec,
                    description = CASE
                        WHEN excluded.description != '' THEN excluded.description
                        ELSE profile_configs.description
                    END,
                    updated_at = excluded.updated_at
                """,
                (
                    profile_id,
                    merged["vlm_threshold"],
                    merged["default_green"],
                    merged["min_green"],
                    merged["max_green"],
                    merged["max_skips"],
                    merged["yellow_sec"],
                    merged["all_red_sec"],
                    merged["yolo_poll_sec"],
                    merged["lookahead_sec"],
                    merged["ambulance_post_clear_sec"],
                    merged["description"],
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return merged


def load_profile_configs(db_path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all configuration profiles from SQLite keyed by profile_id."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT profile_id, vlm_threshold, default_green, min_green, max_green, max_skips,
                       yellow_sec, all_red_sec, yolo_poll_sec, lookahead_sec,
                       ambulance_post_clear_sec, description
                FROM profile_configs
                ORDER BY profile_id
                """
            ).fetchall()
        finally:
            conn.close()

    if not rows:
        init_db(db_path)
        return load_profile_configs(db_path)

    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        result[row["profile_id"]] = {
            "vlm_threshold": int(row["vlm_threshold"]),
            "default_green": int(row["default_green"]),
            "min_green": int(row["min_green"]),
            "max_green": int(row["max_green"]),
            "max_skips": int(row["max_skips"]),
            "yellow_sec": int(row["yellow_sec"]),
            "all_red_sec": int(row["all_red_sec"]),
            "yolo_poll_sec": int(row["yolo_poll_sec"]),
            "lookahead_sec": int(row["lookahead_sec"]),
            "ambulance_post_clear_sec": int(row["ambulance_post_clear_sec"]),
            "description": str(row["description"]),
        }
    return result


def get_active_profile(db_path: Path | None = None) -> str:
    """Return currently persisted active profile ID."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute(
                "SELECT value FROM app_state WHERE key = 'active_profile'"
            ).fetchone()
            return str(row["value"]) if row else DEFAULT_PROFILE_ID
        finally:
            conn.close()


def set_active_profile(profile_id: str, db_path: Path | None = None) -> None:
    """Persist the active profile ID."""
    now = _utc_iso()
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO app_state (key, value, updated_at)
                VALUES ('active_profile', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (profile_id, now),
            )
            conn.commit()
        finally:
            conn.close()


def log_audit(
    role: str,
    action: str,
    details: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Append an RBAC/operator/system audit entry and return the inserted row."""
    now = _utc_iso()
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO audit_logs (timestamp, role, action, details)
                VALUES (?, ?, ?, ?)
                """,
                (now, role, action, details),
            )
            conn.commit()
            row_id = int(cur.lastrowid)
        finally:
            conn.close()
    return {
        "id": row_id,
        "timestamp": now,
        "role": role,
        "action": action,
        "details": details,
    }


def get_audit_logs(limit: int = 100, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Retrieve most recent RBAC and operational audit logs."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT id, timestamp, role, action, details
                FROM audit_logs
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        finally:
            conn.close()
    return [
        {
            "id": int(row["id"]),
            "timestamp": str(row["timestamp"]),
            "role": str(row["role"]),
            "action": str(row["action"]),
            "details": str(row["details"]),
        }
        for row in rows
    ]


def log_failover_event(
    from_tier: str,
    to_tier: str,
    reason: str,
    db_path: Path | None = None,
) -> None:
    """Record a 3-tier failover or recovery transition."""
    now = _utc_iso()
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO failover_events (timestamp, from_tier, to_tier, reason)
                VALUES (?, ?, ?, ?)
                """,
                (now, from_tier, to_tier, reason),
            )
            conn.commit()
        finally:
            conn.close()


def get_failover_events(limit: int = 50, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Retrieve recent failover events newest-first."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT id, timestamp, from_tier, to_tier, reason
                FROM failover_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        finally:
            conn.close()
    return [dict(row) for row in rows]


def log_phase_decision(
    green_arm: str,
    duration_sec: int,
    mode: str,
    reason: str,
    latency_ms: float = 0.0,
    fairness_override: bool = False,
    emergency_override: bool = False,
    junction_id: str = JUNCTION_ID,
    red_wait_sec: float = 0.0,
    vehicle_count: int = 0,
    trigger_reason: str = "",
    endpoint: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist an AI/fallback signal phase decision for telemetry & compliance review."""
    now = _utc_iso()
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO phase_decisions (
                    timestamp, junction_id, green_arm, duration_sec, red_wait_sec,
                    vehicle_count, mode, trigger_reason, endpoint, reason,
                    latency_ms, fairness_override, emergency_override
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    str(junction_id),
                    green_arm,
                    int(duration_sec),
                    round(float(red_wait_sec), 2),
                    int(vehicle_count),
                    mode,
                    str(trigger_reason),
                    str(endpoint),
                    reason,
                    round(float(latency_ms), 2),
                    1 if fairness_override else 0,
                    1 if emergency_override else 0,
                ),
            )
            conn.commit()
            row_id = int(cur.lastrowid)
        finally:
            conn.close()
    return {
        "id": row_id,
        "timestamp": now,
        "junction_id": str(junction_id),
        "green_arm": green_arm,
        "duration_sec": int(duration_sec),
        "red_wait_sec": round(float(red_wait_sec), 2),
        "vehicle_count": int(vehicle_count),
        "mode": mode,
        "trigger_reason": str(trigger_reason),
        "endpoint": str(endpoint),
        "reason": reason,
        "latency_ms": round(float(latency_ms), 2),
        "fairness_override": bool(fairness_override),
        "emergency_override": bool(emergency_override),
    }


def get_phase_decisions(limit: int = 50, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Retrieve recent phase switch decisions newest-first."""
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT id, timestamp, junction_id, green_arm, duration_sec, red_wait_sec,
                       vehicle_count, mode, trigger_reason, endpoint, reason,
                       latency_ms, fairness_override, emergency_override
                FROM phase_decisions
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        finally:
            conn.close()
    return [
        {
            "id": int(row["id"]),
            "timestamp": str(row["timestamp"]),
            "junction_id": str(row["junction_id"]),
            "green_arm": str(row["green_arm"]),
            "duration_sec": int(row["duration_sec"]),
            "red_wait_sec": float(row["red_wait_sec"]),
            "vehicle_count": int(row["vehicle_count"]),
            "mode": str(row["mode"]),
            "trigger_reason": str(row["trigger_reason"]),
            "endpoint": str(row["endpoint"]),
            "reason": str(row["reason"]),
            "latency_ms": float(row["latency_ms"]),
            "fairness_override": bool(row["fairness_override"]),
            "emergency_override": bool(row["emergency_override"]),
        }
        for row in rows
    ]


async def async_log_audit(role: str, action: str, details: str) -> dict[str, Any]:
    """Async wrapper around log_audit."""
    return await asyncio.to_thread(log_audit, role, action, details)


async def async_log_failover_event(from_tier: str, to_tier: str, reason: str) -> None:
    """Async wrapper around log_failover_event."""
    await asyncio.to_thread(log_failover_event, from_tier, to_tier, reason)


async def async_log_phase_decision(
    green_arm: str,
    duration_sec: int,
    mode: str,
    reason: str,
    latency_ms: float = 0.0,
    fairness_override: bool = False,
    emergency_override: bool = False,
    junction_id: str = JUNCTION_ID,
    red_wait_sec: float = 0.0,
    vehicle_count: int = 0,
    trigger_reason: str = "",
    endpoint: str = "",
) -> dict[str, Any]:
    """Async wrapper around log_phase_decision."""
    return await asyncio.to_thread(
        log_phase_decision,
        green_arm,
        duration_sec,
        mode,
        reason,
        latency_ms,
        fairness_override,
        emergency_override,
        junction_id,
        red_wait_sec,
        vehicle_count,
        trigger_reason,
        endpoint,
    )


async def async_get_phase_decisions(limit: int = 50) -> list[dict[str, Any]]:
    """Async wrapper around get_phase_decisions."""
    return await asyncio.to_thread(get_phase_decisions, limit)
