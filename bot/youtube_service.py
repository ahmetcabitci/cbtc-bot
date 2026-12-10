"""YouTube aramasi ve ses dosyasini oynaticiya hazirlama."""

import json
import select
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

from ytdlp_update import ytdlp_command

PROJECT_DIR = Path(__file__).resolve().parent.parent
YOUTUBE_DIR = PROJECT_DIR / "youtube"
_search_lock = threading.Lock()
_search_process = None
_search_cache = OrderedDict()
_CACHE_SECONDS = 300
_CACHE_LIMIT = 32


class YouTubeError(Exception):
    pass


def search_first(query):
    """YouTube.js ile en fazla 10 sonuc ara, ilk videoyu dondur."""
    global _search_process
    query = query.strip()
    if not query:
        raise YouTubeError("Sarki adi bos olamaz.")
    started = time.monotonic()
    key = " ".join(query.casefold().split())
    with _search_lock:
        cached = _search_cache.get(key)
        if cached and started - cached[0] < _CACHE_SECONDS:
            _search_cache.move_to_end(key)
            print("YouTube arama önbelleği kullanıldı.", flush=True)
            return cached[1]
        if _search_process is None or _search_process.poll() is not None:
            try:
                _search_process = subprocess.Popen(
                    ["node", str(YOUTUBE_DIR / "search-first.mjs"), "--server"],
                    cwd=YOUTUBE_DIR,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                )
            except OSError:
                _search_process = None
        if _search_process is not None:
            try:
                _search_process.stdin.write(json.dumps(query, ensure_ascii=False) + "\n")
                _search_process.stdin.flush()
                ready, _, _ = select.select([_search_process.stdout], [], [], 20)
                if not ready:
                    raise TimeoutError("YouTube arama süreci yanıt vermedi.")
                line = _search_process.stdout.readline().strip()
                if line.startswith("CBTC_RESULT="):
                    result = json.loads(line.removeprefix("CBTC_RESULT="))
                    _search_cache[key] = (time.monotonic(), result)
                    _search_cache.move_to_end(key)
                    while len(_search_cache) > _CACHE_LIMIT:
                        _search_cache.popitem(last=False)
                    print(f"YouTube arama süresi: {time.monotonic() - started:.2f} saniye", flush=True)
                    return result
                if line.startswith("CBTC_ERROR="):
                    raise YouTubeError(json.loads(line.removeprefix("CBTC_ERROR=")))
                raise YouTubeError("YouTube arama süreci geçersiz yanıt verdi.")
            except (OSError, ValueError, TimeoutError, YouTubeError) as exc:
                print(f"Kalıcı arama süreci kullanılamadı: {exc}", flush=True)
                if _search_process.poll() is None:
                    _search_process.kill()
                    _search_process.wait()
                _search_process = None
        result = _search_once(query)
        _search_cache[key] = (time.monotonic(), result)
        _search_cache.move_to_end(key)
        while len(_search_cache) > _CACHE_LIMIT:
            _search_cache.popitem(last=False)
        print(f"YouTube arama süresi: {time.monotonic() - started:.2f} saniye", flush=True)
        return result


def _search_once(query):
    """Kalıcı süreç çalışmazsa tek seferlik arama yap."""
    try:
        result = subprocess.run(
            ["node", str(YOUTUBE_DIR / "search-first.mjs"), query],
            cwd=YOUTUBE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise YouTubeError(f"YouTube aramasi baslatilamadi: {exc}") from exc
    if result.returncode:
        raise YouTubeError((result.stderr or result.stdout).strip()[-500:])
    for line in reversed(result.stdout.splitlines()):
        if line.startswith("CBTC_RESULT="):
            return json.loads(line.removeprefix("CBTC_RESULT="))
    raise YouTubeError("YouTube aramasi sonuc vermedi.")


def download_audio(video_id, target_dir, cancel_event=None):
    """yt-dlp ile ilk videonun sesini gecici dizine indir."""
    if len(video_id) != 11 or not all(c.isalnum() or c in "-_" for c in video_id):
        raise YouTubeError("Gecersiz YouTube video kimligi.")
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            [*ytdlp_command(), "--js-runtimes", "node",
             "--no-playlist", "--max-filesize", "100M",
             "-f", "bestaudio", "-o", str(Path(target_dir) / "%(id)s.%(ext)s"),
             f"https://www.youtube.com/watch?v={video_id}"],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 180
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise YouTubeError("İndirme iptal edildi.")
            if time.monotonic() >= deadline:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise YouTubeError("İndirme zaman aşımına uğradı.")
            time.sleep(0.05)
        if process.returncode:
            output.seek(0)
            raise YouTubeError(output.read().decode("utf-8", errors="replace").strip()[-700:])
    files = [p for p in Path(target_dir).iterdir() if p.is_file() and p.name.startswith(video_id)]
    if not files:
        raise YouTubeError("Ses dosyasi indirilemedi.")
    return files[0]


def start_audio_stream(video_id, error_file):
    """yt-dlp ses verisini dosya beklemeden stdout'a aktarir."""
    if len(video_id) != 11 or not all(c.isalnum() or c in "-_" for c in video_id):
        raise YouTubeError("Gecersiz YouTube video kimligi.")
    return subprocess.Popen(
        [*ytdlp_command(), "--js-runtimes", "node",
         "--no-playlist", "--no-progress", "-f", "bestaudio", "-o", "-",
         f"https://www.youtube.com/watch?v={video_id}"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=error_file,
    )




def temporary_audio_dir():
    return tempfile.TemporaryDirectory(prefix="cbtc-youtube-")
