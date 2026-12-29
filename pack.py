#!/usr/bin/env python3
"""릴리스에 올릴 파일을 만든다. 올리지는 않는다.

사용법: pack.py --tag <TVOS 버전> [--tablet-version <TabletOS 버전>] [--repo <계정>/<저장소>] <출력 폴더> [tv=<USB 폴더>] [tv-debug=…] [tablet=…] [tablet-debug=…]
       pack.py --base <주소> <버전> …      올리기 전에 볼 때 (file:// 가능). --tag도 같이 준다
  예: pack.py --tag 1.0.5 --tablet-version 1.0.0 out/ tv=usb-tv tv-debug=usb-tv-debug tablet=usb-tab tablet-debug=usb-tab-debug

릴리스 하나에 빌드마다 ZIP이 하나씩 들어간다(TVOS-1.0.5.zip, TabletOS-1.0.0-debug.zip). TabletOS 버전을 주지 않으면 태그와 같다. ZIP의 내용은 USB에 들어갈 모양 그대로다.
설치기는 GitHub의 최신 릴리스(releases/latest)의 TVOS 정식 버전을 기본으로 보고, 나머지도 고를 수 있다. 무엇을 받을지는 release.json이 정한다.
tv가 없는 릴리스는 "Latest"로 올리면 안 된다. 설치기가 기본으로 받을 버전이 없어서 켜자마자 오류가 난다.

USB 폴더는 make_usb.py --dist로 만들고 check_dist.py를 통과한 것이어야 한다.
여기서도 정해진 파일만 있는지, 커널의 제조사 파일(BL31, board.bin) 자리가 비었는지 본다. 개인용 폴더(순정 백업, 로고, GApps용 커널)는 걸린다.
"""
import argparse
import concurrent.futures
import hashlib
import json
import pathlib
import re
import shutil
import sys
import zipapp
import zipfile
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from kttv_usb import core  # noqa: E402
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$',
                        (HERE / 'installer/facts.h').read_text('utf-8'), re.M))
BL31_AT, BL31_LEN = int(FACTS['BL31_OFFSET']), int(FACTS['BL31_BYTES'])


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(1 << 22):
            result.update(data)
    return result.hexdigest()


def check(usb, paths, tablet):
    """배포해도 되는 USB 폴더인지 본다. version.txt의 내용을 돌려준다."""
    found = sorted(p.relative_to(usb).as_posix() for p in usb.rglob('*') if p.is_file() and not p.name.startswith('._') and p.name != '.DS_Store')
    if found != sorted(paths):
        raise SystemExit('%s: 정해진 파일만 있어야 한다.\n  더 있음: %s\n  없음: %s' % (usb, sorted(set(found) - set(paths)), sorted(set(paths) - set(found))))
    for name in ('kttv/kernel.img', 'kttvboot.img'):
        with open(usb / name, 'rb') as stream:
            stream.seek(BL31_AT)
            if stream.read(BL31_LEN) != bytes(BL31_LEN):
                raise SystemExit('%s: 배포용이 아니다. 제조사 BL31이 들어 있다: %s' % (usb, name))
    rows = [row.split() for row in (usb / 'kttv/manifest.txt').read_text().splitlines()]
    board = [int(row[1]) for row in rows if row[2:] == ['kernel.img:board.bin']]
    if len(board) != 1:
        raise SystemExit('%s: manifest.txt에 board.bin을 채울 자리가 없다. 이대로 배포하면 Wi-Fi가 켜지지 않는다' % usb)
    kernel = (usb / 'kttv/kernel.img').read_bytes()
    if kernel[board[0]:board[0] + int(FACTS['BOARD_BYTES'])] != bytes(int(FACTS['BOARD_BYTES'])):
        raise SystemExit('%s: 배포용이 아니다. 제조사 board.bin이 들어 있다' % usb)
    # 이름과 내용이 다르면 설치 화면이 종류를 잘못 알려 준다. 커널의 표시와 시스템의 앱을 같이 본다.
    if (b'androidboot.kttv.edition = "tablet"' in kernel) != tablet:
        raise SystemExit('%s: 커널이 %s 버전이 아니다' % (usb, '태블릿' if tablet else 'TV'))
    from kttv_usb import addons
    if addons.present(usb / 'kttv/system.img'):
        raise SystemExit('%s: 배포용이 아니다. system.img에 GApps나 Widevine이 들어 있다' % usb)
    if addons.is_tablet(usb / 'kttv/system.img') != tablet:
        raise SystemExit('%s: system.img가 %s 버전이 아니다' % (usb, '태블릿' if tablet else 'TV'))
    version = (usb / 'kttv/version.txt').read_text().strip()
    if not re.fullmatch(r'[\w.-]+', version):
        raise SystemExit('%s: 버전이 이상하다: %s' % (usb, version))
    return version


