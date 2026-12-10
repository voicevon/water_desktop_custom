from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime
from typing import Optional

import paho.mqtt.client as mqtt
from PySide6.QtCore import QObject, QTimer, Signal

from .config import AppConfig
from .protocol import (
    channel_display_name,
    parse_system_status,
    topic_down_cmd,
    topic_photo_status,
    topic_system_status,
)
from .storage import FileStorage, LogRecord
from .tracker import RelayPhotoGate, RelayStatusTracker


DEFAULT_CLIENT_ID_PREFIX = "wst_dsk"


def generate_client_id(prefix: str = DEFAULT_CLIENT_ID_PREFIX) -> str:
    """生成全局唯一的 MQTT Client ID（附带 12 位随机 hex，总长 <= 23，杜绝多客户端冲突）。"""
    clean_prefix = (prefix or DEFAULT_CLIENT_ID_PREFIX).strip()[:10] or DEFAULT_CLIENT_ID_PREFIX
    return f"{clean_prefix}_{uuid.uuid4().hex[:12]}"


class MqttWorker(QObject):
    """
    24/7 后台 MQTT 采集工作器：
    - 运行于 paho-mqtt 独立网络线程 (loop_start) + QTimer 心跳检测
    - 使用 CallbackAPIVersion.VERSION2 与指数退避重连
    - 将状态快照、日志写入与仅 relay 触发的照片保存通过 Qt Signal 通知界面
    """

    connection_changed = Signal(bool, str)
    snapshot_updated = Signal(object)       # SystemSnapshot
    relay_online_changed = Signal(bool)
    log_appended = Signal(object)           # LogRecord
    photo_saved = Signal(str, int)          # 绝对路径, channel

    def __init__(
        self,
        config: AppConfig,
        storage: FileStorage,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config.normalized()
        self._storage = storage
        self._state_lock = threading.Lock()
        self._tracker = RelayStatusTracker(heartbeat_timeout_sec=90.0)
        self._photo_gate = RelayPhotoGate(
            station_en=self._config.station_en,
            window_sec=float(self._config.photo_window_sec),
        )

        self._client: Optional[mqtt.Client] = None
        self._connected: bool = False
        self._has_connected_once: bool = False
        self._stopped: bool = False

        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(5_000)
        self._heartbeat_timer.timeout.connect(self._check_heartbeat)

    def start(self) -> None:
        self._stopped = False
        start_rec = self._storage.append_log(
            LogRecord.now(
                channel=0,
                level="INFO",
                message=f"桌面端后台日志服务启动（站点：{self._config.station_cn} / {self._config.station_en}）",
            )
        )
        self.log_appended.emit(start_rec)
        self._connect_client()
        self._heartbeat_timer.start()

    def stop(self) -> None:
        self._stopped = True
        self._heartbeat_timer.stop()
        self._disconnect_client()
        stop_rec = self._storage.append_log(
            LogRecord.now(channel=0, level="INFO", message="桌面端后台日志服务正常退出")
        )
        self.log_appended.emit(stop_rec)

    def reload_config(self, new_config: AppConfig) -> None:
        norm = new_config.normalized()
        need_reconnect = (
            norm.station_en != self._config.station_en
            or norm.broker_host != self._config.broker_host
            or norm.broker_port != self._config.broker_port
            or norm.username != self._config.username
            or norm.password != self._config.password
        )
        self._config = norm
        with self._state_lock:
            self._photo_gate.window_sec = float(norm.photo_window_sec)
            if need_reconnect:
                self._tracker.reset()
                self._photo_gate.reset(norm.station_en)

        if need_reconnect and not self._stopped:
            self._disconnect_client()
            rec = self._storage.append_log(
                LogRecord.now(
                    channel=0,
                    level="INFO",
                    message=f"配置已更新，重新连接站点 {norm.station_cn} ({norm.station_en})",
                )
            )
            self.log_appended.emit(rec)
            self.relay_online_changed.emit(False)
            self._connect_client()

    def _connect_client(self) -> None:
        cfg = self._config
        client_id = generate_client_id()
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            clean_session=True,
        )
        if cfg.username:
            client.username_pw_set(cfg.username, cfg.password)
        client.reconnect_delay_set(min_delay=2, max_delay=60)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message

        self._client = client
        self.connection_changed.emit(False, f"正在连接 {cfg.broker_host}:{cfg.broker_port}...")
        try:
            client.connect_async(cfg.broker_host, cfg.broker_port, keepalive=20)
            client.loop_start()
        except Exception as exc:
            self.connection_changed.emit(False, f"连接初始化失败：{exc}")

    def _disconnect_client(self) -> None:
        client = self._client
        self._client = None
        self._connected = False
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
            try:
                client.loop_stop()
            except Exception:
                pass

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if client is not self._client or self._stopped:
            return
        if reason_code == 0:
            self._connected = True
            station = self._config.station_en
            client.subscribe(topic_system_status(station), qos=1)
            client.subscribe(topic_down_cmd(station), qos=1)
            client.subscribe(topic_photo_status(station), qos=1)

            self.connection_changed.emit(
                True,
                f"已连接 {self._config.broker_host}:{self._config.broker_port}",
            )
            if self._has_connected_once:
                rec = self._storage.append_log(
                    LogRecord.now(channel=0, level="INFO", message="MQTT 链路重连成功")
                )
                self.log_appended.emit(rec)
            self._has_connected_once = True
        else:
            self._connected = False
            self.connection_changed.emit(False, f"MQTT 连接被拒绝（code={reason_code}）")

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        if client is not self._client:
            return
        was_connected = self._connected
        self._connected = False
        if self._stopped:
            return
        self.connection_changed.emit(False, f"MQTT 已断开，正在退避重连（code={reason_code}）")
        if was_connected:
            rec = self._storage.append_log(
                LogRecord.now(
                    channel=0,
                    level="WARN",
                    message=f"MQTT 连接断开（code={reason_code}），等待自动重连",
                )
            )
            self.log_appended.emit(rec)

    def _on_message(self, client, userdata, msg) -> None:
        if client is not self._client or self._stopped:
            return
        topic = msg.topic or ""
        station = self._config.station_en
        now_mono = time.monotonic()

        if topic == topic_system_status(station):
            try:
                text = msg.payload.decode("utf-8", errors="replace")
            except Exception:
                return
            snapshot = parse_system_status(text, now_mono)
            if snapshot is None:
                return

            with self._state_lock:
                prev_online = self._tracker.is_relay_online
                records = self._tracker.process_snapshot(snapshot)
                cur_online = self._tracker.is_relay_online

            for rec in records:
                self._storage.append_log(rec)
                self.log_appended.emit(rec)

            if cur_online != prev_online:
                self.relay_online_changed.emit(cur_online)
            self.snapshot_updated.emit(snapshot)
            return

        if topic == topic_down_cmd(station):
            try:
                text = msg.payload.decode("utf-8", errors="replace")
            except Exception:
                return
            with self._state_lock:
                self._photo_gate.on_photo_take(text, now_mono)
            return

        if topic == topic_photo_status(station):
            payload_bytes = bytes(msg.payload or b"")
            is_retained = bool(getattr(msg, "retain", False))
            with self._state_lock:
                ch = self._photo_gate.on_photo_arrived(payload_bytes, is_retained, now_mono)

            if ch is None:
                return

            now_dt = datetime.now()
            rel_path = self._storage.save_photo(payload_bytes, ch, now=now_dt)
            if not rel_path:
                return

            ch_label = f"通道{ch}（{channel_display_name(ch)}）" if ch in (1, 2, 3) else "水泵控制"
            rec = self._storage.append_log(
                LogRecord.now(
                    channel=ch,
                    level="INFO",
                    message=f"{ch_label}收到水泵控制触发抓拍照片",
                    image_path=rel_path,
                    dt=now_dt,
                )
            )
            self.log_appended.emit(rec)
            abs_path = self._storage.resolve_photo_path(rel_path)
            if abs_path is not None:
                self.photo_saved.emit(str(abs_path), ch)

    def _check_heartbeat(self) -> None:
        if self._stopped or not self._connected:
            return
        now_mono = time.monotonic()
        with self._state_lock:
            timeout_rec = self._tracker.check_heartbeat_timeout(now_mono)
        if timeout_rec is not None:
            self._storage.append_log(timeout_rec)
            self.log_appended.emit(timeout_rec)
            self.relay_online_changed.emit(False)
