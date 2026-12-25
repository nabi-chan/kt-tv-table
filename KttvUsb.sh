#!/bin/sh
# 테이블TV 설치 USB 만들기 실행기 (macOS).
#
#   curl -fsSL @LATEST@/KttvUsb.sh | sh
#
# 1. 고정한 Python(약 30 MB)과 앱(kttv-usb.pyz)을 OS 임시 폴더의 kttv-usb/에 받는다(SHA-256 확인).
# 2. 창을 띄우고 끝난다. 창의 출력은 그 폴더의 gui.log에 남는다. 설치 파일은 창에서 받는다.
#
# 이 파일은 틀이다. @로 둘러싼 자리는 pack.py가 릴리스를 만들 때 채운다.
# 환경 변수: KTTV_USB_BASE(릴리스 대신 쓸 주소, file:// 가능), KTTV_USB_TEMP(임시 폴더), KTTV_USB_NO_GUI=1(준비만 하고 창은 안 띄움)
set -u

BASE=${KTTV_USB_BASE:-@BASE@}
APP_SHA=@APP_SHA@
PY_VERSION=@PY_VERSION@

fail() { printf '%s\n' "$1" >&2; exit 1; }
sha256_of() { shasum -a 256 "$1" | cut -d' ' -f1; }
fetch() { # fetch 주소 파일 SHA256 이름
    curl -fL --retry 3 -sS -o "$2.part" "$1" || fail "$4을(를) 받지 못했어요: $1"
    if [ "$(sha256_of "$2.part")" != "$3" ]; then
        rm -f "$2.part"
        fail "받은 $4의 SHA-256이 달라요. 다시 실행해 주세요."
    fi
    mv "$2.part" "$2"
}

# 파이프로 받다가 끊겨도 반만 실행되지 않게 전체를 함수로 감싼다.
main() {
    [ "$(uname -s)" = Darwin ] || fail "macOS에서만 돌아요. Windows에서는 PowerShell용 명령을 쓰세요."
    case $(uname -m) in
        arm64) PY_URL=@PY_URL_macos-arm64@ PY_SHA=@PY_SHA_macos-arm64@ ;;
        x86_64) PY_URL=@PY_URL_macos-x64@ PY_SHA=@PY_SHA_macos-x64@ ;;
        *) fail "지원하지 않는 Mac이에요: $(uname -m)" ;;
    esac
    TEMP_ROOT=${KTTV_USB_TEMP:-$(printf '%s' "${TMPDIR:-/tmp}" | sed 's:/*$::')/kttv-usb}
    PY_HOME=$TEMP_ROOT/python-$PY_VERSION
    APP=$TEMP_ROOT/kttv-usb.pyz
    mkdir -p "$TEMP_ROOT" || fail "임시 폴더를 만들지 못했어요: $TEMP_ROOT"

    if [ ! -x "$PY_HOME/bin/python3" ] || [ "$(cat "$PY_HOME/.sha256" 2>/dev/null)" != "$PY_SHA" ]; then
        echo "Python을 받고 있어요 (약 30 MB)."
        fetch "$PY_URL" "$TEMP_ROOT/python.tar.gz" "$PY_SHA" Python
        rm -rf "$PY_HOME" "$TEMP_ROOT/unpack"
        mkdir "$TEMP_ROOT/unpack" && tar -xzf "$TEMP_ROOT/python.tar.gz" -C "$TEMP_ROOT/unpack" || fail "Python을 풀지 못했어요."
        printf '%s\n' "$PY_SHA" >"$TEMP_ROOT/unpack/python/.sha256"
        mv "$TEMP_ROOT/unpack/python" "$PY_HOME" || fail "Python을 옮기지 못했어요."
        rm -rf "$TEMP_ROOT/unpack" "$TEMP_ROOT/python.tar.gz"
    fi
    [ -f "$APP" ] && [ "$(sha256_of "$APP")" = "$APP_SHA" ] || fetch "$BASE/kttv-usb.pyz" "$APP" "$APP_SHA" "앱"

    if [ "${KTTV_USB_NO_GUI:-}" = 1 ]; then echo "준비했어요. 창은 띄우지 않아요."; exit 0; fi
    export KTTV_USB_TEMP="$TEMP_ROOT"      # KTTV_USB_BASE는 준 사람이 있을 때만 앱에 전해진다. 없으면 앱이 최신 릴리스를 찾는다
    nohup "$PY_HOME/bin/python3" "$APP" >"$TEMP_ROOT/gui.log" 2>&1 </dev/null &
    echo "창을 띄웠어요. 이 터미널은 닫아도 돼요. (기록: $TEMP_ROOT/gui.log)"
}
main
