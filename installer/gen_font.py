#!/usr/bin/env python3
"""설치 화면에 쓰는 글자만 뽑아 font.bin을 만든다.

사용법: gen_font.py <글꼴.ttf> <출력>     (Pillow가 필요하다)
        gen_font.py --check <font.bin>    소스의 글자가 전부 들어 있는지만 본다 (Pillow 불필요)

글자는 installer.c와 ui.h의 문자열에서 모은다. 문구를 바꾸면 다시 만든다. 빌드가 --check로 빠진 글자를 잡는다.
글꼴은 Noto Sans KR(OFL 1.1)이다. 형식은 ui.h의 struct font_size, struct glyph.
"""
import pathlib
import re
import struct
import sys

SIZES = (40, 64)
HERE = pathlib.Path(__file__).resolve().parent


def wanted():
    chars = set(map(chr, range(32, 127)))
    for name in ('installer.c', 'ui.h'):
        code = re.sub(r'/\*.*?\*/', '', (HERE / name).read_text(), flags=re.S)
        for literal in re.findall(r'"((?:[^"\\\n]|\\.)*)"', code):
            chars.update(c for c in literal if ord(c) > 126)
    return sorted(map(ord, chars))


def check(path):
    data = pathlib.Path(path).read_bytes()
    assert data[:4] == b'KFNT'
    for i in range(struct.unpack_from('<I', data, 4)[0]):
        px, _, _, count, table = struct.unpack_from('<5I', data, 8 + 20 * i)
        have = {struct.unpack_from('<I', data, table + 20 * k)[0] for k in range(count)}
        missing = [chr(c) for c in wanted() if c not in have]
        if missing:
            raise SystemExit('font.bin에 없는 글자(%dpx): %s. gen_font.py로 다시 만든다' % (px, ''.join(missing)))


def main():
    if sys.argv[1] == '--check':
        return check(sys.argv[2])
    from PIL import Image, ImageDraw, ImageFont
    codes = wanted()
    head = 8 + 20 * len(SIZES)
    tables, bitmaps = b'', b''
    base = head + 20 * len(codes) * len(SIZES)
    sizes = b''
    for index, px in enumerate(SIZES):
        font = ImageFont.truetype(sys.argv[1], px)
        try:
            font.set_variation_by_axes([500 if px < 50 else 700])
        except OSError:
            pass
        ascent, descent = font.getmetrics()
        sizes += struct.pack('<5I', px, ascent, ascent + descent, len(codes), head + 20 * len(codes) * index)
        for code in codes:
            box = font.getbbox(chr(code))
            w, h = max(0, box[2] - box[0]), max(0, box[3] - box[1])
            pixels = b''
            if w and h:
                image = Image.new('L', (w, h), 0)
                ImageDraw.Draw(image).text((-box[0], -box[1]), chr(code), font=font, fill=255)
                pixels = image.tobytes()
            tables += struct.pack('<IHHhhHHI', code, w, h, box[0], box[1], round(font.getlength(chr(code))), 0,
                                  base + len(bitmaps))
            bitmaps += pixels
    pathlib.Path(sys.argv[2]).write_bytes(b'KFNT' + struct.pack('<I', len(SIZES)) + sizes + tables + bitmaps)
    print('글자 %d개, %d B' % (len(codes), head + len(tables) + len(bitmaps)))


if __name__ == '__main__':
    main()
