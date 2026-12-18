# Trying KiaseCut on the tablet from the PC

What the 2026-12-18 Android test pass was driven with. All of it goes through `adb` and the `selftest.py` hook of
`packaging/android/main.py` (a `selftest.py` in the app's own folder is run instead of the program).

Set `KC_SERIAL` (default: the tablet's) and `KC_SHOTS` (a folder for screenshots, default `/tmp/kiasecut-tablet`; make `$KC_SHOTS/shots`).

| file | what it is for |
| --- | --- |
| `push.sh kiasecut/x.py ...` | copy changed Python files into the installed app (then stop and start it): no APK build needed |
| `repl_selftest.py` | push as `files/app/selftest.py`: starts the real program and runs any `cmd.py` put beside it on the UI thread |
| `x.sh [file]` | run Python (a file, or stdin) inside the running program through that hook and print what it printed |
| `helpers.py` | load once with `x.sh helpers.py`: `ui()` lists what can be tapped with its screen position, `trig("檔案", "儲存專案")` triggers a menu item, `menu_at()`, `clips()`, `errors()` (unhandled exceptions, kept in `errors.txt`) |
| `prof.py` | `start_prof(6)` / `show_prof()`: where each thread spends its time (playback, export) |
| `t.sh tap X Y shot NAME ...` | taps, holds, drags, screenshots; coordinates are those of the half-size screenshots (1600 x 1068) |
| `tests_selftest.py` + `runall.sh` | run `tests/test_*.py` on the tablet (push `tests/` with tar through `run-as` first, names in `selftest_modules.txt`); a module that crashes or hangs keeps its BEGIN without an END and the run starts again after it |

Things that cost time:
- The APK runs Python with `PYTHONOPTIMIZE=2`: `assert` lines do not run at all (a test's `assert im.save(...)` saves nothing).
- `PySide6.QtTest` is not in the APK: about a hundred test files cannot load. `QT_QPA_PLATFORM` must be `android` (the tests set `offscreen`).
- `MainWindow.pos` is the playhead, not `QWidget.pos()`: use `QWidget.pos(win)`.
- `adb shell input text` types nothing while a 拼音 keyboard is up; tap the keyboard's keys instead.
- `adb shell input tap` is a real touch; `input motionevent DOWN / MOVE / UP` makes a held drag. Two fingers cannot be made.
- `adb shell dumpsys activity exit-info io.github.kiasenolo.kiasecut` says how the app ended each time (LOW_MEMORY, a crash, ...).
- Remove `selftest.py`, `cmd*.py`, `errors.txt` and `tests/` from `files/app` when done (a new install resets the folder anyway).
