#!/usr/bin/env python3
"""ktt의 spi_identity.c를 이 툴에 맞게 고친다. 사용법: patch_spi.py <원본> <결과>

1. 모델 검사 문자열을 CT1105_BW로 바꾼다.
2. 전원을 켠 뒤 두 번째부터도 읽게 한다. 원본은 시작할 때 OP 레지스터가 켜진 직후 값(0x1c4)이어야 한다고 보는데,
   한 번 읽고 나면 마지막 명령의 값(0x84 또는 0xc4)이 남는다(docs/steps/09). 확인 앱은 확인할 때와 부팅 설정을
   바꾸기 직전에 읽으므로 두 번째가 늘 controller_state_changed로 멈췄다. 이 값은 읽는 동안 명령과 명령 사이의
   상태와 같다. 실행 중 표시(비트 0)가 꺼진 이 두 값만 더 받아들이고, 나머지 레지스터는 그대로 확인한다.
"""
import sys

text = open(sys.argv[1], encoding='utf-8').read()
for old, new in (
    ('"ro.product.model", "CT1105_SB"', '"ro.product.model", "CT1105_BW"'),
    ('static void spi_run_backup(struct spi_io *io, struct spi_backup_result *result,\n'
     '        uint8_t *payload, size_t capacity) {\n',
     '/* kttv: 앞서 끝난 읽기가 남긴 OP 값이면 그 값에서 시작한다 */\n'
     'static int spi_accept_finished(struct spi_run *run) {\n'
     '    uint32_t op;\n'
     '    int reason = spi_read_register(run, R_OP, &op);\n'
     '    if (!reason && (op == 0x84 || op == 0xc4)) run->expected[R_OP] = op;\n'
     '    return reason;\n'
     '}\n\n'
     'static void spi_run_backup(struct spi_io *io, struct spi_backup_result *result,\n'
     '        uint8_t *payload, size_t capacity) {\n'),
    ('    run.deadline += SPI_BACKUP_MS;\n'
     '    memcpy(run.expected, spi_baseline, sizeof(run.expected));\n'
     '    reason = io->prepare(io->context, run.deadline);\n'
     '    if (reason) goto out;\n',
     '    run.deadline += SPI_BACKUP_MS;\n'
     '    memcpy(run.expected, spi_baseline, sizeof(run.expected));\n'
     '    reason = io->prepare(io->context, run.deadline);\n'
     '    if (reason) goto out;\n'
     '    if ((reason = spi_accept_finished(&run))) goto out;\n'),
):
    assert text.count(old) == 1, old
    text = text.replace(old, new)
open(sys.argv[2], 'w', encoding='utf-8').write(text)
