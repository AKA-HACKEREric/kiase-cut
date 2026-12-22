"""The sound effects (聲音效果) there are, and where a project keeps them.

An effect entry is {"id", "effect": a key of EFFECTS, "params": {name: number or curve},
optional "enabled" (default true; it can have keyframes), "side": {"id": a track or bus of the same level} (the
side-chain, for effects that take one)}. A chain is a list of them, applied in order:

    clip["sound_effects"]       the clip's own, after its 音量 and fades (keys in clip time)
    track["sound_effects"]      the whole track's
    bus["sound_effects"]        a bus's, on what is sent into it
    master["sound_effects"]     the level's output

A level (timeline or compound) also holds its buses and master, in the compound that is the
level (project.mix_of): "buses": [{id, name, gain, pan, muted, solo, output, sends,
sound_effects}], "master": {"sound_effects", "gain": keyframes of its volume (master_gain)}. A track has the same pan, output, sends next
to its gain, muted and solo. output: a bus id, absent: the master. sends: [{"bus": id,
"gain": dB (number or curve), "pre": before the fader}]. pan: -1 (left) ... 1 (right).
gain, pan and muted can have keyframes, at the level's time; "expr" {"gain" / "pan": an expression, a 映射 or an LFO's spec} (a
send's: {"gain"}) is what they follow, in the units the mixer shows (channel_number).
The signal's way is soundgraph.py's.
"""
import math
import uuid

import numpy as np

from . import curves, impulse, project
from .i18n import N_, tr

MASTER = "master"
GRAPH = "graph"                  # 聲音節點效果 (soundnodes.py)
GRAPH_TITLE = "聲音節點效果"
SEND_OFF_DB = -60.0              # a send turned this low sends nothing
MAX_TAIL_S = 30.0


def P(name, label, lo, hi, default, unit="", **kw):
    return dict(name=name, label=label, min=lo, max=hi, default=default, unit=unit, **kw)


def C(name, label, choices, default, **kw):
    """A parameter that is one of a few choices (stored as its number)."""
    return P(name, label, 0, len(choices) - 1, default, choices=list(choices), **kw)


def switch(name, label, default=0, **kw):
    return C(name, label, ["關", "開"], default, **kw)


EQ_BANDS = 8
EQ_TYPES = ("鐘形", "低架", "高架", "低切", "高切", "陷波")
EQ_GAIN_TYPES, EQ_Q_TYPES, EQ_CUT_TYPES = (0, 1, 2), (0, 1, 2, 5), (3, 4)
EQ_DEFAULT = [(1, 80.0, 1), (0, 250.0, 1), (0, 1000.0, 1), (0, 4000.0, 1), (2, 10000.0, 1), (0, 500.0, 0),
              (0, 2000.0, 0), (0, 8000.0, 0)]          # (type, frequency, on)
FILTER_MODES = ["低通 12", "低通 24", "低通 36", "高通 12", "高通 24", "高通 36", "帶通 6", "帶通 12", "帶通 18",
                "帶阻 6", "帶阻 12", "帶阻 18", "全通"]


def _eq_params():
    """Each band's parameters carry its number ("band") and, where they only count for
    some types, "when": a function of the effect's values."""
    out = []
    for i, (kind, f, on) in enumerate(EQ_DEFAULT, 1):
        is_a = lambda kinds, i=i: lambda v, i=i: round(v[f"t{i}"]) in kinds
        out += [switch(f"o{i}", "啟用", on, band=i), C(f"t{i}", "類型", EQ_TYPES, kind, band=i),
                C(f"s{i}", "斜率", ["12 dB/oct", "24 dB/oct", "36 dB/oct", "48 dB/oct"], 1, band=i,
                  when=is_a(EQ_CUT_TYPES)),
                P(f"f{i}", "頻率", 20.0, 20000.0, f, "Hz", log=True, band=i),
                P(f"g{i}", "增益", -24.0, 24.0, 0.0, "dB", band=i, when=is_a(EQ_GAIN_TYPES)),
                P(f"q{i}", "Q", 0.1, 18.0, 0.7 if kind in (1, 2) else 1.0, band=i, when=is_a(EQ_Q_TYPES))]
    return out + [P("out", "輸出增益", -24.0, 24.0, 0.0, "dB")]


def _pre():                          # before the detector: the threshold is of the level after it
    return P("gain", "預增益", -24.0, 24.0, 0.0, "dB")


def _ms(name, label, lo, hi, default, **kw):
    return P(name, label, lo, hi, default, "ms", log=True, **kw)


MB_BANDS = ("低頻", "中頻", "高頻")


def crossover_params():
    """The two crossover points (多頻段壓縮's, the 分頻 node's)."""
    return [P("x1", "分頻點 低／中", 40.0, 2000.0, 200.0, "Hz", log=True),
            P("x2", "分頻點 中／高", 500.0, 16000.0, 3000.0, "Hz", log=True)]


