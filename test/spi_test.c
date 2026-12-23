/*
 * SPI 읽기 코드를 가짜 제어기로 돌린다. 전원을 켠 뒤 여러 번 읽어도 되는지 본다.
 * cc -DSPI_IDENTITY_HOST_TEST -DSOURCE='"<고친 spi_identity.c>"' spi_test.c -o spi_test && ./spi_test <SPI 사본 4 MiB> [원본이면 1]
 */
#include SOURCE
#include <assert.h>

static uint8_t flash[SPI_ARRAY_BYTES], got[SPI_ARRAY_BYTES], fifo[SPI_CHUNK_BYTES];
static uint32_t regs[0x100];
static uint64_t ticks;

static int m_ok(void *c) { (void)c; return SPI_OK; }
static int m_prepare(void *c, uint64_t d) { (void)c; (void)d; return SPI_OK; }
static int m_clock(void *c, uint32_t *v) { (void)c; *v = SPI_CLOCK; return SPI_OK; }
static int m_read(void *c, uint32_t at, uint32_t *v) { (void)c; *v = regs[at]; return SPI_OK; }
static int m_write(void *c, uint32_t at, uint32_t v) {
    (void)c;
    assert(spi_write_allowed_backup(at, v));
    regs[at] = v;
    if (at != 0x3c) return SPI_OK;
    if (regs[0x24] == 3) memcpy(fifo, flash + regs[0x2c], regs[0x38]);
    else if (regs[0x24] == 5) fifo[0] = 0;
    else for (int i = 0; i < 8; i++) fifo[i] = "\xc2\x9e\x16"[i % 3];
    regs[at] = v & ~1u;
    return SPI_OK;
}
static int m_buffer(void *c, uint8_t *out, size_t n) { (void)c; memcpy(out, fifo, n); return SPI_OK; }
static uint64_t m_now(void *c) { (void)c; return ++ticks / 1000; }
static int m_pause(void *c, unsigned ms) { (void)c; (void)ms; return SPI_OK; }
static void m_barrier(void *c, int full) { (void)c; (void)full; }

static const char *once(void) {
    struct spi_io io = {NULL, m_prepare, m_clock, m_read, m_write, m_buffer, m_ok, m_now, m_pause, m_barrier, m_ok};
    struct spi_backup_result result;
    memset(got, 0, sizeof(got));
    spi_run_backup(&io, &result, got, sizeof(got));
    if (result.common.reason == SPI_OK) assert(!memcmp(got, flash, sizeof(got)));
    return result.common.reason == SPI_OK ? "ok" : spi_reason_text(result.common.reason);
}
static void power_on(void) { for (int i = 0; i < R_COUNT; i++) regs[spi_offsets[i]] = spi_baseline[i]; }

int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb");
    int original = argc > 2;
    assert(f && fread(flash, 1, sizeof(flash), f) == sizeof(flash));
    power_on();
    assert(!strcmp(once(), "ok"));
    assert(regs[0x3c] == 0x84);
    if (original) {     /* 고치기 전의 증상이 그대로 나오는지 */
        assert(!strcmp(once(), "controller_state_changed"));
        puts("원본: 두 번째 읽기가 controller_state_changed로 실패");
        return 0;
    }
    assert(!strcmp(once(), "ok") && !strcmp(once(), "ok"));
    /* 다른 흔적은 여전히 막아야 한다 */
    power_on(); regs[0x3c] = 0x85; assert(!strcmp(once(), "controller_active"));
    power_on(); regs[0x3c] = 0x184; assert(!strcmp(once(), "controller_state_changed"));
    power_on(); regs[0x2c] = 0x100; assert(!strcmp(once(), "controller_state_changed"));
    power_on(); regs[0x3c] = 0x84; regs[0x24] = 6; assert(!strcmp(once(), "controller_state_changed"));
    puts("고친 것: 세 번 이어서 읽기 통과, 다른 상태는 거부");
    return 0;
}
