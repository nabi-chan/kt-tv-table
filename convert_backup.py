#!/usr/bin/env python3
"""전에 뜬 순정 백업(mmcblk0p1.img ~ p22.img)을 설치 프로그램의 백업 형식으로 바꾼다.

사용법: convert_backup.py <p1~p22 이미지 폴더> <USB의 kttv 폴더>

형식은 installer/installer.c의 "백업" 주석에 있다. 순정 p19와 p20을 이어 붙인 것이 새 p19다.
폴더 이름(기기 번호)은 p3 맨 앞의 MAC 주소를 해시한 값이다. 주소 자체는 출력하지 않는다.
"""
import hashlib
import pathlib
import re
import sys

CHUNK = 64 << 20
HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (HERE / 'installer/facts.h').read_text(), re.M))


def main():
    source = pathlib.Path(sys.argv[1])
    image = lambda n: source / ('mmcblk0p%d.img' % n)
    head = image(2).open('rb').read(0x10000)
    if hashlib.sha256(head).hexdigest() != FACTS['ENV_STOCK']:
        raise SystemExit('p2가 순정이 아니다')
    mac = image(3).open('rb').read(17)
    if not re.fullmatch(rb'([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', mac):
        raise SystemExit('p3의 형식이 예상과 다르다')
    out = pathlib.Path(sys.argv[2]) / 'backup' / hashlib.sha256(mac.lower()).hexdigest()[:12]
    out.mkdir(parents=True)
    rows = ['kttv-backup 1 %s %s' % (FACTS['MODEL'], FACTS['FIRMWARE'])]
    parts = [[n] for n in range(1, 19)] + [[19, 20], [21], [22]]
    for number, sources in enumerate(parts, 1):
        index, pending = 0, b''
        for n in sources:
            with image(n).open('rb') as stream:
                while True:
                    data = stream.read(CHUNK - len(pending))
                    if not data:
                        break
                    pending += data
                    if len(pending) == CHUNK:
                        rows.append(save(out, number, index, pending))
                        index, pending = index + 1, b''
        if pending:
            rows.append(save(out, number, index, pending))
    (out / 'backup.txt').write_text('\n'.join(rows) + '\n')
    print(out, len(rows) - 1, '조각')


def save(out, number, index, data):
    if data.count(0) == len(data):
        return '%d %d %d zero' % (number, index, len(data))
    (out / ('p%02d.%03d' % (number, index))).write_bytes(data)
    return '%d %d %d %s' % (number, index, len(data), hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    main()