def _multiband_params():
    out = crossover_params()
    for i, band in enumerate(MB_BANDS, 1):
        out += [P(f"thr{i}", f"{band}：閾值", -60.0, 0.0, -20.0, "dB"), P(f"ratio{i}", f"{band}：壓縮比", 1.0, 20.0, 3.0, ": 1"),
                P(f"gain{i}", f"{band}：補償增益", -24.0, 24.0, 0.0, "dB"), switch(f"solo{i}", f"{band}：獨奏"),
                switch(f"byp{i}", f"{band}：略過")]
    return out + [_ms("at", "啟音", 0.1, 500.0, 10.0), _ms("rt", "釋音", 1.0, 2000.0, 120.0)]


def _alr(v):
    return v["alr"] > 0.5


# key: {title, params, optional visual: what the panel draws above them, optional side: it takes a side-chain}; the key names the C effect too
EFFECTS = {
    "gain": {"title": "增益", "params": [P("gain", "增益", -60.0, 24.0, 0.0, "dB")]},
    "highpass": {"title": "高通濾波", "params": [P("f", "截止頻率", 20.0, 20000.0, 80.0, "Hz", log=True),
                                              P("q", "Q", 0.1, 10.0, 0.7071)]},
    "lowpass": {"title": "低通濾波", "params": [P("f", "截止頻率", 20.0, 20000.0, 12000.0, "Hz", log=True),
                                             P("q", "Q", 0.1, 10.0, 0.7071)]},
    "eq": {"title": "參數等化器 (EQ)", "visual": "eq", "params": _eq_params()},
    "filter": {"title": "多模式濾波器", "visual": "response",
               "params": [C("mode", "模式", FILTER_MODES, 1), P("freq", "頻率", 20.0, 20000.0, 2000.0, "Hz", log=True),
                          P("res", "共振", 0.71, 32.0, 0.7071, log=True)]},
    "analyzer": {"title": "頻譜分析器", "visual": "spectrum", "params": []},
    "dcblock": {"title": "DC 偏移移除", "params": [P("f", "截止頻率", 1.0, 40.0, 5.0, "Hz", log=True)]},
    "compressor": {"title": "壓縮器", "visual": "dynamics", "side": True, "params": [
        _pre(), P("thr", "閾值", -60.0, 0.0, -18.0, "dB"), P("ratio", "壓縮比", 1.0, 20.0, 4.0, ": 1"),
        _ms("at", "啟音", 0.1, 2000.0, 20.0), _ms("rt", "釋音", 1.0, 5000.0, 100.0),
        P("knee", "拐角", 0.0, 24.0, 6.0, "dB"), P("mk", "補償增益", -12.0, 24.0, 0.0, "dB")]},
    "limiter": {"title": "限制器", "visual": "dynamics", "params": [
        P("gain", "預增益（推高音量）", 0.0, 24.0, 0.0, "dB"), P("ceil", "上限", -24.0, 0.0, -1.0, "dB"),
        P("lk", "前瞻", 0.1, 20.0, 5.0, "ms", nowire=True), P("at", "啟音", 0.25, 20.0, 5.0, "ms"),
        P("rt", "釋音", 0.25, 500.0, 50.0, "ms", log=True), switch("alr", "長釋音 (ALR)"),
        _ms("alr_at", "ALR 啟音", 0.1, 200.0, 5.0, when=_alr), _ms("alr_rt", "ALR 釋音", 10.0, 1000.0, 200.0, when=_alr)]},
    "gate": {"title": "噪音閘", "visual": "dynamics", "side": True, "params": [
        _pre(), P("thr", "閾值", -72.0, 0.0, -40.0, "dB"), P("red", "衰減量", 0.0, 60.0, 24.0, "dB"),
        _ms("at", "啟音", 0.1, 2000.0, 10.0), _ms("hold", "保持", 0.1, 1000.0, 20.0), _ms("rt", "釋音", 1.0, 5000.0, 100.0)]},
    "expander": {"title": "擴展器", "visual": "dynamics", "side": True, "params": [
        _pre(), P("thr", "閾值", -72.0, 0.0, -36.0, "dB"), P("ratio", "比例", 1.0, 20.0, 2.0, ": 1"),
        _ms("at", "啟音", 0.1, 2000.0, 20.0), _ms("rt", "釋音", 1.0, 5000.0, 100.0), P("knee", "拐角", 0.0, 24.0, 6.0, "dB")]},
    "deesser": {"title": "齒音消除 (De-esser)", "side": True, "params": [
        P("thr", "閾值", -60.0, 0.0, -30.0, "dB"), P("red", "最大衰減", 0.0, 24.0, 12.0, "dB"),
        P("freq", "頻率", 3000.0, 12000.0, 6000.0, "Hz", log=True), P("q", "Q", 0.3, 6.0, 1.5),
        C("mode", "模式", ["寬頻", "分頻"], 1), switch("listen", "只聽偵測頻段")]},
    "transient": {"title": "瞬態塑形", "params": [
        P("attack", "起音", -100.0, 100.0, 0.0, "%"), P("sustain", "尾音", -100.0, 100.0, 0.0, "%"),
        P("out", "輸出增益", -24.0, 24.0, 0.0, "dB")]},
    "dyneq": {"title": "動態 EQ", "visual": "response", "side": True, "params": [
        P("freq", "頻率", 20.0, 20000.0, 1000.0, "Hz", log=True), P("q", "Q", 0.1, 10.0, 1.0),
        P("thr", "閾值", -60.0, 0.0, -24.0, "dB"), P("ratio", "壓縮比", 1.0, 20.0, 3.0, ": 1"),
        P("range", "增減範圍", -24.0, 24.0, -6.0, "dB"),
        _ms("at", "啟音", 0.1, 500.0, 5.0), _ms("rt", "釋音", 1.0, 2000.0, 100.0)]},
    "multiband": {"title": "多頻段壓縮", "params": _multiband_params()},
    "pitch": {"title": "音高變換", "params": [
        P("semi", "半音", -24.0, 24.0, 0.0, "st"), P("cents", "微調", -100.0, 100.0, 0.0, "cent"),
        P("mix", "混合", 0.0, 100.0, 100.0, "%")]},
    "denoise": {"title": "降噪", "params": [
        P("amount", "降噪量", 0.0, 40.0, 15.0, "dB"), P("sens", "靈敏度", 0.0, 100.0, 50.0, "%"),
        P("smooth", "平滑", 0.0, 100.0, 50.0, "%")]},
    "clip": {"title": "硬限幅 (Clip)", "visual": "dynamics",
             "params": [P("ceil", "上限", -30.0, 0.0, -1.0, "dB")]},
    "reverb": {"title": "混響", "params": [
        P("decay", "衰減時間", 0.4, 15.0, 1.5, "s", log=True), P("room", "房間大小", 0.0, 5.0, 2.0),
        P("wet", "濕", 0.0, 100.0, 25.0, "%"), P("dry", "乾", 0.0, 100.0, 100.0, "%"),
        P("pre", "預延遲", 0.0, 500.0, 0.0, "ms"), P("damp", "高頻衰減", 1000.0, 20000.0, 6500.0, "Hz", log=True)]},
    "delay": {"title": "延遲", "params": [
        P("ms", "延遲", 1.0, 2000.0, 250.0, "ms"), P("fb", "回授", 0.0, 95.0, 30.0, "%"),
        P("mix", "混合", 0.0, 100.0, 35.0, "%")]},
    "pingpong": {"title": "乒乓延遲", "params": [
        P("ms", "延遲", 1.0, 2000.0, 375.0, "ms"), P("fb", "回授", 0.0, 95.0, 40.0, "%"),
        P("mix", "混合", 0.0, 100.0, 35.0, "%"), P("width", "左右彈跳", 0.0, 100.0, 100.0, "%"),
        P("lp", "回聲變暗", 1000.0, 20000.0, 8000.0, "Hz", log=True)]},
    # (file: which choice of which parameter is a file of its own, and the key of the entry it is kept under)
    "convolver": {"title": "捲積混響", "file": {"param": "ir", "choice": impulse.FILE_CHOICE, "key": impulse.FILE_KEY},
                  "params": [
        C("ir", "脈衝響應", impulse.CHOICES, 0, nowire=True),
        P("wet", "濕", 0.0, 100.0, 30.0, "%"), P("dry", "乾", 0.0, 100.0, 100.0, "%"),
        P("pre", "預延遲", 0.0, 500.0, 0.0, "ms"), P("hp", "濕聲低切", 20.0, 1000.0, 20.0, "Hz", log=True),
        P("lp", "濕聲高切", 1000.0, 20000.0, 20000.0, "Hz", log=True)]},
    "width": {"title": "立體寬度", "params": [P("width", "寬度", 0.0, 200.0, 100.0, "%")]},
    "balance": {"title": "左右平衡", "params": [P("bal", "平衡", -100.0, 100.0, 0.0, "%")]},
    "swap": {"title": "左右交換", "params": []},
    "invert": {"title": "反相", "params": [switch("l", "左聲道反相"), switch("r", "右聲道反相")]},
    "mono": {"title": "單聲道", "params": []},
    "chorus": {"title": "合唱", "params": [
        P("rate", "速度", 0.01, 20.0, 0.8, "Hz", log=True), P("depth", "深度", 0.1, 20.0, 5.0, "ms"),
        P("delay", "延遲", 0.1, 20.0, 8.0, "ms"), P("mix", "混合", 0.0, 100.0, 50.0, "%")]},
    "flanger": {"title": "鑲邊", "params": [
        P("rate", "速度", 0.01, 20.0, 0.25, "Hz", log=True), P("depth", "深度", 0.1, 20.0, 2.0, "ms"),
        P("fb", "回授", 0.0, 89.0, 50.0, "%"), P("mix", "混合", 0.0, 100.0, 50.0, "%")]},
    "phaser": {"title": "相位器", "params": [
        P("rate", "速度", 0.01, 20.0, 0.25, "Hz", log=True), P("depth", "深度", 0.0, 100.0, 100.0, "%"),
        P("q", "共振 Q", 0.1, 10.0, 1.0), P("lo", "掃頻低端", 50.0, 20000.0, 200.0, "Hz", log=True),
        P("hi", "掃頻高端", 50.0, 20000.0, 5000.0, "Hz", log=True), P("mix", "混合", 0.0, 100.0, 50.0, "%")]},
    "pulsator": {"title": "顫音 / 自動左右", "params": [
        P("hz", "速度", 0.01, 40.0, 4.0, "Hz", log=True), P("amount", "深度", 0.0, 100.0, 100.0, "%"),
        P("off", "左右相位差", 0.0, 100.0, 50.0, "%")]},
    "saturator": {"title": "飽和", "params": [
        P("in", "輸入增益", -24.0, 24.0, 0.0, "dB"), P("drive", "飽和量", 0.1, 10.0, 5.0),
        P("blend", "偶 / 奇次諧波", -10.0, 10.0, 10.0), P("mix", "混合", 0.0, 100.0, 100.0, "%")]},
    "bass": {"title": "低音增強", "params": [
        P("in", "輸入增益", -24.0, 24.0, 0.0, "dB"), P("freq", "範圍", 10.0, 250.0, 100.0, "Hz", log=True),
        P("drive", "諧波量", 0.1, 10.0, 6.0), P("out", "輸出增益", -24.0, 24.0, 0.0, "dB")]},
    "exciter": {"title": "激勵器", "params": [
        P("in", "輸入增益", -24.0, 24.0, 0.0, "dB"), P("freq", "範圍", 2000.0, 12000.0, 7500.0, "Hz", log=True),
        P("drive", "諧波量", 0.1, 10.0, 6.0), P("out", "輸出增益", -24.0, 24.0, 0.0, "dB")]},
    "tape": {"title": "磁帶", "params": [
        P("in", "輸入增益", -24.0, 24.0, -6.0, "dB"), P("lp", "高頻衰減", 1000.0, 20000.0, 12500.0, "Hz", log=True),
        P("noise", "底噪", 0.0, 100.0, 10.0, "%"), P("mech", "機械抖動", 0.0, 100.0, 20.0, "%"),
        P("mix", "混合", 0.0, 100.0, 100.0, "%")]},
    "crusher": {"title": "位元壓碎", "params": [
        P("in", "輸入增益", -24.0, 24.0, 0.0, "dB"), P("bits", "位元數", 1.0, 16.0, 8.0, "bit"),
        P("samples", "取樣降低", 1.0, 250.0, 1.0, "×", log=True), P("morph", "Morph", 0.0, 1.0, 0.5)]},
}
CATEGORIES = [("增益、EQ 與濾波", ["gain", "eq", "highpass", "lowpass", "filter", "dcblock", "analyzer"]),
              ("動態", ["compressor", "limiter", "gate", "expander", "clip", "transient", "dyneq", "multiband"]),
              ("空間與聲道", ["reverb", "convolver", "delay", "pingpong", "width", "balance", "swap", "invert", "mono"]),
              ("調變", ["chorus", "flanger", "phaser", "pulsator"]),
              ("失真與色彩", ["saturator", "bass", "exciter", "tape", "crusher"]),
              ("人聲", ["deesser", "pitch", "denoise"])]
