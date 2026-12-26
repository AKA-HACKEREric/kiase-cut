"""KiaseCut: a small Jianying-style video editor on top of the MLT engine."""

__version__ = "0.6.1b1"


def _tests_home():
    """A file of tests/ that imports the program, and every process one starts, gets a home of its own first (tests/apart.py): run as
    plain files, tests wrote into the user's own settings. Not in a built program: there is no tests folder."""
    import os
    import sys
    if "tests" in sys.modules:
        return
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(root, "tests")
    wanted = "KIASECUT_TEST_HOME" in os.environ
    if not os.path.isfile(os.path.join(folder, "apart.py")):
        if wanted:
            raise RuntimeError(f"KIASECUT_TEST_HOME is set, but {folder} is not there")
        return
    here = os.path.normcase(folder)
    frame = None if wanted else sys._getframe()
    while frame is not None and not wanted:
        name = frame.f_code.co_filename
        # ("<string>", "<frozen importlib._bootstrap>": no files. Taken for some, they were in the folder one is in: the program
        #  itself, started from inside tests/, got a home that goes when it ends)
        wanted = not name.startswith("<") and os.path.normcase(os.path.dirname(os.path.abspath(name))) == here
        frame = frame.f_back
    if wanted:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tests", os.path.join(folder, "__init__.py"), submodule_search_locations=[folder])
        sys.modules["tests"] = module = importlib.util.module_from_spec(spec)      # (this one, not another package called tests)
        spec.loader.exec_module(module)


_tests_home()
