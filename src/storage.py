from __future__ import annotations

import csv
import json
import os
import shutil
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional

from .protocol import channel_display_name

MAX_PHOTO_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class LogRecord:
    date: str       # YYYY-MM-DD
    time: str       # HH:MM:SS
    channel: int    # 0=系统, 1..3=通道
    level: str      # INFO / WARN / ERROR
    message: str
    image_path: str = ""  # 相对 data_dir 的 POSIX 路径

    def to_json_line(self) -> str:
        return json.dumps(
            {
                "date": self.date,
                "time": self.time,
                "channel": self.channel,
                "level": self.level,
                "message": self.message,
                "image_path": self.image_path,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def from_json_line(line: str, fallback_date: str = "") -> Optional[LogRecord]:
        text = line.strip()
        if not text:
            return None
        try:
            obj = json.loads(text)
        except Exception:
            return None
        if not isinstance(obj, dict):
            return None
        try:
            ch = int(obj.get("channel", 0))
        except (TypeError, ValueError):
            ch = 0
        rec_date = str(obj.get("date") or fallback_date).strip()
        rec_time = str(obj.get("time") or "").strip()
        level = str(obj.get("level") or "INFO").strip().upper()
        message = str(obj.get("message") or "")
        image_path = str(obj.get("image_path") or "").strip()
        if not rec_date or not rec_time or not message:
            return None
        return LogRecord(
            date=rec_date,
            time=rec_time,
            channel=ch,
            level=level,
            message=message,
            image_path=image_path,
        )

    @classmethod
    def now(
        cls,
        channel: int,
        level: str,
        message: str,
        image_path: str = "",
        dt: Optional[datetime] = None,
    ) -> LogRecord:
        current = dt or datetime.now()
        return cls(
            date=current.strftime("%Y-%m-%d"),
            time=current.strftime("%H:%M:%S"),
            channel=channel,
            level=level,
            message=message,
            image_path=image_path,
        )


class FileStorage:
    """
    纯文件目录存储（零数据库、无任何自动删除逻辑，历史数据永久保留）：
    - logs/YYYY-MM/log_YYYYMMDD.jsonl
    - photos/YYYY-MM/IMG_YYYYMMDD_HHMMSS_CH{ch}.jpg
    """

    def __init__(self, data_dir: Path) -> None:
        self._lock = threading.Lock()
        self.set_data_dir(data_dir)

    def set_data_dir(self, data_dir: Path) -> None:
        with self._lock:
            self.data_dir = Path(data_dir).resolve()
            self.logs_root = self.data_dir / "logs"
            self.photos_root = self.data_dir / "photos"
            self.logs_root.mkdir(parents=True, exist_ok=True)
            self.photos_root.mkdir(parents=True, exist_ok=True)

    def _log_file_for_date(self, day: date) -> Path:
        month_dir = self.logs_root / day.strftime("%Y-%m")
        return month_dir / f"log_{day.strftime('%Y%m%d')}.jsonl"

    def append_log(self, record: LogRecord) -> LogRecord:
        try:
            day = datetime.strptime(record.date, "%Y-%m-%d").date()
        except ValueError:
            day = datetime.now().date()
            record = LogRecord(
                date=day.strftime("%Y-%m-%d"),
                time=record.time,
                channel=record.channel,
                level=record.level,
                message=record.message,
                image_path=record.image_path,
            )

        with self._lock:
            log_path = self._log_file_for_date(day)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(record.to_json_line() + "\n")
                f.flush()
        return record

    def save_photo(
        self,
        jpeg_bytes: bytes,
        channel: int,
        now: Optional[datetime] = None,
    ) -> str:
        if not jpeg_bytes or len(jpeg_bytes) > MAX_PHOTO_BYTES:
            return ""
        current = now or datetime.now()
        month_name = current.strftime("%Y-%m")
        stamp = current.strftime("%Y%m%d_%H%M%S")
        ch_tag = f"CH{channel}" if channel in (1, 2, 3) else "CH0"

        with self._lock:
            month_dir = self.photos_root / month_name
            month_dir.mkdir(parents=True, exist_ok=True)

            base_name = f"IMG_{stamp}_{ch_tag}"
            target = month_dir / f"{base_name}.jpg"
            suffix_idx = 1
            while target.exists():
                target = month_dir / f"{base_name}_{suffix_idx:02d}.jpg"
                suffix_idx += 1

            tmp_path = target.with_suffix(".jpg.tmp")
            with open(tmp_path, "wb") as f:
                f.write(jpeg_bytes)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target)

            rel = target.relative_to(self.data_dir).as_posix()
            return rel

    def resolve_photo_path(self, rel_path: str) -> Optional[Path]:
        if not rel_path:
            return None
        try:
            candidate = (self.data_dir / rel_path).resolve()
            candidate.relative_to(self.data_dir)
        except Exception:
            return None
        if candidate.is_file():
            return candidate
        return None

    def query_logs(
        self,
        start_date: date,
        end_date: date,
        channel: Optional[int] = None,
        level: Optional[str] = None,
        keyword: str = "",
        only_with_photo: bool = False,
    ) -> List[LogRecord]:
        if end_date < start_date:
            return []

        kw = (keyword or "").strip().lower()
        lvl_filter = (level or "").strip().upper()
        results: List[LogRecord] = []

        with self._lock:
            cur = end_date
            while cur >= start_date:
                log_path = self._log_file_for_date(cur)
                if log_path.is_file():
                    day_str = cur.strftime("%Y-%m-%d")
                    day_records: List[LogRecord] = []
                    try:
                        with open(log_path, "r", encoding="utf-8") as f:
                            for line in f:
                                rec = LogRecord.from_json_line(line, fallback_date=day_str)
                                if rec is None:
                                    continue
                                if channel is not None and rec.channel != channel:
                                    continue
                                if lvl_filter and rec.level != lvl_filter:
                                    continue
                                if only_with_photo and not rec.image_path:
                                    continue
                                if kw:
                                    ch_name = channel_display_name(rec.channel).lower()
                                    haystack = f"{rec.message.lower()} {ch_name} ch{rec.channel}"
                                    if kw not in haystack:
                                        continue
                                day_records.append(rec)
                    except OSError:
                        pass
                    # 同一天内部按行序反转（最新在前）
                    day_records.reverse()
                    results.extend(day_records)
                cur -= timedelta(days=1)

        return results

    def export_csv(self, records: List[LogRecord], output_path: Path) -> int:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["日期", "时间", "通道", "级别", "内容", "关联照片"])
            for rec in records:
                ch_label = (
                    "系统"
                    if rec.channel == 0
                    else f"通道{rec.channel} ({channel_display_name(rec.channel)})"
                )
                writer.writerow([
                    rec.date,
                    rec.time,
                    ch_label,
                    rec.level,
                    rec.message,
                    rec.image_path,
                ])
        return len(records)

    def count_logs_on_date(self, target_date: date) -> int:
        with self._lock:
            log_path = self._log_file_for_date(target_date)
            if not log_path.is_file():
                return 0
            count = 0
            try:
                with open(log_path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            count += 1
            except OSError:
                return 0
            return count

    def get_latest_photo_path(self) -> Optional[Path]:
        with self._lock:
            if not self.photos_root.is_dir():
                return None
            month_dirs = sorted(
                (p for p in self.photos_root.iterdir() if p.is_dir()),
                key=lambda p: p.name,
                reverse=True,
            )
            for month_dir in month_dirs:
                jpgs = sorted(
                    (
                        p
                        for p in month_dir.iterdir()
                        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg")
                    ),
                    key=lambda p: p.name,
                    reverse=True,
                )
                if jpgs:
                    return jpgs[0]
            return None

    def get_disk_free_gb(self) -> float:
        try:
            usage = shutil.disk_usage(self.data_dir)
            return usage.free / (1024 ** 3)
        except OSError:
            return 0.0
