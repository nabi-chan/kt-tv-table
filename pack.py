#!/usr/bin/env python3
"""릴리스에 올릴 파일을 만든다. 올리지는 않는다.

사용법: pack.py --tag <릴리스 태그, 디버그 버전은 1.0.0-debug> [--repo <계정>/<저장소>] <배포용 USB 폴더> <출력 폴더>
       pack.py --base <주소> <배포용 USB 폴더> <출력 폴더>      올리기 전에 볼 때 (file:// 가능)
  예: pack.py --tag 1.0.0 usb-dist out/

설치기는 GitHub의 최신 릴리스(releases/latest)를 기본으로 보고, 다른 릴리스도 고를 수 있다. 어떤 파일을 받을지는 그 릴리스의 release.json이 정한다.
디버그 버전과 태블릿 버전(1.0.0-tablet)은 GitHub에서 pre-release로 올린다. 그래야 최신 릴리스가 되지 않는다. USB 만들기 프로그램은 넣지 않는다(정식 버전의 것으로 고른다).

USB 폴더는 make_usb.py --dist로 만들고 check_dist.py를 통과한 것이어야 한다.
여기서도 정해진 파일만 있는지, 커널의 제조사 파일(BL31, board.bin) 자리가 비었는지 본다. 개인용 폴더(순정 백업, 로고, GApps용 커널)는 걸린다.
"""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import sys
import zipapp
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$',
                        (HERE / 'installer/facts.h').read_text('utf-8'), re.M))
BL31_AT, BL31_LEN = int(FACTS['BL31_OFFSET']), int(FACTS['BL31_BYTES'])


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(1 << 22):
            result.update(data)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument('--tag')
    where.add_argument('--base')
    parser.add_argument('--repo', default='nabi-chan/kt-tv-table')
    parser.add_argument('usb', type=pathlib.Path)
    parser.add_argument('out', type=pathlib.Path)
    args = parser.parse_args()
    if args.tag:
        if not re.fullmatch(r'\d+\.\d+\.\d+(-tablet)?(-debug)?', args.tag) or not re.fullmatch(r'[\w.-]+/[\w.-]+', args.repo):
            raise SystemExit('태그(1.0.0)나 저장소(계정/이름)가 이상하다: %s %s' % (args.tag, args.repo))
        releases = 'https://github.com/%s/releases' % args.repo
        base, latest = '%s/download/%s' % (releases, args.tag), releases + '/latest/download'
    else:
        base = latest = args.base.rstrip('/')
    if not re.fullmatch(r"(https|http|file)://[\w./:%+~-]+", base):
        raise SystemExit('주소가 이상하다: %s' % base)
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit('출력 폴더가 비어 있지 않다: %s' % args.out)

    namespace = {}
    source = (HERE / 'kttv_usb/core.py').read_text('utf-8')
    exec(re.search(r'^PATHS = \(.*?\)$', source, re.M | re.S).group(0), namespace)
    paths = namespace['PATHS']
    found = sorted(p.relative_to(args.usb).as_posix() for p in args.usb.rglob('*') if p.is_file() and not p.name.startswith('._') and p.name != '.DS_Store')
    if found != sorted(paths):
        raise SystemExit('USB 폴더에 정해진 파일만 있어야 한다.\n  더 있음: %s\n  없음: %s' % (sorted(set(found) - set(paths)), sorted(set(paths) - set(found))))
    for name in ('kttv/kernel.img', 'kttvboot.img'):
        with open(args.usb / name, 'rb') as stream:
            stream.seek(BL31_AT)
            if stream.read(BL31_LEN) != bytes(BL31_LEN):
                raise SystemExit('배포용이 아니다. 제조사 BL31이 들어 있다: %s' % name)
    rows = [row.split() for row in (args.usb / 'kttv/manifest.txt').read_text().splitlines()]
    board = [int(row[1]) for row in rows if row[2:] == ['kernel.img:board.bin']]
    if len(board) != 1:
        raise SystemExit('manifest.txt에 board.bin을 채울 자리가 없다. 이대로 배포하면 Wi-Fi가 켜지지 않는다')
    with open(args.usb / 'kttv/kernel.img', 'rb') as stream:
        stream.seek(board[0])
        if stream.read(int(FACTS['BOARD_BYTES'])) != bytes(int(FACTS['BOARD_BYTES'])):
            raise SystemExit('배포용이 아니다. 제조사 board.bin이 들어 있다')

    sys.path.insert(0, str(HERE))
    from kttv_usb import addons
    if addons.present(args.usb / 'kttv/system.img'):
        raise SystemExit('배포용이 아니다. system.img에 GApps나 Widevine이 들어 있다')

    args.out.mkdir(parents=True, exist_ok=True)
    files = []
    for name in paths:
        target = args.out / pathlib.Path(name).name
        shutil.copyfile(args.usb / name, target)
        files.append({'path': name, 'size': target.stat().st_size, 'sha256': digest(target)})
        if files[-1]['size'] >= 2 << 30:
            raise SystemExit('GitHub 릴리스 자산은 2 GiB보다 작아야 한다: %s' % name)
    version = (args.usb / 'kttv/version.txt').read_text().strip()
    if not re.fullmatch(r'[\w.-]+', version):
        raise SystemExit('버전이 이상하다: %s' % version)
    (args.out / 'release.json').write_text(json.dumps({'version': args.tag or version, 'system': version, 'base': base, 'files': files}, indent=1) + '\n')

    if args.tag and '-' in args.tag:
        for path in sorted(args.out.iterdir()):
            print('%12d  %s' % (path.stat().st_size, path.name))
        print('\n디버그·태블릿 버전: GitHub에 pre-release로 올릴 것')
        return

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
