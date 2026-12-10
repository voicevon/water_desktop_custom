from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.autostart import build_launch_command, is_autostart_enabled, set_autostart  # noqa: E402
from src.config import AppConfig, ConfigManager  # noqa: E402
from src.protocol import parse_system_status  # noqa: E402
from src.storage import FileStorage, LogRecord  # noqa: E402
from src.tracker import RelayPhotoGate, RelayStatusTracker  # noqa: E402


def make_status_payload(
    *,
    uptime: int = 100,
    ble_connected: bool = True,
    bus_v5: float = 5.05,
    bus_v5_ok: bool = True,
    ch1_stage: int = 1,
    ch1_remark: str = "空闲等待",
    ch1_detected: bool = False,
    ch1_pump: bool = False,
    ch1_on_count: int = 0,
) -> str:
    return json.dumps({
        "uptime_seconds": uptime,
        "ble_connected": ble_connected,
        "bus_v5": bus_v5,
        "bus_v5_ok": bus_v5_ok,
        "sensors": [
            {
                "id": 1,
                "active": 2 <= ch1_stage <= 9,
                "stage": ch1_stage,
                "remark": ch1_remark,
                "pump_on": ch1_pump,
                "on_count": ch1_on_count,
                "detected": ch1_detected,
                "expected_dur_sec": 5400,
                "pump_work_sec": 10,
                "rest_time_sec": 0,
                "stage_start_sec": 10,
                "dry_elapsed_sec": 0,
            },
            {"id": 2, "active": False, "stage": 1, "remark": "空闲等待", "pump_on": False, "on_count": 0, "detected": False},
            {"id": 3, "active": False, "stage": 1, "remark": "空闲等待", "pump_on": False, "on_count": 0, "detected": False},
        ],
    })


class FakeRegistryBackend:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def set_run_value(self, name: str, command: str) -> None:
        self.store[name] = command

    def delete_run_value(self, name: str) -> None:
        self.store.pop(name, None)

    def get_run_value(self, name: str) -> str | None:
        return self.store.get(name)


class TestConfigManager(unittest.TestCase):
    def test_defaults_and_atomic_save_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            mgr = ConfigManager(base_dir=base)
            default_cfg = mgr.load()
            self.assertEqual(default_cfg.station_en, "home")
            self.assertEqual(default_cfg.broker_port, 1883)

            custom_data = base / "custom_data"
            saved = mgr.save(AppConfig(
                station_en="dongzhan",
                station_cn="东站站点",
                broker_host="10.0.0.2",
                broker_port=1884,
                username="u1",
                password="p1",
                data_dir=str(custom_data),
                autostart=True,
                start_minimized=True,
                photo_window_sec=60,
            ))
            self.assertTrue(mgr.config_file.exists())
            reloaded = mgr.load()
            self.assertEqual(reloaded, saved)
            resolved = mgr.resolve_data_dir(reloaded)
            self.assertEqual(resolved, custom_data.resolve())
            self.assertTrue((resolved / "logs").is_dir())
            self.assertTrue((resolved / "photos").is_dir())