# 內建預設: (category, [(name, [(effect, {parameter: value}) ...])]), whole chains made up already (what a parameter is not given is its default)
PRESETS = (
    (N_("人聲"), [
        (N_("人聲清晰"), [("highpass", {"f": 90.0}), ("compressor", {"thr": -20.0, "ratio": 3.0, "at": 15.0, "rt": 120.0}),
                          ("exciter", {"drive": 2.0})]),
        (N_("人聲（含去齒音）"), [("highpass", {"f": 90.0}), ("deesser", {}),
                                 ("compressor", {"thr": -20.0, "ratio": 3.0, "at": 15.0, "rt": 120.0})]),
        (N_("電話聲"), [("highpass", {"f": 400.0}), ("lowpass", {"f": 3400.0}), ("saturator", {"drive": 2.0, "mix": 40.0})]),
        (N_("收音機廣播"), [("highpass", {"f": 200.0}), ("lowpass", {"f": 6000.0}),
                            ("compressor", {"thr": -24.0, "ratio": 6.0}), ("saturator", {"drive": 3.0, "mix": 50.0})]),
        (N_("輕度去雜音"), [("highpass", {"f": 80.0}), ("gate", {"thr": -45.0, "red": 18.0})]),
        (N_("悶悶的（隔著牆）"), [("lowpass", {"f": 600.0})]),
        (N_("機器人"), [("flanger", {"rate": 5.0, "depth": 3.0, "fb": 70.0, "mix": 70.0}),
                        ("delay", {"ms": 8.0, "fb": 60.0, "mix": 50.0})]),
    ]),
    (N_("空間"), [
        (N_("小房間"), [("reverb", {"decay": 0.6, "room": 0.8, "wet": 15.0})]),
        (N_("大廳"), [("reverb", {"decay": 3.5, "room": 4.0, "wet": 30.0, "pre": 30.0})]),
        (N_("浴室回音"), [("reverb", {"decay": 1.8, "room": 1.5, "wet": 35.0, "damp": 12000.0})]),
        (N_("山谷回音"), [("delay", {"ms": 600.0, "fb": 40.0, "mix": 40.0}), ("reverb", {"decay": 2.5, "wet": 20.0})]),
        (N_("立體聲加寬"), [("width", {"width": 160.0})]),
        (N_("水底"), [("lowpass", {"f": 500.0}), ("chorus", {"rate": 0.3, "depth": 8.0, "mix": 40.0}),
                      ("reverb", {"decay": 2.0, "wet": 30.0})]),
    ]),
    (N_("質感"), [
        (N_("老式錄音帶"), [("tape", {}), ("lowpass", {"f": 9000.0})]),
        (N_("8-bit 遊戲機"), [("crusher", {"bits": 8.0, "samples": 8.0})]),
        (N_("老電視（單聲道）"), [("mono", {}), ("lowpass", {"f": 5000.0}), ("tape", {})]),
        (N_("溫暖"), [("bass", {"freq": 100.0, "drive": 3.0}), ("saturator", {"drive": 2.0, "mix": 50.0})]),
    ]),
    (N_("音量"), [
        (N_("母帶限幅"), [("compressor", {"thr": -14.0, "ratio": 2.0, "knee": 12.0}), ("limiter", {"gain": 3.0, "ceil": -1.0})]),
        (N_("Podcast 母帶"), [("dcblock", {}), ("multiband", {"thr1": -24.0, "thr2": -20.0, "ratio2": 2.0, "thr3": -24.0}),
                              ("limiter", {"gain": 3.0, "ceil": -1.0})]),
        (N_("夜間模式（壓小音量差）"), [("compressor", {"thr": -30.0, "ratio": 8.0, "mk": 6.0}), ("limiter", {"ceil": -3.0})]),
        (N_("去掉低頻轟隆"), [("highpass", {"f": 100.0})]),
        (N_("低音加強"), [("bass", {})]),
    ]),
)


