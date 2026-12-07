#!/usr/bin/env bash
# whisper.cpp's whisper-cli for Android (arm64-v8a), cross-compiled with the NDK: the app runs it as libwhisper-cli.so from
# its native library directory (build.android_program), next to libffmpeg.so; packaging/android/build_apk.sh copies every
# .so of the store's ffmpeg-build/out/arm64-v8a into the APK, so that is where it goes. Same release as tools/build_whisper.py.
# CPU only, static (libc++ included). Build tree on an ext4 disk (NTFS is a poor one).
#   tools/build_whisper_android.sh [NDK dir] [output dir]
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
STORE=/mnt/kstore
[ -d "$STORE/android-sdk" ] || STORE="/mnt/windows/KIASE_LINUX_STORE"       # (the store, bind-mounted or not)
NDK="${1:-$STORE/android-sdk/ndk/28.2.13676358}"
OUT="${2:-$STORE/ffmpeg-build/out/arm64-v8a}"
SRC="$HERE/../.cache/whisper-src"
[ -f "$SRC/CMakeLists.txt" ] || "${PYTHON:-$HERE/../.venv/bin/python}" -c "import sys; sys.path.insert(0, '$HERE'); import build_whisper as b; b.build()"
WORK="${KC_WHISPER_BUILD:-$HOME/kc-whisper-build}"
cmake -S "$SRC" -B "$WORK" -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-28 -DANDROID_STL=c++_static -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DWHISPER_BUILD_EXAMPLES=ON \
    -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DGGML_LLAMAFILE=OFF -DCMAKE_EXE_LINKER_FLAGS="-Wl,-z,max-page-size=16384"
cmake --build "$WORK" --target whisper-cli -j "$(nproc)"
mkdir -p "$OUT"
cp "$WORK/bin/whisper-cli" "$OUT/libwhisper-cli.so"
"$NDK"/toolchains/llvm/prebuilt/*/bin/llvm-strip "$OUT/libwhisper-cli.so"
ls -l "$OUT/libwhisper-cli.so"
