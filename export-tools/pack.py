#!/usr/bin/env python3
"""릴리스에 올릴 파일을 만든다. 올리지는 않는다.

사용법: pack.py --base <릴리스 자산 주소> <배포용 USB 폴더> <출력 폴더>
  예: pack.py --base https://github.com/<계정>/<저장소>/releases/download/<태그> usb-064-dist out/

USB 폴더는 tools/usb-installer/make_usb.py --dist로 만들고 check_dist.py를 통과한 것이어야 한다.
여기서도 정해진 파일만 있는지, 커널의 제조사 BL31 자리가 비었는지 본다. 개인용 폴더(순정 백업, 로고, GApps용 커널)는 걸린다.
"""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import zipapp
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
FACTS = dict(re.findall(r'^#define FACT_(\w+) "?([^"\n]+)"?$',
                        (HERE.parent / 'tools/usb-installer/installer/facts.h').read_text('utf-8'), re.M))
BL31_AT, BL31_LEN = int(FACTS['BL31_OFFSET']), int(FACTS['BL31_BYTES'])


def digest(path):
    result = hashlib.sha256()
    with open(path, 'rb') as stream:
        while data := stream.read(1 << 22):
            result.update(data)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', required=True)
    parser.add_argument('usb', type=pathlib.Path)
    parser.add_argument('out', type=pathlib.Path)
    args = parser.parse_args()
    base = args.base.rstrip('/')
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
    (args.out / 'release.json').write_text(json.dumps({'version': version, 'files': files}, indent=1) + '\n')

    app = args.out / 'kttv-usb.pyz'
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(HERE / 'kttv_usb', pathlib.Path(folder, 'kttv_usb'), ignore=shutil.ignore_patterns('__pycache__'))
        pathlib.Path(folder, 'kttv_usb/_base.py').write_text('BASE = %r\n' % base)
        zipapp.create_archive(folder, app, main='kttv_usb.gui:main', compressed=True)

    values = {'BASE': base, 'APP_SHA': digest(app)}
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
    print('\nmacOS    curl -fsSL %s/KttvUsb.sh | sh\nWindows  irm %s/KttvUsb.ps1 | iex' % (base, base))


if __name__ == '__main__':
    main()
