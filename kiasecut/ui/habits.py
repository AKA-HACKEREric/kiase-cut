"""使用習慣: how the program behaves for people used to other ways. Where the timeline's Ctrl+wheel (and a touchpad's
pinch) zooms around: the mouse pointer (預設), the playhead (while it is in the time area; out of it, the pointer), or a fixed place of the time area, given as a percent of its width (0 % is
its left edge: with the start of the video in view it stays where it is). And the CHOICES: a scroll bar under the tracks,
what Delete does, where a clip added from a list goes, what a click on empty track space does. (What the node editors'
wheel does and whether the wheel alone changes a value were here too: they are 按鍵行為's now, mousemap.py, which moves
a changed one over.) Saved in the program's settings (load / save); the places that do these ask
`state` each time."""

from ..i18n import N_

POINTER, PLAYHEAD, FIXED = "pointer", "playhead", "fixed"
ZOOM_ANCHORS = ((POINTER, N_("跟著滑鼠游標")), (PLAYHEAD, N_("播放頭")), (FIXED, N_("固定位置")))

# key: (the default first, then the others), with the words of each in the settings page
CHOICES = {
    "hscroll": ((False, N_("不顯示")), (True, N_("顯示"))),
    "delete": (("gap", N_("留下空隙")), ("close", N_("後面的片段補上空隙"))),
    "add_at": (("playhead", N_("播放頭的位置（新的軌道）")), ("end", N_("接在軌道最後面"))),
    "empty_click": (("seek", N_("播放頭移過去")), ("deselect", N_("只取消選取"))),
    "start": (("manager", N_("開啟專案管理器")), ("last", N_("直接開啟上次的專案"))),
    "follow": ((False, N_("關")), (True, N_("開"))),
    "scrub_sound": ((False, N_("關")), (True, N_("開"))),     # the stopped playhead moved (dragged, stepped): the sound there is heard (player.py)
    "after_add": (("stay", N_("留在原地")), ("end", N_("移到新片段的結尾"))),
    "count_in": (("0", N_("不倒數")), ("1", N_("1 秒")), ("2", N_("2 秒")), ("3", N_("3 秒"))),    # before 錄音 starts (recorder.py)
    "time_format": (("mmss", N_("分:秒.格（01:23.45）")), ("hmsf", N_("時:分:秒:格（00:01:23:45）")),
                    ("seconds", N_("秒（83.75 秒）")), ("frames", N_("格數（5025）"))),
}

# key: (default, lowest, highest): numbers, saved like the CHOICES (a float default: a float)
NUMBERS = {
    "still_s": (5.0, 0.1, 3600.0),          # a new picture / shape / path / static compound, in seconds
    "text_s": (3.0, 0.1, 3600.0),           # a new text
    "drag_px": (2, 1, 50),                  # px a step when dragging a number
    "undo_limit": (200, 10, 9999),          # undo steps kept
    "trail_s": (3.0, 0.5, 10.0),            # the 移動路線 on the preview: seconds either side of the playhead (motion_trail.py)
}

state = {"zoom_anchor": POINTER, "zoom_at": 0, **{k: v[0][0] for k, v in CHOICES.items()},
         **{k: v[0] for k, v in NUMBERS.items()}}


def zoom_x(pointer_x, left, right, own=None, playhead_x=None):
    """The x the time zooms around: the pointer's, the playhead's (playhead_x, while it is between left and right: the
    time area; out of it, the pointer's), or the fixed place between left and right. own: a state to ask instead (the
    settings page's preview, before OK)."""
    st = own or state
    if st["zoom_anchor"] == PLAYHEAD:
        return playhead_x if playhead_x is not None and left <= playhead_x <= right else pointer_x
    if st["zoom_anchor"] != FIXED:
        return pointer_x
    return left + (right - left) * st["zoom_at"] / 100.0


def load(settings):
    anchor = str(settings.value("zoom_anchor", POINTER))
    state["zoom_anchor"] = anchor if anchor in (POINTER, PLAYHEAD, FIXED) else POINTER
    try:
        state["zoom_at"] = max(0, min(100, int(settings.value("zoom_at", 0))))
    except (TypeError, ValueError):
        state["zoom_at"] = 0
    for key, options in CHOICES.items():
        v = settings.value("habit_" + key, options[0][0])
        if isinstance(options[0][0], bool):
            v = v in (True, "true", "1", 1)
        state[key] = v if v in [o[0] for o in options] else options[0][0]
    for key, (default, lo, hi) in NUMBERS.items():
        try:
            v = type(default)(float(settings.value("habit_" + key, default)))
        except (TypeError, ValueError):
            v = default
        state[key] = max(lo, min(hi, v))
    apply()


def save(settings):
    settings.setValue("zoom_anchor", state["zoom_anchor"])
    settings.setValue("zoom_at", state["zoom_at"])
    for key in (*CHOICES, *NUMBERS):
        settings.setValue("habit_" + key, state[key])


def apply():
    """Hand the values the program's core reads to it (the lengths of new still clips): after load and after 設定's 確定."""
    from .. import lengths
    lengths.state["still_us"] = round(state["still_s"] * 1_000_000)
    lengths.state["text_us"] = round(state["text_s"] * 1_000_000)

