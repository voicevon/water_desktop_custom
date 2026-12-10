from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Deque, List, Optional

from .protocol import SystemSnapshot, channel_display_name
from .storage import LogRecord, MAX_PHOTO_BYTES


class RelayStatusTracker:
    """
    监听水泵控制 system/status 快照，仅在状态跳变、有液边沿、水泵启停或硬件异常变化时生成业务日志。
    连接后第一帧仅作为基线，避免启动软件时产生伪跳变日志；心跳周期重复数据不会刷屏记录。
    """

    def __init__(self, heartbeat_timeout_sec: float = 90.0) -> None:
        self.heartbeat_timeout_sec = heartbeat_timeout_sec
        self._last_snapshot: Optional[SystemSnapshot] = None
        self._last_rx_mono: Optional[float] = None
        self._relay_online: Optional[bool] = None

    def reset(self) -> None:
        self._last_snapshot = None
        self._last_rx_mono = None
        self._relay_online = None

    @property
    def is_relay_online(self) -> bool:
        return bool(self._relay_online)

    def process_snapshot(
        self,
        snapshot: SystemSnapshot,
        now_dt: Optional[datetime] = None,
    ) -> List[LogRecord]:
        events: List[LogRecord] = []
        current_dt = now_dt or datetime.now()
        self._last_rx_mono = snapshot.received_mono

        # 若此前判定离线，收到新包则恢复在线
        if self._relay_online is False:
            events.append(
                LogRecord.now(
                    channel=0,
                    level="INFO",
                    message="水泵控制设备心跳恢复在线",
                    dt=current_dt,
                )
            )
        self._relay_online = True

        prev = self._last_snapshot
        if prev is None:
            # 首包基线静默初始化
            self._last_snapshot = snapshot
            return events

        # 设备层面：BLE 传感器连接状态变化
        if prev.ble_connected != snapshot.ble_connected:
            if snapshot.ble_connected:
                events.append(
                    LogRecord.now(
                        channel=0,
                        level="INFO",
                        message="水位传感器 BLE 连接恢复",
                        dt=current_dt,
                    )
                )
            else:
                events.append(
                    LogRecord.now(
                        channel=0,
                        level="WARN",
                        message="水位传感器 BLE 连接断开",
                        dt=current_dt,
                    )
                )

        # 设备层面：5V 母线电压状态变化
        if prev.bus_v5_ok != snapshot.bus_v5_ok:
            if snapshot.bus_v5_ok:
                events.append(
                    LogRecord.now(
                        channel=0,
                        level="INFO",
                        message=f"5V 供电恢复正常（{snapshot.bus_v5:.2f}V）",
                        dt=current_dt,
                    )
                )
            else:
                events.append(
                    LogRecord.now(
                        channel=0,
                        level="WARN",
                        message=f"5V 供电异常（{snapshot.bus_v5:.2f}V）",
                        dt=current_dt,
                    )
                )

        # 3 路独立采样通道状态对比
        for ch_id in (1, 2, 3):
            cur_ch = snapshot.channels.get(ch_id)
            prev_ch = prev.channels.get(ch_id)
            if cur_ch is None or prev_ch is None:
                continue

            ch_name = channel_display_name(ch_id)

            if prev_ch.detected != cur_ch.detected:
                msg = (
                    f"通道{ch_id}（{ch_name}）检测到有液"
                    if cur_ch.detected
                    else f"通道{ch_id}（{ch_name}）液位恢复无水"
                )
                events.append(
                    LogRecord.now(
                        channel=ch_id,
                        level="INFO",
                        message=msg,
                        dt=current_dt,
                    )
                )

            if prev_ch.stage != cur_ch.stage:
                events.append(
                    LogRecord.now(
                        channel=ch_id,
                        level="INFO",
                        message=f"通道{ch_id}（{ch_name}）状态跳转：{cur_ch.remark}（阶段 {cur_ch.stage}/10）",
                        dt=current_dt,
                    )
                )

            if prev_ch.pump_on != cur_ch.pump_on:
                msg = (
                    f"通道{ch_id}（{ch_name}）水泵启动（累计第 {cur_ch.on_count} 次）"
                    if cur_ch.pump_on
                    else f"通道{ch_id}（{ch_name}）水泵停止"
                )
                events.append(
                    LogRecord.now(
                        channel=ch_id,
                        level="INFO",
                        message=msg,
                        dt=current_dt,
                    )
                )

        self._last_snapshot = snapshot
        return events

    def check_heartbeat_timeout(
        self,
        now_mono: float,
        now_dt: Optional[datetime] = None,
    ) -> Optional[LogRecord]:
        if self._last_rx_mono is None or self._relay_online is not True:
            return None
        if (now_mono - self._last_rx_mono) >= self.heartbeat_timeout_sec:
            self._relay_online = False
            return LogRecord.now(
                channel=0,
                level="WARN",
                message="水泵控制设备心跳超时离线",
                dt=now_dt,
            )
        return None


@dataclass(frozen=True)
class PendingCapture:
    channel: int
    expires_at: float


class RelayPhotoGate:
    """
    仅放行由 water_relay 发出的拍照请求所回传的照片：
    - 监听 water/photo/take：仅 site_name 匹配、action == "capture" 且 source == "relay" 时入队；
    - 忽略任何手机端/外部触发（无 source == "relay"）；
    - 忽略 MQTT Retained 历史缓存照片；
    - 按 SHA-256 去重防止同一张图片重复写入。
    """

    def __init__(self, station_en: str, window_sec: float = 45.0) -> None:
        self.station_en = station_en
        self.window_sec = float(window_sec)
        self._pending: Deque[PendingCapture] = deque()
        self._last_sha256: str = ""

    def reset(self, station_en: Optional[str] = None) -> None:
        if station_en is not None:
            self.station_en = station_en
        self._pending.clear()

    def _prune_expired(self, now_mono: float) -> None:
        while self._pending and self._pending[0].expires_at < now_mono:
            self._pending.popleft()

    def on_photo_take(self, payload_text: str, now_mono: float) -> Optional[int]:
        if not payload_text:
            return None
        try:
            obj = json.loads(payload_text)
        except Exception:
            return None
        if not isinstance(obj, dict):
            return None

        if obj.get("target") not in ("camera", "all"):
            return None
        if obj.get("site_name") is not None and obj.get("site_name") != self.station_en:
            return None
        if obj.get("action") != "capture":
            return None
        if obj.get("source") != "relay":
            return None

        try:
            ch = int(obj.get("channel", 0))
        except (TypeError, ValueError):
            ch = 0
        if ch not in (1, 2, 3):
            ch = 0

        self._prune_expired(now_mono)
        self._pending.append(PendingCapture(channel=ch, expires_at=now_mono + self.window_sec))
        return ch

    def on_photo_arrived(
        self,
        payload_bytes: bytes,
        is_retained: bool,
        now_mono: float,
    ) -> Optional[int]:
        if is_retained:
            return None
        if not payload_bytes or len(payload_bytes) > MAX_PHOTO_BYTES:
            return None

        self._prune_expired(now_mono)
        if not self._pending:
            return None

        digest = hashlib.sha256(payload_bytes).hexdigest()
        if digest == self._last_sha256:
            return None

        item = self._pending.popleft()
        self._last_sha256 = digest
        return item.channel
