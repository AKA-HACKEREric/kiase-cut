"""Build whisper.cpp's whisper-cli (自動字幕) for this machine into .cache/whisper/, for packaging/kiasecut.spec to carry.

CPU only and static (no ggml/whisper DLL or .so beside it), so the one file runs anywhere. Needs git, cmake and a C++
compiler. The source is a pinned release, fetched once into .cache/whisper-src. Prints the program's path.
    python tools/build_whisper.py [--force]"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAG = "v1.9.6"
URL = "https://github.com/ggml-org/whisper.cpp"
SRC = os.path.join(ROOT, ".cache", "whisper-src")
OUT = os.path.join(ROOT, ".cache", "whisper")
EXE = "whisper-cli" + (".exe" if sys.platform == "win32" else "")
LICENSE = os.path.join(OUT, "whisper.cpp-LICENSE.txt")


def run(*cmd):
    subprocess.run(cmd, check=True)


def build(force=False):
    """The built program's path (made when it is not there, or force)."""
    exe = os.path.join(OUT, EXE)
    if os.path.exists(exe) and os.path.exists(LICENSE) and not force:
        return exe
    for tool in ("git", "cmake"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} is needed to build whisper-cli (autosub: 自動字幕)")
    if force or not os.path.exists(os.path.join(SRC, "CMakeLists.txt")):
        shutil.rmtree(SRC, ignore_errors=True)
        run("git", "clone", "--depth", "1", "--branch", TAG, URL, SRC)
    work = os.path.join(SRC, "build")
    run("cmake", "-S", SRC, "-B", work, "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DWHISPER_BUILD_TESTS=OFF",
        "-DWHISPER_BUILD_SERVER=OFF", "-DWHISPER_BUILD_EXAMPLES=ON", "-DGGML_NATIVE=OFF", "-DGGML_CUDA=OFF",
        "-DGGML_VULKAN=OFF", "-DGGML_BLAS=OFF", "-DGGML_OPENMP=OFF")
    run("cmake", "--build", work, "--config", "Release", "--target", "whisper-cli", "-j", str(os.cpu_count() or 2))
    os.makedirs(OUT, exist_ok=True)
    for sub in ("bin", os.path.join("bin", "Release"), ""):
        built = os.path.join(work, sub, EXE)
        if os.path.exists(built):
            shutil.copy2(built, exe)
            break
    else:
        raise SystemExit("whisper-cli was not built")
    shutil.copy2(os.path.join(SRC, "LICENSE"), LICENSE)
    return exe


if __name__ == "__main__":
    print(build("--force" in sys.argv))