def preset_chain(chain):
    """A built-in preset's effects as add_preset takes them: entries with every parameter (the ones not given at their default)."""
    out = []
    for kind, values in chain:
        e = new_effect(kind, "")
        e.pop("id")
        e["params"].update(values)
        out.append(e)
    return out


KEYWORDS = {"gain": "volume 音量", "highpass": "高通 low cut", "lowpass": "低通 high cut", "eq": "equalizer 等化 均衡",
            "filter": "濾波 lowpass highpass bandpass 帶通 帶阻", "analyzer": "spectrum 頻譜 meter",
            "dcblock": "dc offset 直流 偏移 dc blocker",
            "compressor": "壓縮 dynamics 側鏈 sidechain ducking", "limiter": "限制器 限幅 loudness", "gate": "噪音閘 noise",
            "expander": "擴展 downward", "clip": "clipper 削波",
            "transient": "transient shaper 瞬態 起音 打擊 punch attack sustain",
            "dyneq": "dynamic eq 動態等化 等化器 均衡 resonance 共鳴 側鏈",
            "ms_split": "mid side split m/s 中側 分離 立體聲",
            "ms_merge": "mid side merge m/s 中側 合併 立體聲",
            "crossover": "crossover band split 分頻 三段 低頻 中頻 高頻 linkwitz",
            "multiband": "multiband compressor 多頻段 分頻 壓縮 mastering 母帶 crossover",
            "denoise": "denoise noise reduction 降噪 去雜音 底噪 嘶聲 hiss hum spectral",
            "pitch": "pitch shift 音高 移調 變調 半音 harmonizer chipmunk 變聲",
            "deesser": "de-esser 去齒音 齒音 sibilance 嘶聲 人聲", "reverb": "混響 殘響 room hall", "delay": "延遲 回音 echo",
            "convolver": "convolution reverb impulse response ir 捲積 脈衝響應 空間 房間 hall",
            "pingpong": "ping pong delay 乒乓 回音 echo stereo 左右",
            "width": "stereo 寬度 mid side 中側", "balance": "pan 平衡 左右", "swap": "左右 交換 flip",
            "invert": "phase 反相 polarity", "mono": "單聲道 downmix", "chorus": "合唱", "flanger": "鑲邊", "phaser": "相位",
            "pulsator": "tremolo autopan 顫音", "saturator": "distortion 失真 overdrive 飽和", "bass": "低音 enhancer",
            "exciter": "高頻 激勵 harmonics", "tape": "磁帶 analog 類比", "crusher": "bitcrusher lofi 壓碎"}


