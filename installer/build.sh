#!/usr/bin/env bash
# USB 설치 프로그램과 정적 mke2fs를 만든다. arm64 Linux(kttv-arm64)에서 실행한다.
# 사용법: build.sh <결과 폴더>
# 그다음 kt-table-tv 저장소의 tools/kernel/build.sh installer가 결과를 커널에 넣는다 (INSTALLER_OUT=<결과 폴더>).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:?결과 폴더}"
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"
CC="${CC:-aarch64-linux-gnu-gcc}"
E2_VERSION=1.47.2
E2_SHA256=08242e64ca0e8194d9c1caad49762b19209a06318199b63ce74ae4ef2d74e63c

# mke2fs. 데이터 영역을 Android와 같은 설정(mke2fs.conf, AOSP의 것)으로 만든다.
if [ ! -x "$OUT/mke2fs" ]; then
  W="$OUT/e2fsprogs"; mkdir -p "$W"
  TAR="$W/e2fsprogs-$E2_VERSION.tar.xz"
  [ -f "$TAR" ] || curl -fsSL -o "$TAR" "https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v$E2_VERSION/e2fsprogs-$E2_VERSION.tar.xz"
  echo "$E2_SHA256  $TAR" | sha256sum -c - >/dev/null || { echo "e2fsprogs 해시가 다르다"; sha256sum "$TAR"; exit 1; }
  tar -C "$W" -xf "$TAR"
  mkdir -p "$W/build"
  (cd "$W/build" && "../e2fsprogs-$E2_VERSION/configure" --host=aarch64-linux-gnu CC="$CC" CFLAGS="-Os" LDFLAGS="-static" \
     --disable-nls --disable-fuse2fs --disable-uuidd --disable-debugfs --disable-imager --disable-resizer --disable-defrag \
     --without-libarchive --enable-libuuid --enable-libblkid >configure.log 2>&1 && make -j"$(nproc)" libs >make.log 2>&1 && make -C misc mke2fs >>make.log 2>&1) \
     || { tail -20 "$W/build/"*.log; exit 1; }
  aarch64-linux-gnu-strip -o "$OUT/mke2fs" "$W/build/misc/mke2fs"
fi
file "$OUT/mke2fs" | grep -q "statically linked" || { echo "mke2fs가 정적이 아니다"; exit 1; }
cp "$HERE/mke2fs.conf" "$OUT/mke2fs.conf"

python3 "$HERE/gen_font.py" --check "$HERE/font.bin"
"$CC" -static -O2 -g0 -Wall -Wextra -Wno-format-truncation -Wno-missing-field-initializers -Wa,-I"$HERE" -I"$HERE" -o "$OUT/installer" "$HERE/installer.c" "$HERE/font.S"
aarch64-linux-gnu-strip "$OUT/installer"
ls -l "$OUT/installer" "$OUT/mke2fs"
