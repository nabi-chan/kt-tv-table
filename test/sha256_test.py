#!/usr/bin/env python3
"""installer/sha256.h를 파이썬의 hashlib과 비교한다. arm64 Linux에서 실행하면 SHA 명령을 쓰는 쪽과 C 쪽을 둘 다 본다."""
import hashlib
import os
import pathlib
import random
import subprocess
import tempfile

HEADER = pathlib.Path(__file__).resolve().parent.parent / 'installer'
CODE = r'''
#include <stdlib.h>
#include "sha256.h"
/* 표준입력: <첫 조각 크기> <전체 크기> 줄 다음에 내용. 두 번에 나눠 넣는다 */
int main(void)
{
	size_t cut, len;
	char hex[65];
	while (scanf("%zu %zu", &cut, &len) == 2) {
		unsigned char *p = malloc(len + 1);
		struct sha256 s;
		getchar();
		if (fread(p, 1, len, stdin) != len)
			return 1;
		sha256_init(&s);
		sha256_add(&s, p, cut);
		sha256_add(&s, p + cut, len - cut);
		sha256_hex(&s, hex);
		puts(hex);
		sha256_of(p, len, hex);
		puts(hex);
		free(p);
	}
}
'''
random.seed(1)
cases = [os.urandom(n) for n in list(range(0, 200)) + [4095, 4096, 100003, 1 << 20]]
stdin = b''.join(b'%d %d\n' % (random.randint(0, len(c)), len(c)) + c + b'\n' for c in cases)
want = [hashlib.sha256(c).hexdigest() for c in cases for _ in range(2)]
with tempfile.TemporaryDirectory() as folder:
    source = pathlib.Path(folder, 't.c')
    source.write_text(CODE)
    for name, flags in (('기본', []), ('C만', ['-DKTTV_SHA_C_ONLY'])):
        program = pathlib.Path(folder, 't')
        subprocess.run(['cc', '-O2', '-w', '-I', HEADER, '-o', program, source] + flags, check=True)
        got = subprocess.run([program], input=stdin, stdout=subprocess.PIPE, check=True).stdout.decode().split()
        assert got == want, name
        print('통과: %s (%d개)' % (name, len(want)))
