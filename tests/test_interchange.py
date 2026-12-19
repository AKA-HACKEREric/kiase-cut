"""交換專案: a small project written to every format and read back (kiasecut/interchange), and files as other programs
write them."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from kiasecut import edit, project, transitions
from kiasecut import interchange as IC
from kiasecut.interchange import flatten, timeline as T

S = 1_000_000


def media_clip(kind, path, start, dur, src=0, **more):
    c = {"id": edit.new_clip_id(), "type": kind, "name": os.path.basename(path), "start_us": start, "duration_us": dur,
         "source_start_us": src, "media": {"path": path}}
    if kind != "audio":
        c["media"].update(width=1920, height=1080)
        c["transform"] = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
    if kind != "image":
        c["media"]["duration_us"] = 10 * S
        c["volume"] = 1.0
    c.update(more)
    return c


def keys(*pairs):
    return {"keys": [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in pairs]}


def sample(folder):
    """A 30 fps project: two picture tracks (cuts, a 交叉淡化, speed, backwards, a held frame, a picture, a text, keyframed
    position and opacity) and a sound track (volume keys, fades), with two markers."""
    vid, snd, pic = (os.path.join(folder, n) for n in ("a.mp4", "b.wav", "c.png"))
    p = project.new(1920, 1080, 30.0)
    a = media_clip("video", vid, 0, 2 * S, src=1 * S, volume=0.5, fade_in_us=S // 2)
    a["transform"].update(x=keys((0, 0.0), (S, 0.5)), scale=1.5, rotation=10.0, opacity=keys((0, 1.0), (2 * S, 0.25)))
    b = media_clip("video", vid, 2 * S, 2 * S, src=S, speed=2.0)
    b["transition"] = {"id": transitions.ensure(p, "builtin:fade", edit.new_clip_id), "duration_us": S // 2, "align": "center"}
    c = media_clip("image", pic, 5 * S, S)
    r = media_clip("video", vid, 4 * S, S, src=2 * S, speed=1.0,
                   speed_curve={"points": [[0.0, -1.0], [1.0, -1.0]], "reverse": True})
    f = media_clip("video", vid, 6 * S, S, src=3 * S, freeze={"on": True, "src_us": 3 * S})
    t = {"id": edit.new_clip_id(), "type": "text", "name": "hello", "start_us": S, "duration_us": 2 * S, "source_start_us": 0,
         "text": {"content": "hello", "size": 7.95, "color": [1.0, 1.0, 1.0]},
         "transform": {"x": 0.0, "y": -0.5, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    au = media_clip("audio", snd, 0, 3 * S, src=S // 2, volume=keys((0, 1.0), (S, 0.5)), fade_out_us=S // 3)
    p["tracks"] += [{"id": "t0", "kind": "video", "name": "V1", "clips": [a, b, c]},
                    {"id": "t1", "kind": "video", "name": "V2", "clips": [t, r, f]},
                    {"id": "t2", "kind": "audio", "name": "A1", "clips": [au]}]
    project.timeline(p)["markers"] = [{"id": "m1", "t_us": S, "name": "one", "color": "#e5484d"},
                                      {"id": "m2", "t_us": 3 * S, "name": "two", "color": "#4c8dff"}]
    transitions.settle(p)
    return p


def clips(proj, kind=None):
    out = []
    for t in proj["tracks"]:
        for c in t["clips"]:
            if kind is None or c["type"] == kind:
                out.append(c)
    return sorted(out, key=lambda c: (c["start_us"], c["type"]))


def val(p, t=0):
    from kiasecut import curves
    return curves.value(p, t)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.p = sample(self.dir)

    def trip(self, key):
        path = os.path.join(self.dir, "out" + IC.BY_KEY[key][3])
        left = IC.export(self.p, path, key)
        proj, warnings = IC.import_file(path, key, probe=False)
        return proj, left, warnings

    def assertNear(self, a, b, tol=S // 30 + 1, msg=None):
        self.assertLessEqual(abs(a - b), tol, msg or f"{a} != {b}")

    def check_cuts(self, proj, titles=True, freeze=True):
        """Every media clip back at its place, with its source, speed, direction and held frame."""
        got = {(c["type"], c["start_us"] // (S // 10)): c for c in clips(proj)}
        vids = [c for c in clips(proj) if c["type"] == "video"]
        self.assertEqual(len(vids), 4)
        a, b, r, f = vids
        self.assertNear(a["start_us"], 0)
        self.assertNear(a["duration_us"], 2 * S)
        self.assertNear(a["source_start_us"], S)
        self.assertNear(b["duration_us"], 2 * S)
        self.assertAlmostEqual(project.speed(b), 2.0, places=3)
        self.assertNear(b["source_start_us"], S, 2 * S // 30 + 1)
        self.assertTrue(project.curve_reverses(r))
        self.assertNear(r["start_us"], 4 * S)
        self.assertEqual(project.source_window(r)[0] // 1000, 2 * S // 1000)
        if freeze:
            self.assertIsNotNone(project.frozen(f))
            self.assertNear(project.frozen(f), 3 * S)
        self.assertEqual(len(clips(proj, "image")), 1)
        self.assertNear(clips(proj, "image")[0]["start_us"], 5 * S)
        auds = clips(proj, "audio")
        self.assertEqual(len(auds), 1)
        self.assertNear(auds[0]["source_start_us"], S // 2)
        if titles:
            ts = clips(proj, "text")
            self.assertEqual([c["text"]["content"] for c in ts], ["hello"])
            self.assertNear(ts[0]["start_us"], S)
        del got
        return a, b, r, f, auds[0]

    def check_transition(self, proj):
        a, b = [c for c in clips(proj, "video")][:2]
        x = b.get("transition")
        self.assertIsNotNone(x)
        self.assertNear(x["duration_us"], S // 2)
        lo, hi = {"center": (-S // 4, S // 4), "end": (-S // 2, 0), "start": (0, S // 2)}[x["align"]]
        self.assertNear(b["start_us"] + lo, 2 * S - S // 4)          # (the overlap is where it was)
        self.assertNear(project.end_us([{"clips": [a]}]), b["start_us"])
        self.assertTrue(transitions.is_transition(proj["compounds"].get(x["id"])))

    def check_markers(self, proj):
        ms = project.timeline(proj).get("markers") or []
        self.assertEqual([(m["name"], m["t_us"]) for m in ms], [("one", S), ("two", 3 * S)])


class RoundTrips(Base):
    def test_otio(self):
        proj, left, _ = self.trip("otio")
        a, b, r, f, au = self.check_cuts(proj)
        self.check_transition(proj)
        self.check_markers(proj)
        self.assertEqual(project.timeline(proj)["markers"][0]["color"], "#e5484d")
        self.assertAlmostEqual(val(a["volume"]), 0.5)
        self.assertEqual(a["fade_in_us"], S // 2)
        self.assertAlmostEqual(val(a["transform"]["x"], S), 0.5)
        self.assertAlmostEqual(val(a["transform"]["opacity"], 2 * S), 0.25)
        self.assertAlmostEqual(val(au["volume"], S), 0.5)
        self.assertEqual(au["fade_out_us"], S // 3)
        self.assertEqual(val(b["volume"]), 1.0)
        self.assertEqual(left, [])

    def test_fcpxml(self):
        proj, left, _ = self.trip("fcpxml")
        a, b, r, f, au = self.check_cuts(proj)
        self.check_transition(proj)
        self.check_markers(proj)
        self.assertAlmostEqual(val(a["volume"]), 0.5, places=3)
        self.assertNear(a["fade_in_us"], S // 2)
        self.assertAlmostEqual(val(a["transform"]["x"], S), 0.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["scale"]), 1.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["rotation"]), 10.0, places=4)
        self.assertAlmostEqual(val(a["transform"]["opacity"], 2 * S), 0.25, places=4)
        self.assertAlmostEqual(val(au["volume"], S), 0.5, places=3)
        self.assertNear(au["fade_out_us"], S // 3)
        t = clips(proj, "text")[0]
        self.assertAlmostEqual(val(t["transform"]["y"]), -0.5, places=4)
        self.assertEqual(left, [])

    def test_xmeml(self):
        proj, left, _ = self.trip("xmeml")
        a, b, r, f, au = self.check_cuts(proj, freeze=False)
        self.assertEqual(left, ["凍結幀"])
        self.check_transition(proj)
        self.check_markers(proj)
        self.assertAlmostEqual(val(a["volume"]), 0.5, places=3)
        self.assertAlmostEqual(val(a["transform"]["x"], S), 0.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["scale"]), 1.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["rotation"]), 10.0, places=4)
        self.assertAlmostEqual(val(a["transform"]["opacity"], 2 * S), 0.25, places=4)
        self.assertAlmostEqual(val(au["volume"], S), 0.5, places=3)
        self.assertNear(au["fade_out_us"], S // 3)
        self.assertNear(a["fade_in_us"], S // 2)

    def test_edl(self):
        proj, left, _ = self.trip("edl")
        vids = clips(proj, "video")
        # one picture track: V1's clips; its picture and the text of V2 are named as left out
        self.assertEqual(len(vids), 2)
        a, b = vids
        self.assertNear(a["source_start_us"], S)
        self.assertAlmostEqual(project.speed(b), 2.0, places=3)
        self.check_transition(proj)
        self.check_markers(proj)
        self.assertEqual(len(clips(proj, "audio")), 1)
        self.assertNear(clips(proj, "audio")[0]["source_start_us"], S // 2)
        self.assertEqual(len(clips(proj, "image")), 1)
        for w in ("多出來的畫面軌道（EDL 只有一條）", "文字片段", "音量", "淡入淡出", "位置、縮放、旋轉、不透明度"):
            self.assertIn(w, left)

    def test_mlt(self):
        proj, left, _ = self.trip("mlt")
        a, b, r, f, au = self.check_cuts(proj)
        self.check_transition(proj)
        self.check_markers(proj)
        self.assertAlmostEqual(val(a["volume"]), 0.5, places=3)
        self.assertNear(a["fade_in_us"], S // 2)
        self.assertAlmostEqual(val(a["transform"]["x"], S), 0.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["scale"]), 1.5, places=4)
        self.assertAlmostEqual(val(a["transform"]["rotation"]), 10.0, places=4)
        self.assertAlmostEqual(val(a["transform"]["opacity"], 2 * S), 0.25, places=4)
        self.assertAlmostEqual(val(au["volume"], S), 0.5, places=3)
        self.assertNear(au["fade_out_us"], S // 3)
        self.assertEqual(left, [])


class Flatten(Base):
    def test_compound_is_taken_apart(self):
        inner = media_clip("video", os.path.join(self.dir, "a.mp4"), 0, 4 * S, src=0)
        snd = media_clip("audio", os.path.join(self.dir, "b.wav"), 0, 4 * S)
        comp = {"name": "inner", "width": 1920, "height": 1080, "duration_us": 4 * S,
                "tracks": [{"id": "i0", "kind": "video", "name": "", "clips": [inner]},
                           {"id": "i1", "kind": "audio", "name": "", "clips": [snd]}]}
        self.p["compounds"]["k1"] = comp
        cc = {"id": edit.new_clip_id(), "type": "compound", "name": "inner", "compound_id": "k1", "start_us": 10 * S,
              "duration_us": S, "source_start_us": S, "speed": 2.0,
              "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 0.5},
              "effects": [{"id": "e1", "ref": "builtin:blur", "params": {}}]}
        self.p["tracks"][0]["clips"].append(cc)
        self.p = project.link(self.p)
        tl, left = flatten.from_project(self.p)
        got = [c for t in tl["tracks"] for c in t["clips"] if c["start_us"] >= 10 * S]
        v = next(c for c in got if c["kind"] == "video")
        s = next(c for c in got if c["kind"] == "audio")
        self.assertEqual((v["start_us"], v["duration_us"], v["source_start_us"], v["speed"]), (10 * S, S, S, 2.0))
        self.assertEqual(v["transform"]["opacity"], 0.5)
        self.assertEqual((s["start_us"], s["duration_us"], s["source_start_us"]), (10 * S, S, S))
        self.assertIn("效果、調色和節點效果", left)

    def test_what_is_left_out_is_named(self):
        c = self.p["tracks"][0]["clips"][0]
        c["mask"] = {"kind": "circle"}
        c["blend"] = "screen"
        _, left = flatten.from_project(self.p)
        self.assertIn("遮罩", left)
        self.assertIn("混合模式", left)


class OtherPrograms(unittest.TestCase):
    """Files as other programs write them (small ones written here)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_resolve_style_edl(self):
        path = self.write("r.edl", """TITLE: Timeline 1
FCM: NON-DROP FRAME

001  AX       V     C        00:00:10:00 00:00:12:00 01:00:00:00 01:00:02:00
* FROM CLIP NAME: shot.mov

002  AX       AA/V  C        00:00:00:00 00:00:01:00 01:00:02:00 01:00:03:00
* FROM CLIP NAME: other.mov
""")
        proj, _ = IC.import_file(path, "edl", probe=False, fps=25.0)
        self.assertEqual(proj["fps"], 25.0)
        vids = clips(proj, "video")
        self.assertEqual([(c["start_us"], c["duration_us"], c["source_start_us"]) for c in vids],
                         [(0, 2 * S, 10 * S), (2 * S, S, 0)])
        self.assertEqual(val(vids[0]["volume"]), 0.0)      # (V only: no sound)
        self.assertEqual(val(vids[1]["volume"]), 1.0)      # (AA/V: its sound)
        self.assertEqual(clips(proj, "audio"), [])
        self.assertTrue(vids[0]["media"]["path"].endswith("shot.mov"))

    def test_premiere_xml_with_transition_ends(self):
        path = self.write("p.xml", """<?xml version="1.0" encoding="UTF-8"?>
<xmeml version="4"><sequence><name>Seq</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate>
<media><video><format><samplecharacteristics><width>1280</width><height>720</height></samplecharacteristics></format>
<track>
<clipitem id="c1"><name>x</name><start>0</start><end>-1</end><in>0</in><out>48</out>
 <file id="f1"><name>x.mov</name><pathurl>file://localhost/media/x%20y.mov</pathurl><duration>480</duration>
 <media><video/><audio/></media></file></clipitem>
<transitionitem><start>36</start><end>60</end><alignment>center</alignment>
 <effect><name>Cross Dissolve</name><effectid>Cross Dissolve</effectid></effect></transitionitem>
<clipitem id="c2"><name>x</name><start>-1</start><end>96</end><in>100</in><out>148</out><file id="f1"/></clipitem>
</track></video></media></sequence></xmeml>""")
        proj, _ = IC.import_file(path, "xmeml", probe=False)
        self.assertEqual((proj["width"], proj["height"]), (1280, 720))
        self.assertAlmostEqual(proj["fps"], 23.976, places=3)
        a, b = clips(proj, "video")
        self.assertEqual(a["media"]["path"], "/media/x y.mov")
        self.assertEqual(T.frames(a["duration_us"], proj["fps"]), 48)
        self.assertEqual(T.frames(b["start_us"], proj["fps"]), 48)
        self.assertEqual(T.frames(b["transition"]["duration_us"], proj["fps"]), 24)
        self.assertEqual(b["transition"]["align"], "center")

    def test_kdenlive_style_mlt(self):
        path = self.write("k.kdenlive", """<?xml version='1.0' encoding='utf-8'?>
<mlt LC_NUMERIC="C" producer="main_bin" version="7.22.0">
 <profile width="1920" height="1080" frame_rate_num="25" frame_rate_den="1"/>
 <chain id="chain0" out="249"><property name="length">250</property><property name="resource">clip.mp4</property>
  <property name="mlt_service">avformat-novalidate</property><property name="meta.media.width">1920</property>
  <property name="meta.media.height">1080</property></chain>
 <chain id="chain1" out="249"><property name="length">250</property><property name="resource">clip.mp4</property>
  <property name="mlt_service">avformat-novalidate</property><property name="kdenlive:clip_type">1</property>
  <filter id="filter0" in="25" out="74"><property name="mlt_service">volume</property><property name="level">-6.0206</property></filter></chain>
 <playlist id="playlist0"><property name="kdenlive:audio_track">1</property><blank length="50"/>
  <entry producer="chain1" in="25" out="74"/></playlist>
 <playlist id="playlist1"/>
 <tractor id="tractor0"><property name="kdenlive:audio_track">1</property><property name="kdenlive:track_name">A1</property>
  <track hide="video" producer="playlist0"/><track hide="video" producer="playlist1"/></tractor>
 <playlist id="playlist2"><blank length="50"/><entry producer="chain0" in="25" out="74"/></playlist>
 <playlist id="playlist3"/>
 <tractor id="tractor1"><property name="kdenlive:track_name">V1</property>
  <track hide="audio" producer="playlist2"/><track hide="audio" producer="playlist3"/></tractor>
 <tractor id="tractor2"><track producer="tractor0"/><track producer="tractor1"/>
  <property name="kdenlive:sequenceproperties.guides">[{"comment":"here","pos":75,"type":0}]</property></tractor>
</mlt>""")
        proj, _ = IC.import_file(path, "mlt", probe=False)
        vids = clips(proj, "video")
        self.assertEqual(len(vids), 1)
        v = vids[0]
        self.assertEqual((v["start_us"], v["duration_us"], v["source_start_us"]), (2 * S, 2 * S, S))
        self.assertAlmostEqual(val(v["volume"]), 0.5, places=3)   # (its sound was the audio track's clip)
        self.assertEqual(clips(proj, "audio"), [])
        self.assertEqual([(m["name"], m["t_us"]) for m in project.timeline(proj)["markers"]], [("here", 3 * S)])
        self.assertTrue(v["media"]["path"].endswith("clip.mp4") and os.path.isabs(v["media"]["path"]))

    def test_fcpxml_primary_storyline_and_connected_clip(self):
        path = self.write("f.fcpxml", """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.9"><resources>
 <format id="r1" frameDuration="100/2500s" width="1920" height="1080"/>
 <asset id="r2" name="a" start="3600s" duration="20s" hasVideo="1" hasAudio="1" format="r1">
  <media-rep kind="original-media" src="file:///v/a.mov"/></asset>
 <asset id="r3" name="m" start="0s" duration="60s" hasAudio="1"><media-rep kind="original-media" src="file:///v/m.wav"/></asset>
</resources><library><event name="e"><project name="P"><sequence format="r1" duration="10s"><spine>
 <asset-clip ref="r2" offset="0s" name="a" start="3602s" duration="4s">
  <asset-clip ref="r3" lane="-1" offset="3603s" name="m" start="5s" duration="2s"/>
 </asset-clip>
 <gap offset="4s" start="0s" duration="1s"/>
 <asset-clip ref="r2" offset="5s" name="a" start="3610s" duration="2s"><marker start="3611s" duration="1/25s" value="mk"/></asset-clip>
</spine></sequence></project></event></library></fcpxml>""")
        proj, _ = IC.import_file(path, "fcpxml", probe=False)
        self.assertEqual(proj["fps"], 25.0)
        vids = clips(proj, "video")
        self.assertEqual([(c["start_us"], c["duration_us"], c["source_start_us"]) for c in vids],
                         [(0, 4 * S, 2 * S), (5 * S, 2 * S, 10 * S)])
        au = clips(proj, "audio")
        self.assertEqual([(c["start_us"], c["duration_us"], c["source_start_us"]) for c in au], [(S, 2 * S, 5 * S)])
        self.assertEqual([(m["name"], m["t_us"]) for m in project.timeline(proj)["markers"]], [("mk", 6 * S)])