# 聲道: how a clip's two channels are rearranged before its effects (clip["channels"], absent = 正常)
CHANNEL_MODES = [("normal", "正常"), ("l2r", "左聲道複製到右"), ("r2l", "右聲道複製到左"), ("swap", "左右交換"),
                 ("mono", "單聲道混合"), ("left", "只留左聲道（右靜音）"), ("right", "只留右聲道（左靜音）")]
BUILTIN_EQ = "builtin-eq"        # the id a 內建 EQ kept apart (take_in_eq) runs as, where a clip has not been brought up to date


def clip_eq(c):
    """The EQ the properties show and edit (屬性's 等化器): the 參數等化器 that is first in the clip's chain, as its entry - or None."""
    chain = c.get("sound_effects") or ()
    return chain[0] if chain and chain[0].get("effect") == "eq" else None


def take_in_eq(c):
    """A clip of before 2026-12-23 kept its 內建 EQ apart (clip["eq"] = {"enabled", "params"}), run before its chain: now it is the first
    effect of the chain. It sounds the same."""
    one = c.pop("eq", None)
    if not one:
        return
    e = new_effect("eq", "s" + uuid.uuid4().hex[:8])
    e["params"].update(one.get("params") or {})
    if not one.get("enabled", True):
        e["enabled"] = False
    c.setdefault("sound_effects", []).insert(0, e)


