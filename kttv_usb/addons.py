"""사용자가 고른 MindTheGapps ZIP과 Widevine 파일을 설치용 system.img에 넣는다.

파일은 이 도구에도 릴리스에도 들어 있지 않다. 사용자가 직접 받은 것만 쓴다.

system.img는 압축한 읽기 전용 erofs다. 다시 묶지 않고 이렇게 고친다.
  - 이미지 끝에 바뀐 폴더의 새 목록, 새 파일과 폴더의 inode, 파일 내용(압축하지 않음)을 붙인다.
  - 원래 있던 폴더의 inode가 새 목록을 가리키게 하고, 슈퍼블록의 블록 수, inode 수, 체크섬을 고친다.
소유자는 root, 권한은 폴더 0755, 파일 0644, SELinux 레이블은 들어갈 폴더의 것을 쓴다. GApps를 넣어 빌드한
이미지와 같다(실기에서 쓰는 067과 비교). 원래 있던 파일은 바꾸지 않는다. 형식: Linux의 fs/erofs/erofs_fs.h
"""
import hashlib
import os
import stat
import struct
import zipfile

from .disks import DiskError

WIDEVINE = 'system/vendor/apex/com.google.android.widevine.nonupdatable.apex'
WIDEVINE_SHA256 = 'd5f36c0da3d5af782cd580227110b007fd21c3b3c25448af3e67c8652b60d82a'    # 테이블TV에서 확인한 판. 다른 것은 받지 않는다
GAPPS_BUILD = {'arch': 'arm64', 'version': '37'}        # system.img의 구조와 SDK (Android 17)
GMS = 'system/product/priv-app/PrebuiltGmsCorePano'     # TV용 ZIP의 Play 서비스
GMS_APEX = 'system/product/apex/com.google.android.gmssystem.'  # 태블릿용 ZIP의 Play 서비스. 뒤에 판 이름이 붙는다
TABLET_UI = 'system/system_ext/priv-app/SystemUI'       # 태블릿 버전의 system.img에만 있다. TV 버전은 TvSystemUI다
# ZIP의 폴더 → system.img의 폴더
GAPPS_ROOTS = (('system/product/', 'system/product/'), ('system/system_ext/', 'system/system_ext/'), ('system/system/', 'system/'))
GAPPS_SKIP = ('system/product/priv-app/SetupWraithPrebuilt/',)      # LineageOS의 설정 마법사를 쓴다. GApps를 넣은 빌드에서도 빠진다
# 태블릿용 ZIP에서 뺄 것 (Play 스토어와 Play 서비스 위주). 시스템 자리에 다 들어가지 않는다.
# 앞의 둘은 MindTheGapps 설치 스크립트가 자리가 좁은 기기에서 빼는 것(remove_big_optional_apps)이고, 셋째 줄은 우리가 더 뺀 것이다.
TABLET_SKIP = tuple('system/product/' + name for name in (
    'app/GoogleTTS/', 'app/SpeechServicesByGoogle/', 'app/talkback/', 'priv-app/GoogleRestore/',
    'priv-app/Velvet/', 'priv-app/VelvetTitan/', 'priv-app/Wellbeing/', 'overlay/GmsSetupWizardOverlay.apk',
    'priv-app/FamilyLinkParentalControls/', 'priv-app/AndroidAutoStub/', 'app/PrebuiltExchange3Google/', 'lib64/libjni_latinimegoogle.so',
)) + ('system/system_ext/priv-app/SetupWizard/',)
LAUNCHERS = ('TVLauncher', 'LauncherX')     # full, gtv 판에만 있다
GAPPS_HELP = 'TV 버전에는 17.0.0-arm64-ATV의 minimal ZIP, 태블릿 버전에는 17.0.0-arm64 ZIP을 골라 주세요.'
# 설치기가 받는 곳. 우리가 확인한 버전으로 고정한다. 태블릿용은 자리가 얼마 남지 않아서, 바꿀 때는 들어가는지 먼저 본다.
SOURCES = {
    'gapps': {'title': 'Google 앱', 'size': 230043054, 'sha256': '082209850746aa5da16e36317dc224508dc99e827e0417202a304587e9838b88',
              'url': 'https://github.com/MindTheGapps/17.0.0-arm64-ATV/releases/download/MindTheGapps-17.0.0-arm64-ATV-20261218_003505/'
                     'MindTheGapps-17.0.0-arm64-ATV-minimal-20261218_003505.zip'},
    'gapps-tablet': {'title': 'Google 앱', 'size': 544284491, 'sha256': '3e4cbb79d9b5caf74ebbbfaacf2097a59c48ad9432eaeff4c879842fda3bbd75',
                     'url': 'https://github.com/MindTheGapps/17.0.0-arm64/releases/download/MindTheGapps-17.0.0-arm64-20261127_104311/'
                            'MindTheGapps-17.0.0-arm64-20261127_104311.zip'},
    'widevine': {'title': 'Widevine', 'size': 3334144, 'sha256': 'd5f36c0da3d5af782cd580227110b007fd21c3b3c25448af3e67c8652b60d82a',
                 'url': 'https://github.com/TheMuppets/proprietary_vendor_amlogic_g12-common/raw/bbdf94a6ddcd0fdbd6103a795ed9c180c6c5036e/'
                        'proprietary/vendor/apex/com.google.android.widevine.nonupdatable.apex'},
}
LIMIT = 1600 << 20      # 테이블TV의 system 자리(p19)
BLOCK = 4096
CHUNK = 4 << 20
SUPER = 1024
PLAIN, INLINE = 0, 2    # inode의 자료 배치
FILE, FOLDER = 1, 2     # 목록에 적는 종류
SLOT = 128              # 새 inode 하나의 자리. 블록 경계를 넘지 않는다
STRANGE = 'system.img의 형식이 예상과 달라요. 도구를 다시 받아 주세요.'


