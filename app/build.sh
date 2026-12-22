#!/usr/bin/env bash
# USB 설치의 첫 단계 앱(SmartFactory.apk)을 만든다. macOS에서 실행한다 (맥 스튜디오).
# 사용법: build.sh <결과 폴더>
# AOSP 5.1.1 공개 platform 테스트 키로 v1 서명한다. 순정 OS가 USB의 앱을 실행해 주는 조건이다 (docs/research/secure-boot.md).
#   SDK       Android SDK (platforms/android-22, build-tools, ndk)
#   KTT_ROOT  ktt 저장소. SPI 읽기 코드를 쓴다
#   KEYS      platform.pk8, platform.x509.pem이 있는 폴더. 없으면 AOSP에서 받는다
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:?결과 폴더}"; mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"
BUILD="${BUILD:-/Volumes/eunsol.chan/kt-table-tv-build}"
SDK="${SDK:-$BUILD/tools/android-sdk}"
BT="${BUILD_TOOLS:-$SDK/build-tools/36.0.0}"
JAR="$SDK/platforms/android-22/android.jar"
NDK_BIN="${NDK_BIN:-$SDK/ndk/29.0.14206865/toolchains/llvm/prebuilt/darwin-x86_64/bin}"
KTT="${KTT_ROOT:-$BUILD/src/ktt}/hardware/panel-app/native"
KEYS="${KEYS:-$OUT/keys}"
AOSP='https://android.googlesource.com/platform/build/+/refs/tags/android-5.1.1_r38/target/product/security'
rm -rf "$OUT/classes" "$OUT/dex" "$OUT/gen" "$OUT/native"
mkdir -p "$OUT/classes" "$OUT/dex" "$OUT/gen/net/quber/afactorymode" "$OUT/native/lib/armeabi-v7a" "$KEYS"

fetch() {
  [ -f "$KEYS/$1" ] || curl -fsSL "$AOSP/$1?format=TEXT" | base64 -d > "$KEYS/$1"
  echo "$2  $KEYS/$1" | shasum -a 256 -c - >/dev/null
}
fetch platform.pk8 1ad8ef556870edb70f69a9d3c112544c07de5162ba440d84d33f8bb0c5962875
fetch platform.x509.pem 9837de028f460c35cc8d3fa45f14eecce30f6fbfe4b93d399aef1acb80c20d14

# SPI 읽기용 네이티브 라이브러리. tools/probe-app/build.sh와 같다: ktt(MIT, 029c321)의 소스에서 모델 검사 문자열만 바꾼다.
echo "6c49148aa1b7bf6562c0ba2b4dcfeea38d0495704733bb848a21cfbdc2e23169  $KTT/spi_identity.c" | shasum -a 256 -c - >/dev/null
sed 's/"ro.product.model", "CT1105_SB"/"ro.product.model", "CT1105_BW"/' "$KTT/spi_identity.c" > "$OUT/native/spi_identity.c"
[ "$(diff "$KTT/spi_identity.c" "$OUT/native/spi_identity.c" | grep -c '^[<>]')" = 2 ]
"$NDK_BIN/clang" --target=armv7a-linux-androideabi22 -std=c11 -O2 -marm -shared -fPIC -fvisibility=hidden \
  -fstack-protector-strong -Wall -Wextra -Werror -Wl,--no-undefined -Wl,-z,relro,-z,now -Wl,--hash-style=both \
  -Wl,--pack-dyn-relocs=none -Wl,-soname,libhome_panel_spi.so \
  "$OUT/native/spi_identity.c" -o "$OUT/native/lib/armeabi-v7a/libhome_panel_spi.so"

# 기준값은 installer/facts.h 한 곳에만 둔다. 거기서 Facts.java를 만든다.
python3 -I - "$HERE/../installer/facts.h" > "$OUT/gen/net/quber/afactorymode/Facts.java" <<'PY'
import re, sys
print('package net.quber.afactorymode;\n/** build.sh가 installer/facts.h에서 만든다. 손으로 고치지 않는다. */\nfinal class Facts {')
for name, value in re.findall(r'^#define FACT_(\w+) (.+)$', open(sys.argv[1], encoding='utf-8').read(), re.M):
    print('    static final %s %s = %s;' % (('String', name, value) if value.startswith('"') else ('int', name, value)))
print('}')
PY

javac -Xlint:-options -encoding UTF-8 -source 8 -target 8 -bootclasspath "$JAR" \
  -d "$OUT/classes" $(find "$HERE/src" "$OUT/gen" -name '*.java')
java -cp "$BT/lib/d8.jar" com.android.tools.r8.D8 --release --min-api 21 --lib "$JAR" \
  --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
rm -f "$OUT/unsigned.apk"
"$BT/aapt" package -f -M "$HERE/AndroidManifest.xml" -I "$JAR" -F "$OUT/unsigned.apk"
(cd "$OUT/dex" && zip -q "$OUT/unsigned.apk" classes.dex)
(cd "$OUT/native" && zip -q "$OUT/unsigned.apk" lib/armeabi-v7a/libhome_panel_spi.so)
"$BT/zipalign" -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
java -jar "$BT/lib/apksigner.jar" sign --key "$KEYS/platform.pk8" --cert "$KEYS/platform.x509.pem" \
  --min-sdk-version 21 --v1-signing-enabled true --v2-signing-enabled false \
  --v3-signing-enabled false --v4-signing-enabled false --out "$OUT/SmartFactory.apk" "$OUT/aligned.apk"
java -jar "$BT/lib/apksigner.jar" verify --min-sdk-version 21 --max-sdk-version 22 "$OUT/SmartFactory.apk"
rm -f "$OUT/unsigned.apk" "$OUT/aligned.apk" "$OUT/SmartFactory.apk.idsig"
shasum -a 256 "$OUT/SmartFactory.apk"