def channels_of(c):
    """The 聲道 mode of a clip, "normal" when it is not set (or unknown)."""
    m = c.get("channels")
    return m if m in dict(CHANNEL_MODES) else "normal"


def arrange(x, mode):
    """x [n, 2] with its channels rearranged as 聲道 mode says (x itself for 正常)."""
    if mode == "l2r":
        return np.repeat(x[:, :1], 2, axis=1)
    if mode == "r2l":
        return np.repeat(x[:, 1:], 2, axis=1)
    if mode == "swap":
        return x[:, ::-1].copy()
    if mode == "mono":
        return np.repeat(x.mean(axis=1, keepdims=True), 2, axis=1)
    if mode == "left":
        return np.stack([x[:, 0], np.zeros_like(x[:, 0])], axis=1)
    if mode == "right":
        return np.stack([np.zeros_like(x[:, 1]), x[:, 1]], axis=1)
    return x


def own_chain(c):
    """The effects a clip runs."""
    old = c.get("eq")
    first = [{"id": BUILTIN_EQ, "effect": "eq", "params": old.get("params") or {}}] if old and old.get("enabled", True) else []
    return first + list(c.get("sound_effects") or ())


def curve_value(v, t_us):
    return float(curves.value(v, t_us))


def new_effect(kind, effect_id):
    if kind == GRAPH:
        from . import soundnodes
        return {"id": effect_id, "effect": GRAPH, "graph": soundnodes.new_graph()}
    return {"id": effect_id, "effect": kind, "params": {p["name"]: p["default"] for p in EFFECTS[kind]["params"]}}


SHORT = {"gain": "Gain", "highpass": "HPF", "lowpass": "LPF", "eq": "EQ", "filter": "Filter", "analyzer": "Analyzer", "dcblock": "DC",
         "compressor": "Comp", "limiter": "Limiter", "gate": "Gate", "expander": "Expander", "clip": "Clip", "deesser": "De-esser", "transient": "Transient", "dyneq": "Dyn EQ", "multiband": "Multiband", "pitch": "Pitch", "denoise": "Denoise", "convolver": "Conv Rev",
         "reverb": "Reverb", "delay": "Delay", "pingpong": "Ping-pong", "width": "Width", "balance": "Balance", "swap": "Swap", "invert": "Invert",
         "mono": "Mono", "chorus": "Chorus", "flanger": "Flanger", "phaser": "Phaser", "pulsator": "Pulsator",
         "saturator": "Saturator", "bass": "Bass", "exciter": "Exciter", "tape": "Tape", "crusher": "Crusher",
         GRAPH: "Nodes"}


def short_title(e):
    """A short name for where there is little room (a mixer strip's slot): English, or what the user named a graph."""
    if e.get("effect") == GRAPH and e.get("name"):
        return e["name"]
    return SHORT.get(e.get("effect")) or title(e)


def title(e):
    if e.get("effect") == GRAPH:
        return e.get("name") or GRAPH_TITLE
    spec = EFFECTS.get(e.get("effect"))
    return spec["title"] if spec else str(e.get("effect"))


def active(chain):
    """The entries of a chain that do something: on (or switched by keyframes: soundgraph runs it all along and lets it be heard
    while it is on), and of a kind there is."""
    return [e for e in chain or () if e.get("enabled", True) and (e.get("effect") in EFFECTS or
                                                                  e.get("effect") == GRAPH and e.get("graph"))]


def spec(e, name):
    """The description of parameter name of an entry (a graph's effect or mix node too), or None."""
    from . import soundnumbers
    if e.get("type") in soundnumbers.TYPES:                 # (a graph's number node)
        return soundnumbers.spec(e, name)
    if e.get("type") == "crossover":
        return next((p for p in crossover_params() if p["name"] == name), None)
    if e.get("type") == "mix" and name[:1] == "g" and name[1:].isdigit():
        return P(name, f"第 {name[1:]} 路音量", -60.0, 12.0, 0.0, "dB")
    kind = EFFECTS.get(e.get("effect"))
    return next((p for p in kind["params"] if p["name"] == name), None) if kind else None


