"""A home of the tests' own: the user's settings and the folders they and the 文件 folder lead to (a Library that lives on a drive which
is not plugged in makes a window ask a question nobody answers) are never read or written, however a test is started:

  - tools/run_tests.py makes a home for every file it runs and gives it along (environment);
  - tests/__init__.py makes one when there is none (`python -m unittest tests.test_x`, pytest);
  - kiasecut/__init__.py imports tests/__init__.py when a file of this folder imports the program (`python tests/test_x.py`);
  - a process a test starts has the variables, and kiasecut/__init__.py goes by them.

There is no switch that turns this off. A test that opens the user's own settings all the same gets an error (RealSettings) there and
then. tests/test_own_home.py starts a file in each of these ways and looks where its settings are.

Windows itself says where the user's folders are, whatever the variables say: QStandardPaths is answered for it here, all but the folder
for temporary files and the fonts'. Not moved: what is found by %LOCALAPPDATA% (the user's own fonts, Kdenlive's MLT)."""
import atexit
import importlib.machinery
import os
import shutil
import sys
import tempfile

HOME = "KIASECUT_TEST_HOME"                # the home the tests of this process, and of those it starts, live in
PREFIX = "kiasecut-test-home-"
USERS = "KIASECUT_TEST_USERS_FOLDERS"      # where the variables said the user's settings were, before any was changed (users_folders)


class RealSettings(RuntimeError):
    """A test was about to use the user's own settings."""


def real_home():
    """The user's home as the system has it, whatever HOME and USERPROFILE say now."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel, advapi, userenv = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32"), ctypes.WinDLL("userenv")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        advapi.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
        userenv.GetUserProfileDirectoryW.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        token, size = wintypes.HANDLE(), wintypes.DWORD(32768)
        out = ctypes.create_unicode_buffer(size.value)
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):      # (TOKEN_QUERY)
            raise ctypes.WinError()
        try:
            if not userenv.GetUserProfileDirectoryW(token, out, ctypes.byref(size)):
                raise ctypes.WinError()
        finally:
            kernel.CloseHandle(token)
        return out.value
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def real_profile():
    """The variables that say where the user's own home is (test_own_home.py starts programs that are no tests with them)."""
    return {"USERPROFILE": real_home()} if os.name == "nt" else {}


def real_folders():
    """The folders the user's settings files are in (Windows: none, they are in the registry)."""
    if os.name == "nt":
        return []
    ours = os.environ.get(HOME)
    return [os.path.join(real_home(), ".config"), os.path.join(real_home(), "Library", "Preferences"),
            *(d for d in users_folders() if not (ours and _within(d, ours)))]


def _within(path, folder):
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def users_folders():
    """The folders the user's settings are in by the variables as they were before the tests' home was put in place: noted there and given
    along, since Qt goes on by those when it was asked for a setting earlier (XDG_CONFIG_HOME may lead anywhere)."""
    noted = os.environ.get(USERS)
    if noted:
        return noted.split(os.pathsep)
    home = os.environ.get("HOME") or real_home()
    return [os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), os.path.join(home, "Library", "Preferences")]


def is_real(settings):
    """Whether a QSettings is one of the user's own."""
    if os.name == "nt":
        return settings.format() == type(settings).NativeFormat        # (the registry)
    return any(_within(settings.fileName(), d) for d in real_folders())


def environment(home):
    """The variables of a process whose tests live in home."""
    return {
        HOME: home,
        USERS: os.pathsep.join(users_folders()),
        "HOME": home,
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        "XDG_DATA_HOME": os.path.join(home, ".local/share"),
        "XDG_STATE_HOME": os.path.join(home, ".local/state"),
        **({"USERPROFILE": home} if os.name == "nt" else {}),            # (what "~" is there)
        # a window draws the wiki's demo pictures into that home's cache in a process of its own (wikibuild): one test's window
        # left it half way through the folder when test_wiki read it, and every window started one more
        "KIASECUT_NO_WIKI_DEMOS": "1",
        # (and none reads the user's: on Windows they are where %LOCALAPPDATA% says, which is not moved)
        "KIASECUT_WIKI_CACHE": os.path.join(home, ".cache", "KiaseCut", "wikiimg"),
        # closing a window that has a project opens the project manager (a modal dialog): a test that closes its window would leave
        # that dialog to the next test's event loop, which waits for it for ever. test_close_project switches this off for its tests
        "KIASECUT_NO_MANAGER_ON_CLOSE": "1",
    }


