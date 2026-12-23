#!/usr/bin/env python3
"""QEMU 시험용 이미지를 만들고 결과를 확인한다.

disk.py make <순정 백업 emmc 폴더> <출력 디스크>
    순정 백업으로 eMMC를 흉내 낸 8 GiB 디스크를 만든다. p2에는 앱이 넣는 환경변수를, misc에는 0을 둔다
    (앱이 돌고 부트로더가 옮긴 뒤의 상태). 0인 구간은 건너뛰어 자리를 차지하지 않는다.
disk.py usb <폴더> <출력 USB 이미지> <GiB>        MBR + FAT32 이미지를 만들고 폴더를 넣는다
disk.py stock <순정 백업 emmc 폴더> <디스크>       디스크가 순정과 같은지 본다 (misc는 전환 명령이 있어야 한다)
disk.py installed <순정 백업 emmc 폴더> <디스크> <USB 폴더>   설치가 맞게 됐는지 본다
"""
import hashlib
import os
import pathlib
import re
import struct
import subprocess
import sys
import zlib

MIB = 1 << 20
SIZES = [1, 1, 2, 8, 8, 20, 20, 40, 40, 20, 1, 300, 40, 40, 40, 800, 40, 40, 800, 800, 32]
START = [sum(SIZES[:i]) * MIB for i in range(23)]
HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (HERE / '../installer/facts.h').read_text(), re.M))


def ours(stock):
    """앱의 Worker.environment와 같은 결과를 따로 만든다. 서로 견주려고 kt-table-tv 저장소의 스크립트를 쓴다."""
    import tempfile
    tools = pathlib.Path(os.environ.get('KT_TABLE_TV') or HERE.parents[1] / 'kt-table-tv') / 'tools'
    with tempfile.TemporaryDirectory() as box:
        a, b, c = (os.path.join(box, n) for n in 'abc')
        open(a, 'wb').write(stock)
        run = lambda *args: subprocess.run([sys.executable, *args], check=True, stdout=subprocess.DEVNULL)
        run(tools / 'probe-app/make_env.py', a, b, 'kttv_env=2', 'redirect', 'usbboot')
        run(tools / 'emmc-install/make_emmc_env.py', b, c)
        return open(c, 'rb').read()


def blocks(path):
    with open(path, 'rb') as stream:
        at = 0
        while data := stream.read(4 * MIB):
            yield at, data
            at += len(data)


def make(emmc, out):
    with open(out, 'wb') as disk:
        disk.truncate(8 << 30)
        for n in range(1, 23):
            for at, data in blocks(emmc / ('mmcblk0p%d.img' % n)):
                if n == 2 and at == 0:
                    data = ours(data[:0x10000]) + data[0x10000:]
                if data.count(0) != len(data):
                    disk.seek(START[n - 1] + at)
                    disk.write(data)


def differs(disk, n, path):
    for at, data in blocks(path):
        disk.seek(START[n - 1] + at)
        if disk.read(len(data)) != data:
            return True
    return False


def stock(emmc, disk):
    for n in range(1, 23):
        if n != 10 and differs(disk, n, emmc / ('mmcblk0p%d.img' % n)):
            raise SystemExit('p%d가 순정과 다르다' % n)
    disk.seek(START[9])
    misc = disk.read(20 * MIB)
    original = (emmc / 'mmcblk0p10.img').read_bytes()
    assert misc[:64] == b'boot-kernel'.ljust(32, b'\0') + b'install-success-2'.ljust(32, b'\0') and misc[64:] == original[64:]
    print('순정과 같다 (misc에는 전환 명령)')


def installed(emmc, disk, usb):
    logo = usb / 'kttv/logo.img'
    if logo.exists():       # 로고 뒤쪽은 순정 그대로여야 한다
        want = bytearray((emmc / 'mmcblk0p6.img').read_bytes())
        want[:logo.stat().st_size] = logo.read_bytes()
        disk.seek(START[5])
        assert disk.read(len(want)) == want, '로고(p6)가 다르다'
        print('로고가 맞다')
    for n in (1, 3, 4, 5, *(() if logo.exists() else (6,)), 7, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18):
        if differs(disk, n, emmc / ('mmcblk0p%d.img' % n)):
            raise SystemExit('건드리면 안 되는 p%d가 바뀌었다' % n)
    disk.seek(START[1])
    assert hashlib.sha256(disk.read(0x10000)).hexdigest() == FACTS['ENV_OURS']
    assert not differs(disk, 19, usb / 'kttv/system.img'), 'system이 다르다'
    source = (usb / 'kttv/kernel.img').read_bytes()
    disk.seek(START[7])
    kernel = disk.read(len(source))
    mac = (emmc / 'mmcblk0p3.img').open('rb').read(17).lower()
    serial = b'CT1105' + hashlib.sha256(mac).hexdigest()[:6].upper().encode()
    at = int(FACTS['BL31_OFFSET']) + int(FACTS['BL31_BYTES'])
    header = kernel[at:at + 64]
    size = struct.unpack_from('>I', header, 12)[0]
    assert kernel.count(b'androidboot.serialno = "%s"' % serial) == 1 and len(kernel) == len(source)
    assert zlib.crc32(kernel[at + 64:at + 64 + size]) == struct.unpack_from('>I', header, 24)[0]
    assert zlib.crc32(header[:4] + bytes(4) + header[8:]) == struct.unpack_from('>I', header, 4)[0]
    # 시리얼과 CRC 두 개 말고는 원본과 같아야 한다
    changed = [i for i in range(len(source)) if source[i] != kernel[i]]
    place = source.index(b'"CT1105BW0001"') + 1
    assert all(place <= i < place + 12 or at + 4 <= i < at + 8 or at + 24 <= i < at + 28 for i in changed), len(changed)
    for n, label in ((21, b'kttv_metadata'), (22, b'kttv_userdata')):
        disk.seek(START[n - 1] + 1024)
        block = disk.read(1024)
        assert block[56:58] == b'\x53\xef' and block[120:136].rstrip(b'\0') == label, n
    print('설치 결과가 맞다. 시리얼은 기기 번호에서 나온 값')


def usb_image(folder, out, gib):
    with open(out, 'wb') as disk:
        disk.truncate(int(gib) << 30)
    subprocess.run(['sfdisk', '-q', out], input=b'label: dos\nstart=2048, type=c\n', check=True)
    subprocess.run(['mkfs.vfat', '-F', '32', '-n', 'KTTV', '--offset', '2048', out, str((int(gib) << 20) - 1024)],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['mcopy', '-s', '-i', out + '@@1M', *map(str, pathlib.Path(folder).iterdir()), '::'], check=True)


if __name__ == '__main__':
    verb = sys.argv[1]
    if verb == 'make':
        make(pathlib.Path(sys.argv[2]), sys.argv[3])
    elif verb == 'usb':
        usb_image(*sys.argv[2:5])
    elif verb == 'stock':
        stock(pathlib.Path(sys.argv[2]), open(sys.argv[3], 'rb'))
    elif verb == 'installed':
        installed(pathlib.Path(sys.argv[2]), open(sys.argv[3], 'rb'), pathlib.Path(sys.argv[4]))