class TestProtocolAndTracker(unittest.TestCase):
    def test_parse_invalid_and_valid_json(self) -> None:
        self.assertIsNone(parse_system_status("", 1.0))
        self.assertIsNone(parse_system_status("{bad json", 1.0))
        self.assertIsNone(parse_system_status('{"uptime_seconds": 5}', 1.0))

        snap = parse_system_status(make_status_payload(ch1_stage=3, ch1_remark="正在取头样", ch1_pump=True), 12.5)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap.received_mono, 12.5)
        self.assertTrue(snap.channels[1].pump_on)
        self.assertEqual(snap.channels[1].stage, 3)

    def test_tracker_first_baseline_silent_and_transitions(self) -> None:
        tracker = RelayStatusTracker(heartbeat_timeout_sec=90.0)
        # 首包基线静默，不产生日志
        s1 = parse_system_status(make_status_payload(), 10.0)
        assert s1 is not None
        self.assertEqual(tracker.process_snapshot(s1), [])
        self.assertTrue(tracker.is_relay_online)

        # 重复空闲心跳不产生日志
        s2 = parse_system_status(make_status_payload(uptime=130), 40.0)
        assert s2 is not None
        self.assertEqual(tracker.process_snapshot(s2), [])

        # 检测到有液 + 阶段跳变 + 水泵开启 + BLE/5V 异常
        s3 = parse_system_status(
            make_status_payload(
                uptime=140,
                ble_connected=False,
                bus_v5=4.20,
                bus_v5_ok=False,
                ch1_stage=3,
                ch1_remark="正在取头样",
                ch1_detected=True,
                ch1_pump=True,
                ch1_on_count=1,
            ),
            50.0,
        )
        assert s3 is not None
        events = tracker.process_snapshot(s3)
        messages = [e.message for e in events]
        self.assertTrue(any("水位传感器 BLE 连接断开" in m for m in messages))
        self.assertTrue(any("5V 供电异常" in m for m in messages))
        self.assertTrue(any("检测到有液" in m for m in messages))
        self.assertTrue(any("正在取头样" in m for m in messages))
        self.assertTrue(any("水泵启动（累计第 1 次）" in m for m in messages))

        # 心跳超时与恢复
        self.assertIsNone(tracker.check_heartbeat_timeout(100.0))
        timeout_rec = tracker.check_heartbeat_timeout(145.0)
        self.assertIsNotNone(timeout_rec)
        assert timeout_rec is not None
        self.assertEqual(timeout_rec.level, "WARN")
        self.assertEqual(timeout_rec.message, "水泵控制设备心跳超时离线")
        self.assertFalse(tracker.is_relay_online)
        # 超时后不重复报离线
        self.assertIsNone(tracker.check_heartbeat_timeout(200.0))

        # 恢复上线
        s4 = parse_system_status(make_status_payload(uptime=210, ch1_stage=3, ch1_remark="正在取头样", ch1_detected=True, ch1_pump=True, ch1_on_count=1), 210.0)
        assert s4 is not None
        rec_back = tracker.process_snapshot(s4)
        self.assertTrue(any("水泵控制设备心跳恢复在线" in r.message for r in rec_back))
        self.assertTrue(tracker.is_relay_online)


class TestRelayPhotoGate(unittest.TestCase):
    def test_only_relay_source_passes_and_filters_retained_and_duplicates(self) -> None:
        gate = RelayPhotoGate(station_en="home", window_sec=45.0)

        # 手机端手动触发（无 source="relay"）应被忽略
        self.assertIsNone(gate.on_photo_take('{"target":"camera","action":"capture"}', 10.0))
        self.assertIsNone(gate.on_photo_arrived(b"\xff\xd8\xff\xe0phone", is_retained=False, now_mono=11.0))

        # 非 camera 目标指令（如重启）应被忽略
        self.assertIsNone(gate.on_photo_take('{"target":"relay","action":"restart","source":"relay"}', 12.0))

        # 本站点 relay 通道 2 触发 -> 进入窗口
        ch = gate.on_photo_take('{"target":"camera","action":"capture","source":"relay","channel":2}', 20.0)
        self.assertEqual(ch, 2)

        # Retained 旧图应被忽略且不消耗窗口
        self.assertIsNone(gate.on_photo_arrived(b"\xff\xd8\xff\xe0old", is_retained=True, now_mono=21.0))

        # 窗口期内新图放行返回 channel=2
        img_a = b"\xff\xd8\xff\xe0frameA"
        self.assertEqual(gate.on_photo_arrived(img_a, is_retained=False, now_mono=25.0), 2)

        # 即使再次触发相同图片，SHA-256 去重应拦截
        self.assertEqual(gate.on_photo_take('{"target":"camera","action":"capture","source":"relay","channel":2}', 26.0), 2)
        self.assertIsNone(gate.on_photo_arrived(img_a, is_retained=False, now_mono=27.0))

        # 超时窗口（>45s）应被拒绝
        self.assertEqual(gate.on_photo_take('{"target":"camera","action":"capture","source":"relay","channel":3}', 30.0), 3)
        self.assertIsNone(gate.on_photo_arrived(b"\xff\xd8\xff\xe0frameB", is_retained=False, now_mono=80.0))

        # 多通道并发 FIFO 顺序匹配
        self.assertEqual(gate.on_photo_take('{"target":"camera","action":"capture","source":"relay","channel":1}', 100.0), 1)
        self.assertEqual(gate.on_photo_take('{"target":"camera","action":"capture","source":"relay","channel":3}', 101.0), 3)
        self.assertEqual(gate.on_photo_arrived(b"\xff\xd8\xff\xe0img1", is_retained=False, now_mono=102.0), 1)
        self.assertEqual(gate.on_photo_arrived(b"\xff\xd8\xff\xe0img3", is_retained=False, now_mono=103.0), 3)


