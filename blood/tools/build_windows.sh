#!/bin/sh
# Builds edith.exe on Linux (or WSL) without Visual Studio. Run it in the blood folder.
# Needs: blood, clang 18, lld, llvm, and Debian/Ubuntu's mingw-w64-x86-64-dev for the
# import libraries. windows/start.c and chk.s stand in for Microsoft's start-up code.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
mingw=${MINGW_LIB:-/usr/x86_64-w64-mingw32/lib}
lib=$(mktemp -d)
trap 'rm -rf "$lib"' EXIT
for n in kernel32 synchronization bcrypt ws2_32 ntdll advapi32 shell32 user32 ucrt; do
    cp "$mingw/lib$n.a" "$lib/$n.lib"
done
t=--target=x86_64-pc-windows-msvc
clang $t -O2 -fno-stack-protector -c "$here/windows/start.c" -o "$lib/start.obj"
clang $t -c "$here/windows/chk.s" -o "$lib/chk.obj"
ar=$(command -v llvm-ar || command -v llvm-ar-18)
"$ar" rc "$lib/msvcrt.lib" "$lib/start.obj" "$lib/chk.obj"
echo 'void edith_unused(void) {}' > "$lib/none.c"
clang $t -c "$lib/none.c" -o "$lib/none.obj"
dlltool=$(command -v llvm-dlltool || command -v llvm-dlltool-18)
"$dlltool" -m i386:x86-64 -d "$here/windows/math.def" -l "$lib/oldnames.lib"
for n in vcruntime legacy_stdio_definitions; do "$ar" rc "$lib/$n.lib" "$lib/none.obj"; done
LIB="$lib" BLOOD_CPU=${BLOOD_CPU:-x86-64} blood build edith.main --target windows-x64 -o "${1:-edith.exe}"
