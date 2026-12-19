"""How much memory the app uses and how much the system has left, for the export's progress
window (an export that asks for too much can take the whole system down with it).

used(): the resident memory of this process and every process it started (the MLT engine,
ffmpeg, the video readers). available(): (bytes free, bytes in all). Either is None where
the system does not say (Linux reads /proc, Windows asks the kernel; elsewhere: nothing).
"""
import ctypes
import os
import sys
import time


def _linux_children():
    """{parent pid: [child pids]} of every process."""
    kids = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as f:
                stat = f.read()
        except OSError:
            continue
        ppid = int(stat[stat.rfind(b")") + 2:].split()[1])     # (the name may hold spaces and brackets)
        kids.setdefault(ppid, []).append(int(name))
    return kids


def _linux_rss(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def _tree(root, kids):
    out, todo = [], [root]
    while todo:
        pid = todo.pop()
        out.append(pid)
        todo += kids.get(pid, [])
    return out


def _linux_tree(root):
    """root and every process it started, from /proc/<pid>/task/<thread>/children (only its own are read: reading the
    stat of every process of the system - hundreds of files - every few seconds took the interpreter from the window);
    None where the kernel does not have those files."""
    out, todo = [], [root]
    try:
        while todo:
            pid = todo.pop()
            out.append(pid)
            try:
                threads = os.listdir(f"/proc/{pid}/task")
            except OSError:                              # (it ended meanwhile)
                continue
            for tid in threads:
                try:
                    with open(f"/proc/{pid}/task/{tid}/children", "rb") as f:
                        todo += [int(k) for k in f.read().split()]
                except FileNotFoundError:
                    if pid == root and not os.path.exists(f"/proc/{pid}/task/{tid}"):
                        continue                         # (a thread that ended)
                    if pid == root:
                        return None                      # (no such file on this kernel)
                except (OSError, ValueError):
                    continue
    except OSError:
        return None
    return out


if sys.platform == "win32":
    from ctypes import wintypes

    class _MEMSTATUS(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    class _COUNTERS(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    class _ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.OpenProcess.restype = wintypes.HANDLE

    def _win_children():
        kids = {}
        snap = _k32.CreateToolhelp32Snapshot(0x2, 0)          # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return kids
        try:
            e = _ENTRY()
            e.dwSize = ctypes.sizeof(e)
            ok = _k32.Process32First(snap, ctypes.byref(e))
            while ok:
                kids.setdefault(e.th32ParentProcessID, []).append(e.th32ProcessID)
                ok = _k32.Process32Next(snap, ctypes.byref(e))
        finally:
            _k32.CloseHandle(snap)
        return kids

    def _win_rss(pid):
        h = _k32.OpenProcess(0x1000 | 0x0010, False, pid)     # QUERY_LIMITED_INFORMATION | VM_READ
        if not h:
            return 0
        try:
            c = _COUNTERS()
            c.cb = ctypes.sizeof(c)
            return c.WorkingSetSize if _psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb) else 0
        finally:
            _k32.CloseHandle(h)


def _proc():
    """Whether /proc says what the memory is (Linux, and Android: sys.platform "android" since Python 3.13)."""
    return sys.platform.startswith("linux") or sys.platform == "android"


def scaled(desktop_bytes, phone_bytes):
    """The size of a cache: desktop_bytes, or phone_bytes on a phone / tablet, where the card has no memory of its own
    (the app shares the 8 GB of the system, and Android ends it at the first low-memory warning)."""
    return phone_bytes if sys.platform == "android" else desktop_bytes


def shared_gpu(info):
    """Whether the card a GL context (its ctx.info) draws on has no memory of its own - an Intel or AMD chip in the processor,
    or drawn by the CPU (llvmpipe...) - so that its textures and layers are the system's memory: the caches sized for a
    card of its own are then too big (all of it is RAM)."""
    if sys.platform == "android" or not info:
        return False                             # (scaled() already sized them for a tablet)
    r = (info.get("GL_RENDERER") or "").lower()
    v = (info.get("GL_VENDOR") or "").lower()
    if any(k in r for k in ("llvmpipe", "softpipe", "swrast", "software", "basic render", "gdi generic")):
        return True
    if "intel" in r or "intel" in v:
        return not ("arc(tm) a" in r or "arc a" in r or "arc(tm) b" in r or "arc b" in r)    # (Arc A / B series: cards of their own)
    if "apple" in v or "apple m" in r:
        return True
    if "amd" in r or "radeon" in r or "ati" in v:
        # (Radeon Graphics / Vega 8 / 680M... in a Ryzen: no model number of a card; mesa names the chip in brackets)
        apu = ("renoir", "cezanne", "rembrandt", "phoenix", "raphael", "barcelo", "lucienne", "picasso", "raven",
               "mendocino", "vangogh", "van gogh", "hawk point", "strix", "krackan", "granite ridge")
        if any(k in r for k in apu):
            return True
        return "radeon(tm) graphics" in r or "radeon graphics" in r or "radeon vega" in r
    return False


def used():
    """Bytes of memory this process and the processes it started hold; None if unknown."""
    try:
        if _proc():
            pids = _linux_tree(os.getpid())
            return sum(_linux_rss(p) for p in (pids if pids is not None else _tree(os.getpid(), _linux_children())))
        if sys.platform == "win32":
            return sum(_win_rss(p) for p in _tree(os.getpid(), _win_children()))
    except Exception:
        pass
    return None


def available():
    """(bytes the system can still give, bytes in all); None if unknown."""
    try:
        if _proc():
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0]) * 1024
            return info["MemAvailable"], info["MemTotal"]
        if sys.platform == "win32":
            s = _MEMSTATUS()
            s.dwLength = ctypes.sizeof(s)
            if _k32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return s.ullAvailPhys, s.ullTotalPhys
    except Exception:
        pass
    return None


PHONE_FLOOR = 256 * 2 ** 20      # Android: free memory under this ...
PHONE_WAIT_S = 5.0               # ... for this long is too low


class Guard:
    """Says when the system's free memory has fallen too low to go on: below 5% of it
    (at least 512 MB, at most 1 GB), or below half of what was free when the guard was
    made, if that was already less (so a system that starts low is not stopped at once).

    Android keeps its memory full of other apps and ends those as memory is asked for: "available" falls to a few hundred MB
    and is back at 2 GB a moment later (an export of 52 s was stopped at 508 MB free). There the floor is PHONE_FLOOR, and
    low only once the free memory has stayed under it for PHONE_WAIT_S."""
    def __init__(self):
        a = available()
        phone = sys.platform == "android"
        self.floor = None if a is None else min(max(a[1] * 0.05, 512 * 2 ** 20), PHONE_FLOOR if phone else 2 ** 30, a[0] / 2)
        self.wait = PHONE_WAIT_S if phone else 0.0
        self.since = None                # when the free memory was first seen under the floor (while it stays there)

    def low(self):
        """(bytes free, bytes in all) when free memory is under the floor, else None."""
        if self.floor is None:
            return None
        a = available()
        if a is None or a[0] >= self.floor:
            self.since = None
            return None
        if self.wait:
            now = time.monotonic()
            if self.since is None:
                self.since = now
            if now - self.since < self.wait:
                return None
        return a


def gb(n):
    """n bytes as a short text: 512 MB, 3.4 GB."""
    return f"{n / 2 ** 30:.1f} GB" if n >= 2 ** 30 else f"{n / 2 ** 20:.0f} MB"