def is_home(folder):
    """Whether it is a folder of the tests' by its name (where a link leads counts): one that is anything else may hold anything."""
    return os.path.basename(os.path.realpath(folder)).startswith(PREFIX)


def make_home():
    return tempfile.mkdtemp(prefix=PREFIX)


def isolate():
    """Put this process in a home of its own - the one it was given, else a new one that goes when the process ends."""
    home = os.environ.get(HOME)
    if home and _within(real_home(), home):
        raise RealSettings(f"{HOME} is the user's own home: {home}")
    if home and not is_home(home):
        raise RealSettings(f"{HOME} is not a folder of the tests' (its name has to begin with {PREFIX}): {home}")
    if not home:
        home = make_home()
        atexit.register(shutil.rmtree, home, ignore_errors=True)
        os.environ.update(environment(home))
    elif USERS not in os.environ:                  # (only told where it is: the other variables are the user's still)
        os.environ.update(environment(home))
    else:
        for k, v in environment(home).items():
            os.environ.setdefault(k, v)            # (a test may give a process it starts folders of its own)
    os.environ.pop("XDG_DOCUMENTS_DIR", None)
    if "PySide6.QtCore" in sys.modules:
        _hold(sys.modules["PySide6.QtCore"], home)
    else:                                          # (not loaded for this: some tests are about what the program loads, and when)
        sys.meta_path.insert(0, _WhenLoaded(home))


class _WhenLoaded:
    """Holds PySide6.QtCore's settings the moment it is loaded."""

    def __init__(self, home):
        self.home = home

    def find_spec(self, name, path=None, target=None):
        if name != "PySide6.QtCore":
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is not None:
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                _hold(module, self.home)

            spec.loader.exec_module = exec_module
        return spec


def _hold(QtCore, home):
    """QSettings and the user's folders of this process are in home. Windows keeps settings in the registry, which no folder moves (nor
    does QSettings.setPath, for the native format): QSettings(organisation, program) is an .ini file there instead. The class itself
    is changed, so a module that took QSettings from Qt before this has it too."""
    QSettings = QtCore.QSettings
    if getattr(QSettings, "_apart", False):
        return
    QSettings._apart = True
    init = QSettings.__init__

    def __init__(self, *args, **more):
        if os.name == "nt" and len(args) in (2, 3) and all(isinstance(a, str) for a in args[:2]):
            args = (QSettings.IniFormat, QSettings.UserScope) + args
        init(self, *args, **more)
        if is_real(self):
            raise RealSettings(f"a test opened the user's own settings: {self.fileName()}")

    QSettings.__init__ = __init__
    if os.name == "nt":
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.environ["XDG_CONFIG_HOME"])
        # nor are the user's folders where a variable says: Windows itself is asked. 文件 (the root folder and the Library are in it),
        # the caches (a test's window trimmed the user's, by a limit that was not theirs), the data of the program
        Paths = QtCore.QStandardPaths
        location, profile = Paths.writableLocation, real_home()
        system = (Paths.TempLocation, Paths.FontsLocation, Paths.ApplicationsLocation)

        def writable(where):
            place = location(where)
            if where in system or _within(place, home):      # (Windows goes by USERPROFILE for those that were never moved)
                return place
            if where == Paths.DocumentsLocation or not _within(place, profile):       # (moved to another drive, or into OneDrive)
                return os.path.join(home, where.name.removesuffix("Location")).replace("\\", "/")
            return os.path.normpath(os.path.join(home, os.path.relpath(place, profile))).replace("\\", "/")

        Paths.writableLocation = staticmethod(writable)
