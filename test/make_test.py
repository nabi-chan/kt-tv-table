#!/usr/bin/env python3
"""USB 만들기 시험 (macOS). 진짜 USB 대신 16 GB 가상 디스크(hdiutil sparse)를 쓴다. 꽂힌 USB는 건드리지 않는다.

사용법: <실행기가 받은 python3> test/make_test.py
  KTTV_TEST_USB=<배포용 USB 폴더> KTTV_TEST_GAPPS=<MindTheGapps ZIP>을 주면 진짜 이미지에 GApps를 넣어 만드는 시험도 한다 (약 1분)
"""
import hashlib
import http.server
import io
import json
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
TEMP = pathlib.Path(tempfile.mkdtemp(prefix='kttv-usb-test.'))
os.environ['KTTV_USB_TEMP'] = str(TEMP / 'cache')
import pack  # noqa: E402
from kttv_usb import core, disks, stock  # noqa: E402


class Server(http.server.BaseHTTPRequestHandler):
    files, asked, paths = {}, [], []

    def do_GET(self):
        name = self.path.rsplit('/', 1)[-1]
        data = self.files[name]
        start = int((self.headers.get('Range') or 'bytes=0-')[6:-1])
        self.asked.append((name, start))
        self.paths.append(self.path)
        self.send_response(206 if start else 200)
        self.send_header('Content-Length', str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])

    def log_message(self, *args):
        pass


