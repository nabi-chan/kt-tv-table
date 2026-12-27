"""릴리스에서 비워 둔 제조사 파일을 USB의 순정 백업에서 꺼내 커널 이미지에 채운다.

처음 설치할 때는 확인 앱이 기기에서 꺼내 채운다. LineageOS를 설치한 뒤에는 앱이 돌지 않으므로, USB를 다시 만들 때 여기서 채운다.
값은 installer/facts.h와 같아야 한다 (test/stock_test.py가 확인한다).
"""
import hashlib

from .disks import DiskError

CHUNK = 64 << 20                    # 백업 파일 하나의 크기 (installer.c의 CHUNK)
BL31 = 'b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d'
BL31_BYTES, BL31_OFFSET, P18_BL31_OFFSET = 36904, 16520, 24712
BOARD = '859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44'
BOARD_BYTES, P19_BOARD_OFFSET = 8124, 108687360
BOARD_ROW = 'kernel.img:board.bin'  # manifest.txt의 이 줄은 크기 자리에 kernel.img 안의 위치를 적는다


def _good(data, sha):
    return hashlib.sha256(data).hexdigest() == sha


def _read(folder, part, offset, size):
    """백업한 파티션의 한 곳. 0뿐인 조각은 파일이 없다."""
    path = folder / ('p%02d.%03d' % (part, offset // CHUNK))
    if not path.exists():
        return b''
    with open(path, 'rb') as stream:
        stream.seek(offset % CHUNK)
        return stream.read(size)


def _board(folder):
    data = _read(folder, 19, P19_BOARD_OFFSET, BOARD_BYTES)
    if _good(data, BOARD):
        return data
    # 파일이 다른 자리에 있는 기기를 위해 4 KiB 경계마다 찾는다
    for path in sorted(folder.glob('p19.*')):
        chunk = path.read_bytes()
        for at in range(0, len(chunk), 4096):
            if chunk[at:at + 1] != b'\0' and _good(chunk[at:at + BOARD_BYTES], BOARD):
                return chunk[at:at + BOARD_BYTES]
    return None


def load(root):
    """USB의 순정 백업에서 (BL31, board.bin)을 꺼낸다. 끝난 백업이 없으면 None이다. 이때 기기는 아직 순정이라 앱이 채운다."""
    folders = [path.parent for path in sorted((root / 'kttv/backup').glob('*/backup.txt'))]
    for folder in folders:
        bl31 = _read(folder, 18, P18_BL31_OFFSET, BL31_BYTES)
        board = _board(folder) if _good(bl31, BL31) else None
        if board:
            return bl31, board
    if folders:
        raise DiskError('USB에 있는 순정 백업이 손상돼서 부팅에 필요한 파일을 꺼내지 못했어요. 아무것도 바꾸지 않았어요.\n'
                        '컴퓨터에 따로 보관한 kttv/backup 폴더가 있으면 USB에 다시 복사한 뒤 해 보세요.')
    return None


def fill(images, manifest, pieces):
    """{이름: 내용}인 커널 이미지 두 개를 채운다. 채운 결과가 manifest.txt의 해시와 같아야 한다."""
    rows = {row[2]: row for row in map(str.split, manifest.splitlines()) if len(row) == 3}
    bl31, board = pieces
    result = {}
    for name, data in images.items():
        data = bytearray(data)
        data[BL31_OFFSET:BL31_OFFSET + BL31_BYTES] = bl31
        if name == 'kernel.img' and BOARD_ROW in rows:
            at = int(rows[BOARD_ROW][1])
            data[at:at + BOARD_BYTES] = board
        if name not in rows or not _good(data, rows[name][0]):
            raise DiskError('%s을(를) 완성하지 못했어요. 아무것도 바꾸지 않았어요.' % name)
        result[name] = bytes(data)
    return result
