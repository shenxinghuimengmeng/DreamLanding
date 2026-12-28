"""Home Wi-Fi presence state machine for iOS Shortcut automation (/api/home/wifi)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from storage import DreamStorage, utc_now_iso

META_KEY = "home_wifi_state"
DEFAULT_GRACE_SECONDS = 120

_JOIN_ACTIONS = {"joined", "join", "connected", "connect", "home", "in"}
_LEAVE_ACTIONS = {"left", "leave", "disconnected", "disconnect", "away", "out"}


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        s = str(ts).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _now_dt(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _grace_seconds_from_config(config: Optional[Dict[str, Any]]) -> int:
    if not config:
        return DEFAULT_GRACE_SECONDS
    try:
        val = int(config.get("home_wifi_grace_seconds", DEFAULT_GRACE_SECONDS))
        return max(0, val)
    except (TypeError, ValueError):
        return DEFAULT_GRACE_SECONDS


def normalize_action(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if s in _JOIN_ACTIONS:
        return "joined"
    if s in _LEAVE_ACTIONS:
        return "left"
    raise ValueError("action must be 'joined' or 'left'")


def load_home_wifi_state(storage: DreamStorage) -> Optional[Dict[str, Any]]:
    raw = storage.get_meta(META_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_home_wifi_state(storage: DreamStorage, state: Dict[str, Any]) -> None:
    storage.set_meta(META_KEY, json.dumps(state, ensure_ascii=False))


def _existing_place_context(storage: DreamStorage) -> Tuple[Dict[str, Any], bool]:
    signals = storage.get_all_signals()
    place_sig = signals.get("location.place") or {}
    val = place_sig.get("value") if isinstance(place_sig.get("value"), dict) else {}
    place_name = str(val.get("place_name") or "").strip()
    is_home = bool(val.get("is_home")) or (place_name == "家")
    return val, is_home


def _build_place_value(
    prev_val: Dict[str, Any],
    is_home: bool,
    ssid: str = "",
) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in ("city", "district"):
        if prev_val.get(k):
            out[k] = prev_val[k]
    if is_home:
        out["place_name"] = "家"
        out["is_home"] = True
        out["source"] = "home_wifi"
        if ssid:
            out["wifi_ssid"] = ssid
    else:
        out["place_name"] = "外出中"
        out["is_home"] = False
        out["source"] = "home_wifi"
    return out


def _with_grace_remaining(state: Dict[str, Any], now_dt: datetime) -> Dict[str, Any]:
    out = dict(state)
    if out.get("state") == "grace_leaving":
        left_dt = _parse_iso(out.get("left_at"))
        grace = int(out.get("grace_seconds", DEFAULT_GRACE_SECONDS))
        if left_dt is not None:
            rem = max(0, int((left_dt + timedelta(seconds=grace) - now_dt).total_seconds()))
            out["grace_remaining_seconds"] = rem
    else:
        out.pop("grace_remaining_seconds", None)
    return out


def resolve_home_wifi_state(
    storage: DreamStorage,
    config: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Resolve current home Wi-Fi state, finalizing expired grace_leaving -> away."""
    state = load_home_wifi_state(storage)
    if not state:
        return None
    now_dt = _now_dt(now)
    if state.get("state") == "grace_leaving":
        left_dt = _parse_iso(state.get("left_at"))
        grace = int(state.get("grace_seconds", _grace_seconds_from_config(config)))
        if left_dt is None or now_dt >= left_dt + timedelta(seconds=grace):
            now_iso = now_dt.isoformat(timespec="seconds")
            state["state"] = "away"
            state["confirmed_away_at"] = now_iso
            state["updated_at"] = now_iso
            _save_home_wifi_state(storage, state)

            prev_val, was_home = _existing_place_context(storage)
            if was_home:
                ssid = str(state.get("ssid") or "").strip()
                ssid_hint = f"「{ssid}」" if ssid else ""
                new_val = _build_place_value(prev_val, is_home=False, ssid=ssid)
                wake_events = [{
                    "signal_key": "location.place",
                    "event_type": "left_home",
                    "summary": f"出门了（离开家里 Wi-Fi{ssid_hint}）",
                    "prev": str(prev_val.get("place_name") or "家"),
                    "new": "外出中",
                }]
                storage.update_signal_state(
                    signal_key="location.place",
                    status="ok",
                    value=new_val,
                    observed_at=now_iso,
                    wake_events=wake_events,
                    report_id=f"home_wifi-{uuid.uuid4().hex[:12]}",
                )
    return _with_grace_remaining(state, now_dt)


