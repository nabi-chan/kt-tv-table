#!/usr/bin/env python3
"""첫 단계 앱의 root 프로세스(Worker)를 순정 백업의 사본으로 시험한다. 기기가 필요 없다.

사용법: worker_test.py <앱 결과 폴더(classes)> <순정 백업 emmc 폴더> <spi-nor-4m.bin> <배포용 USB 폴더> <작업 폴더>
작업 폴더는 백업과 같은 APFS 볼륨에 둔다. 파일을 복제(cp -c)로 만들어 자리를 차지하지 않는다.
경우마다 사본을 새로 만들고 동시에 돌린다.
"""
import concurrent.futures
import hashlib
import pathlib
import subprocess
import sys
import re
import zlib

classes, emmc, spi, usb, work = map(pathlib.Path, sys.argv[1:6])
MIB = 1 << 20
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (pathlib.Path(__file__).parent / '../installer/facts.h').read_text(), re.M))
CMD = 'androidboot.selinux=disabled bootid=2'


def clone(source, target):
    subprocess.run(['cp', '-c', str(source), str(target)], check=True)
    target.chmod(0o644)


def patch(path, offset, data):
    with open(path, 'r+b') as stream:
        stream.seek(offset)
        stream.write(data)


def run(box, mode, name='out.txt'):
    out = box / name
    out.write_text('')
    subprocess.run(['java', '-Dkttv.test.part=%s/p' % box, '-Dkttv.test.cmdline=%s/cmdline' % box,
                    '-Dkttv.test.spi=%s/spi' % box, '-Dkttv.test.board=%s/board' % box, '-Dkttv.test.firmware=' + (box / 'firmware').read_text(), '-cp', str(classes),
                    'net.quber.afactorymode.Worker', mode, str(box / 'usb'), '-', str(out)], check=True)
    return out.read_text()


def state(box):
    return [hashlib.sha256((box / ('p%d' % n)).read_bytes()).hexdigest() for n in (1, 2, 3, 8, 10, 13, 18)]


def case(name, mode, want, change=lambda box: None, written=False, after=lambda box, text: None):
    box = work / name
    (box / 'usb').mkdir(parents=True)
    for n in range(1, 23):
        clone(emmc / ('mmcblk0p%d.img' % n), box / ('p%d' % n))
    clone(spi, box / 'spi')
    with open(emmc / 'mmcblk0p19.img', 'rb') as stream:
        stream.seek(int(FACTS['P19_BOARD_OFFSET']))
        (box / 'board').write_bytes(stream.read(int(FACTS['BOARD_BYTES'])))
    subprocess.run(['cp', '-cR', '%s/' % usb, str(box / 'usb')], check=True)
    (box / 'cmdline').write_text(CMD + '\n')
    (box / 'firmware').write_text('1.0.2160')
    change(box)
    before = state(box)
    text = run(box, mode)
    same = state(box) == before
    assert text.endswith('END %s\n' % want), (name, text)
    assert same != written, (name, '기기에 쓴 것이 예상과 다르다', text)
    after(box, text)
    return name


def armed(box, text):
    env = (box / 'p2').read_bytes()
    stock = (emmc / 'mmcblk0p2.img').read_bytes()
    facts = (pathlib.Path(__file__).parent / '../installer/facts.h').read_text()
    assert hashlib.sha256(env[:0x10000]).hexdigest() in facts and env[0x10000:] == stock[0x10000:]
    misc = (box / 'p10').read_bytes()
    assert misc[:64] == b'boot-kernel'.ljust(32, b'\0') + b'install-success-2'.ljust(32, b'\0')
    assert misc[64:] == (emmc / 'mmcblk0p10.img').read_bytes()[64:]
    rows = [row.split() for row in (box / 'usb/kttv/manifest.txt').read_text().splitlines()]
    assert rows[2][2] == 'kernel.img:board.bin'
    for want, _, image in rows[:2]:
        path = box / 'usb' / image if image == 'kttvboot.img' else box / 'usb/kttv' / image
        assert hashlib.sha256(path.read_bytes()).hexdigest() == want, image
    # 다음 부팅: 부트로더가 p2를 SPI로 옮기고 misc를 지운다. 그 상태로 다시 확인하면 active여야 한다.
    patch(box / 'spi', 0x100000, env[:0x20000])
    patch(box / 'p10', 0, bytes(0x1800))
    (box / 'cmdline').write_text(CMD + ' kttv_env=2 kttv_fs= initrd=0x4000000\n')
    again = run(box, 'check')
    assert again.endswith('END active\n') and '읽지 못했어요' in again, again
    before = state(box)
    assert run(box, 'arm').endswith('END armed\n') and state(box) == before


def middle(box):
    """p2는 바뀌었는데 misc를 쓰기 전에 전원이 나간 상태"""
    run(box, 'arm')
    patch(box / 'p10', 0, bytes(64))


def plain(box, text):
    """통과했으면 사본이 무엇인지 따로 말하지 않는다."""
    assert 'OK 정품 부팅 설정 사본\n' in text and not (box / 'usb/kttv/diag').exists(), text