class TestFileStorage(unittest.TestCase):
    def test_monthly_dirs_cross_month_query_and_bom_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            storage = FileStorage(data_dir)

            # 保存照片到 2026-11 与 2026-12 月目录
            rel_p1 = storage.save_photo(b"\xff\xd8\xff\xe0jpg1", channel=1, now=datetime(2026, 11, 30, 23, 50, 1))
            rel_p2 = storage.save_photo(b"\xff\xd8\xff\xe0jpg2", channel=2, now=datetime(2026, 12, 4, 8, 15, 23))
            self.assertEqual(rel_p1, "photos/2026-11/IMG_20261130_235001_CH1.jpg")
            self.assertEqual(rel_p2, "photos/2026-12/IMG_20261204_081523_CH2.jpg")
            self.assertIsNotNone(storage.resolve_photo_path(rel_p1))
            # 路径穿越防护
            self.assertIsNone(storage.resolve_photo_path("../config.json"))

            # 写入跨月日志
            storage.append_log(LogRecord("2026-11-30", "23:50:01", 1, "INFO", "通道1（次氯酸钠）水泵启动", rel_p1))
            storage.append_log(LogRecord("2026-12-04", "08:15:20", 2, "INFO", "通道2（碳源）状态跳转：正在取头样"))
            storage.append_log(LogRecord("2026-12-04", "08:15:23", 2, "INFO", "通道2（碳源）收到水泵控制触发抓拍照片", rel_p2))

            self.assertTrue((data_dir / "logs" / "2026-11" / "log_20261130.jsonl").is_file())
            self.assertTrue((data_dir / "logs" / "2026-12" / "log_20261204.jsonl").is_file())

            # 跨月全量查询（倒序）
            all_recs = storage.query_logs(date(2026, 11, 30), date(2026, 12, 4))
            self.assertEqual(len(all_recs), 3)
            self.assertEqual(all_recs[0].date, "2026-12-04")
            self.assertEqual(all_recs[0].time, "08:15:23")
            self.assertEqual(all_recs[-1].date, "2026-11-30")

            # 仅看含图 + 通道筛选 + 关键词
            ch2_photos = storage.query_logs(date(2026, 11, 1), date(2026, 12, 31), channel=2, only_with_photo=True)
            self.assertEqual(len(ch2_photos), 1)
            self.assertEqual(ch2_photos[0].image_path, rel_p2)

            kw_hits = storage.query_logs(date(2026, 11, 1), date(2026, 12, 31), keyword="取头样")
            self.assertEqual(len(kw_hits), 1)

            # 导出 UTF-8-BOM CSV 验证
            csv_path = Path(tmp) / "export.csv"
            count = storage.export_csv(all_recs, csv_path)
            self.assertEqual(count, 3)
            raw_bytes = csv_path.read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0], ["日期", "时间", "通道", "级别", "内容", "关联照片"])
            self.assertEqual(len(rows), 4)


class TestAutostartMocked(unittest.TestCase):
    def test_autostart_with_fake_registry_backend(self) -> None:
        fake = FakeRegistryBackend()
        self.assertFalse(is_autostart_enabled(reg_backend=fake))
        set_autostart(True, minimized=True, reg_backend=fake)
        self.assertTrue(is_autostart_enabled(reg_backend=fake))
        cmd = build_launch_command(minimized=True)
        self.assertIn("--minimized", cmd)
        set_autostart(False, reg_backend=fake)
        self.assertFalse(is_autostart_enabled(reg_backend=fake))


class TestMqttClientId(unittest.TestCase):
    def test_generate_client_id_unique_and_mqtt_311_compliant(self) -> None:
        from src.mqtt_worker import generate_client_id

        ids = {generate_client_id() for _ in range(1000)}
        self.assertEqual(len(ids), 1000)
        for cid in ids:
            self.assertTrue(cid.startswith("wst_dsk_"))
            self.assertEqual(len(cid), 20)
            self.assertLessEqual(len(cid), 23)


if __name__ == "__main__":
    unittest.main()