def publish(version, seed):
    """작은 가짜 릴리스."""
    contents = {path: hashlib.shake_128((seed + path).encode()).digest(3_000_000 + i) for i, path in enumerate(core.PATHS)}
    Server.files = {pathlib.Path(path).name: data for path, data in contents.items()}
    Server.files['release.json'] = json.dumps({'version': version, 'files': [
        {'path': path, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for path, data in contents.items()]}).encode()
    Server.asked.clear()
    return contents


def publish_zips(tag, *kinds):
    """ZIP으로 묶인 가짜 릴리스. 빌드마다 내용이 다르다. {빌드의 이름: 내용}을 돌려준다."""
    contents, builds, files = {}, {}, {}
    for kind in kinds:
        name = tag + kind
        data = contents[name] = publish(name, name)
        folder = TEMP / 'zip' / name
        for path, body in data.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(body)
        target = TEMP / core.zip_name(name)
        pack.make_zip(folder, core.PATHS, target)
        body = target.read_bytes()
        files[target.name] = body
        builds[name] = {'system': 'x', 'files': json.loads(Server.files['release.json'])['files'],
                        'zip': {'name': target.name, 'size': len(body), 'sha256': hashlib.sha256(body).hexdigest()}}
    Server.files = {**files, 'release.json': json.dumps({'version': tag, 'builds': builds}).encode()}
    Server.asked.clear()
    return contents


def run(*args):
    return subprocess.run(args, check=True, capture_output=True).stdout


class MakeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        os.environ['KTTV_USB_BASE'] = 'http://127.0.0.1:%d' % server.server_port
        cls.real_filter = staticmethod(disks._mac_is_usb_stick)

    def setUp(self):
        shutil.rmtree(TEMP / 'cache', ignore_errors=True)
        self.image = TEMP / (self.id().rsplit('.', 1)[-1] + '.sparseimage')
        run('hdiutil', 'create', '-size', '16g', '-type', 'SPARSE', '-layout', 'NONE', str(self.image))
        self.attach()

    def attach(self):
        out = plistlib.loads(run('hdiutil', 'attach', '-plist', '-nomount', str(self.image)))
        self.node = min((e['dev-entry'] for e in out['system-entities']), key=len).rsplit('/', 1)[-1]
        # 이 가상 디스크만 보이게 한다
        disks.MAC_LIST = ['list', '-plist', self.node]
        disks._mac_is_usb_stick = lambda info: info['DeviceIdentifier'] == self.node and info['BusProtocol'] == 'Disk Image'

    def tearDown(self):
        subprocess.run(['hdiutil', 'detach', '-force', self.node], capture_output=True)
        self.image.unlink(missing_ok=True)

    def disk(self):
        found = disks.list_disks()
        self.assertEqual(len(found), 1)
        return found[0]

    def make(self, disk=None, task=None):
        disk = disk or self.disk()
        self.log = []
        return core.make(disk, task or core.plan(disk), core.load_release(), lambda *row: self.log.append(row))

    def check(self, contents):
        """꺼낸 이미지를 다시 붙여서 본다."""
        subprocess.run(['hdiutil', 'detach', '-force', self.node], capture_output=True)
        self.attach()
        run('diskutil', 'mount', self.node + 's1')
        disk = self.disk()
        self.assertTrue(disk.mbr and disk.volumes[0].fat32 and len(disk.volumes) == 1)
        root = pathlib.Path(disk.volumes[0].path)
        for path, data in contents.items():
            self.assertEqual((root / path).read_bytes(), data, path)
        for path in contents:
            self.assertFalse((root / path).with_name('._' + pathlib.Path(path).name).exists(), path)
        return root

    def format(self, scheme='MBRFormat'):
        run('diskutil', 'eraseDisk', 'FAT32', 'OLD', scheme, self.node)
        return pathlib.Path(self.disk().volumes[-1].path)

    def test_blank_then_update_keeps_backup(self):
        first = publish('1', 'a')
        self.assertEqual(core.plan(self.disk()), 'erase')
        self.assertTrue(self.make())
        self.assertEqual(self.log[-1][1], None)
        root = self.check(first)
        (root / 'kttv/backup/abc').mkdir(parents=True)
        (root / 'kttv/backup/abc/p01.000').write_bytes(b'stock')
        second = publish('2', 'b')
        self.assertEqual(core.plan(self.disk()), 'keep')
        self.make()
        root = self.check(second)
        self.assertEqual((root / 'kttv/backup/abc/p01.000').read_bytes(), b'stock')

    def test_update_fills_from_backup(self):
        """끝난 순정 백업이 있는 USB는 커널 이미지의 빈자리를 백업에서 채워 만든다. 꺼낼 수 없으면 아무것도 바꾸지 않는다."""
        saved = stock.BL31, stock.BOARD
        self.addCleanup(lambda: (setattr(stock, 'BL31', saved[0]), setattr(stock, 'BOARD', saved[1])))
        sha = lambda data: hashlib.sha256(data).hexdigest()
        bl31, board = b'\1' * stock.BL31_BYTES, b'\2' * stock.BOARD_BYTES
        stock.BL31, stock.BOARD = sha(bl31), sha(board)
        contents = publish('1', 'a')
        want, rows = dict(contents), []
        for path, spots in (('kttvboot.img', [(stock.BL31_OFFSET, bl31)]), ('kttv/kernel.img', [(stock.BL31_OFFSET, bl31), (2_000_000, board)])):
            full, blank = bytearray(contents[path]), bytearray(contents[path])
            for at, data in spots:
                full[at:at + len(data)], blank[at:at + len(data)] = data, bytes(len(data))
            want[path], contents[path] = bytes(full), bytes(blank)
            rows.append('%s %d %s\n' % (sha(full), len(full), pathlib.Path(path).name))
        want['kttv/manifest.txt'] = contents['kttv/manifest.txt'] = (''.join(rows) + '%s 2000000 kernel.img:board.bin\n' % sha(board)).encode()
        Server.files = {pathlib.Path(path).name: data for path, data in contents.items()}
        Server.files['release.json'] = json.dumps({'version': '1', 'files': [
            {'path': path, 'size': len(data), 'sha256': sha(data)} for path, data in contents.items()]}).encode()
        folder = self.format() / 'kttv/backup/abc'
        folder.mkdir(parents=True)
        (folder / 'backup.txt').write_text('')
        with self.assertRaisesRegex(core.DiskError, '손상돼서'):
            self.make()
        self.assertFalse((folder.parents[1] / 'kernel.img').exists())
        (folder / 'p18.000').write_bytes(bytes(stock.P18_BL31_OFFSET) + bl31)
        (folder / 'p19.003').write_bytes(bytes(8192) + board)
        self.make()
        root = self.check(want)
        self.assertTrue((root / 'kttv/backup/abc/p19.003').exists())

    def test_refuses(self):
        publish('1', 'a')
        root = self.format()
        (root / 'mine.txt').write_text('mine')
        disk = self.disk()
        self.assertEqual(core.plan(disk), 'erase')
        # 고른 뒤 다른 USB로 바뀜
        other = disks.Disk(disk.id, disk.name, disk.size, 'other', disk.mbr, disk.volumes)
        with self.assertRaisesRegex(core.DiskError, '빠졌거나 바뀌었'):
            self.make(other, 'erase')
        # 받은 파일이 릴리스와 다름
        good = Server.files['kernel.img']
        shutil.rmtree(TEMP / 'cache')
        Server.files['kernel.img'] = good[:-1] + bytes([good[-1] ^ 1])
        with self.assertRaisesRegex(core.DiskError, '릴리스와 달라요'):
            self.make()
        Server.files['kernel.img'] = good
        # 확인한 뒤 백업이 생김
        (root / 'kttv/backup/abc').mkdir(parents=True)
        with self.assertRaisesRegex(core.DiskError, '내용이 바뀌었'):
            self.make(disk, 'erase')
        # 설치하다 멈춘 USB
        (root / 'kttv/job.txt').write_text('install')
        with self.assertRaisesRegex(core.DiskError, '멈춘 USB'):
            core.plan(self.disk())
        (root / 'kttv/job.txt').unlink()
        # 마운트가 풀려 백업이 있는지 볼 수 없음
        run('diskutil', 'unmount', self.node + 's1')
        with self.assertRaisesRegex(core.DiskError, '열 수 없어서'):
            core.plan(self.disk())
        run('diskutil', 'mount', self.node + 's1')
        self.assertEqual((root / 'mine.txt').read_text(), 'mine')

    def test_latest_release(self):
        """최신 릴리스의 release.json이 가리키는 버전 고정 주소에서 받는다. 사용자가 준 주소가 있으면 그것이 먼저다."""
        publish('1', 'a')
        here = os.environ['KTTV_USB_BASE']
        release = json.loads(Server.files['release.json'])
        Server.files['release.json'] = json.dumps({**release, 'base': here + '/download/1'}).encode()
        self.assertEqual(core.load_release()['base'], here)
        module = types.ModuleType('kttv_usb._base')
        module.BASE = here + '/latest/download'
        sys.modules['kttv_usb._base'] = module
        del os.environ['KTTV_USB_BASE']
        try:
            found = core.load_release()
            self.assertEqual(found['base'], here + '/download/1')
            Server.paths.clear()
            core.download(found)
        finally:
            os.environ['KTTV_USB_BASE'] = here
            del sys.modules['kttv_usb._base']
        self.assertEqual({path.rsplit('/', 1)[0] for path in Server.paths}, {'/download/1'})

    def test_choose_release(self):
        """목록에서 정식·디버그 버전만 추리고, 고른 버전의 주소에서 받는다."""
        publish('1.0.2-debug', 'a')
        here = os.environ['KTTV_USB_BASE']
        row = lambda tag, draft=False, name='release.json': {'tag_name': tag, 'draft': draft, 'assets': [{'name': name}]}
        rows = [row('1.0.2-debug'), row('1.0.2'), row('1.0.3', draft=True), row('067.1-x'), row('1.0.1', name='other'), row('1.0.0-tablet'), row('1.0.0'),
                {'tag_name': '1.0.4', 'draft': False, 'assets': [{'name': name} for name in (
                    'release.json', 'TabletOS-1.0.4-debug.zip', 'TVOS-1.0.4.zip', 'TabletOS-1.0.4.zip', 'TVOS-1.0.4-debug.zip', 'TVOS-9.9.9.zip')]},
                {'tag_name': '1.0.5', 'draft': False, 'assets': [{'name': name} for name in (
                    'release.json', 'TabletOS-1.0.0.zip', 'TabletOS-1.0.0-debug.zip', 'TVOS-1.0.5.zip')]}]
        real, asked = core._open, []

        def fake(url, start=0):
            asked.append(url)
            if url.startswith('https://api.github.com/'):
                return io.BytesIO(json.dumps(rows).encode())
            return real(url.replace('https://github.com', here), start)
        module = types.ModuleType('kttv_usb._base')
        module.BASE = 'https://github.com/a/b/releases/latest/download'
        sys.modules['kttv_usb._base'] = module
        del os.environ['KTTV_USB_BASE']
        core._open = fake
        try:
            self.assertEqual(core.list_releases(), ['1.0.2-debug', '1.0.2', '1.0.0', '1.0.4', '1.0.4-tablet', '1.0.4-debug', '1.0.4-tablet-debug',
                                                    '1.0.5', '1.0.0-tablet', '1.0.0-tablet-debug'])
            self.assertEqual((core.TAGS['1.0.0'], core.TAGS['1.0.0-tablet'], core.title('1.0.0-tablet')), ('1.0.0', '1.0.5', 'TabletOS 1.0.0'))
            self.assertEqual(core.TAGS['1.0.4-tablet-debug'], '1.0.4')
            self.assertEqual(asked, ['https://api.github.com/repos/a/b/releases?per_page=100'])
            found = core.load_release('1.0.2-debug')
            self.assertEqual(asked[-1], 'https://github.com/a/b/releases/download/1.0.2-debug/release.json')
            self.assertEqual(found['base'], 'https://github.com/a/b/releases/download/1.0.2-debug')
            with self.assertRaisesRegex(core.DiskError, '달라요'):
                core.load_release('1.0.0')
            rows[:] = [{}]
            self.assertEqual(core.list_releases(), [])
            core._open = lambda url, start=0: (_ for _ in ()).throw(OSError('limit'))
            self.assertEqual(core.list_releases(), [])
        finally:
            core._open = real
            os.environ['KTTV_USB_BASE'] = here
            del sys.modules['kttv_usb._base']
        self.assertEqual(core.list_releases(), [])

    def test_zip(self):
        """ZIP 하나를 받아 풀어서 만든다. 고른 빌드의 것만 받고, 끊기면 이어서 받고, 끝나면 ZIP을 지운다."""
        contents = publish_zips('1.0.4', '', '-tablet')
        release = core.load_release()
        self.assertEqual((release['version'], release['others']), ('1.0.4', ['1.0.4-tablet']))
        self.assertLess(core.total(release), core.download_size(release) + (1 << 20))
        name = 'TabletOS-1.0.4.zip'
        folder = TEMP / 'cache/images/1.0.4-tablet'
        folder.mkdir(parents=True)
        (folder / (name + '.part')).write_bytes(Server.files[name][:5000])
        self.log = []
        self.assertTrue(core.make(self.disk(), 'erase', core.load_release('1.0.4-tablet'), lambda *row: self.log.append(row)))
        self.assertEqual([row for row in Server.asked if row[0] != 'release.json'], [(name, 5000)])
        self.assertTrue(all(row[1] is None or 0 <= row[1] <= 1 for row in self.log))
        self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted(pathlib.Path(path).name for path in core.PATHS))
        self.check(contents['1.0.4-tablet'])
        Server.asked.clear()
        core.download(core.load_release('1.0.4-tablet'))        # 이미 풀어 둔 것은 다시 받지 않는다
        self.assertEqual([row for row in Server.asked if row[0] != 'release.json'], [])
        with self.assertRaisesRegex(core.DiskError, '없어요'):
            core.load_release('1.0.4-debug')

    def test_extras(self):
        """고른 것만 정해진 곳에서 받고, 태블릿 버전이면 태블릿용을 받는다. 다시 만들 때는 받아 둔 것을 쓴다."""
        real = core.addons.SOURCES, core.addons.load_gapps, core.addons.load_widevine
        here = os.environ['KTTV_USB_BASE']
        Server.files = {name: name.encode() * 1000 for name in ('gapps', 'gapps-tablet', 'widevine')}
        core.addons.SOURCES = {name: {'title': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'url': here + '/' + name}
                               for name, data in Server.files.items()}
        core.addons.load_gapps = core.addons.load_widevine = lambda path: [path.name]
        Server.asked.clear()
        log = []
        try:
            self.assertEqual(core.load_extras([], False, lambda *row: log.append(row)), [])
            self.assertEqual(core.load_extras(['gapps', 'widevine'], False, lambda *row: log.append(row)), ['gapps', 'widevine'])
            self.assertEqual(core.load_extras(['gapps', 'widevine'], True, lambda *row: log.append(row)), ['gapps-tablet', 'widevine'])
            self.assertEqual(Server.asked, [('gapps', 0), ('widevine', 0), ('gapps-tablet', 0)])
            self.assertTrue(all(0 <= row[1] <= 1 for row in log))
            Server.files['gapps'] = b'x' * 5000
            shutil.rmtree(TEMP / 'cache/extras')
            with self.assertRaisesRegex(core.DiskError, '릴리스와 달라요'):
                core.load_extras(['gapps'], False, lambda *row: None)
        finally:
            core.addons.SOURCES, core.addons.load_gapps, core.addons.load_widevine = real

    def test_bad_zip(self):
        """받은 ZIP이나 그 안의 파일이 릴리스 정보와 다르면 쓰지 않는다."""
        publish_zips('1.0.4', '')
        good = json.loads(Server.files['release.json'])
        name = 'TVOS-1.0.4.zip'
        body = Server.files[name]
        Server.files[name] = body[:-1] + b'x'
        with self.assertRaisesRegex(core.DiskError, '받은 TVOS-1.0.4.zip'):
            core.download(core.load_release())
        Server.files[name] = body
        good['builds']['1.0.4']['files'][0]['sha256'] = '0' * 64
        Server.files['release.json'] = json.dumps(good).encode()
        with self.assertRaisesRegex(core.DiskError, 'ZIP에 든 system.img'):
            core.download(core.load_release())
        self.assertFalse((TEMP / 'cache/images/1.0.4/system.img').exists())

    def test_backup_on_gpt(self):
        root = self.format('GPTFormat')
        (root / 'kttv/backup/abc').mkdir(parents=True)
        with self.assertRaisesRegex(core.DiskError, '형식이 달라요'):
            core.plan(self.disk())

    def test_resume_and_bad_write(self):
        publish('1', 'a')
        images = TEMP / 'cache/images/1'
        images.mkdir(parents=True)
        (images / 'system.img.part').write_bytes(Server.files['system.img'][:1000])
        real = disks.reopen

        def broken(disk):
            now = real(disk)
            with open(pathlib.Path(now.volumes[0].path, 'kttv/system.img'), 'r+b') as stream:
                stream.write(b'broken')
            return now
        disks.reopen = broken
        try:
            with self.assertRaisesRegex(core.DiskError, '복사한 내용이 달라요'):
                self.make()
        finally:
            disks.reopen = real
        self.assertIn(('system.img', 1000), Server.asked)

    @unittest.skipUnless(os.environ.get('KTTV_TEST_USB') and os.environ.get('KTTV_TEST_GAPPS'), '진짜 이미지 없음')
    def test_real_gapps(self):
        folder = pathlib.Path(os.environ['KTTV_TEST_USB'])
        contents = {path: (folder / path).read_bytes() for path in core.PATHS}
        Server.files = {pathlib.Path(path).name: data for path, data in contents.items()}
        Server.files['release.json'] = json.dumps({'version': 'gapps', 'files': [
            {'path': path, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for path, data in contents.items()]}).encode()
        self.log = []
        found = core.addons.load_gapps(os.environ['KTTV_TEST_GAPPS'])
        self.assertTrue(core.make(self.disk(), 'erase', core.load_release(), lambda *row: self.log.append(row), found))
        self.assertTrue(all(row[1] is None or 0 <= row[1] <= 1 for row in self.log))
        root = self.check({path: data for path, data in contents.items() if path not in ('kttv/system.img', 'kttv/manifest.txt')})
        system = root / 'kttv/system.img'
        self.assertTrue(core.addons.present(system))
        self.assertIn('%s %d system.img' % (core.digest(system), system.stat().st_size), (root / 'kttv/manifest.txt').read_text().splitlines())
        self.assertFalse(list((root / 'kttv').glob('._*')))

    def test_filter(self):
        usb = {'BusProtocol': 'USB', 'Internal': False, 'RemovableMedia': True, 'WritableMedia': True, 'WholeDisk': True}
        self.assertTrue(self.real_filter(usb))
        for key, value in (('BusProtocol', 'Apple Fabric'), ('Internal', True), ('RemovableMedia', False), ('WritableMedia', False)):
            self.assertFalse(self.real_filter({**usb, key: value}), key)
        self.assertFalse(self.real_filter(disks._mac_info('disk0')))

    def test_windows_parse(self):
        rows = [{'id': '2', 'name': 'SanDisk', 'size': 61524148224, 'serial': "a'b", 'style': 'MBR',
                 'volumes': [{'path': 'E:\\', 'fs': 'FAT32'}]}]
        disk, = disks._win_parse(json.dumps(rows))
        self.assertEqual(disk, disks.Disk('2', 'SanDisk', 61524148224, "a'b", True, (disks.Volume(1, 'E:\\', True),)))
        self.assertEqual(disks._win_parse('[]'), [])
        self.assertEqual(disks._quote("a'b"), "'a''b'")


if __name__ == '__main__':
    try:
        unittest.main()
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)