def file_shown(e):
    """Of an entry (or a graph's effect node) whose effect takes a file: the file's path ("" none yet) while its
    choice is the file one; else None."""
    given = (EFFECTS.get(e.get("effect")) or {}).get("file")
    if given is None:
        return None
    held = (e.get("params") or {}).get(given["param"], 0)
    choice = curves.value(held, 0) if curves.is_animated(held) else held
    return e.get(given["key"]) or "" if round(float(choice)) == given["choice"] else None


def followed(e, name, v, t_us, names):
    """v, the number parameter name of entry e holds at t_us, as e's expression for it (or a
    global parameter it is bound to) makes it, kept within the parameter's limits."""
    text = (e.get("expr") or {}).get(name)
    if not text:                            # (first: spec() is a search, and this is asked for every parameter of
        return v                            # every effect each block of sound)
    p = spec(e, name)
    return v if p is None else follow(text, v, t_us, names, p["min"], p["max"])


def follow(text, v, t_us, names, lo, hi):
    """What number v is under text (an expression, a 映射 or an LFO) at t_us of its own time, kept between lo and hi."""
    from . import lfo, propexpr, rack
    if lfo.is_lfo(text):                    # (its clock: the chain's time, which began at t_us before the moment the names are of)
        start = getattr(names, "t_us", None)
        out = float(lfo.safe(text, t_us / 1_000_000, v, None, None if start is None else rack.clock(names, start - t_us)))
        return min(hi, max(lo, out)) if out == out else v
    env = {"time": t_us / 1_000_000}
    env.update(names or {})
    out = float(propexpr.follow(text, v, env, names, t_us / 1_000_000, 1.0))
    return min(hi, max(lo, out)) if out == out else v


# -- a channel's own numbers: 推桿, 聲像 and what a line sends -----------------------------------------
FADER_DB = (-60.0, 12.0)                    # a 推桿's numbers; under the first it is silence


def channel_number(h, name, default, t_us, names=None):
    """The "gain" or "pan" of a track, bus or master (h), or the "gain" of a route of one (dB), at t_us of the level's time: its
    value or keyframes, and what its expression, 映射 or LFO makes of them - h["expr"] {name: ...}, which reads and gives what the mixer
    shows: a 推桿 and a line in dB, 聲像 -100 ... 100."""
    v = float(curves.value(h.get(name, default), t_us))
    text = (h.get("expr") or {}).get(name)
    if not text:
        return v
    if name == "pan":
        return follow(text, v * 100, t_us, names, -100.0, 100.0) / 100
    if "to" in h:                           # (a route)
        return follow(text, v, t_us, names, SEND_OFF_DB, FADER_DB[1])
    db = follow(text, FADER_DB[0] if v <= 10 ** (FADER_DB[0] / 20) else 20 * math.log10(v), t_us, names, *FADER_DB)
    return 0.0 if db <= FADER_DB[0] else 10 ** (db / 20)


def channel_exprs(root):
    """Every {"gain" / "pan": what it follows} of the project's tracks, buses, masters and the lines between them."""
    for h in list((root.get("compounds") or {}).values()) or [root]:
        for one in [*(h.get("buses") or ()), h.get(MASTER) or {}, *project.all_tracks(h.get("tracks") or [], inline=False)]:
            for d in (one, *(one.get("routes") or ())):
                if d.get("expr"):
                    yield d["expr"]


def values(e, t_us, names=None):
    """{name: number} of entry e's parameters at time t_us (a missing one: its default).
    names: what the global parameters read now (rack.values), for those that follow them."""
    given = e.get("params") or {}
    out = {}
    for p in EFFECTS[e["effect"]]["params"]:
        v = float(curves.value(given.get(p["name"], p["default"]), t_us))
        v = min(p["max"], max(p["min"], v))               # (a curve's ease may overshoot)
        out[p["name"]] = followed(e, p["name"], v, t_us, names)
    return out


def entries(chain):
    """(path, entry) of everything in a chain that has parameters: "<effect id>", and for a
    graph's effect and mix nodes "<effect id>/<node id>"."""
    for e in chain or ():
        if e.get("graph"):
            for nid, node in e["graph"]["nodes"].items():
                if node.get("params"):
                    yield e["id"] + "/" + nid, node
        else:
            yield e["id"], e


def every_chain(root):
    """Every chain of the project: clips', tracks', buses' and masters', of all compounds."""
    for h in list((root.get("compounds") or {}).values()) or [root]:
        for one in [*(h.get("buses") or ()), h.get(MASTER) or {}]:
            if one.get("sound_effects"):
                yield one["sound_effects"]
        for t in project.all_tracks(h.get("tracks") or [], inline=False):
            if t.get("sound_effects"):
                yield t["sound_effects"]
            for c in t["clips"]:
                if c.get("sound_effects"):
                    yield c["sound_effects"]