class Addition:
    """넣을 파일 하나. read()는 내용을 조각으로 내놓는다. 여러 번 부를 수 있다.
    tablet은 태블릿 버전용인지(True), TV 버전용인지(False)다. 둘 다에 쓰면 None이다."""
    def __init__(self, path, size, read, tablet=None):
        self.path, self.size, self.read, self.tablet = path, size, read, tablet


def load_widevine(path):
    try:
        with open(path, 'rb') as stream:
            data = stream.read(16 << 20)
    except OSError as error:
        raise DiskError('Widevine 파일을 읽지 못했어요.\n%s' % error)
    if hashlib.sha256(data).hexdigest() != WIDEVINE_SHA256:
        raise DiskError('테이블TV에서 확인한 Widevine 파일이 아니에요.\n%s의 정해진 판만 넣을 수 있어요.' % WIDEVINE.rsplit('/', 1)[1])
    return [Addition(WIDEVINE, len(data), lambda: [data])]


def _member(path, name):
    with zipfile.ZipFile(path) as archive, archive.open(name) as stream:
        while data := stream.read(CHUNK):
            yield data


def load_gapps(path):
    """MindTheGapps ZIP을 살펴보고 넣을 파일을 돌려준다. 끝까지 읽어서 손상됐는지도 본다."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if 'build.prop' not in names or 'META-INF/com/google/android/update-binary' not in names:
                raise DiskError('MindTheGapps ZIP이 아니에요.')
            text = archive.read('build.prop').decode('utf-8', 'replace')
            build = dict(line.split('=', 1) for line in text.splitlines() if '=' in line)
            if any(build.get(key) != value for key, value in GAPPS_BUILD.items()):
                raise DiskError('이 ZIP은 Android %s, %s용이에요.\n%s'
                                % (build.get('version_nice', '?'), build.get('arch', '?'), GAPPS_HELP))
            tablet = any(name.startswith(GMS_APEX) for name in names)
            skip = GAPPS_SKIP + (TABLET_SKIP if tablet else ())
            found = []
            for item in archive.infolist():
                target = next((new + item.filename[len(old):] for old, new in GAPPS_ROOTS if item.filename.startswith(old)), None)
                if target is None or item.is_dir() or target.startswith(skip):
                    continue
                parts = target.split('/')
                if any(part in ('', '.', '..') for part in parts) or '\\' in target or len(parts) < 3:
                    raise DiskError('ZIP에 이상한 파일 이름이 있어요. (%s)' % item.filename)
                if any(part.startswith(LAUNCHERS) for part in parts):
                    raise DiskError('이 ZIP은 테이블TV에 맞지 않아요.\n' + GAPPS_HELP)
                found.append(Addition(target, item.file_size, lambda name=item.filename: _member(path, name), tablet))
            if not tablet and not any(item.path.startswith(GMS + '/') for item in found):
                raise DiskError('이 ZIP에는 Play 서비스가 없어요.\n' + GAPPS_HELP)
            if archive.testzip():
                raise DiskError('ZIP이 손상됐어요. 다시 받아 주세요.')
            return found
    except (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, RuntimeError, ValueError) as error:
        raise DiskError('ZIP을 읽지 못했어요. 다시 받아 주세요.\n%s' % error)


def _crc32c(data):
    crc = 0xffffffff
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x82f63b78 if crc & 1 else 0)
    return crc


class _Image:
    def __init__(self, stream):
        self.stream = stream
        self.size = stream.seek(0, os.SEEK_END)
        self.head = bytearray(self.read(0, BLOCK))
        magic, crc, self.compat, bits, _, self.root = struct.unpack_from('<IIIBBH', self.head, SUPER)
        self.inodes, = struct.unpack_from('<Q', self.head, SUPER + 16)
        self.blocks, self.meta = struct.unpack_from('<II', self.head, SUPER + 36)
        incompat, = struct.unpack_from('<I', self.head, SUPER + 80)
        # 아는 형식만 고친다: 4 KiB 블록, 체크섬 있음, 기기 하나짜리(0x8 없음), 이미지 끝에 다른 것이 없음
        if magic != 0xe0f5e1e2 or bits != 12 or not self.compat & 1 or incompat & ~1 or self.blocks * BLOCK != self.size:
            raise DiskError(STRANGE)
        if self.sum() != crc:
            raise DiskError('system.img가 손상됐어요.')

    def sum(self):
        body = bytearray(self.head[SUPER:])
        body[4:8] = bytes(4)
        return _crc32c(body)

    def read(self, at, size):
        self.stream.seek(at)
        data = self.stream.read(size)
        if len(data) != size:
            raise DiskError('system.img가 손상됐어요.')
        return data

    def inode(self, nid):
        """(위치, 원본 바이트(확장 속성 포함), 크기, 배치, 내용 위치)"""
        at = self.meta * BLOCK + nid * 32
        layout, icount = struct.unpack('<HH', self.read(at, 4))
        body = 64 if layout & 1 else 32
        extra = 12 + 4 * (icount - 1) if icount else 0
        raw = self.read(at, body + extra)
        size, = struct.unpack_from('<Q' if layout & 1 else '<I', raw, 8)
        block, = struct.unpack_from('<I', raw, 16)
        return at, raw, size, layout >> 1 & 7, block

    def entries(self, nid):
        """폴더의 {이름: (nid, 종류)}"""
        at, raw, size, layout, block = self.inode(nid)
        if layout not in (PLAIN, INLINE) or size > 1 << 20:
            raise DiskError(STRANGE)
        whole = size // BLOCK * BLOCK if layout == INLINE else size
        data = (self.read(block * BLOCK, whole) if whole else b'') + self.read(at + len(raw), size - whole)
        found = {}
        for start in range(0, size, BLOCK):
            part = data[start:start + BLOCK]
            count = struct.unpack_from('<H', part, 8)[0] // 12
            rows = [struct.unpack_from('<QHB', part, 12 * i) for i in range(count)]
            ends = [row[1] for row in rows[1:]] + [len(part)]
            for row, end in zip(rows, ends):
                found[part[row[1]:end].split(b'\0')[0]] = (row[0], row[2])
        return found


class _Folder:
    def __init__(self, nid, rows, model, at=None):
        self.nid, self.rows, self.model, self.at = nid, rows, model, at
        self.folders = {}


def _listing(rows):
    """{이름: (nid, 종류)} → 폴더의 내용. 이름은 바이트 순서로 늘어놓고, 한 줄이 블록을 넘지 않게 나눈다."""
    blocks, now, used = [], [], 0
    for name in sorted(rows):
        need = 12 + len(name)
        if used + need > BLOCK:
            blocks.append(now)
            now, used = [], 0
        now.append(name)
        used += need
    blocks.append(now)
    out = b''
    for index, names in enumerate(blocks):
        at, table = 12 * len(names), b''
        for name in names:
            table += struct.pack('<QHBB', rows[name][0], at, rows[name][1], 0)
            at += len(name)
        part = table + b''.join(names)
        out += part if index == len(blocks) - 1 else part.ljust(BLOCK, b'\0')
    return out


def _blocks(size):
    return (size + BLOCK - 1) // BLOCK


class Patch:
    """system.img에 additions를 넣은 결과. 원본 파일은 바꾸지 않는다. parts()가 새 이미지의 내용을 차례로 내놓는다."""
    def __init__(self, path, additions):
        self.path = path
        with open(path, 'rb') as stream:
            image = _Image(stream)
            tablet = _find(image, TABLET_UI) is not None
            if any(item.tablet not in (None, tablet) for item in additions):
                raise DiskError(WRONG[tablet])
            folders = self._place(image, additions)
        # 배치: [새 목록들][새 inode들][파일 내용들]
        fresh = [folder for folder in folders if folder.at is None]
        at = image.blocks
        lists = []
        # 목록의 크기는 nid 값과 상관없으므로, 자리를 먼저 정하고 nid를 채운다
        for folder in folders:
            folder.block = at
            at += _blocks(len(_listing(folder.rows)))
        table = at
        at += _blocks(SLOT * (len(fresh) + len(additions)))
        numbers = [((table - image.meta) * BLOCK + SLOT * i) // 32 for i in range(len(fresh) + len(additions))]
        for folder, nid in zip(fresh, numbers):
            folder.nid = nid
        inodes = b''
        for folder in folders:
            for name, child in folder.folders.items():
                folder.rows[name] = (child.nid, FOLDER)
                child.rows[b'..'] = (folder.nid, FOLDER)
            if folder.at is None:
                folder.rows[b'.'] = (folder.nid, FOLDER)
        for (folder, name, _), nid in zip(self.files, numbers[len(fresh):]):
            folder.rows[name] = (nid, FILE)
        serial = image.inodes
        for folder in folders:
            data = _listing(folder.rows)
            lists.append(data.ljust(_blocks(len(data)) * BLOCK, b'\0'))
            links = sum(kind == FOLDER for _, kind in folder.rows.values())
            if folder.at is None:
                serial += 1
                inodes += self._inode(folder.model, stat.S_IFDIR | 0o755, links, len(data), folder.block, serial)
            else:
                raw = bytearray(folder.model[:64])
                struct.pack_into('<H', raw, 0, 1 | PLAIN << 1)
                struct.pack_into('<QI', raw, 8, len(data), folder.block)
                struct.pack_into('<I', raw, 44, links)
                folder.raw = bytes(raw)
        for folder, _, item in self.files:
            serial += 1
            inodes += self._inode(folder.model, stat.S_IFREG | 0o644, 1, item.size, at if item.size else 0, serial)
            at += _blocks(item.size)
        if at * BLOCK > LIMIT:
            raise DiskError('고른 파일을 넣으면 테이블TV의 시스템 자리보다 %d MB 커져요.' % ((at * BLOCK - LIMIT + (1 << 20) - 1) >> 20))
        self.edits = [(folder.at, folder.raw) for folder in folders if folder.at is not None]
        for start, raw in self.edits:
            if start < BLOCK:
                image.head[start:start + 64] = raw
        struct.pack_into('<Q', image.head, SUPER + 16, serial)
        struct.pack_into('<I', image.head, SUPER + 36, at)
        struct.pack_into('<I', image.head, SUPER + 4, image.sum())
        self.edits.append((0, bytes(image.head)))
        self.old, self.size = image.size, at * BLOCK
        self.meta = b''.join(lists) + inodes.ljust(_blocks(len(inodes)) * BLOCK, b'\0')

    def _place(self, image, additions):
        """넣을 파일이 들어갈 폴더를 찾거나 새로 만든다. 목록이 바뀌는 폴더를 모두 돌려준다."""
        known, self.files = {}, []

        def old(nid):
            at, raw, *_ = image.inode(nid)
            if len(raw) < 64 + 16 or len(raw) > SLOT:       # 긴 inode이고 SELinux 레이블이 있어야 한다
                raise DiskError(STRANGE)
            return _Folder(nid, image.entries(nid), raw, at)

        top = known[()] = old(image.root)
        changed = []
        for item in additions:
            *parts, name = [part.encode() for part in item.path.split('/')]
            folder, way = top, ()
            for part in parts:
                way += (part,)
                if way not in known:
                    row = folder.rows.get(part)
                    if row and row[1] != FOLDER:
                        raise DiskError(STRANGE)
                    if row:
                        known[way] = old(row[0])
                    else:
                        child = _Folder(0, {b'.': (0, FOLDER), b'..': (0, FOLDER)}, folder.model)
                        folder.rows[part] = (0, FOLDER)
                        folder.folders[part] = child
                        known[way] = child
                        changed += [entry for entry in (folder, child) if entry not in changed]
                folder = known[way]
            if name in folder.rows:
                raise DiskError('설치 파일에 이미 들어 있어요. (%s)' % item.path)
            folder.rows[name] = (0, FILE)
            self.files.append((folder, name, item))
            if folder not in changed:
                changed.append(folder)
        return changed

    @staticmethod
    def _inode(model, mode, links, size, block, serial):
        raw = bytearray(model)
        struct.pack_into('<H', raw, 0, 1 | PLAIN << 1)
        struct.pack_into('<H', raw, 4, mode)
        struct.pack_into('<QII', raw, 8, size, block, serial)
        struct.pack_into('<II', raw, 24, 0, 0)      # root:root
        struct.pack_into('<I', raw, 44, links)
        return bytes(raw).ljust(SLOT, b'\0')

    def parts(self):
        at = 0
        with open(self.path, 'rb') as stream:
            while data := bytearray(stream.read(CHUNK)):
                for start, new in self.edits:
                    low, high = max(start, at), min(start + len(new), at + len(data))
                    if low < high:
                        data[low - at:high - at] = new[low - start:high - start]
                yield bytes(data)
                at += len(data)
        if at != self.old:
            raise DiskError('system.img가 바뀌었어요. 다시 해 주세요.')
        yield self.meta
        for _, _, item in self.files:
            size = 0
            for data in item.read():
                size += len(data)
                yield data
            if size != item.size:
                raise DiskError('고른 파일이 바뀌었어요. 다시 해 주세요. (%s)' % item.path)
            if size % BLOCK:
                yield bytes(BLOCK - size % BLOCK)


# 고른 GApps가 받을 릴리스와 맞지 않을 때. 열쇠는 릴리스가 태블릿 버전인지다
WRONG = {True: '고른 MindTheGapps는 TV용이에요. 태블릿 버전에는 17.0.0-arm64 ZIP을 골라 주세요.',
         False: '고른 MindTheGapps는 태블릿용이에요. TV 버전에는 17.0.0-arm64-ATV의 minimal ZIP을 골라 주세요.'}


def _find(image, path):
    """경로의 nid. 없으면 None"""
    nid = image.root
    for part in path.encode().split(b'/'):
        row = image.entries(nid).get(part)
        if row is None:
            return None
        nid = row[0]
    return nid


def present(path):
    """배포할 수 없는 것(GApps, Widevine)이 이미 들어 있는가."""
    with open(path, 'rb') as stream:
        image = _Image(stream)
        if any(_find(image, target) is not None for target in (WIDEVINE, GMS)):
            return True
        folder, name = GMS_APEX.rsplit('/', 1)
        nid = _find(image, folder)
        return nid is not None and any(entry.startswith(name.encode()) for entry in image.entries(nid))


def is_tablet(path):
    """system.img가 태블릿 버전인가."""
    with open(path, 'rb') as stream:
        return _find(_Image(stream), TABLET_UI) is not None


def digest(parts, step=lambda size: None):
    result, size = hashlib.sha256(), 0
    for part in parts:
        result.update(part)
        size += len(part)
        step(len(part))
    return result.hexdigest(), size


def manifest(text, name, sha, size):
    """manifest.txt에서 한 파일의 해시와 크기를 바꾼다. 설치 화면이 이 값으로 확인한다."""
    rows = [line.split() for line in text.splitlines()]
    if sum(row[-1:] == [name] for row in rows) != 1:
        raise DiskError('manifest.txt에 %s이(가) 없어요.' % name)
    return ''.join('%s %s %s\n' % ((sha, size, name) if row[2] == name else tuple(row)) for row in rows)
