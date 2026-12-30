#!/bin/sh
# usage: lib.sh SDK_DIR HOME_DIR      builds HOME_DIR/chips/rp2350 from the TickTrace SDK
set -eu
ROOT=$(dirname "$(realpath "$0")")/../..; SDK=$1; CHIP=$2/chips/rp2350
make -s -C "$SDK" build/librp_asm.a build/startup.o
mkdir -p "$CHIP" "$2/obj"; cp "$ROOT/chips/rp2350/flash.ld" "$CHIP/"
(cd "$2/obj" && llvm-ar x "$SDK/build/librp_asm.a"); cp "$SDK/build/startup.o" "$2/obj/"
AS="arm-none-eabi-as -mcpu=cortex-m33 -mthumb -mimplicit-it=always"
(cd "$SDK" && $AS -I include -o "$2/obj/timer.o" src/timer.S)
for f in cores/cortex-m33/trap chips/rp2350/board chips/rp2350/shim; do $AS -o "$2/obj/tt_${f##*/}.o" "$ROOT/$f.S"; done
llvm-ar rcsD "$CHIP/libticktrace.a" "$2"/obj/*.o
