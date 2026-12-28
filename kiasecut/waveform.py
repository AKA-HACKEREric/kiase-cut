"""Audio peaks for drawing waveforms on the timeline.

Each media file is decoded once (mono) into the highest and lowest sample of every BIN_S
seconds (an N x 2 array, -1..1) and cached as .npy next to the other caches. Decoding runs on a background thread; `on_ready`
is called (from that thread) when a file's peaks are available. A file with several sound
streams has peaks for each (get's stream: 0 the first). Times are media times:
the stream's start_time (an MP3's encoder delay) is applied, as the mixer does.
"""
import hashlib
import os
import subprocess
import threading

import numpy as np

from .build import find_ffmpeg, media_start, sound_info, sound_input, sound_scale

BIN_S = 0.001                 # 1000 bins per second: one per pixel up to 1000 px/s
RATE = 24000
FORMAT = 2                    # 2: signed max / min per bin (1 was one absolute peak)


class Peaks:
    def __init__(self, cache_dir, on_ready=None):
        self.dir = os.path.join(cache_dir, "peaks")
        os.makedirs(self.dir, exist_ok=True)
        self.on_ready = on_ready
        self.done = {}                    # (path, stream) -> (peaks float32 N x 2: max, min; start seconds)
        self.queue = []
        self.lock = threading.Lock()
        self.thread = None

    def get(self, path, stream=0):
        """(peaks, start_s) if decoded, else None (and decoding is queued)."""
        key = (path, stream)
        with self.lock:
            if key in self.done:
                return self.done[key]
            if key not in self.queue:
                self.queue.append(key)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._work, daemon=True)
                self.thread.start()
        return None

    def _work(self):
        while True:
            with self.lock:
                if not self.queue:
                    return
                key = self.queue.pop(0)
            path = key[0]
            try:
                res = self._decode(*key)
            except Exception:
                res = (np.zeros((0, 2), np.float32), 0.0)
            with self.lock:
                self.done[key] = res
            if self.on_ready:
                self.on_ready(path)

    def _decode(self, path, stream=0):
        st, inf = os.stat(path), sound_info(path, stream)
        name = hashlib.sha1(repr((path, st.st_size, st.st_mtime, BIN_S, RATE, FORMAT)
                                 + ((stream,) if stream else ()) + (("by the file's times",) if inf["unlisted"] else ())
                                 + (("folded",) if inf["channels"] > 2 else ())).encode()).hexdigest()[:16]
        cached = os.path.join(self.dir, name + ".npy")
        start = media_start(path, stream)
        if os.path.exists(cached):
            return np.load(cached, mmap_mode="r"), start
        n = round(RATE * BIN_S)
        proc = subprocess.Popen([find_ffmpeg(), "-v", "error", *sound_input(path, stream, rate=RATE, folded=True), "-ac", "1", "-ar", str(RATE),
                                 "-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        timer = threading.Timer(3600, proc.kill)
        timer.start()
        parts, rest = [], b""                            # (read a piece at a time: the sound of a 3 hour video is half a GB as it comes)
        try:
            while True:
                buf = proc.stdout.read(n * 2 * 4096)
                if not buf:
                    break
                buf = rest + buf
                keep = len(buf) // (2 * n) * (2 * n)
                rest = buf[keep:]
                if keep:
                    pcm = np.frombuffer(buf, np.int16, keep // 2).reshape(-1, n)
                    parts.append(np.stack([pcm.max(axis=1), pcm.min(axis=1)], axis=1))
            proc.wait()
        finally:
            timer.cancel()
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        peaks = (np.concatenate(parts) if parts else np.zeros((0, 2), np.int16)).astype(np.float32) / 32768.0
        if (k := sound_scale(path, stream)) != 1.0:
            peaks = np.clip(peaks * np.float32(k), -1.0, 1.0)
        os.makedirs(self.dir, exist_ok=True)            # (the project's cache may have been cleared)
        np.save(cached, peaks)
        return peaks, start


def columns(peaks, start_s, t0_s, t1_s, n):
    """Media time t0..t1 split into n columns: for N x 2 peaks the (highest, lowest) sample
    of each column, for one-column peaks the peak of each (0 where there is none)."""
    signed = peaks.ndim == 2
    out = np.zeros((max(n, 0), 2) if signed else max(n, 0), np.float32)
    if n > 0 and len(peaks):
        e = (np.linspace(t0_s, t1_s, n + 1) - start_s) / BIN_S
        lo = np.floor(e[:-1]).astype(np.int64)        # columns share edges, so lo is sorted
        ok = (lo >= 0) & (lo < len(peaks))
        if ok.any():
            end = min(max(int(np.ceil(e[-1])), int(lo[ok][-1]) + 1), len(peaks))
            if signed:
                out[ok, 0] = np.maximum.reduceat(peaks[:end, 0], lo[ok])
                out[ok, 1] = np.minimum.reduceat(peaks[:end, 1], lo[ok])
            else:
                out[ok] = np.maximum.reduceat(peaks[:end], lo[ok])
    return (out[:, 0], out[:, 1]) if signed else out