@unittest.skipUnless(shutil.which("melt") and shutil.which("ffmpeg"), "needs melt and ffmpeg")
class MeltPlaysIt(Base):
    """The MLT file KiaseCut writes is one melt (Shotcut's engine) can play from start to end."""

    def test_melt_renders(self):
        run = lambda *a: subprocess.run(a, capture_output=True, timeout=60, check=True)  # noqa: E731
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=30:duration=10", "-f", "lavfi",
            "-i", "sine=duration=10", "-shortest", "-c:v", "mpeg4", "-c:a", "pcm_s16le", os.path.join(self.dir, "a.mp4"))
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=10", os.path.join(self.dir, "b.wav"))
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:size=32x32", "-frames:v", "1",
            os.path.join(self.dir, "c.png"))
        self.p["width"], self.p["height"] = 64, 36
        for comp in (self.p.get("compounds") or {}).values():      # (the timeline's own size is what is written: small, quick to render)
            if comp.get("width"):
                comp["width"], comp["height"] = 64, 36
        path = os.path.join(self.dir, "out.mlt")
        IC.export(self.p, path, "mlt")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('width="64" height="36"', text)
        ids = re.findall(r'<producer id="([^"]+)"', text)
        self.assertEqual(len(ids), len(set(ids)), ids)                  # (each producer once: the one after a transition was written twice)
        out = os.path.join(self.dir, "out.nut")
        try:                                             # (terminate_on_pause: older melt, 7.22 on the CI, otherwise waits at the end)
            r = subprocess.run(["melt", "-quiet", path, "-consumer", f"avformat:{out}", "vcodec=rawvideo", "acodec=pcm_s16le",
                                "terminate_on_pause=1", "real_time=-1"], capture_output=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            self.fail(f"melt did not end: {(exc.stderr or b'')[-2000:]!r}")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                "stream=nb_read_frames", "-of", "csv=p=0", out], capture_output=True, text=True, timeout=60)
        self.assertGreaterEqual(int(probe.stdout.strip() or 0), 7 * 30 - 2)


if __name__ == "__main__":
    unittest.main()