def slot2(box):
    patch(box / 'spi', 0x200000, (emmc / 'mmcblk0p2.img').read_bytes()[:0x20000])


def forged(box):
    """내용을 바꾸고 CRC와 해시는 맞췄지만 서명은 옛것"""
    data = bytearray((emmc / 'mmcblk0p2.img').read_bytes()[:0x20000])
    data[4:0x10000] = data[4:0x10000].replace(b'bootdelay=0', b'bootdelay=9')
    data[:4] = zlib.crc32(data[4:0x10000]).to_bytes(4, 'little')
    data[0x10050:0x10070] = hashlib.sha256(data[:0x10000]).digest()
    patch(box / 'spi', 0x200000, bytes(data))


def diagnosed(box, text, words):
    """막힌 이유와 원인을 볼 자료가 USB에 남아야 한다."""
    assert words in text and '저장하지 못했어요' not in text, text
    assert words in (box / 'usb/kttv/report.txt').read_text()
    folder, = (box / 'usb/kttv/diag').iterdir()
    assert (folder / 'spi-nor.bin').read_bytes() == (box / 'spi').read_bytes()
    assert (folder / 'p01.bin').read_bytes() == (box / 'p1').read_bytes()[:MIB]
    assert (folder / 'p02.bin').read_bytes() == (box / 'p2').read_bytes()[:MIB]
    assert len((folder / 'info.txt').read_text().splitlines()) == 2 + 22 + 64


CASES = [
    ('ready', 'check', 'ready', lambda b: None, False,
     lambda b, t: list((b / 'usb/kttv/backup').glob('*/spi-nor.bin'))[0]),
    ('arm', 'arm', 'armed', lambda b: (b / 'usb/kttv/job.txt').write_text('restore x\n'), True, armed),
    ('resume', 'arm', 'armed', middle, True),
    ('firmware', 'arm', 'bad', lambda b: (b / 'firmware').write_text('1.0.2070')),
    ('slot1', 'arm', 'bad', lambda b: (b / 'cmdline').write_text('bootid=1\n')),
    ('p1', 'arm', 'bad', lambda b: patch(b / 'p1', 100, b'x')),
    ('p2-env', 'arm', 'bad', lambda b: patch(b / 'p2', 100, b'x')),
    ('p2-sig', 'arm', 'bad', lambda b: patch(b / 'p2', 0x10010, b'x')),
    ('p8-used', 'arm', 'bad', lambda b: patch(b / 'p8', 0, b'x')),
    ('p13', 'arm', 'bad', lambda b: patch(b / 'p13', 4000000, b'x')),
    ('p18', 'arm', 'bad', lambda b: patch(b / 'p18', 9000000, b'x')),
    ('board', 'arm', 'bad', lambda b: patch(b / 'board', 100, b'xx')),
    ('board-missing', 'arm', 'bad', lambda b: (b / 'board').unlink()),
    ('misc', 'arm', 'bad', lambda b: patch(b / 'p10', 0, b'boot-recovery')),
    ('spi-copy', 'check', 'bad', lambda b: patch(b / 'spi', 0x200010, b'x'), False, lambda b, t: diagnosed(b, t, '내용이 깨졌어요')),
    ('spi-empty', 'check', 'bad', lambda b: patch(b / 'spi', 0x200000, b'\xff' * 0x20000), False, lambda b, t: diagnosed(b, t, '비어 있어요')),
    # 두 번째 기기처럼 사본이 다른 슬롯의 정품이면 서명으로 통과한다
    ('spi-slot2', 'check', 'ready', slot2, False, plain),
    ('spi-slot2-arm', 'arm', 'armed', slot2, True, armed),
    ('spi-forged', 'arm', 'bad', forged, False, lambda b, t: diagnosed(b, t, '서명이 맞지 않아요')),
    ('spi-key', 'arm', 'bad', lambda b: (slot2(b), patch(b / 'spi', 0x40, b'x'))),
    ('fastboot', 'arm', 'bad', lambda b: patch(b / 'spi', 0x7000, b'x')),
    ('usb-missing', 'arm', 'bad', lambda b: (b / 'usb/kttv/system.img').unlink()),
    ('usb-corrupt', 'arm', 'bad', lambda b: patch(b / 'usb/kttvboot.img', 5 * MIB, b'xxxx')),
    ('small', 'arm', 'bad', lambda b: (b / 'p22').write_bytes(bytes(MIB))),
]
def together():
    """같은 앱 폴더에서 둘이 같이 뜨면 하나가 기다렸다가 끝난다."""
    box = work / 'ready'
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        texts = [job.result() for job in [pool.submit(run, box, 'check', name) for name in ('a.txt', 'b.txt')]]
    assert all(t.endswith('END ready\n') for t in texts), texts
    assert sum('기다리고 있어요' in t for t in texts) == 1, texts


with concurrent.futures.ThreadPoolExecutor(6) as pool:
    for job in [pool.submit(case, *row) for row in CASES]:
        print('통과', job.result())
together()
print('통과 together')
print('모두 통과:', len(CASES))
