#!/usr/bin/env python3
"""빈 커널 이미지를 순정 백업으로 채우는 시험.

사용법: test/stock_test.py [<배포용 USB 폴더> <순정 백업이 든 폴더(backup.txt가 있는 곳)>...]
인자를 주면 진짜 이미지를 진짜 백업으로 채워 manifest.txt의 해시와 맞는지도 본다.
"""
import hashlib
import pathlib
import re
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from kttv_usb import stock  # noqa: E402
from kttv_usb.disks import DiskError  # noqa: E402

FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$', (HERE / '../installer/facts.h').read_text('utf-8'), re.M))
REAL = [pathlib.Path(arg) for arg in sys.argv[1:]]
del sys.argv[1:]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class StockTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='kttv-stock-test.'))
        self.addCleanup(shutil.rmtree, self.root)
        self.saved = stock.BL31, stock.BOARD
        self.addCleanup(lambda: (setattr(stock, 'BL31', self.saved[0]), setattr(stock, 'BOARD', self.saved[1])))

    def test_facts(self):
        for name in ('BL31', 'BL31_BYTES', 'BL31_OFFSET', 'P18_BL31_OFFSET', 'BOARD', 'BOARD_BYTES', 'P19_BOARD_OFFSET'):
            self.assertEqual(str(getattr(stock, name)), FACTS[name], name)

    def backup(self, at):
        """가짜 백업. at은 p19 안에서 board.bin이 놓인 자리다."""
        bl31, board = (hashlib.shake_128(seed).digest(size) for seed, size in ((b'bl31', stock.BL31_BYTES), (b'board', stock.BOARD_BYTES)))
        stock.BL31, stock.BOARD = sha(bl31), sha(board)
        folder = self.root / 'kttv/backup/abc'
        folder.mkdir(parents=True)
        (folder / 'p18.000').write_bytes(bytes(stock.P18_BL31_OFFSET) + bl31)
        with open(folder / ('p19.%03d' % (at // stock.CHUNK)), 'wb') as stream:
            stream.seek(at % stock.CHUNK)
            stream.write(board)
        return folder, bl31, board

    def test_load(self):
        self.assertIsNone(stock.load(self.root))
        folder, bl31, board = self.backup(stock.P19_BOARD_OFFSET)
        self.assertIsNone(stock.load(self.root))            # 끝나지 않은 백업
        (folder / 'backup.txt').write_text('')
        self.assertEqual(stock.load(self.root), (bl31, board))
        with open(folder / 'p18.000', 'r+b') as stream:
            stream.seek(stock.P18_BL31_OFFSET)
            stream.write(b'xx')
        with self.assertRaisesRegex(DiskError, '손상돼서'):
            stock.load(self.root)

    def test_moved_board(self):
        folder, bl31, board = self.backup(5 * stock.CHUNK + 7 * 4096)
        (folder / 'backup.txt').write_text('')
        self.assertEqual(stock.load(self.root), (bl31, board))

    def test_fill(self):
        _, bl31, board = self.backup(0)
        full = bytearray(hashlib.shake_128(b'image').digest(200_000))
        full[stock.BL31_OFFSET:stock.BL31_OFFSET + len(bl31)] = bl31
        boot = bytes(full)
        full[100_000:100_000 + len(board)] = board
        text = '%s 200000 kttvboot.img\n%s 100000 kernel.img:board.bin\n%s 200000 kernel.img\n' % (sha(boot), sha(board), sha(full))
        blank = lambda data, *spots: b''.join(b'\0' if any(a <= i < b for a, b in spots) else data[i:i + 1] for i in range(len(data)))
        spot = (stock.BL31_OFFSET, stock.BL31_OFFSET + len(bl31))
        images = {'kttvboot.img': blank(boot, spot), 'kernel.img': blank(full, spot, (100_000, 100_000 + len(board)))}
        self.assertEqual(stock.fill(images, text, (bl31, board)), {'kttvboot.img': boot, 'kernel.img': bytes(full)})
        images['kernel.img'] = images['kernel.img'][:-1] + b'!'
        with self.assertRaisesRegex(DiskError, 'kernel.img'):
            stock.fill(images, text, (bl31, board))

    @unittest.skipUnless(REAL, '진짜 이미지 없음')
    def test_real(self):
        usb, *folders = REAL
        images = {'kttvboot.img': (usb / 'kttvboot.img').read_bytes(), 'kernel.img': (usb / 'kttv/kernel.img').read_bytes()}
        for number, folder in enumerate(folders):
            root = self.root / str(number)
            (root / 'kttv/backup').mkdir(parents=True)
            (root / 'kttv/backup/abc').symlink_to(folder.resolve())
            stock.fill(images, (usb / 'kttv/manifest.txt').read_text(), stock.load(root))


if __name__ == '__main__':
    unittest.main()
