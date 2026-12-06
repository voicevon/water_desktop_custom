from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QByteArray, QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QCloseEvent, QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.config import AppConfig, ConfigManager  # noqa: E402
from src.main import SingleInstanceGuard, parse_args  # noqa: E402
from src.mqtt_worker import MqttWorker  # noqa: E402
from src.protocol import parse_system_status  # noqa: E402
from src.storage import FileStorage, LogRecord  # noqa: E402
from src.ui.main_window import MainWindow  # noqa: E402
from src.ui.photo_dialog import PhotoPreviewDialog  # noqa: E402


def make_valid_jpeg_bytes() -> bytes:
    img = QImage(160, 120, QImage.Format.Format_RGB32)
    img.fill(QColor("#2563eb"))
    buf = QByteArray()
    qbuf = QBuffer(buf)
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(qbuf, "JPEG")
    qbuf.close()
    return bytes(buf)


class FakeRegistry:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def set_run_value(self, name: str, command: str) -> None:
        self.data[name] = command

    def delete_run_value(self, name: str) -> None:
        self.data.pop(name, None)

    def get_run_value(self, name: str) -> str | None:
        return self.data.get(name)


class TestUiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_main_window_history_monitor_settings_and_close_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_mgr = ConfigManager(base_dir=base)
            cfg = cfg_mgr.save(AppConfig(station_en="dongzhan", station_cn="东站测试"))
            data_dir = cfg_mgr.resolve_data_dir(cfg)
            storage = FileStorage(data_dir)

            now_dt = datetime.now()
            jpeg_bytes = make_valid_jpeg_bytes()
            rel_photo = storage.save_photo(jpeg_bytes, channel=1, now=now_dt)
            storage.append_log(
                LogRecord.now(
                    channel=1,
                    level="INFO",
                    message="通道1（次氯酸钠）收到水泵控制触发抓拍照片",
                    image_path=rel_photo,
                    dt=now_dt,
                )
            )
            storage.append_log(
                LogRecord.now(
                    channel=2,
                    level="WARN",
                    message="通道2（碳源）测试告警日志",
                    dt=now_dt,
                )
            )

            fake_reg = FakeRegistry()
            win = MainWindow(
                config_manager=cfg_mgr,
                start_mqtt=False,
                reg_backend=fake_reg,
            )
            self.assertEqual(win.tabs.count(), 3)
            self.assertEqual(win.tabs.currentIndex(), 0)
            self.assertEqual(win.history_tab.table.rowCount(), 2)

            # 关键词筛选
            win.history_tab.keyword_input.setText("抓拍")
            win.history_tab.refresh_query()
            self.assertEqual(win.history_tab.table.rowCount(), 1)

            # 导出 CSV
            csv_out = base / "ui_export.csv"
            written = storage.export_csv(win.history_tab._current_records, csv_out)
            self.assertEqual(written, 1)
            self.assertTrue(csv_out.is_file())

            # 打开大图预览对话框（非模态 show 校验实例化无报错）
            abs_photo = storage.resolve_photo_path(rel_photo)
            assert abs_photo is not None
            dlg = PhotoPreviewDialog(abs_photo, title="测试预览", parent=win)
            dlg.show()
            dlg.close()

            # 实时看板更新测试
            snap = parse_system_status(
                '{"uptime_seconds":55,"ble_connected":true,"bus_v5":5.03,"bus_v5_ok":true,'
                '"sensors":[{"id":1,"active":true,"stage":3,"remark":"正在取头样","pump_on":true,"on_count":2,"detected":true},'
                '{"id":2,"active":false,"stage":1,"remark":"空闲等待","pump_on":false,"on_count":0,"detected":false},'
                '{"id":3,"active":false,"stage":1,"remark":"空闲等待","pump_on":false,"on_count":0,"detected":false}]}',
                100.0,
            )
            assert snap is not None
            win.monitor_tab.update_snapshot(snap)
            self.assertEqual(win.monitor_tab.relay_badge.text(), "水泵控制: 在线")
            self.assertEqual(win.monitor_tab.ble_badge.text(), "水位传感器: 已连接")
            self.assertIn("正在取头样", win.monitor_tab._cards[1].stage_label.text())

            # 设置页保存配置（含 mock 自启注册表）
            win.settings_tab.station_cn_edit.setText("新站点名")
            win.settings_tab.autostart_chk.setChecked(True)
            new_cfg = win.settings_tab.build_config_from_inputs()
            win._on_config_saved(new_cfg)
            self.assertEqual(cfg_mgr.load().station_cn, "新站点名")
            self.assertIn("WaterDesktopCustom", fake_reg.data)

            # 关闭事件测试（在 offscreen 下托盘若不可用则走 force_quit，否则 hide）
            evt = QCloseEvent()
            win.closeEvent(evt)
            win.force_quit()

    def test_mqtt_worker_message_pipeline_and_single_instance_guard(self) -> None:
        args = parse_args(["--minimized"])
        self.assertTrue(args.minimized)

        called = []
        guard = SingleInstanceGuard(server_name="water_desktop_custom_test_guard")
        self.assertTrue(guard.start_server(lambda: called.append("SHOW")))
        try:
            self.assertTrue(guard.try_notify_existing(timeout_ms=500))
            self._app.processEvents()
            self.assertEqual(called, ["SHOW"])
        finally:
            guard.close()

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            storage = FileStorage(data_dir)
            cfg = AppConfig(station_en="dongzhan", station_cn="东站")
            worker = MqttWorker(cfg, storage)

            class FakeMsg:
                def __init__(self, topic: str, payload: bytes, retain: bool = False) -> None:
                    self.topic = topic
                    self.payload = payload
                    self.retain = retain

            # 首帧基线（不产生日志）
            base_payload = (
                b'{"uptime_seconds":10,"ble_connected":true,"bus_v5":5.0,"bus_v5_ok":true,'
                b'"sensors":[{"id":1,"active":false,"stage":1,"remark":"\xe7\xa9\xba\xe9\x97\xb2\xe7\xad\x89\xe5\xbe\x85","pump_on":false,"on_count":0,"detected":false},'
                b'{"id":2,"active":false,"stage":1,"pump_on":false,"on_count":0,"detected":false},'
                b'{"id":3,"active":false,"stage":1,"pump_on":false,"on_count":0,"detected":false}]}'
            )
            worker._on_message(None, None, FakeMsg("water/dongzhan/system/status", base_payload))
            self.assertEqual(storage.count_logs_on_date(datetime.now().date()), 0)

            # 第二帧：通道 1 有液 + 取头样 + 水泵启动
            active_payload = (
                b'{"uptime_seconds":20,"ble_connected":true,"bus_v5":5.0,"bus_v5_ok":true,'
                b'"sensors":[{"id":1,"active":true,"stage":3,"remark":"\xe6\xad\xa3\xe5\x9c\xa8\xe5\x8f\x96\xe5\xa4\xb4\xe6\xa0\xb7","pump_on":true,"on_count":1,"detected":true},'
                b'{"id":2,"active":false,"stage":1,"pump_on":false,"on_count":0,"detected":false},'
                b'{"id":3,"active":false,"stage":1,"pump_on":false,"on_count":0,"detected":false}]}'
            )
            worker._on_message(None, None, FakeMsg("water/dongzhan/system/status", active_payload))
            self.assertEqual(storage.count_logs_on_date(datetime.now().date()), 3)

            # 手机端抓拍触发应被忽略，不保存图片
            worker._on_message(None, None, FakeMsg("water/photo/take", b'{"site_name":"dongzhan","action":"capture"}'))
            worker._on_message(None, None, FakeMsg("water/photo/status/dongzhan", make_valid_jpeg_bytes(), retain=False))
            self.assertIsNone(storage.get_latest_photo_path())

            # 水泵控制触发抓拍应放行并落盘
            worker._on_message(None, None, FakeMsg("water/photo/take", b'{"site_name":"dongzhan","action":"capture","source":"relay","channel":1}'))
            worker._on_message(None, None, FakeMsg("water/photo/status/dongzhan", make_valid_jpeg_bytes(), retain=False))
            latest = storage.get_latest_photo_path()
            self.assertIsNotNone(latest)
            assert latest is not None
            self.assertIn("_CH1.jpg", latest.name)
            self.assertEqual(storage.count_logs_on_date(datetime.now().date()), 4)


if __name__ == "__main__":
    unittest.main()
