"""A home of the tests' own: the user's settings and the folders they and the 文件 folder lead to (a Library that lives on a drive which
is not plugged in makes a window ask a question nobody answers) are never read or written, however a test is started:

  - tools/run_tests.py makes a home for every file it runs and gives it along (environment);
  - tests/__init__.py makes one when there is none (`python -m unittest tests.test_x`, pytest);
  - kiasecut/__init__.py imports tests/__init__.py when a file of this folder imports the program (`python tests/test_x.py`);
  - a process a test starts has the variables, and kiasecut/__init__.py goes by them.

There is no switch that turns this off. A test that opens the user's own settings all the same gets an error (RealSettings) there and
then. tests/test_own_home.py starts a file in each of these ways and looks where its settings are.

Not moved on Windows: what is found by %LOCALAPPDATA% and %APPDATA% (the user's fonts and downloaded models)."""
import atexit
import importlib.machinery
import os
import shutil
import sys
import tempfile

HOME = "KIASECUT_TEST_HOME"                # the home the tests of this process, and of those it starts, live in
PREFIX = "kiasecut-test-home-"


class RealSettings(RuntimeError):
    """A test was about to use the user's own settings."""


def real_home():
    """The user's home as the system has it, whatever HOME says now."""
    if os.name == "nt":
        return os.environ["USERPROFILE"]
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def real_folders():
    """The folders the user's settings files are in (Windows: none, they are in the registry)."""
    return [] if os.name == "nt" else [os.path.join(real_home(), ".config"), os.path.join(real_home(), "Library", "Preferences")]


def _within(path, folder):
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def is_real(settings):
    """Whether a QSettings is one of the user's own."""
    if os.name == "nt":
        return settings.format() == type(settings).NativeFormat        # (the registry)
    return any(_within(settings.fileName(), d) for d in real_folders())


def environment(home):
    """The variables of a process whose tests live in home."""
    return {
        HOME: home,
        "HOME": home,
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        "XDG_DATA_HOME": os.path.join(home, ".local/share"),
        # a window draws the wiki's demo pictures into that home's cache in a process of its own (wikibuild): one test's window
        # left it half way through the folder when test_wiki read it, and every window started one more
        "KIASECUT_NO_WIKI_DEMOS": "1",
        # (and none reads the user's: on Windows they are where %LOCALAPPDATA% says, which is not moved)
        "KIASECUT_WIKI_CACHE": os.path.join(home, ".cache", "KiaseCut", "wikiimg"),
        # closing a window that has a project opens the project manager (a modal dialog): a test that closes its window would leave
        # that dialog to the next test's event loop, which waits for it for ever. test_close_project switches this off for its tests
        "KIASECUT_NO_MANAGER_ON_CLOSE": "1",
    }


def make_home():
    return tempfile.mkdtemp(prefix=PREFIX)


def isolate():
    """Put this process in a home of its own - the one it was given, else a new one that goes when the process ends."""
    home = os.environ.get(HOME)
    if not home:
        home = make_home()
        atexit.register(shutil.rmtree, home, ignore_errors=True)
        os.environ.update(environment(home))
    elif _within(real_home(), home):
        raise RealSettings(f"{HOME} is the user's own home: {home}")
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
    """QSettings and the 文件 folder of this process are in home. Windows keeps settings in the registry, which no folder moves (nor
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
        # nor is the user's 文件 folder (the root folder and the Library are in it) where HOME says: Windows itself is asked
        location = QtCore.QStandardPaths.writableLocation

        def writable(where):
            if where == QtCore.QStandardPaths.DocumentsLocation:
                return os.path.join(home, "Documents").replace("\\", "/")
            return location(where)

        QtCore.QStandardPaths.writableLocation = staticmethod(writable)
