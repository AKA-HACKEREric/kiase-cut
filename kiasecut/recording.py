"""錄音 on sound tracks: what does not need a microphone - the WAV file being written, the peaks drawn while it is, and where
the finished recording goes on the timeline.

A sound track is readied with its header's R button (Timeline.armed: the view's, not the project's - nothing to undo);
錄音 (Shift+R) then records every readied track's input from the playhead while the timeline plays (ui/recorder.py). The
file goes in the library folder 錄音 (Media/錄音 of a saved project; of an unsaved one the cache, copied into Media on its
first save as any outside file is). The clip goes on its track where it was recorded, or, when that place is taken, on a
new sound track right under it: what was there is never cut.
"""
import os
import time
import wave

import numpy as np

from . import edit, project

FOLDER = "錄音"
PEAKS_PER_S = 100                   # the live waveform: one peak a 10 ms
SHORTEST_US = 100_000               # a recording shorter than this (a press of the key and its release) is thrown away
US = 1_000_000


def file_name(track_name, when=None):
    """A recording's file name: the track's name and the time it began (the user knows which take that was)."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(when))
    safe = "".join(ch for ch in (track_name or "audio") if ch.isalnum() or ch in " -_").strip() or "audio"
    return f"{safe} {stamp}.wav"


def unique_path(folder, name):
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem} ({n}){ext}")
        n += 1
    return path.replace("\\", "/")


def peaks(pcm, channels, rate, carry=b""):
    """Peaks (0..1) of 16-bit PCM, one a 1/PEAKS_PER_S s; returns (peaks, what was left over for the next call)."""
    data = carry + pcm
    per = max(1, rate // PEAKS_PER_S) * channels * 2
    whole = len(data) // per * per
    if not whole:
        return [], data
    a = np.abs(np.frombuffer(data[:whole], np.int16).astype(np.int32)).reshape(-1, per // 2)
    return (a.max(axis=1) / 32768.0).tolist(), data[whole:]


def level(pcm):
    """The loudest sample of 16-bit PCM, 0..1."""
    if len(pcm) < 2:
        return 0.0
    a = np.frombuffer(pcm[:len(pcm) // 2 * 2], np.int16)
    return float(np.abs(a.astype(np.int32)).max()) / 32768.0


class WavWriter:
    """A 16-bit WAV written as the sound comes."""

    def __init__(self, path, channels, rate):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path, self.channels, self.rate = path, channels, rate
        self.frames = 0
        self.w = wave.open(path, "wb")
        self.w.setnchannels(channels)
        self.w.setsampwidth(2)
        self.w.setframerate(rate)

    def write(self, pcm):
        n = len(pcm) // (2 * self.channels)
        if n:
            self.w.writeframes(pcm[:n * 2 * self.channels])
            self.frames += n

    def duration_us(self):
        return self.frames * US // self.rate

    def close(self):
        if self.w is not None:
            self.w.close()
            self.w = None


def is_free(track, start_us, duration_us):
    """Whether track has room for a clip there (and is not locked)."""
    if project.locked(track):
        return False
    end = start_us + duration_us
    return all(edit.end(c) <= start_us or c["start_us"] >= end for c in track["clips"])


def place(container, track_id, clip):
    """Put a recorded clip (library.clip_from) on its track, or on a new sound track right under it when its place is
    taken. Returns the track it went on."""
    tracks = container["tracks"]
    track = next((t for t in tracks if t["id"] == track_id), None)
    if track is None or track["kind"] != "audio" or not is_free(track, clip["start_us"], clip["duration_us"]):
        n = sum(1 for t in tracks if t["kind"] == "audio") + 1
        new = {"id": edit.new_track_id(container), "kind": "audio", "name": f"audio {n}", "clips": []}
        if track is not None and track.get("rec_input"):
            new["rec_input"] = dict(track["rec_input"])          # (the next take comes from the same microphone)
        tracks.insert(tracks.index(track) + 1 if track is not None else len(tracks), new)
        track = new
    track["clips"].append(clip)
    track["clips"].sort(key=lambda k: k["start_us"])
    return track
