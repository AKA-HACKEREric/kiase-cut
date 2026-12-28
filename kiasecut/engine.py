"""Render engine process.

The UI never loads MLT itself: an engine crash cannot take the editor down, and MLT's Qt
(from Kdenlive/Shotcut) never meets PySide6's Qt in one process.

Protocol: one JSON object per line on stdin; one JSON reply per line on stdout.
Pixels go through shared memory, audio as base64 PCM (s16, stereo, 48 kHz).
  {"cmd": "load", "xml": path}                          -> {length, fps, width, height}
  {"cmd": "frame", "pos": n, "w": w, "h": h,
   "audio": bool, "shm": name}                          -> {pos, w, h, [pcm]}
  {"cmd": "media", "path": p, "us": t, "fps": f,
   "w": w, "h": h, "shm": name}                         -> {w, h}   one picture of a file ({w, h, too_big: bytes} when it does not fit shm)
  {"cmd": "export", "xml": path, "out": path,
   "opts": {in, out, crf, preset, ...}}                 -> {progress} lines, then {done} ({error, unread: [paths]} when files cannot be read,
                                                           {error, unfinished} when the file was not written to its end)
  {"cmd": "quit"}
"""
import base64
import ctypes as C
import json
import sys
import time
import xml.etree.ElementTree as ET
from fractions import Fraction

from . import mltlib
mltlib.preload_openssl()        # Windows: before shared_memory pulls in hashlib (see there)

from multiprocessing import shared_memory  # noqa: E402

from .mltlib import AUDIO_S16, IMAGE_RGBA, LISTENER, P, Mlt  # noqa: E402

RATE, CHANNELS = 48000, 2
READERS = {"qimage": ("qimage", "pixbuf"), "avformat": ("avformat", "avformat-novalidate")}     # who may read what was meant for whom (unread)
ENCODER_KEYS = ("rc", "cq", "vb", "tune")      # more encoder settings passed through (NVENC's)


def attach(name):
    """The UI's shared memory, not tracked here: a tracked one is unlinked when the engine
    quits, before the UI that made it unlinks it (FileNotFoundError there)."""
    try:
        return shared_memory.SharedMemory(name=name, track=False)        # (Python 3.13+)
    except TypeError:
        from multiprocessing import resource_tracker
        mem = shared_memory.SharedMemory(name=name)
        resource_tracker.unregister(mem._name, "shared_memory")
        return mem


class Unread(RuntimeError):
    def __init__(self, paths):
        super().__init__("MLT cannot read " + ", ".join(paths))
        self.paths = paths


class Unfinished(RuntimeError):
    def __init__(self, out):
        super().__init__(f"MLT gave up writing {out}")


