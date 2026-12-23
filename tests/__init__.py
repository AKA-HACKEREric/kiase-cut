"""The tests run against a home of their own: the user's settings, Library and caches (a Library that lives on a drive
which is not plugged in makes a window ask a question nobody answers) are never read or written."""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("KIASECUT_TEST_REAL_HOME"):
    _home = tempfile.mkdtemp(prefix="kiasecut-test-home-")
    atexit.register(shutil.rmtree, _home, ignore_errors=True)
    os.environ["HOME"] = _home
    for _k, _d in (("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache"), ("XDG_DATA_HOME", ".local/share")):
        os.environ[_k] = os.path.join(_home, _d)
    os.environ.pop("XDG_DOCUMENTS_DIR", None)
    # a window draws the wiki's demo pictures into that home's cache in a process of its own (wikibuild): one test's window
    # left it half way through the folder when test_wiki read it, and every window started one more
    os.environ["KIASECUT_NO_WIKI_DEMOS"] = "1"
    # closing a window that has a project opens the project manager (a modal dialog): a test that closes its window would leave that
    # dialog to the next test's event loop, which waits for it for ever. test_close_project switches this off for the tests of it
    os.environ["KIASECUT_NO_MANAGER_ON_CLOSE"] = "1"
    if os.name == "nt":
        # Windows keeps settings in the registry, which no folder above moves (nor does QSettings.setPath, for the native format):
        # the tests read the user's own settings there and wrote theirs into them. QSettings(organisation, program) is an .ini
        # file in the home above instead, for every module loaded after this one
        try:
            from PySide6 import QtCore

            _Real = QtCore.QSettings            # (kept: a test may put something else in QtCore.QSettings for a while)

            class _Settings(_Real):
                def __init__(self, *args):
                    if len(args) == 2 and all(isinstance(a, str) for a in args):
                        args = (_Real.IniFormat, _Real.UserScope) + args
                    super().__init__(*args)

            _Settings.setPath(QtCore.QSettings.IniFormat, QtCore.QSettings.UserScope, os.path.join(_home, ".config"))
            QtCore.QSettings = _Settings

            # nor is the user's 文件 folder (the root folder and the Library are in it) where HOME says: Windows itself is asked
            _location = QtCore.QStandardPaths.writableLocation

            def _writable(where):
                if where == QtCore.QStandardPaths.DocumentsLocation:
                    return os.path.join(_home, "Documents").replace("\\", "/")
                return _location(where)

            QtCore.QStandardPaths.writableLocation = staticmethod(_writable)
        except ImportError:
            pass
