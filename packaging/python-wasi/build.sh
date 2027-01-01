#!/bin/bash
# Build python.wasm: CPython compiled to WASI, with sqlite3 and zlib, for common/wasm_sandbox.py.
#
#     bash packaging/python-wasi/build.sh [target-folder]     (default: build/wasm)
#
# Linux x86_64 with a C compiler, make, curl, unzip and pkg-config (CI uses ubuntu-24.04, .github/workflows/shell-vm.yml).
# Every source and the compiler are pinned by version and SHA-256. To take a CPython security release, change
# PYTHON and its checksum here and the version in THIRD_PARTY_NOTICES.md.
set -euo pipefail

PYTHON=3.12.16
ZLIB=1.4
SQLITE=3550000
SDK=20
PYTHON_SHA256=b5796915dc45ff745cfb4e990a7e7c93d6f546328a102ce31448d69ebc37575c
ZLIB_SHA256=02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584
SQLITE_SHA256=c3408626159420e3096ff78825648787eb92e3e1250ecbae1ea096cfeb1fd782
SDK_SHA256=7030139d495a19fbeccb9449150c2b1531e15d8fb74419872a719a7580aad0f9

mkdir -p "${1:-build/wasm}"
target=$(cd "${1:-build/wasm}" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

fetch() {  # url checksum
  curl -fsSL --retry 5 --retry-delay 15 --retry-all-errors -o "${1##*/}" "$1"
  echo "$2  ${1##*/}" | sha256sum -c -
}
fetch "https://www.python.org/ftp/python/$PYTHON/Python-$PYTHON.tar.xz" "$PYTHON_SHA256"
fetch "https://github.com/madler/zlib/releases/download/v$ZLIB/zlib-$ZLIB.tar.gz" "$ZLIB_SHA256"
fetch "https://www.sqlite.org/2026/sqlite-amalgamation-$SQLITE.zip" "$SQLITE_SHA256"
fetch "https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-$SDK/wasi-sdk-$SDK.0-linux.tar.gz" "$SDK_SHA256"
tar -xf "Python-$PYTHON.tar.xz"
tar -xzf "zlib-$ZLIB.tar.gz"
unzip -q "sqlite-amalgamation-$SQLITE.zip"
tar -xzf "wasi-sdk-$SDK.0-linux.tar.gz"

export WASI_SDK_PATH="$work/wasi-sdk-$SDK.0"
cc="$WASI_SDK_PATH/bin/clang --sysroot=$WASI_SDK_PATH/share/wasi-sysroot"
deps="$work/deps"
mkdir -p "$deps/include" "$deps/lib"

(cd "zlib-$ZLIB"
 CC="$cc" AR="$WASI_SDK_PATH/bin/llvm-ar" RANLIB="$WASI_SDK_PATH/bin/llvm-ranlib" CFLAGS=-O2 \
   ./configure --static --prefix="$deps" > /dev/null
 make -j"$(nproc)" libz.a > /dev/null
 cp libz.a "$deps/lib/"
 cp zlib.h zconf.h "$deps/include/")

(cd "sqlite-amalgamation-$SQLITE"
 $cc -O2 -c sqlite3.c -DSQLITE_THREADSAFE=0 -DSQLITE_OMIT_LOAD_EXTENSION -DSQLITE_OMIT_WAL -DSQLITE_MAX_MMAP_SIZE=0 \
   -DSQLITE_ENABLE_FTS4 -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_MATH_FUNCTIONS -D_WASI_EMULATED_GETPID
 "$WASI_SDK_PATH/bin/llvm-ar" rcs "$deps/lib/libsqlite3.a" sqlite3.o
 cp sqlite3.h sqlite3ext.h "$deps/include/")

source="$work/Python-$PYTHON"
mkdir -p "$source/cross-build/build" "$source/cross-build/wasi"
(cd "$source/cross-build/build" && ../../configure -q && make -s -j"$(nproc)")
(cd "$source/cross-build/wasi"
 CONFIG_SITE=../../Tools/wasm/config.site-wasm32-wasi \
 ZLIB_CFLAGS="-I$deps/include" ZLIB_LIBS="-L$deps/lib -lz" \
 LIBSQLITE3_CFLAGS="-I$deps/include" LIBSQLITE3_LIBS="-L$deps/lib -lsqlite3 -lwasi-emulated-getpid -lm" \
   ../../Tools/wasm/wasi-env ../../configure -q --host=wasm32-unknown-wasi --build="$(../../config.guess)" \
     --with-build-python="$source/cross-build/build/python"
 make -s -j"$(nproc)")

# The interpreter and the standard library as the guest sees it under /usr/local/lib.
minor=${PYTHON%.*}
rm -rf "$target/pylib"
mkdir -p "$target/pylib/python$minor/lib-dynload"
# Python looks for this folder; a file in it keeps it through artifact uploads, which drop empty folders.
echo "No extension modules: they are built into python.wasm." > "$target/pylib/python$minor/lib-dynload/README"
cp "$source/cross-build/wasi/python.wasm" "$target/python.wasm"
"$WASI_SDK_PATH/bin/llvm-strip" "$target/python.wasm"
cp -R "$source/Lib/." "$target/pylib/python$minor/"
(cd "$target/pylib/python$minor" && rm -rf test idlelib tkinter turtledemo lib2to3 */test */tests && find . -name __pycache__ -prune -exec rm -rf {} +)
cp "$source"/cross-build/wasi/build/lib.*/_sysconfigdata_*.py "$target/pylib/python$minor/"
# Compiled ahead: the folder is read-only to learner programs, which would otherwise compile it on every run.
"$source/cross-build/build/python" -m compileall -q -j0 --invalidation-mode unchecked-hash \
  -s "$target/pylib" -p /usr/local/lib "$target/pylib" > /dev/null
cp "$source/LICENSE" "$target/LICENSE-CPython.txt"
echo "python.wasm $PYTHON (zlib $ZLIB, sqlite $SQLITE, wasi-sdk $SDK.0) -> $target"
