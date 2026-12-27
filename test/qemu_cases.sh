#!/usr/bin/env bash
# 설치 프로그램의 QEMU 시험. kttv-arm64에서 실행한다.
# 사용법: qemu_cases.sh <QEMU용 Image> <작업 폴더> <순정 백업 emmc 폴더> <USB 폴더> <경우>...
#   작업 폴더에는 disk.py가 만든 disk0.img(순정 + 우리 환경변수)와 usb0.img가 있어야 한다.
#   경우마다 이미지를 복제해서 쓰므로 여러 경우를 동시에 돌려도 된다. install을 먼저 돌려야 나머지 일부가 쓸 사본이 생긴다.
# 버튼 자리는 ui.h의 ask()가 정한다: 가로 140~1780을 나누고 세로 830~960.
set -euo pipefail
IMAGE=$1 W=$2 EMMC=$3 USBDIR=$4; shift 4
HERE="$(cd "$(dirname "$0")" && pwd)"
LAST=tap:1380,895                         # 확인 화면의 오른쪽 버튼
STOCK_INSTALL=tap:400,895 STOCK_MIDDLE=tap:960,895      # 가운데는 백업이 없으면 백업, 있으면 복원
OURS_UPDATE=tap:320,895 OURS_FRESH=tap:740,895 OURS_RESTORE=tap:1160,895
box() { rm -rf "${W:?}/$1"; mkdir -p "$W/$1"; cp --reflink=auto "$W/$2" "$W/$1/disk.img"; cp --reflink=auto "$W/$3" "$W/$1/usb.img"; }
qemu() { local n=$1; shift; python3 -u "$HERE/qemu.py" "$IMAGE" "$W/$n/disk.img" "$W/$n/usb.img" "$W/$n" "$@" || exit 1; }
installed() { python3 "$HERE/disk.py" installed "$EMMC" "$W/$1/disk.img" "$USBDIR"; }
same() { cmp "$W/$1/disk.img" "$W/$2" && echo "기기에 쓴 것이 없다" || exit 1; }
poke() { printf 'KTTVBAD!' | dd of="$1" bs=1 seek="$2" conv=notrunc status=none; }

run() {
  case $1 in
    install)      # 순정에서 처음 설치. 끝난 상태를 다른 경우가 쓰게 남긴다
      box $1 disk0.img usb0.img
      qemu $1 wait:"page: 기가지니" shot:menu $STOCK_INSTALL wait:"page: LineageOS" shot:confirm $LAST \
        wait:"step: 순정 시스템을" sleep:3 shot:backup wait:"backup complete" wait:"p8 <-" wait:"page: 설치가 끝났어요" shot:done unplug reboot
      installed $1; cp --reflink=auto "$W/$1/disk.img" "$W/disk1.img"; cp --reflink=auto "$W/$1/usb.img" "$W/usb1.img" ;;
    backup)       # 백업만. 도중에 전원이 나갔다가 이어서. 기기는 그대로고, 다음에 켜면 같은 자리가 복원이 된다
      box $1 disk0.img usb0.img
      qemu $1 wait:"page: 기가지니" $STOCK_MIDDLE wait:"page: 순정 시스템을 백업할까요" shot:confirm $LAST wait:"step: 순정 시스템을" sleep:15 shot:work kill
      qemu $1 wait:"resume backup" wait:"backup complete" wait:"page: 백업이 끝났어요" shot:done unplug reboot; same $1 disk0.img
      qemu $1 wait:"page: 기가지니" sleep:1 shot:menu $STOCK_MIDDLE wait:"page: 순정으로 되돌릴까요" tap:540,895 wait:"page: 기가지니" key:up sleep:1 key:ret wait:"page: 바꾼 것이" unplug reboot; same $1 disk0.img ;;
    cancel)       # 메뉴만 보고 끝낸다. 터치 대신 키로 고른다
      box $1 disk0.img usb0.img
      qemu $1 wait:"page: 기가지니" key:up sleep:1 shot:focus key:ret wait:"page: 바꾼 것이" unplug reboot
      same $1 disk0.img ;;
    badkernel)    # 서명된 순정 커널이 다르면 멈춘다
      box $1 disk0.img usb0.img; poke "$W/$1/disk.img" $(((1421 << 20) + 5000)); cp --reflink=auto "$W/$1/disk.img" "$W/$1/before.img"
      qemu $1 wait:"FAIL: 지원하지 않는" shot:fail; same $1 $1/before.img ;;
    badusb)       # USB의 system.img가 깨졌으면 아무것도 쓰기 전에 멈춘다
      box $1 disk0.img usb0.img
      poke "$W/$1/usb.img" "$(python3 - "$W/$1/usb.img" "$USBDIR/kttv/system.img" <<'PY'
