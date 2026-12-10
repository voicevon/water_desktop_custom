from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, Optional


CHANNEL_NAMES: Dict[int, str] = {
    0: "系统",
    1: "次氯酸钠",
    2: "碳源",
    3: "铁盐",
}

STAGE_REMARKS: Dict[int, str] = {
    1: "空闲等待",
    2: "待稳准备",
    3: "正在取头样",
    4: "第1次延时待命",
    5: "正在取中样",
    6: "第2次延时待命",
    7: "正在取尾样",
    8: "采样完成等待排空",
    9: "正在进行管道排空",
    10: "采样流程结束",
}

def topic_down_cmd(station: str) -> str:
    return f"w/{station}/down/cmd"


def topic_system_status(station: str) -> str:
    return f"w/{station}/up/status"


def topic_photo_status(station: str) -> str:
    return f"w/{station}/up/photo"


def channel_display_name(channel: int) -> str:
    return CHANNEL_NAMES.get(channel, f"通道{channel}")


def default_stage_remark(stage: int) -> str:
    return STAGE_REMARKS.get(stage, "未知状态")


@dataclass(frozen=True)
class ChannelSnapshot:
    id: int
    active: bool = False
    stage: int = 1
    remark: str = "空闲等待"
    pump_on: bool = False
    on_count: int = 0
    detected: bool = False
    expected_dur_sec: int = 0
    pump_work_sec: int = 10
    rest_time_sec: int = 0
    stage_start_sec: int = 0
    dry_elapsed_sec: int = 0


@dataclass(frozen=True)
class SystemSnapshot:
    uptime_seconds: int = 0
    ble_connected: bool = False
    bus_v5: float = 0.0
    bus_v5_ok: bool = False
    received_mono: float = 0.0
    channels: Dict[int, ChannelSnapshot] = field(default_factory=dict)


def _safe_int(val, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def parse_system_status(payload_text: str, received_mono: float) -> Optional[SystemSnapshot]:
    """解析 water/{station}/system/status 全量 JSON 快照。"""
    if not payload_text:
        return None
    try:
        root = json.loads(payload_text)
    except Exception:
        return None

    if not isinstance(root, dict):
        return None

    sensors_raw = root.get("sensors")
    if not isinstance(sensors_raw, list):
        return None

    channels: Dict[int, ChannelSnapshot] = {
        ch_id: ChannelSnapshot(id=ch_id) for ch_id in (1, 2, 3)
    }

    for idx, item in enumerate(sensors_raw):
        if not isinstance(item, dict):
            continue
        ch_id = _safe_int(item.get("id", idx + 1), -1)
        if ch_id not in (1, 2, 3):
            continue
        stage = max(1, min(10, _safe_int(item.get("stage", 1), 1)))
        active = bool(item.get("active", 2 <= stage <= 9))
        remark_raw = item.get("remark")
        remark = str(remark_raw).strip() if remark_raw else default_stage_remark(stage)
        if not remark:
            remark = default_stage_remark(stage)

        channels[ch_id] = ChannelSnapshot(
            id=ch_id,
            active=active,
            stage=stage,
            remark=remark,
            pump_on=bool(item.get("pump_on", False)),
            on_count=max(0, _safe_int(item.get("on_count", 0), 0)),
            detected=bool(item.get("detected", False)),
            expected_dur_sec=max(0, _safe_int(item.get("expected_dur_sec", 0), 0)),
            pump_work_sec=max(0, _safe_int(item.get("pump_work_sec", 10), 10)),
            rest_time_sec=max(0, _safe_int(item.get("rest_time_sec", 0), 0)),
            stage_start_sec=max(0, _safe_int(item.get("stage_start_sec", 0), 0)),
            dry_elapsed_sec=max(0, _safe_int(item.get("dry_elapsed_sec", 0), 0)),
        )

    return SystemSnapshot(
        uptime_seconds=max(0, _safe_int(root.get("uptime_seconds", 0), 0)),
        ble_connected=bool(root.get("ble_connected", False)),
        bus_v5=max(0.0, _safe_float(root.get("bus_v5", 0.0), 0.0)),
        bus_v5_ok=bool(root.get("bus_v5_ok", False)),
        received_mono=received_mono,
        channels=channels,
    )
