#!/bin/sh
# Temporary: stands in for `ticktrace build` until that exists.
#   build.sh lib SDK_DIR OUT         chip library
#   build.sh fw PACKAGE LIB_DIR OUT  firmware, linked with three different name tables
set -eu
HERE=$(dirname "$(realpath "$0")"); ROOT=$HERE/../..
if [ "$1" = lib ]; then
    make -s -C "$2" build/librp_asm.a build/startup.o
    cd "$3"; mkdir lib; cp "$2/build/startup.o" lib/; (cd lib && llvm-ar x "$2/build/librp_asm.a")
    AS="arm-none-eabi-as -mcpu=cortex-m33 -mthumb -mimplicit-it=always"
    (cd "$2" && $AS -I include -o "$3/lib/timer.o" src/timer.S)
    for f in cores/cortex-m33/trap chips/rp2350/board chips/rp2350/shim; do $AS -o "lib/tt_${f##*/}.o" "$ROOT/$f.S"; done
    llvm-ar rcsD libticktrace.a lib/*.o
    exit
fi
PKG=$2; LIB=$3; mkdir "$4"; OUT=$4
(cd "$PKG" && BLOOD_CPU=-mno-simd128 blood build --release --target wasm32-unknown-unknown --emit ir -o "$OUT/ir")
python3 "${RETARGET:-/home/hkeni/blood-rp2350/retarget.py}" "$OUT/ir" "$OUT/arm"
llvm-link "$OUT"/arm/*.ll -o "$OUT/fw.bc"
opt -passes='internalize,globaldce,default<Oz>,globaldce' -internalize-public-api-list=main,__blood_last_trap "$OUT/fw.bc" -o "$OUT/fw.opt.bc"
llc -O2 -mtriple=thumbv8m.main-none-unknown-eabi -mcpu=cortex-m33 -float-abi=soft -function-sections -data-sections -filetype=obj "$OUT/fw.opt.bc" -o "$OUT/blood.o"
llvm-objcopy --redefine-sym main=blood_main "$OUT/blood.o"
if llvm-nm "$OUT/blood.o" | grep -q "__heap_base"; then ZERO=0x20070000; else ZERO=__bss_end__; fi
table() {  # NAME ID...: each ID is named bloodmcu.tick
    n=$1; shift
    { echo '.section .rodata.tt_fn_names,"a"'; echo '.p2align 2'; echo '.global tt_fn_names'; echo 'tt_fn_names:'
      for id; do echo ".word $id, 1f, 13"; done
      echo '.word 0, 0, 0'; echo '1: .ascii "bloodmcu.tick"'; } > "$OUT/$n.s"
    llvm-mc -triple=thumbv8m.main-none-unknown-eabi -filetype=obj "$OUT/$n.s" -o "$OUT/$n.o"
}
table named 0x11111111 0x47aa1ee5; table othernames 0x11111111
for v in named othernames nonames; do
    T=$OUT/$v.o; [ -f "$T" ] || T=
    ld.lld --defsym=_zero_end=$ZERO --defsym=__heap_base=__bss_end__+8 -T "$ROOT/chips/rp2350/flash.ld" -u _reset -u tt_led_set --gc-sections \
        -o "$OUT/$v.elf" "$OUT/blood.o" ${T:+"$T"} "$LIB/libticktrace.a"
done