import mmap, sys
part = open(sys.argv[2], 'rb').read(3 << 20)[2 << 20:]
with open(sys.argv[1], 'rb') as f:
    print(mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ).find(part))
PY
)"
      qemu $1 wait:"page: 기가지니" $STOCK_INSTALL wait:"page: LineageOS" $LAST wait:"FAIL: USB의 system.img" shot:fail; same $1 disk0.img ;;
    cut-backup)   # 백업하다가 전원이 나감 → 이어서 설치까지
      box $1 disk0.img usb0.img
      qemu $1 wait:"page: 기가지니" $STOCK_INSTALL wait:"page: LineageOS" $LAST wait:"step: 순정 시스템을" sleep:25 kill
      same $1 disk0.img
      qemu $1 wait:"resume install" wait:"backup complete" wait:"page: 설치가 끝났어요" unplug reboot; installed $1 ;;
    cut-system)   # system을 쓰다가 전원이 나감 → 이어서
      box $1 disk0.img usb1.img
      qemu $1 wait:"page: 기가지니" $STOCK_INSTALL wait:"page: LineageOS" $LAST wait:"step: 시스템을" sleep:6 kill
      qemu $1 wait:"resume install" wait:"page: 설치가 끝났어요" unplug reboot; installed $1 ;;
    update)       # 데이터를 남기는 업데이트. p20, p21이 그대로인지 본다
      box $1 disk1.img usb1.img; poke "$W/$1/disk.img" $(((1470 << 20))); poke "$W/$1/disk.img" $((3500 << 20))
      dd if="$W/$1/disk.img" of="$W/$1/data0" bs=1M skip=3061 count=600 status=none
      qemu $1 wait:"page: 기가지니" shot:menu $OURS_UPDATE wait:"page: 업데이트할까요" $LAST wait:"page: 설치가 끝났어요" unplug reboot
      dd if="$W/$1/disk.img" of="$W/$1/data1" bs=1M skip=3061 count=600 status=none
      cmp "$W/$1/data0" "$W/$1/data1" && installed $1 && echo "데이터 그대로" ;;
    switch)       # USB의 것이 다른 종류(TV와 태블릿)면 업데이트가 눌리지 않는다. 처음부터 설치는 된다
      box $1 disk1.img usb1.img
      qemu $1 wait:"page: 기가지니" sleep:1 shot:menu $OURS_UPDATE sleep:2 shot:still $OURS_FRESH wait:"page: 처음부터 설치할까요" $LAST \
        wait:"p8 <-" wait:"page: 설치가 끝났어요" unplug reboot
      installed $1 ;;
    switch-job)   # 종류가 다른 USB로 바뀐 채 끊긴 업데이트를 이어서 하려 하면 아무것도 쓰지 않고 멈춘다
      box $1 disk1.img usbjob.img
      qemu $1 wait:"resume update" wait:"FAIL: 설치된 LineageOS와" shot:fail; same $1 disk1.img ;;
    restore)      # 순정 복원. 도중에 전원이 나갔다가 이어서
      box $1 disk1.img usb1.img
      qemu $1 wait:"page: 기가지니" $OURS_RESTORE wait:"page: 순정으로" shot:confirm $LAST wait:"step: 순정 시스템을" sleep:8 kill
      qemu $1 wait:"resume restore" wait:"restore complete" wait:"page: 순정으로 되돌렸어요" shot:done unplug reboot
      python3 "$HERE/disk.py" stock "$EMMC" "$W/$1/disk.img" ;;
    fullusb)      # USB에 백업할 자리가 없으면 멈춘다
      box $1 disk0.img usbsmall.img
      qemu $1 wait:"page: 기가지니" $STOCK_INSTALL wait:"page: LineageOS" $LAST wait:"FAIL: USB의 남은 공간" shot:fail; same $1 disk0.img ;;
    restore-again) # restore가 끊긴 상태에서 한 번 더 이어서
      qemu restore wait:"resume restore" wait:"restore complete" wait:"page: 순정으로 되돌렸어요" shot:done unplug reboot
      python3 "$HERE/disk.py" stock "$EMMC" "$W/restore/disk.img" ;;
    *) echo "모르는 경우: $1"; return 1 ;;
  esac
}
# &&로 이으면 run 안에서는 set -e가 듣지 않는다. 그래서 qemu와 same이 직접 끝낸다.
for c in "$@"; do ( ( run "$c" ) && echo "PASS $c" || echo "FAIL $c" ) > "$W/$c.log" 2>&1 & done
wait
grep -hE '^(PASS|FAIL) ' $(printf "$W/%s.log " "$@")
