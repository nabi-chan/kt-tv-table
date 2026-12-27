#!/usr/bin/env python3
"""설치 USB에 넣을 폴더를 만든다.

사용법: make_usb.py --apk SmartFactory.apk --boot <설치 커널> --kernel <내장 저장소용 커널> --system <system.img>
                    --version <글> [--logo <p6 이미지>] [--dist] <출력 폴더>

결과를 MBR + FAT32로 포맷한 16 GB 이상의 USB 메모리 최상위에 그대로 복사한다. 첫 파티션이어야 한다.
  SmartFactory.apk      순정 OS가 실행하는 첫 단계 앱
  kttvboot.img          부트로더가 읽는 설치 커널
  kttv/kernel.img, system.img, logo.img, version.txt, manifest.txt

--dist  배포용. 커널 이미지에 든 제조사 파일(순정 BL31, Wi-Fi board.bin)의 자리를 0으로 비운다. 처음 설치할 때는 앱이 기기에서,
        USB를 다시 만들 때는 USB 만들기 프로그램이 순정 백업에서 꺼내 채운다.
        manifest.txt에는 채운 뒤의 해시와, board.bin이 들어갈 자리(크기 대신)를 적는다. logo.img(KT 로고)는 배포용에 넣지 못하게 막는다.
"""
import argparse
import hashlib
import pathlib
import re
import shutil

HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (HERE / 'installer/facts.h').read_text(), re.M))
BL31_AT, BL31_LEN = int(FACTS['BL31_OFFSET']), int(FACTS['BL31_BYTES'])

# 커널에 내장한 ramdisk의 압축하지 않은 구간에 이 이름이 보인다 (kt-table-tv의 mkramdisk.py --plain)
BOARD_NAME, BOARD_LEN = b'lib/firmware/ath10k/QCA6174/hw3.0/board.bin\0', int(FACTS['BOARD_BYTES'])


def board_at(data):
    """압축하지 않은 board.bin의 자리. 없으면 None (압축된 ramdisk에 든 예전 커널)."""
    name = data.find(BOARD_NAME)
    if name < 0:
        return None
    start = name - 110              # newc cpio 헤더
    at = start + (110 + len(BOARD_NAME) + 3 & ~3)
    if data[start:start + 6] != b'070701' or data.find(BOARD_NAME, name + 1) >= 0 \
            or hashlib.sha256(data[at:at + BOARD_LEN]).hexdigest() != FACTS['BOARD']:
        raise SystemExit('커널 안의 board.bin이 예상과 다르다')
    return at


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(1 << 22):
            result.update(data)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    for name in ('apk', 'boot', 'kernel', 'system', 'version'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--logo')
    parser.add_argument('--dist', action='store_true')
    parser.add_argument('out', type=pathlib.Path)
    args = parser.parse_args()
    if args.dist and args.logo:
        raise SystemExit('배포용에는 로고를 넣지 않는다 (타사 브랜드 자산)')
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit('출력 폴더가 비어 있지 않다: %s' % args.out)
    kttv = args.out / 'kttv'
    kttv.mkdir(parents=True)
    rows = []
    for source, target in ((args.boot, args.out / 'kttvboot.img'), (args.kernel, kttv / 'kernel.img')):
        data = bytearray(pathlib.Path(source).read_bytes())
        if data[:8] != b'ANDROID!' or hashlib.sha256(data[BL31_AT:BL31_AT + BL31_LEN]).hexdigest() != FACTS['BL31']:
            raise SystemExit('부트 이미지가 아니거나 BL31이 예상한 자리에 없다: %s' % source)
        if len(data) > 32 << 20:
            raise SystemExit('32 MiB를 넘는다: %s' % source)
        rows.append((hashlib.sha256(data).hexdigest(), len(data), target.name))
        if target.name == 'kernel.img':
            at = board_at(data)
            if at is not None:
                rows.append((FACTS['BOARD'], at, 'kernel.img:board.bin'))
            elif args.dist:
                raise SystemExit('배포용 커널에는 순정 board.bin이 압축하지 않은 구간에 있어야 한다: %s' % source)
            if args.dist:
                data[at:at + BOARD_LEN] = bytes(BOARD_LEN)
        if args.dist:
            data[BL31_AT:BL31_AT + BL31_LEN] = bytes(BL31_LEN)
        target.write_bytes(data)
    if pathlib.Path(args.kernel).read_bytes().count(b'androidboot.serialno = "CT1105BW0001"') != 1:
        raise SystemExit('내장 저장소용 커널에 시리얼 자리가 없다: %s' % args.kernel)
    with open(args.system, 'rb') as stream:
        if stream.read(1028)[1024:] != b'\xe2\xe1\xf5\xe0':
            raise SystemExit('system 이미지가 erofs가 아니다')
    for source, name in ((args.system, 'system.img'), (args.logo, 'logo.img')):
        if source:
            shutil.copyfile(source, kttv / name)
            rows.append((digest(kttv / name), (kttv / name).stat().st_size, name))
    shutil.copyfile(args.apk, args.out / 'SmartFactory.apk')
    (kttv / 'version.txt').write_text(args.version + '\n')
    (kttv / 'manifest.txt').write_text(''.join('%s %d %s\n' % row for row in rows))
    for row in rows:
        print(*row)


if __name__ == '__main__':
    main()
