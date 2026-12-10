"""Kisa omurlu, sinirli YouTube ses onbellegi."""

import queue
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

from youtube_service import download_audio


class AudioCache:
    def __init__(self, max_files=3, max_bytes=200 * 1024 * 1024):
        self.directory = tempfile.TemporaryDirectory(prefix="cbtc-audio-cache-")
        self.max_files = max_files
        self.max_bytes = max_bytes
        self.files = OrderedDict()
        self.pinned = set()
        self.pending = set()
        self.lock = threading.Lock()
        self.jobs = queue.Queue()
        threading.Thread(target=self._work, daemon=True, name="cbtc-audio-prefetch").start()

    def prefetch(self, video_id, cancel_event):
        if cancel_event.is_set():
            return
        with self.lock:
            if video_id in self.files or video_id in self.pending:
                return
            self.pending.add(video_id)
        self.jobs.put((video_id, cancel_event))

    def acquire(self, video_id):
        with self.lock:
            path = self.files.get(video_id)
            if path is None or not path.is_file():
                return None
            self.files.move_to_end(video_id)
            self.pinned.add(video_id)
            return path

    def release(self, video_id):
        with self.lock:
            self.pinned.discard(video_id)
            self._evict()

    def _evict(self):
        while self.files and (
            len(self.files) > self.max_files
            or sum(path.stat().st_size for path in self.files.values()) > self.max_bytes
        ):
            candidate = next((key for key in self.files if key not in self.pinned), None)
            if candidate is None:
                break
            self.files.pop(candidate).unlink(missing_ok=True)

    def _work(self):
        while True:
            video_id, cancel_event = self.jobs.get()
            try:
                if cancel_event.is_set():
                    continue
                path = Path(download_audio(video_id, self.directory.name, cancel_event))
                if cancel_event.is_set() or path.stat().st_size > self.max_bytes:
                    path.unlink(missing_ok=True)
                    continue
                with self.lock:
                    self.files[video_id] = path
                    self.files.move_to_end(video_id)
                    self._evict()
                print(f"Siradaki ses hazir: {video_id}", flush=True)
            except Exception as exc:
                print(f"Ses on hazirligi atlandi: {video_id}: {exc}", flush=True)
                for path in Path(self.directory.name).glob(f"{video_id}*"):
                    path.unlink(missing_ok=True)
            finally:
                with self.lock:
                    self.pending.discard(video_id)
                self.jobs.task_done()