def clip_rows(chain, switches=False):
    """((group, name, label, factor, default) of every number of a clip's chain that can be
    keyframed in the curve editor); group "sfx:<path>". switches: the effects' 啟用 instead ("sfxon:<effect id>")."""
    out = []
    entries_of = list(chain or ())
    for i, e in enumerate(entries_of):
        head = tr(title(e)) if len(entries_of) == 1 else f"{tr(title(e))} #{i + 1}"
        if switches:
            out.append(("sfxon:" + e["id"], "enabled", tr("聲音 {what}").format(what=f"{head}·{tr('啟用')}"), 1, True))
            continue
        for path, one in entries([e]):
            if one is e:
                label, specs = head, EFFECTS.get(e.get("effect"), {}).get("params", [])
            elif one.get("type") == "mix":
                label = tr("{head}·混合").format(head=head)
                specs = [spec(one, n) for n in sorted(one["params"])]
            elif one.get("type") != "fx":                   # a number node (全局參數 has nothing of its own)
                from . import soundnodes
                label = f"{head}·{tr(soundnodes.title(one))}"
                specs = [spec(one, n) for n in one["params"]] if one.get("type") != "global" else []
            else:
                label, specs = f"{head}·{tr(title(one))}", EFFECTS.get(one.get("effect"), {}).get("params", [])
            out += [("sfx:" + path, p["name"], tr("聲音 {what}").format(what=f"{label}·{tr(p['label'])}"), 1, p["default"])
                    for p in specs if p and not p.get("choices") and not p.get("fixed")]
    return out


def param_dicts(chain):
    """Every dict of parameter values in a chain, graphs' nodes' too (to walk keyframes)."""
    out = []
    for e in chain or ():
        if e.get("graph"):
            from . import soundnodes
            out += soundnodes.param_dicts(e["graph"])
        elif e.get("params"):
            out.append(e["params"])
    return out


def pan_of(holder):
    return holder.get("pan", 0.0)


def moving(holder):
    """Whether a channel's 推桿 or 靜音 has keyframes, or its 推桿 or 聲像 follows something (a 聲像 always needs the engine: routed)."""
    return curves.is_animated(holder.get("gain")) or curves.is_animated(holder.get("muted")) or bool(holder.get("expr"))


def master_gain(view):
    """The output's volume (主音量) of the level a view, or the project, shows: the project's one number - or, once it has
    keyframes, the level's own, kept in its master ("gain") and played by soundgraph (a timeline fades out at its own end,
    and does so as a compound clip too)."""
    own = (project.mix_of(view).get(MASTER) or {}).get("gain")
    return own if curves.is_animated(own) else view.get("master_gain", 1.0)


def to_master():
    return [{"to": MASTER}]


def routes_of(holder):
    """Where a track or bus sends its sound, as in FL Studio: [{"to": channel id or MASTER,
    "gain"?: dB (keyframeable), "pre"?: taken before the fader}]. None written: into the
    master as it is; an empty list: nowhere."""
    if "routes" in holder:
        return holder["routes"]
    if holder.get("output") or holder.get("sends"):         # (as first written: one output, and sends)
        return [{"to": holder.get("output") or MASTER}] + \
            [{"to": s["bus"], **{k: s[k] for k in ("gain", "pre", "expr") if k in s}} for s in holder.get("sends") or ()]
    return to_master()


def live_routes(holder, ids, own):
    """The routes of channel `own` that lead to a channel there is (ids, the master among
    them). One that has lost every channel it went to goes to the master."""
    routes = routes_of(holder)
    found, seen = [], set()
    for r in routes:
        if r.get("to") in ids and r["to"] != own and r["to"] not in seen:
            seen.add(r["to"])
            found.append(r)
    if routes and not any(r.get("to") in ids for r in routes):
        return to_master()
    return found


def routed(holder):
    """Whether a track or bus is set to anything but straight into the master, unchanged."""
    return bool(active(holder.get("sound_effects")) or routes_of(holder) != to_master()
                or holder.get("pan", 0.0) != 0.0 or moving(holder))


def level_used(tracks, mix, seen=None):
    """Whether a level's sound needs the processing engine: an effect, a bus, a send or a pan
    on it or in anything its clips show. Without any, audiomix mixes it as it always did."""
    mix = mix or {}
    master = mix.get(MASTER) or {}
    if mix.get("buses") or active(master.get("sound_effects")) or moving(master):
        return True
    seen = set() if seen is None else seen
    for t in tracks:
        if routed(t):
            return True
        for c in t["clips"]:
            if active(own_chain(c)) or channels_of(c) != "normal":
                return True
            comp = c.get("compound")
            if project.is_group(c) or (c.get("type") == "compound" and not project.is_static(c)):
                inner = c.get("tracks") if project.is_group(c) else (comp or {}).get("tracks")
                if inner is not None and id(inner) not in seen:
                    seen.add(id(inner))
                    if level_used(inner, comp, seen):
                        return True
    return False


def used(view):
    """level_used of the level a view (or the project) shows."""
    return level_used(view["tracks"], project.mix_of(view))