def is_home_wifi_active(
    storage: DreamStorage,
    config: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Return True if Wi-Fi state currently guarantees user is at home (connected or in grace window)."""
    state = resolve_home_wifi_state(storage, config=config, now=now)
    if not state:
        return False, None
    return state.get("state") in ("connected", "grace_leaving"), state


def record_home_wifi_event(
    storage: DreamStorage,
    action: Any,
    ssid: str = "",
    source: str = "ios_shortcut",
    ts: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Process a joined/left event from iOS Shortcuts automation."""
    norm_action = normalize_action(action)
    now_dt = _now_dt(now) if now is not None else (_parse_iso(ts) or _now_dt())
    now_iso = now_dt.isoformat(timespec="seconds")
    grace_seconds = _grace_seconds_from_config(config)

    # First settle any previously expired grace window
    prev_state = resolve_home_wifi_state(storage, config=config, now=now_dt)
    prev_val, prev_place_is_home = _existing_place_context(storage)
    prev_wifi_status = (prev_state or {}).get("state")
    effective_ssid = str(ssid or "").strip() or str((prev_state or {}).get("ssid") or "").strip()
    clean_source = str(source or "ios_shortcut").strip() or "ios_shortcut"
    wake_events: List[Dict[str, Any]] = []

    if norm_action == "joined":
        was_already_home = (prev_wifi_status in ("connected", "grace_leaving")) or prev_place_is_home
        new_state: Dict[str, Any] = {
            "state": "connected",
            "action": "joined",
            "ssid": effective_ssid,
            "source": clean_source,
            "updated_at": now_iso,
            "left_at": None,
            "grace_seconds": grace_seconds,
        }
        _save_home_wifi_state(storage, new_state)

        new_val = _build_place_value(prev_val, is_home=True, ssid=effective_ssid)
        if not was_already_home:
            old_place = str(prev_val.get("place_name") or "").strip()
            ssid_hint = f"（连上 {effective_ssid}）" if effective_ssid else "（连上家里 Wi-Fi）"
            wake_events.append({
                "signal_key": "location.place",
                "event_type": "arrived_home",
                "summary": f"到家了（从{old_place or '外面'}回到家）{ssid_hint}",
                "prev": old_place or None,
                "new": "家",
            })
            if config and config.get("home_auto_lights") is True:
                try:
                    from extensions_smarthome import auto_lights_on_arrival
                    light_res = auto_lights_on_arrival(config)
                    wake_events[0]["home_lights"] = light_res
                except Exception:
                    pass

        storage.update_signal_state(
            signal_key="location.place",
            status="ok",
            value=new_val,
            observed_at=now_iso,
            wake_events=wake_events,
            report_id=f"home_wifi-{uuid.uuid4().hex[:12]}",
        )
        return {
            "home_wifi": _with_grace_remaining(new_state, now_dt),
            "wake_events": wake_events,
            "schedule_grace_check": False,
        }

    # norm_action == "left"
    if prev_wifi_status == "away":
        new_state = {
            "state": "away",
            "action": "left",
            "ssid": effective_ssid,
            "source": clean_source,
            "updated_at": now_iso,
            "left_at": (prev_state or {}).get("left_at") or now_iso,
            "confirmed_away_at": (prev_state or {}).get("confirmed_away_at") or now_iso,
            "grace_seconds": grace_seconds,
        }
        _save_home_wifi_state(storage, new_state)
        return {
            "home_wifi": _with_grace_remaining(new_state, now_dt),
            "wake_events": [],
            "schedule_grace_check": False,
        }

    if grace_seconds <= 0:
        new_state = {
            "state": "away",
            "action": "left",
            "ssid": effective_ssid,
            "source": clean_source,
            "updated_at": now_iso,
            "left_at": now_iso,
            "confirmed_away_at": now_iso,
            "grace_seconds": 0,
        }
        _save_home_wifi_state(storage, new_state)
        if prev_place_is_home:
            ssid_hint = f"「{effective_ssid}」" if effective_ssid else ""
            new_val = _build_place_value(prev_val, is_home=False, ssid=effective_ssid)
            wake_events.append({
                "signal_key": "location.place",
                "event_type": "left_home",
                "summary": f"出门了（离开家里 Wi-Fi{ssid_hint}）",
                "prev": str(prev_val.get("place_name") or "家"),
                "new": "外出中",
            })
            storage.update_signal_state(
                signal_key="location.place",
                status="ok",
                value=new_val,
                observed_at=now_iso,
                wake_events=wake_events,
                report_id=f"home_wifi-{uuid.uuid4().hex[:12]}",
            )
        return {
            "home_wifi": _with_grace_remaining(new_state, now_dt),
            "wake_events": wake_events,
            "schedule_grace_check": False,
        }

    # Enter grace_leaving window (keep left_at if already in grace_leaving)
    left_at = (
        (prev_state or {}).get("left_at")
        if prev_wifi_status == "grace_leaving" and (prev_state or {}).get("left_at")
        else now_iso
    )
    new_state = {
        "state": "grace_leaving",
        "action": "left",
        "ssid": effective_ssid,
        "source": clean_source,
        "updated_at": now_iso,
        "left_at": left_at,
        "grace_seconds": grace_seconds,
    }
    _save_home_wifi_state(storage, new_state)
    return {
        "home_wifi": _with_grace_remaining(new_state, now_dt),
        "wake_events": [],
        "schedule_grace_check": True,
    }
