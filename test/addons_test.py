#!/usr/bin/env python3
"""GApps와 Widevine 넣기 시험 (Linux, root 필요: SELinux 레이블이 든 폴더를 만들고 마운트해서 본다). erofs-utils 1.7 이상이 필요하다.

사용법: sudo python3 test/addons_test.py
       sudo python3 test/addons_test.py real <system.img> <MindTheGapps ZIP> [<Widevine APEX>] <작업 폴더>
가짜 파일로 형식을 시험한다. real은 진짜 이미지에 넣고, 원래 파일이 모두 그대로인지와 새 파일을 마운트해서 비교한다.
"""
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
TEMP = pathlib.Path(tempfile.mkdtemp(prefix='kttv-addons-test.'))
os.environ['KTTV_USB_TEMP'] = str(TEMP / 'cache')
from kttv_usb import addons, core  # noqa: E402

SYSTEM, VENDOR = 'u:object_r:system_file:s0', 'u:object_r:vendor_apex_file:s0'
APEX = hashlib.shake_128(b'apex').digest(3_334_144)


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def row(path):
    info = path.lstat()
    text = ''
    if path.is_symlink():
        text = os.readlink(path)
    elif path.is_file():
        with open(path, 'rb') as stream:
            text = hashlib.file_digest(stream, 'sha256').hexdigest()
    label = os.getxattr(path, 'security.selinux', follow_symlinks=False).rstrip(b'\0').decode()
    folder = path.is_dir() and not path.is_symlink()
    return (oct(info.st_mode), info.st_uid, info.st_gid, info.st_nlink if folder else 0, 0 if folder else info.st_size, label, text)


def tree(image):
    point = pathlib.Path(tempfile.mkdtemp(dir=TEMP))
    run('mount', '-t', 'erofs', '-o', 'ro,loop', str(image), str(point))
    try:
        found = {'': row(point)}
        for folder, folders, files in os.walk(point):
            names = os.listdir(folder)
            assert sorted(names) == sorted(folders + files) and len(set(names)) == len(names)
            for name in names:
                path = pathlib.Path(folder, name)
                found[path.relative_to(point).as_posix()] = row(path)
        return found
    finally:
        run('umount', str(point))
        point.rmdir()


def write(image, additions, target):
    patch = addons.Patch(image, additions)
    with open(target, 'wb') as stream:
        for data in patch.parts():
            stream.write(data)
    assert target.stat().st_size == patch.size
    run('fsck.erofs', str(target))


def compare(case, before, after, additions):
    """원래 있던 것은 그대로고, 더해진 것은 additions와 그 폴더뿐이다."""
    links = lambda item: item[:3] + item[4:]
    for path, item in before.items():
        case.assertEqual(links(after[path]), links(item), path)
    wanted = {item.path: item for item in additions}
    folders = {parent.as_posix() for path in wanted for parent in pathlib.PurePosixPath(path).parents} - {'.'} - set(before)
    case.assertEqual(set(after) - set(before), set(wanted) | folders)
    for path, item in wanted.items():
        label = before[next(p.as_posix() for p in pathlib.PurePosixPath(path).parents if p.as_posix() in before)][5]
        case.assertEqual(after[path], ('0o100644', 0, 0, 0, item.size, label, addons.digest(item.read())[0]), path)
    for path in folders:
        case.assertEqual(after[path][:3], ('0o40755', 0, 0), path)
    for path, item in after.items():        # 폴더의 링크 수는 2 + 하위 폴더 수
        if item[0].startswith('0o4'):
            inside = [p for p in after if p and p != path and pathlib.PurePosixPath(p).parent.as_posix() == (path or '.')]
            case.assertEqual(item[3], 2 + sum(after[p][0].startswith('0o4') for p in inside), path)


class AddonsTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(dir=TEMP))
        self.pin, addons.WIDEVINE_SHA256 = addons.WIDEVINE_SHA256, hashlib.sha256(APEX).hexdigest()

    def tearDown(self):
        addons.WIDEVINE_SHA256 = self.pin

    def image(self, many=0):
        source = self.root / 'source'
        for name in ('system/vendor/apex', 'system/product/app/Old', 'system/product/priv-app', 'system/system_ext/priv-app', 'system/etc'):
            (source / name).mkdir(parents=True)
        for i, name in enumerate(('system/vendor/apex/com.android.a.apex', 'system/vendor/apex/zz.apex', 'system/product/app/Old/Old.apk')):
            (source / name).write_bytes(hashlib.shake_128(bytes([i])).digest(70_000 + i))
        for i in range(many):       # 목록이 블록 여러 개인 폴더
            (source / 'system/product/app' / ('file-with-a-long-name-%04d' % i)).write_text('x' * i)
        for path in [source, *source.rglob('*')]:
            os.setxattr(path, 'security.selinux', (VENDOR if 'apex' in str(path) else SYSTEM).encode() + b'\0')
        os.chown(source / 'system/vendor/apex', 0, 2000)
        target = self.root / 'kttv/system.img'
        target.parent.mkdir()
        run('mkfs.erofs', '-zlz4hc,9', '-x1', str(target), str(source))
        target.with_name('manifest.txt').write_text('%s 5 kernel.img\n%s %d system.img\n' % ('0' * 64, core.digest(target), target.stat().st_size))
        return target

    def zip(self, name='gapps.zip', build='arch=arm64\nversion=37\nversion_nice=17.0.0\n', more=(), many=0, gms=True):
        path = self.root / name
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('build.prop', build)
            archive.writestr('META-INF/com/google/android/update-binary', '#!/sbin/sh')
            archive.writestr('toybox', 'x')
            archive.writestr('system/addon.d/addond_head', 'x')
            archive.writestr('system/product/priv-app/SetupWraithPrebuilt/SetupWraithPrebuilt.apk', 'x')
            if gms:
                archive.writestr('system/product/priv-app/PrebuiltGmsCorePano/PrebuiltGmsCorePano.apk', hashlib.shake_128(b'gms').digest(9_000_001))
            archive.writestr('system/product/etc/deep/er/one.xml', '<a/>')
            archive.writestr('system/product/etc/empty', '')
            archive.writestr('system/system/etc/permissions/g.xml', 'y' * 4096)
            archive.writestr('system/system_ext/priv-app/Gsf/Gsf.apk', 'z' * 5000)
            for i in range(many):
                archive.writestr('system/product/app/another-long-file-name-%04d' % i, str(i))
            for item in more:
                archive.writestr(item, 'x')
        return path

    def both(self, image, **options):
        apex = self.root / 'w.apex'
        apex.write_bytes(APEX)
        found = addons.load_gapps(self.zip(**options)) + addons.load_widevine(apex)
        paths = [item.path for item in found]
        self.assertIn('system/etc/permissions/g.xml', paths)
        self.assertFalse([path for path in paths if 'Wraith' in path or 'addon' in path or 'toybox' in path])
        before, old = tree(image), image.read_bytes()
        target = self.root / 'new.img'
        write(image, found, target)
        self.assertEqual(image.read_bytes(), old)
        compare(self, before, tree(target), found)
        self.assertEqual((addons.present(image), addons.present(target)), (False, True))
        with self.assertRaisesRegex(addons.DiskError, '이미 들어'):
            addons.Patch(target, found)

    def test_small(self):
        self.both(self.image())

    def test_big_folders(self):
        self.both(self.image(many=900), many=700)

    def test_one_at_a_time(self):
        image = self.image()
        apex = self.root / 'w.apex'
        apex.write_bytes(APEX)
        for found in (addons.load_widevine(apex), addons.load_gapps(self.zip())):
            before, target = tree(image), self.root / 'one.img'
            write(image, found, target)
            compare(self, before, tree(target), found)
            self.assertTrue(addons.present(target))

    def test_tablet(self):
        """태블릿용 ZIP은 필요한 것만 넣고, TV용과 서로 섞이지 않는다."""
        path = self.root / 'tablet.zip'
        names = ['system/product/apex/com.google.android.gmssystem.x.apex', 'system/product/priv-app/Phonesky/Phonesky.apk',
                 'system/system_ext/priv-app/GoogleServicesFramework/G.apk', 'system/product/etc/init/gapps.rc']
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('build.prop', 'arch=arm64\nversion=37\n')
            for name in ['META-INF/com/google/android/update-binary', 'system/product/priv-app/Velvet/V.apk', 'system/product/app/talkback/t.apk',
                         'system/system_ext/priv-app/SetupWizard/S.apk', 'system/product/priv-app/AndroidAutoStub/A.apk', *names]:
                archive.writestr(name, name)
        found, tv = addons.load_gapps(path), addons.load_gapps(self.zip())
        self.assertEqual(sorted(item.path for item in found), sorted(names))
        image = self.image()
        with self.assertRaisesRegex(addons.DiskError, '태블릿용이에요'):
            addons.Patch(image, found)
        core.check_additions({'version': '1.0.0-debug'}, tv)
        core.check_additions({'version': '1.0.0-tablet-debug'}, found)
        for version, wrong in (('1.0.0', found), ('1.0.0-tablet', tv)):
            with self.assertRaises(addons.DiskError):
                core.check_additions({'version': version}, wrong)
        ui = addons.Addition(addons.TABLET_UI + '/SystemUI.apk', 1, lambda: [b'x'])
        tablet, target = self.root / 'tablet.img', self.root / 'new.img'
        write(image, [ui], tablet)
        with self.assertRaisesRegex(addons.DiskError, 'TV용이에요'):
            addons.Patch(tablet, tv)
        before = tree(tablet)
        write(tablet, found, target)
        compare(self, before, tree(target), found)
        self.assertEqual((addons.present(tablet), addons.present(target)), (False, True))

    def test_refuses_files(self):
        with self.assertRaisesRegex(addons.DiskError, '확인한 Widevine'):
            path = self.root / 'other.apex'
            path.write_bytes(APEX[:-1] + b'x')
            addons.load_widevine(path)
        for options, words in (
                ({'build': 'arch=arm\nversion=37\n'}, 'arm용'), ({'build': 'arch=arm64\nversion=36\nversion_nice=16.0.0\n'}, 'Android 16'),
                ({'gms': False}, 'Play 서비스가 없'), ({'more': ['system/product/priv-app/TVLauncher/TVLauncher.apk']}, '맞지 않'),
                ({'more': ['system/product/../../etc/passwd']}, '이상한 파일 이름'), ({'more': ['system/product/top']}, None)):
            if words:
                with self.assertRaisesRegex(addons.DiskError, words):
                    addons.load_gapps(self.zip(**options))
        good = bytearray(self.zip().read_bytes())
        good[len(good) // 2] ^= 1
        (self.root / 'bad.zip').write_bytes(good)
        (self.root / 'text.zip').write_text('x')
        for name in ('bad.zip', 'text.zip', 'none.zip'):
            with self.assertRaisesRegex(addons.DiskError, '손상|읽지 못'):
                addons.load_gapps(self.root / name)
        with zipfile.ZipFile(self.root / 'photo.zip', 'w') as archive:
            archive.writestr('a.jpg', 'x')
        with self.assertRaisesRegex(addons.DiskError, 'MindTheGapps ZIP이 아니'):
            addons.load_gapps(self.root / 'photo.zip')

    def test_refuses_image(self):
        image = self.image()
        found, good = addons.load_gapps(self.zip()), image.read_bytes()
        for change, words in ((good[:1100] + b'\1' + good[1101:], '손상'), (good + bytes(4096), '형식'), (bytes(len(good)), '형식')):
            image.write_bytes(change)
            with self.assertRaisesRegex(addons.DiskError, words):
                addons.Patch(image, found)
        image.write_bytes(good)
        limit, addons.LIMIT = addons.LIMIT, len(good) + 4096
        try:
            with self.assertRaisesRegex(addons.DiskError, '자리보다'):
                addons.Patch(image, found)
        finally:
            addons.LIMIT = limit
        with self.assertRaisesRegex(addons.DiskError, '이미 들어'):
            addons.Patch(image, [addons.Addition('system/product/app/Old/Old.apk', 1, lambda: [b'x'])])
        with self.assertRaisesRegex(addons.DiskError, '바뀌었'):
            list(addons.Patch(image, [addons.Addition('system/etc/x', 2, lambda: [b'x'])]).parts())

    def test_release(self):
        """USB를 만들 때의 목록과 내용이 맞고, 받은 파일은 그대로다."""
        image = self.image()
        cache = core.CACHE / 'images/1'
        shutil.copytree(image.parent, cache)
        files = [{'path': 'kttv/' + name, 'size': (cache / name).stat().st_size, 'sha256': core.digest(cache / name)} for name in ('system.img', 'manifest.txt')]
        seen = []
        new, contents = core.add_files({'version': '1', 'files': files}, addons.load_gapps(self.zip()), seen.append)
        self.assertEqual(seen[-1], 1)
        for item in files:
            self.assertEqual(core.digest(cache / pathlib.Path(item['path']).name), item['sha256'])
        for item in new['files']:
            data = b''.join(contents[item['path']]())
            self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (item['size'], item['sha256']))
        rows = b''.join(contents['kttv/manifest.txt']()).decode().splitlines()
        self.assertEqual(rows, ['0' * 64 + ' 5 kernel.img', '%s %d system.img' % (new['files'][0]['sha256'], new['files'][0]['size'])])


def real(system, gapps, *rest):
    found = addons.load_gapps(gapps) + (addons.load_widevine(rest[0]) if len(rest) > 1 else [])
    target = pathlib.Path(rest[-1], 'new.img')
    write(system, found, target)
    before, after = tree(system), tree(target)
    compare(unittest.TestCase(), before, after, found)
    print('원래 있던 %d개 그대로, 새 파일 %d개, 크기 %d MiB → %d MiB' % (
        len(before), len(found), os.path.getsize(system) >> 20, target.stat().st_size >> 20))


if __name__ == '__main__':
    try:
        real(*sys.argv[2:]) if sys.argv[1:2] == ['real'] else unittest.main()
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)
