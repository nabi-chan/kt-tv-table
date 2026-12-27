#!/usr/bin/env python3
"""배포용 USB 폴더에 배포할 수 없는 것이 들어 있는지 본다. 하나라도 있으면 실패한다. Linux에서 실행한다.

사용법: check_dist.py <USB 폴더> <system.img를 읽기 전용으로 마운트한 폴더> <순정 /system 백업 폴더>
  마운트: sudo mount -t erofs -o ro,loop <USB 폴더>/kttv/system.img <폴더>   (sudo로 실행해야 모든 파일을 읽는다)

보는 것:
  1. 순정 /system에 있던 파일과 내용이 같은 파일 (이름을 바꿨어도 찾는다). PUBLIC은 AOSP에도 있는 파일이라 뺀다
  2. GApps, Widevine, KT 부팅 화면 (이름과 해시)
  3. 커널 이미지 두 개의 순정 BL31, 내장 ramdisk(압축한 구간과 압축하지 않은 구간) 안의 1번 파일
  4. USB에 남은 백업·기록·로고 (기기 고유값이 들어 있다)
APK와 APEX 안은 열어 보지 않는다. 이름과 전체 해시로만 본다.
"""
import hashlib
import os
import pathlib
import re
import sys
import zlib

HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (HERE / 'installer/facts.h').read_text(), re.M))
NAMES = re.compile(r'widevine|com\.google\.android\.(gms|gmssystem|gsf|tv|katniss|feedback)|GmsCore|Phonesky|PrebuiltGms|GoogleServicesFramework|'
                   r'AndroidMediaShell|AtvRemoteService|kttv/bootanim\.bin', re.I)
KNOWN = {
    'fa1af283d3dab5ad8aa0d7643233002d90a771a76f34207a1e193663b7f0fb4e': 'KT 부팅 화면 (bootanim.bin)',
    '0eb01543628055d77638cdc65b3f0d98aab6fc40a96272c7a216091a374ee1e7': 'KT 부팅 화면 (bootanimation.zip)',
    'd5f36c0da3d5af782cd580227110b007fd21c3b3c25448af3e67c8652b60d82a': 'Widevine APEX',
}
PUBLIC = re.compile(r'(usr/keylayout/(Vendor_\w+|AVRCP)\.kl|usr/share/bmd/\w+\.bmd|etc/security/cacerts/\w+\.0|etc/permissions/android\.[\w.]+\.xml)$')
SMALL = 64      # 이보다 작은 파일은 우연히 같을 수 있다


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(1 << 22):
            result.update(data)
    return result.hexdigest()


def files(root):
    for folder, _, names in os.walk(root):
        for name in names:
            path = pathlib.Path(folder, name)
            if path.is_file() and not path.is_symlink():
                yield path


def cpio(data):
    """newc cpio의 (이름, 내용)."""
    at = 0
    while data[at:at + 6] == b'070701':
        field = [int(data[at + 6 + 8 * i:at + 14 + 8 * i], 16) for i in range(13)]
        name = data[at + 110:at + 110 + field[11] - 1].decode()
        body = (at + 110 + field[11] + 3) & ~3
        if name == 'TRAILER!!!':
            return
        yield name, data[body:body + field[6]]
        at = (body + field[6] + 3) & ~3


def ramdisk(image):
    """커널에 내장된 gzip cpio를 푼다."""
    at = image.find(b'\x1f\x8b\x08')
    while at >= 0:
        try:
            data = zlib.decompressobj(31).decompress(image[at:])
            if data[:6] == b'070701':
                return data
        except zlib.error:
            pass
        at = image.find(b'\x1f\x8b\x08', at + 1)
    raise SystemExit('커널에서 내장 ramdisk를 찾지 못했다')


def main():
    usb, system, stock = map(pathlib.Path, sys.argv[1:4])
    known = dict(KNOWN)
    for path in files(stock):
        if path.stat().st_size >= SMALL and not PUBLIC.match(str(path.relative_to(stock))):
            known.setdefault(digest(path), '순정 파일 (%s)' % path.relative_to(stock))
    if len(known) < 100:
        raise SystemExit('순정 /system 백업이 비어 있는 것 같다: %s' % stock)
    bad, count = [], 0

    def check(where, name, value):
        if NAMES.search(name):
            bad.append('%s:%s  배포하지 않는 구성 요소' % (where, name))
        elif value in known:
            bad.append('%s:%s  %s' % (where, name, known[value]))

    for path in files(system):
        count += 1
        check('system', str(path.relative_to(system)), digest(path))
    if count < 1000:
        raise SystemExit('system 이미지의 파일이 %d개뿐이다. 마운트를 확인할 것' % count)
    for path in (usb / 'kttvboot.img', usb / 'kttv/kernel.img'):
        image = path.read_bytes()
        at, size = int(FACTS['BL31_OFFSET']), int(FACTS['BL31_BYTES'])
        if any(image[at:at + size]):
            bad.append('%s  순정 BL31 자리가 비어 있지 않다' % path.name)
        front = re.search(rb'070701[0-9a-f]{104}', image)       # 압축하지 않은 구간의 첫 헤더
        plain = list(cpio(image[front.start():])) if front else []
        if path.name == 'kernel.img' and not any(name.endswith('/board.bin') and not any(data) for name, data in plain):
            bad.append('kernel.img  board.bin 자리가 비어 있지 않거나 없다')
        for name, data in plain + list(cpio(ramdisk(image))):
            count += 1
            if len(data) >= SMALL:
                check(path.name, name, hashlib.sha256(data).hexdigest())
    allowed = {'SmartFactory.apk', 'kttvboot.img', 'kttv/kernel.img', 'kttv/system.img', 'kttv/version.txt', 'kttv/manifest.txt'}
    bad += ['%s  배포용 USB에 있으면 안 되는 파일' % name for name in
            sorted(str(p.relative_to(usb)) for p in files(usb)) if name not in allowed]
    print('파일 %d개를 순정 파일 %d개와 비교했다' % (count, len(known)))
    print('\n'.join(bad) or '배포할 수 없는 것을 찾지 못했다')
    sys.exit(bool(bad))


if __name__ == '__main__':
    main()
