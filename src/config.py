from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


DEFAULT_STATION_EN = "home"
DEFAULT_STATION_CN = "工厂之家"
DEFAULT_BROKER_HOST = "voicevon.vicp.io"
DEFAULT_BROKER_PORT = 1883
DEFAULT_USERNAME = "von"
DEFAULT_PASSWORD = "von123456"
DEFAULT_PHOTO_WINDOW_SEC = 45


def get_app_base_dir() -> Path:
    """返回应用根目录：打包态取可执行文件所在目录，源码态取项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass
class AppConfig:
    station_en: str = DEFAULT_STATION_EN
    station_cn: str = DEFAULT_STATION_CN
    broker_host: str = DEFAULT_BROKER_HOST
    broker_port: int = DEFAULT_BROKER_PORT
    username: str = DEFAULT_USERNAME
    password: str = DEFAULT_PASSWORD
    data_dir: str = ""
    autostart: bool = False
    start_minimized: bool = False
    photo_window_sec: int = DEFAULT_PHOTO_WINDOW_SEC

    def normalized(self) -> AppConfig:
        station_en = (self.station_en or "").strip() or DEFAULT_STATION_EN
        station_cn = (self.station_cn or "").strip() or DEFAULT_STATION_CN
        broker_host = (self.broker_host or "").strip() or DEFAULT_BROKER_HOST
        try:
            broker_port = int(self.broker_port)
        except (TypeError, ValueError):
            broker_port = DEFAULT_BROKER_PORT
        if not (1 <= broker_port <= 65535):
            broker_port = DEFAULT_BROKER_PORT

        try:
            photo_window_sec = int(self.photo_window_sec)
        except (TypeError, ValueError):
            photo_window_sec = DEFAULT_PHOTO_WINDOW_SEC
        photo_window_sec = max(5, min(300, photo_window_sec))

        return AppConfig(
            station_en=station_en,
            station_cn=station_cn,
            broker_host=broker_host,
            broker_port=broker_port,
            username=(self.username or "").strip(),
            password=self.password or "",
            data_dir=(self.data_dir or "").strip(),
            autostart=bool(self.autostart),
            start_minimized=bool(self.start_minimized),
            photo_window_sec=photo_window_sec,
        )


class ConfigManager:
    """持久化读写 config.json（原子替换防断电损坏）。"""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = (base_dir or get_app_base_dir()).resolve()
        self.config_file = self.base_dir / "data" / "config.json"

    def load(self) -> AppConfig:
        if not self.config_file.exists():
            return AppConfig().normalized()
        try:
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return AppConfig().normalized()
            return AppConfig(
                station_en=str(raw.get("station_en", DEFAULT_STATION_EN)),
                station_cn=str(raw.get("station_cn", DEFAULT_STATION_CN)),
                broker_host=str(raw.get("broker_host", DEFAULT_BROKER_HOST)),
                broker_port=raw.get("broker_port", DEFAULT_BROKER_PORT),
                username=str(raw.get("username", DEFAULT_USERNAME)),
                password=str(raw.get("password", DEFAULT_PASSWORD)),
                data_dir=str(raw.get("data_dir", "")),
                autostart=bool(raw.get("autostart", False)),
                start_minimized=bool(raw.get("start_minimized", False)),
                photo_window_sec=raw.get("photo_window_sec", DEFAULT_PHOTO_WINDOW_SEC),
            ).normalized()
        except Exception:
            return AppConfig().normalized()

    def save(self, cfg: AppConfig) -> AppConfig:
        norm = cfg.normalized()
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.config_file.with_suffix(".json.tmp")
        payload = json.dumps(asdict(norm), ensure_ascii=False, indent=2)
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self.config_file)
        return norm

    def resolve_data_dir(self, cfg: AppConfig) -> Path:
        raw = (cfg.data_dir or "").strip()
        if raw:
            p = Path(raw)
            if not p.is_absolute():
                p = (self.base_dir / p).resolve()
            else:
                p = p.resolve()
        else:
            p = (self.base_dir / "data").resolve()

        (p / "logs").mkdir(parents=True, exist_ok=True)
        (p / "photos").mkdir(parents=True, exist_ok=True)
        return p