def make_zip(usb, paths, target):
    """USB에 들어갈 모양 그대로 묶는다. 시각을 고정해서 내용이 같으면 ZIP도 같다."""
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in paths:
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o100644 << 16
            with open(usb / name, 'rb') as source, archive.open(info, 'w') as stream:
                shutil.copyfileobj(source, stream, 1 << 22)
    if target.stat().st_size >= 2 << 30:
        raise SystemExit('GitHub 릴리스 자산은 2 GiB보다 작아야 한다: %s' % target)


def build(usb, name, paths, out):
    system = check(usb, paths, core.is_tablet(name))
    target = out / core.zip_name(name)
    make_zip(usb, paths, target)
    files = [{'path': path, 'size': (usb / path).stat().st_size, 'sha256': digest(usb / path)} for path in paths]
    return {'system': system, 'files': files, 'zip': {'name': target.name, 'size': target.stat().st_size, 'sha256': digest(target)}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tag', required=True)
    parser.add_argument('--tablet-version')
    parser.add_argument('--base')
    parser.add_argument('--repo', default='nabi-chan/kt-tv-table')
    parser.add_argument('out', type=pathlib.Path)
    parser.add_argument('usb', nargs='+')
    args = parser.parse_args()
    tablet = args.tablet_version or args.tag
    if not all(re.fullmatch(r'\d+\.\d+\.\d+', version) for version in (args.tag, tablet)) or not re.fullmatch(r'[\w.-]+/[\w.-]+', args.repo):
        raise SystemExit('버전(1.0.0)이나 저장소(계정/이름)가 이상하다: %s %s %s' % (args.tag, tablet, args.repo))
    if args.base:
        base = latest = args.base.rstrip('/')
    else:
        releases = 'https://github.com/%s/releases' % args.repo
        base, latest = '%s/download/%s' % (releases, args.tag), releases + '/latest/download'
    if not re.fullmatch(r"(https|http|file)://[\w./:%+~-]+", base):
        raise SystemExit('주소가 이상하다: %s' % base)
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit('출력 폴더가 비어 있지 않다: %s' % args.out)
    folders = dict(row.split('=', 1) for row in args.usb)
    names = {'tv': args.tag, 'tv-debug': args.tag + '-debug', 'tablet': tablet + '-tablet', 'tablet-debug': tablet + '-tablet-debug'}
    if set(folders) - set(names) or len(folders) != len(args.usb):
        raise SystemExit('빌드는 %s 중에서 한 번씩 준다' % ', '.join(names))
    if 'tv' not in folders:
        print('주의: TVOS 정식 버전이 없다. 이 릴리스를 "Latest"로 올리지 않는다')

    args.out.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = {names[kind]: pool.submit(build, pathlib.Path(folder), names[kind], core.PATHS, args.out) for kind, folder in folders.items()}
        builds = {name: job.result() for name, job in jobs.items()}
    (args.out / 'release.json').write_text(json.dumps({'version': args.tag, 'base': base, 'builds': builds}, indent=1) + '\n')

    app = args.out / 'kttv-usb.pyz'
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(HERE / 'kttv_usb', pathlib.Path(folder, 'kttv_usb'), ignore=shutil.ignore_patterns('__pycache__'))
        pathlib.Path(folder, 'kttv_usb/_base.py').write_text('BASE = %r\n' % latest)
        zipapp.create_archive(folder, app, main='kttv_usb.gui:main', compressed=True)

    values = {'BASE': base, 'LATEST': latest, 'APP_SHA': digest(app)}
    for line in (HERE / 'python.lock').read_text('utf-8').splitlines():
        if line and not line.startswith('#'):
            values['PY_VERSION'], platform, values['PY_URL_' + platform], values['PY_SHA_' + platform] = line.split()
    for name in ('KttvUsb.sh', 'KttvUsb.ps1'):
        text = (HERE / name).read_bytes().decode('utf-8')
        text = re.sub(r'@([A-Z][\w-]*)@', lambda match: values[match.group(1)], text)
        (args.out / name).write_bytes(text.encode('utf-8'))
    (args.out / 'KttvUsb.sh').chmod(0o755)

    for path in sorted(args.out.iterdir()):
        print('%12d  %s' % (path.stat().st_size, path.name))
    print('\nmacOS    curl -fsSL %s/KttvUsb.sh | sh\nWindows  irm %s/KttvUsb.ps1 | iex' % (latest, latest))


if __name__ == '__main__':
    main()
