"""Talk to the engine process (engine.py) from the UI or command line."""
import base64
import json
import os
import subprocess
import sys

from . import mltlib, unread, upright, videoreader
from .i18n import tr


class EngineClient:
    def __init__(self, max_w=1920, max_h=1080):
        mltlib.require()
        env = mltlib.env()
        pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env["PYTHONPATH"] = pkg_root + os.pathsep + env.get("PYTHONPATH", "")
        if getattr(sys, "frozen", False):       # built: a program of its own (packaging/kiasecut.spec)
            cmd = [os.path.join(os.path.dirname(sys.executable), "engine",
                                "kiasecut-engine" + (".exe" if sys.platform == "win32" else ""))]
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"     # (another built program, not this one again)
        else:
            cmd = [sys.executable, "-m", "kiasecut.engine"]
        self.proc = subprocess.Popen(cmd, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     encoding="utf-8", bufsize=1,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        from multiprocessing import shared_memory         # (Android has no shm_open)
        self.shm = shared_memory.SharedMemory(create=True, size=max_w * max_h * 4)
        hello = self._read()
        if not hello.get("ready"):
            raise RuntimeError(f"engine failed to start: {hello}")

    def _read(self):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("engine exited")
            line = line.strip()
            if line.startswith("{"):            # MLT may print plain text on stdout too
                return json.loads(line)

    def call(self, **req):
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        reply = self._read()
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply

    def load(self, xml):
        return self.call(cmd="load", xml=xml)

    def frame(self, pos, w, h, audio=False):
        """(rgba bytes, w, h, pcm bytes or None) for frame pos."""
        r = self.call(cmd="frame", pos=pos, w=w, h=h, audio=audio, shm=self.shm.name)
        pixels = bytes(self.shm.buf[: r["w"] * r["h"] * 4])
        return pixels, r["w"], r["h"], base64.b64decode(r["pcm"]) if "pcm" in r else None

    def media_frame(self, path, us, fps, w, h):                 # (path: upright.named's; MLT gives the picture upright either way)
        """(rgba bytes, w, h) of a media file at source time us: the picture its streams have there (videoreader.in_engine)."""
        us, fps = videoreader.in_engine(path, us, fps)
        path = upright.path_of(path)
        r = self.call(cmd="media", path=path, us=us, fps=fps, w=w, h=h, shm=self.shm.name)
        if "too_big" in r:                                # (a picture bigger than the shared buffer: a bigger one, and again)
            from multiprocessing import shared_memory
            old, self.shm = self.shm, shared_memory.SharedMemory(create=True, size=int(r["too_big"]))
            old.close()
            old.unlink()
            r = self.call(cmd="media", path=path, us=us, fps=fps, w=w, h=h, shm=self.shm.name)
        return bytes(self.shm.buf[: r["w"] * r["h"] * 4]), r["w"], r["h"]

    def export(self, xml, dest, on_progress=None, **opts):
        """Render xml to the file dest. opts: encoder settings and the frame range
        ("in" / "out", inclusive)."""
        self.proc.stdin.write(json.dumps({"cmd": "export", "xml": xml, "out": dest, "opts": opts}) + "\n")
        self.proc.stdin.flush()
        while True:
            r = self._read()
            if r.get("unread"):
                raise unread.Unread(r["unread"])
            if r.get("unfinished"):
                raise RuntimeError(tr("MLT 沒有把檔案寫完：{out}").format(out=dest))
            if "error" in r:
                raise RuntimeError(r["error"])
            if "done" in r:
                if not (os.path.isfile(dest) and os.path.getsize(dest)):          # (whatever the engine says: no file, no 匯出完成)
                    raise RuntimeError(tr("沒有寫出檔案：{out}").format(out=dest))
                return r
            if on_progress:
                on_progress(r["progress"])

    def close(self):
        try:
            self.proc.stdin.write('{"cmd": "quit"}\n')
            self.proc.stdin.flush()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
            try:
                self.proc.wait(timeout=5)                  # (till it has ended, the file it was writing cannot be removed on Windows)
            except subprocess.TimeoutExpired as exc:
                print(f"kiasecut: the engine has not ended: {exc}", file=sys.stderr)
        for pipe in (self.proc.stdin, self.proc.stdout):   # (an engine that was killed: the line never sent is not tried again when
            try:                                           # the pipe is thrown away - that was an error nobody could catch, and
                pipe.close()                               # a crash report for every cancelled export)
            except Exception:
                pass
        self.shm.close()
        self.shm.unlink()