class Engine:
    def __init__(self):
        self.m = Mlt()
        self.profile = None
        self.producer = None
        self.shm = {}
        self.media = {}            # (path, fps) -> (profile, producer) for single media frames

    def load(self, xml):
        m = self.m
        if self.producer:
            m.producer_close(self.producer)
        self.profile = m.profile_init(None)
        self.profile.contents.is_explicit = 0       # let the document set the profile
        self.producer = m.factory_producer(self.profile, b"xml", xml.encode())
        if not self.producer:
            raise RuntimeError(f"MLT could not load {xml}")
        pr = self.profile.contents
        return {"length": m.producer_get_length(self.producer),
                "fps": pr.frame_rate_num / pr.frame_rate_den, "width": pr.width, "height": pr.height}

    def unread(self, xml):
        """The files of the loaded project that MLT did not read as they were meant to be. It says nothing of them: one that nobody reads is
        white from end to end, and a picture that ends up with avformat is white now and then (only its first frame can be decoded, and
        the threads of an export do not always ask for that one first)."""
        meant = {}
        for _, el in ET.iterparse(xml):
            if el.tag == "producer":
                said = {p.get("name"): p.text or "" for p in el.findall("property")}
                if said.get("mlt_service") in READERS:
                    meant[el.get("id")] = said
        out = []
        for producer in self.m.files(self.producer):
            said = meant.get(self.m.get(producer, "id"))
            if said and self.m.get(producer, "mlt_service") not in READERS[said["mlt_service"]] and said["resource"] not in out:
                out.append(said["resource"])
        return out

    def paint_backgrounds(self):
        """The plain colours under the tracks of the loaded project, drawn before the threads of an export ask for them. MLT's producer of
        colours keeps one picture for everybody and lets go of its lock before that is filled (7.22, and still so in 2026): the picture is
        made anew whenever it is asked for in another format, and a thread that came at that moment got it empty, which is green, or half
        filled. In one format, of the size every frame has, it is made once, here."""
        m, pr = self.m, self.profile.contents
        for producer in m.files(self.producer):
            if m.get(producer, "mlt_service") not in ("color", "colour"):
                continue
            m.set(producer, mlt_image_format="rgba")
            fr, buf = P(), C.POINTER(C.c_uint8)()
            m.service_get_frame(producer, C.byref(fr), 0)
            fmt, w, h = C.c_int(IMAGE_RGBA), C.c_int(pr.width), C.c_int(pr.height)
            m.frame_get_image(fr, C.byref(buf), C.byref(fmt), C.byref(w), C.byref(h), 0)
            m.frame_close(fr)

    def frame(self, pos, w, h, audio, shm):
        m = self.m
        m.producer_seek(self.producer, pos)
        fr = P()
        m.service_get_frame(self.producer, C.byref(fr), 0)
        buf = C.POINTER(C.c_uint8)()
        fmt, cw, ch = C.c_int(IMAGE_RGBA), C.c_int(w), C.c_int(h)
        m.frame_get_image(fr, C.byref(buf), C.byref(fmt), C.byref(cw), C.byref(ch), 0)
        size = cw.value * ch.value * 4
        if shm not in self.shm:
            self.shm[shm] = attach(shm)
        mem = self.shm[shm]
        C.memmove((C.c_char * size).from_buffer(mem.buf), buf, size)
        reply = {"pos": pos, "w": cw.value, "h": ch.value}
        if audio:
            pr = self.profile.contents
            n = C.c_int(m.audio_samples(pr.frame_rate_num / pr.frame_rate_den, RATE, pos))
            abuf, afmt = P(), C.c_int(AUDIO_S16)
            freq, chans = C.c_int(RATE), C.c_int(CHANNELS)
            m.frame_get_audio(fr, C.byref(abuf), C.byref(afmt), C.byref(freq), C.byref(chans), C.byref(n))
            reply["pcm"] = base64.b64encode(C.string_at(abuf, n.value * chans.value * 2)).decode()
        m.frame_close(fr)
        return reply

    def media_frame(self, path, us, fps, w, h, shm):
        """One picture of a media file at source time us, for the live preview renderer. It
        comes at the file's own size (MLT's scaler shifts the colours of scaled pictures); the
        caller's shared buffer must hold it."""
        m = self.m
        key = (path, fps)
        if key not in self.media:
            prof = m.profile_init(None)
            rate = Fraction(fps).limit_denominator(10_000)            # (30000 / 1001 to the value)
            pr = prof.contents
            pr.frame_rate_num, pr.frame_rate_den = rate.numerator, rate.denominator
            pr.width, pr.height, pr.is_explicit = w, h, 1
            prod = m.factory_producer(prof, b"avformat", path.encode())
            if not prod:
                raise RuntimeError(f"cannot open {path}")
            self.media[key] = (prof, prod)
        prof, prod = self.media[key]
        m.producer_seek(prod, round(us * fps / 1_000_000))
        fr = P()
        m.service_get_frame(prod, C.byref(fr), 0)
        buf = C.POINTER(C.c_uint8)()
        fmt, cw, ch = C.c_int(IMAGE_RGBA), C.c_int(w), C.c_int(h)
        m.frame_get_image(fr, C.byref(buf), C.byref(fmt), C.byref(cw), C.byref(ch), 0)
        size = cw.value * ch.value * 4
        if shm not in self.shm:
            self.shm[shm] = attach(shm)
        if size > self.shm[shm].size:                   # (the caller makes a bigger buffer and asks again: a 4096 x 2160 file does not fit 3840 x 2160)
            m.frame_close(fr)
            return {"w": cw.value, "h": ch.value, "too_big": size}
        C.memmove((C.c_char * size).from_buffer(self.shm[shm].buf), buf, size)
        m.frame_close(fr)
        return {"w": cw.value, "h": ch.value}

    def start(self, cons):
        """Start the export of consumer cons. -> ({"stopped", "failed"}: what it says of itself from then on, what has to be kept meanwhile).

        MLT (7.22, 7.42) starts the thread that writes the file first and marks the consumer as running afterwards. A thread that got to
        its loop before that took itself for stopped: an empty file. One that had ended before that was marked as running for ever: the
        export stayed at 0 %. So it is marked here, just before that thread is made (MLT puts the thread's handle into its property
        "thread" then), and the end is what the thread itself says, not the mark."""
        m, said = self.m, {"stopped": False, "failed": False}

        def changed(_owner, _data, what):
            if C.cast(what.p, C.c_char_p).value == b"thread":
                m.set(cons, running=1)
        listeners = {b"property-changed": LISTENER(changed), b"consumer-stopped": LISTENER(lambda *_: said.update(stopped=True)),
                     b"consumer-fatal-error": LISTENER(lambda *_: said.update(failed=True))}
        events = {name: m.events_listen(cons, None, name, f) for name, f in listeners.items()}
        failed = m.consumer_start(cons)
        m.event_block(events[b"property-changed"])     # (it is told of every value that changes)
        if failed:
            said.update(stopped=True, failed=True)
        return said, listeners

    def export(self, xml, out, opts, emit):
        m = self.m
        info = self.load(xml)
        unread = self.unread(xml)
        if unread:
            raise Unread(unread)
        self.paint_backgrounds()
        cons = m.factory_consumer(self.profile, b"avformat", out.encode())
        m.set(cons, vcodec=opts.get("vcodec", "libx264"), crf=opts.get("crf", 18),
              preset=opts.get("preset", "medium"), acodec=opts.get("acodec", "aac"),
              ab=opts.get("ab", "320k"), ar=RATE, channels=CHANNELS,
              real_time=-max(1, opts.get("threads", 4)), terminate_on_pause=1)
        m.set(cons, **{k: opts[k] for k in ENCODER_KEYS if k in opts})
        first = max(0, int(opts.get("in", 0)))
        last = min(info["length"] - 1, int(opts.get("out", info["length"] - 1)))
        if last < first:
            raise ValueError("empty export range")
        m.set(self.producer, **{"in": first, "out": last})
        m.producer_seek(self.producer, 0)              # positions count from the in point
        m.consumer_connect(cons, self.producer)
        said, listeners = self.start(cons)
        t0 = time.time()
        span = last - first + 1
        while not (said["stopped"] or m.consumer_is_stopped(cons)):
            time.sleep(0.25)
            emit({"progress": min(1.0, m.producer_position(self.producer) / span),
                  "elapsed": time.time() - t0})
        m.consumer_stop(cons)                          # (the frames read ahead hold on to it: closed only, its threads went on drawing while
        m.consumer_close(cons)                         #  the program ended, which crashed with a big picture)
        del listeners                                  # (kept till here: MLT calls them)
        if said["failed"]:
            raise Unfinished(out)
        return {"done": out, "elapsed": time.time() - t0}


def main():
    eng = Engine()
    out = sys.stdout

    def emit(obj):
        out.write(json.dumps(obj) + "\n")
        out.flush()

    emit({"ready": True})
    for line in sys.stdin:
        req = json.loads(line)
        cmd = req.get("cmd")
        try:
            if cmd == "load":
                emit(eng.load(req["xml"]))
            elif cmd == "frame":
                emit(eng.frame(req["pos"], req["w"], req["h"], req.get("audio", False), req["shm"]))
            elif cmd == "media":
                emit(eng.media_frame(req["path"], req["us"], req["fps"], req["w"], req["h"], req["shm"]))
            elif cmd == "export":
                emit(eng.export(req["xml"], req["out"], req.get("opts", {}), emit))
            elif cmd == "quit":
                break
        except Unread as exc:
            emit({"error": str(exc), "unread": exc.paths})
        except Unfinished as exc:
            emit({"error": str(exc), "unfinished": True})
        except Exception as exc:            # report and keep serving
            emit({"error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    main()
