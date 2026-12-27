"""릴리스에서 설치 파일을 받아 USB에 넣는다. 화면과 상관없는 부분.

순서: 받기(SHA-256 확인) → 파티션 → 복사 → USB에서 다시 읽어 확인.
USB에 순정 백업(kttv/backup)이 있으면 포맷하지 않고 설치 파일만 바꾼다. 그 백업은 순정으로 돌아가는 유일한 사본이다.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

from . import addons, disks, stock
from .disks import DiskError

# USB에 들어갈 수 있는 파일. 뒤로 갈수록 늦게 쓴다. kttvboot.img가 맨 끝이라, 만들다 만 USB로는 설치 화면이 뜨지 않는다.
PATHS = ('kttv/system.img', 'kttv/kernel.img', 'kttv/version.txt', 'kttv/manifest.txt', 'SmartFactory.apk', 'kttvboot.img')
CHUNK = 4 << 20
CACHE = Path(os.environ.get('KTTV_USB_TEMP') or Path(tempfile.gettempdir(), 'kttv-usb'))


def base_url():
    """최신 릴리스의 자산 주소. pack.py가 _base.py를 만들어 넣는다. KTTV_USB_BASE(file:// 가능)가 먼저다."""
    url = os.environ.get('KTTV_USB_BASE')
    if not url:
        try:
            from ._base import BASE as url
        except ImportError:
            raise DiskError('받을 릴리스가 정해지지 않았어요. KTTV_USB_BASE에 주소를 넣고 실행하세요.')
    return url.rstrip('/')


def _open(url, start=0):
    request = urllib.request.Request(url, headers={'User-Agent': 'kttv-usb', **({'Range': 'bytes=%d-' % start} if start else {})})
    return urllib.request.urlopen(request, timeout=30)


def list_releases():
    """고를 수 있는 다른 릴리스의 태그. 새것부터 나온다. 최신 정식 릴리스를 받는 데는 필요 없으므로 실패하면 빈 목록이다."""
    match = re.fullmatch(r'https://github\.com/([\w.-]+/[\w.-]+)/releases/latest/download', base_url())
    if not match:
        return []
    try:
        with _open('https://api.github.com/repos/%s/releases?per_page=100' % match.group(1)) as stream:
            return [row['tag_name'] for row in json.load(stream) if re.fullmatch(r'\d+\.\d+\.\d+(-tablet)?(-debug)?', row['tag_name'])
                    and not row['draft'] and any(asset['name'] == 'release.json' for asset in row['assets'])]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def is_debug(version):
    return version.endswith('-debug')


def title(version):
    """사람에게 보일 이름. 1.0.3은 TVOS 1.0.3, 1.0.0-tablet-debug는 TabletOS 1.0.0 디버그다."""
    return ('TabletOS ' if is_tablet(version) else 'TVOS ') + version.split('-')[0] + (' 디버그' if is_debug(version) else '')


def is_tablet(version):
    return '-tablet' in version


def check_additions(release, additions):
    """고른 GApps가 릴리스의 종류와 맞는지. 받기 전에 이름으로 먼저 보고, 넣을 때 이미지로 다시 본다 (addons.Patch)."""
    tablet = is_tablet(release['version'])
    if any(item.tablet not in (None, tablet) for item in additions):
        raise DiskError(addons.WRONG[tablet])


def load_release(tag=None):
    """릴리스 정보를 읽는다. tag가 없으면 최신 정식 릴리스다 (디버그 버전은 GitHub의 최신 릴리스가 되지 않는다)."""
    url = base_url()
    if tag:
        url = url.removesuffix('/latest/download') + '/download/' + tag
    try:
        with _open(url + '/release.json') as stream:
            release = json.load(stream)
    except (OSError, ValueError) as error:
        raise DiskError('릴리스 정보를 받지 못했어요. 인터넷 연결을 확인하세요.\n%s' % error)
    if sorted(item['path'] for item in release['files']) != sorted(PATHS):
        raise DiskError('이 릴리스는 지금 도구와 맞지 않아요. 도구를 다시 받아 주세요.')
    if tag and release['version'] != tag:
        raise DiskError('받은 릴리스 정보가 고른 버전(%s)과 달라요.' % tag)
    release['files'].sort(key=lambda item: PATHS.index(item['path']))
    # 파일은 그 버전에 고정된 주소에서 받는다. 받는 사이에 새 릴리스가 올라와도 두 버전이 섞이지 않는다.
    if os.environ.get('KTTV_USB_BASE') or not release.get('base'):
        release['base'] = url
    return release


def total(release):
    return sum(item['size'] for item in release['files'])


def digest(path, step=lambda size: None):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(CHUNK):
            result.update(data)
            step(len(data))
    return result.hexdigest()


def _cached(release, item):
    return CACHE / 'images' / release['version'] / Path(item['path']).name


def download(release, step=lambda size: None):
    """파일을 임시 폴더에 받는다. 끊기면 다음에 이어서 받는다."""
    todo = 0
    for item in release['files']:
        path = _cached(release, item)
        if not (path.exists() and path.stat().st_size == item['size']):
            todo += item['size']
    folder = CACHE / 'images' / release['version']
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < todo + (200 << 20):
        raise DiskError('컴퓨터의 저장 공간이 부족해요. %.1f GB를 비워 주세요.' % ((todo + (200 << 20)) / 1e9))
    for item in release['files']:
        path = _cached(release, item)
        if path.exists() and path.stat().st_size == item['size'] and digest(path) == item['sha256']:
            step(item['size'])
            continue
        path.unlink(missing_ok=True)
        part = path.with_name(path.name + '.part')
        have = part.stat().st_size if part.exists() else 0
        if have >= item['size']:
            part.unlink()
            have = 0
        url = release['base'].rstrip('/') + '/' + path.name
        try:
            with _open(url, have) as source:
                if have and getattr(source, 'status', None) != 206:
                    have = 0        # 서버가 이어받기를 모른다. 처음부터 받는다
                step(have)
                with open(part, 'ab' if have else 'wb') as target:
                    while have < item['size'] and (data := source.read(min(CHUNK, item['size'] - have))):
                        target.write(data)
                        have += len(data)
                        step(len(data))
        except OSError as error:
            raise DiskError('%s을(를) 받다가 끊겼어요. 다시 누르면 이어서 받아요.\n%s' % (path.name, error))
        if have != item['size']:
            raise DiskError('%s을(를) 받다가 끊겼어요. 다시 누르면 이어서 받아요.' % path.name)
        if digest(part) != item['sha256']:
            part.unlink()
            raise DiskError('받은 %s이(가) 릴리스와 달라요. 다시 눌러 새로 받아 주세요.' % path.name)
        part.replace(path)


def clear_images():
    shutil.rmtree(CACHE / 'images', ignore_errors=True)


def plan(disk):
    """이 USB에 할 일: 'erase'(포맷) 또는 'keep'(백업을 두고 파일만 바꾸기). 손대면 안 되는 USB면 멈춘다."""
    for volume in disk.volumes:
        if not volume.path:
            if disk.mbr and volume.number == 1 and volume.fat32:
                raise DiskError('USB 메모리를 열 수 없어서 순정 백업이 있는지 모르겠어요.\n뺐다가 다시 꽂아 주세요.')
            continue
        kttv = Path(volume.path, 'kttv')
        try:
            busy = (kttv / 'job.txt').exists()
            backup = (kttv / 'backup').is_dir() and any((kttv / 'backup').iterdir())
        except OSError as error:
            raise DiskError('USB 메모리의 내용을 읽지 못해서 멈췄어요.\n%s' % error)
        if busy:
            raise DiskError('설치하다가 멈춘 USB예요. 테이블TV에 꽂고 켜서 먼저 끝내 주세요.')
        if backup:
            if disk.mbr and volume.number == 1 and volume.fat32:
                return 'keep'
            raise DiskError('순정 백업이 들어 있는데 USB의 형식이 달라요.\nkttv 폴더를 컴퓨터에 옮겨 둔 뒤 다시 해 주세요.')
    return 'erase'


def _clean_appledouble(root):
    """macOS가 FAT32에 만드는 ._ 파일 중 우리가 쓴 파일의 것만 지운다."""
    for name in PATHS + ('kttv',):
        path = root / name
        path.with_name('._' + path.name).unlink(missing_ok=True)


def _read(path):
    with open(path, 'rb') as stream:
        while data := stream.read(CHUNK):
            yield data


def add_files(release, additions, step=lambda size: None):
    """받은 system.img에 사용자가 고른 파일을 넣은 것으로 바꾼다. (바뀐 목록, {경로: 내용})을 돌려준다. 받은 파일은 그대로다."""
    system = next(item for item in release['files'] if item['path'] == 'kttv/system.img')
    listing = next(item for item in release['files'] if item['path'] == 'kttv/manifest.txt')
    patch = addons.Patch(_cached(release, system), additions)
    done = 0

    def count(size):
        nonlocal done
        done += size
        step(done / patch.size)
    sha, size = addons.digest(patch.parts(), count)
    if size != patch.size:
        raise DiskError('고른 파일이 바뀌었어요. 다시 해 주세요.')
    text = addons.manifest(_cached(release, listing).read_text(), 'system.img', sha, size).encode()
    new = {system['path']: (size, sha), listing['path']: (len(text), hashlib.sha256(text).hexdigest())}
    files = [{'path': item['path'], 'size': new[item['path']][0], 'sha256': new[item['path']][1]} if item['path'] in new else item
             for item in release['files']]
    return {**release, 'files': files}, {system['path']: patch.parts, listing['path']: lambda: [text]}


def fill_stock(release, pieces):
    """받은 커널 이미지 두 개의 빈자리를 순정 백업에서 꺼낸 것으로 채운다. add_files와 같은 모양으로 돌려준다."""
    items = {Path(item['path']).name: item for item in release['files']}
    images = stock.fill({name: _cached(release, items[name]).read_bytes() for name in ('kernel.img', 'kttvboot.img')},
                        _cached(release, items['manifest.txt']).read_text(), pieces)
    new = {items[name]['path']: data for name, data in images.items()}
    files = [{**item, 'sha256': hashlib.sha256(new[item['path']]).hexdigest()} if item['path'] in new else item for item in release['files']]
    return {**release, 'files': files}, {path: lambda data=data: [data] for path, data in new.items()}


def make(disk, expected, release, report, additions=()):
    """USB를 만든다. expected는 사용자가 확인한 할 일이다. report(단계 이름, 0~1 또는 None)를 부른다.
    additions는 사용자가 고른 GApps와 Widevine이다 (addons.load_gapps, addons.load_widevine)."""
    size = total(release)
    changed = {}

    def progress(label):
        done = 0

        def step(count):
            nonlocal done
            done += count
            report(label, min(done / size, 1))
        report(label, 0)
        return step

    download(release, progress('설치 파일을 받고 있어요'))
    if additions:
        words = '고른 파일을 시스템에 넣고 있어요'
        report(words, 0)
        release, changed = add_files(release, additions, lambda part: report(words, min(part, 1)))
        size = total(release)
    disk = disks.find(disk)
    if plan(disk) != expected:
        raise DiskError('USB 메모리의 내용이 바뀌었어요. 다시 골라 주세요.')
    if expected == 'keep':
        report('순정 백업에서 부팅에 필요한 파일을 꺼내고 있어요', None)
        try:
            pieces = stock.load(Path(disk.volumes[0].path))
        except OSError as error:
            raise DiskError('USB 메모리의 내용을 읽지 못해서 멈췄어요.\n%s' % error)
        if pieces:
            release, filled = fill_stock(release, pieces)
            changed.update(filled)
    if expected == 'erase':
        report('USB 메모리를 포맷하고 있어요', None)
        disk = disks.erase(disk)
    root = Path(disk.volumes[0].path)
    try:
        # 끝에 쓰는 것부터 지운다. 중간에 멈춰도 새 파일과 옛 파일이 섞인 USB로 설치되지 않는다.
        for name in reversed(PATHS):
            path = root / name
            if path.exists():
                path.unlink()
        if shutil.disk_usage(root).free < size + (16 << 20):
            raise DiskError('USB 메모리의 남은 공간이 부족해요.')
        step = progress('USB 메모리에 복사하고 있어요')
        (root / 'kttv').mkdir(exist_ok=True)
        for item in release['files']:
            source = changed[item['path']]() if item['path'] in changed else _read(_cached(release, item))
            with open(root / item['path'], 'wb') as target:
                for data in source:
                    target.write(data)
                    target.flush()
                    os.fsync(target.fileno())       # 진행률이 실제로 쓴 만큼만 오르게 한다
                    step(len(data))
        disk = disks.reopen(disk)
        root = Path(disk.volumes[0].path)
        step = progress('복사한 내용을 확인하고 있어요')
        for item in release['files']:
            if digest(root / item['path'], step) != item['sha256']:
                raise DiskError('복사한 내용이 달라요. 다른 USB 메모리를 써 보세요. (%s)' % item['path'])
        if not disks.WINDOWS:
            _clean_appledouble(root)
    except OSError as error:
        raise DiskError('USB 메모리에 쓰지 못했어요. 빠지지 않았는지 확인하세요.\n%s' % error)
    report('마무리하고 있어요', None)
    return disks.eject(disk)
