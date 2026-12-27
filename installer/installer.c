// SPDX-License-Identifier: GPL-2.0
/*
 * USB 설치 프로그램. 설치용 커널의 initramfs에서 PID 1(/init)로 돈다.
 *
 * 하는 일: 순정 백업, 설치, 업데이트(데이터 유지), 순정 복원. 화면의 버튼으로 고른다.
 * 앞 단계(순정 OS에서 도는 앱)가 부트 환경변수를 바꿔 두었기 때문에 여기까지 온다. 그 앱은 ../app에 있다.
 *
 * 지키는 것
 *  - 쓰는 파티션은 writable()에 적힌 것뿐이다. p1, p3, p13, p18에는 어떤 경우에도 쓰지 않는다.
 *    커널이 파티션을 읽기 전용으로 잡아 두고, 여기서 그 파티션만 잠깐 푼다. 디스크 전체 장치에는 쓰지 않는다.
 *  - 쓰기 전에 기기(기준값 facts.h)와 USB의 파일(manifest.txt의 해시)을 모두 확인한다. 하나라도 다르면 쓰지 않는다.
 *  - 모든 쓰기는 "읽어서 비교 → 다를 때만 쓰기 → 다시 읽어 비교"다. 그래서 몇 번을 다시 돌려도 결과가 같다.
 *  - 전원이 끊기면 USB의 job.txt를 보고 처음부터 다시 돈다. 이미 맞게 쓴 부분은 비교만 하고 지나간다.
 *  - 순정 시스템을 지우기 전에 백업이 끝나 있어야 한다.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <linux/fs.h>
#include <signal.h>
#include <stdarg.h>
#include <sys/klog.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/wait.h>

#include "facts.h"
#include "sha256.h"
#include "ui.h"

#define USB "/usb"
#define KTTV USB "/kttv"
#define MIB (1024u * 1024u)
#define BLOCK (4 * MIB)			/* 한 번에 읽고 쓰는 양 */
#define CHUNK (64ull * MIB)		/* 백업 파일 하나의 크기. FAT32의 4 GiB 제한과 상관없게 나눈다 */
#define ENV_BYTES 0x10000
#define MISC_BYTES 0x1800
#define KERNEL_MAX (32 * MIB)		/* bootcmd가 p8에서 읽는 양 */
#define PARTS 21

/* 우리 커널이 보는 파티션 표 (bootconfig의 kernel.blkdevparts). 크기는 MiB, 0은 "나머지 전부" */
static const struct { const char *name; unsigned mib; } layout[PARTS + 1] = {
	{ "", 0 }, { "bootargs1", 1 }, { "bootargs2", 1 }, { "deviceinfo", 2 }, { "baseparam", 8 }, { "pqparam", 8 },
	{ "logo", 20 }, { "logobak", 20 }, { "kttvboot", 40 }, { "fastplaybak", 40 }, { "misc", 20 }, { "qbboot", 1 },
	{ "qbdata", 300 }, { "trustedcore", 40 }, { "recovery1", 40 }, { "kernel1", 40 }, { "system1", 800 },
	{ "recovery", 40 }, { "kernel", 40 }, { "system", 1600 }, { "metadata", 32 }, { "userdata", 0 },
};
enum { P_ENV1 = 1, P_ENV2 = 2, P_INFO = 3, P_LOGO = 6, P_BOOT = 8, P_MISC = 10, P_TEE = 13, P_KERNEL = 18,
	P_SYSTEM = 19, P_META = 20, P_DATA = 21 };

static int writable(int n)
{
	return n == P_ENV2 || n == P_LOGO || n == P_BOOT || n == P_MISC || n == P_SYSTEM || n == P_META || n == P_DATA;
}

static uint8_t *buf_a, *buf_b;		/* BLOCK 크기, 4096 정렬 (O_DIRECT) */
static uint8_t *chunk_buf;		/* CHUNK 크기 */
static char device_id[13], serial[13], usb_dev[32], backup_dir[128];
static int log_fd = -1;

/* ---- 기록과 실패 처리 ---- */
void say(const char *format, ...)
{
	char line[400];
	va_list args;
	int fd, n = snprintf(line, sizeof(line), "kttv-install: ");

	va_start(args, format);
	n += vsnprintf(line + n, sizeof(line) - n - 1, format, args);
	va_end(args);
	if (n > (int)sizeof(line) - 2)
		n = sizeof(line) - 2;
	line[n++] = '\n';
	fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
	if (fd >= 0) {
		(void)!write(fd, line, n);
		close(fd);
	}
	if (log_fd >= 0)
		(void)!write(log_fd, line, n);
}

static void usb_release(void)
{
	if (log_fd >= 0) {
		fsync(log_fd);
		close(log_fd);
		log_fd = -1;
	}
	sync();
	umount(USB);
}

static void __attribute__((noreturn)) hang(void)
{
	usb_release();
	for (;;)
		sleep(60);
}

/* 멈춘다. 작업 표시(job.txt)는 그대로 남으므로 전원을 껐다 켜면 이어서 한다. */
static void __attribute__((noreturn, format(printf, 1, 2))) fail(const char *format, ...)
{
	char why[400];
	va_list args;

	va_start(args, format);
	vsnprintf(why, sizeof(why), format, args);
	va_end(args);
	page("작업을 멈췄어요");
	say("FAIL: %s", why);
	rect(140, 220, 120, 8, C_DANGER);
	lines(lines(280, C_TEXT, why) + 40, C_DIM,
	      "USB를 꽂은 채로 전원을 껐다 켜면 다시 시도해요.\n"
	      "같은 곳에서 또 멈추면 USB의 kttv/log.txt를 확인하세요.");
	flush();
	hang();
}

/* ---- 블록 장치 ---- */
static const char *part_path(int n)
{
	static char path[32];

	snprintf(path, sizeof(path), "/dev/mmcblk0p%d", n);
	return path;
}

static uint64_t part_bytes(int n)
{
	uint64_t size = 0;
	int fd = open(part_path(n), O_RDONLY | O_CLOEXEC);

	if (fd < 0 || ioctl(fd, BLKGETSIZE64, &size))
		size = 0;
	if (fd >= 0)
		close(fd);
	return size;
}

/* 캐시를 거치지 않고 연다. 다시 읽을 때 메모리가 아니라 저장소의 내용을 보려는 것이다. */
static int part_open_read(int n)
{
	int fd = open(part_path(n), O_RDONLY | O_DIRECT | O_CLOEXEC);

	if (fd < 0)
		fail("내장 저장소를 읽을 수 없어요. (p%d)", n);
	return fd;
}

static void part_set_ro(int n, int ro)
{
	int fd = open(part_path(n), O_RDONLY | O_CLOEXEC);

	if (fd < 0 || ioctl(fd, BLKROSET, &ro))
		say("BLKROSET p%d=%d failed", n, ro);
	if (fd >= 0)
		close(fd);
}

static int part_open_write(int n)
{
	int fd;

	if (!writable(n))
		fail("쓰면 안 되는 자리예요. (p%d)", n);	/* 프로그램 오류다 */
	part_set_ro(n, 0);
	fd = open(part_path(n), O_RDWR | O_DIRECT | O_CLOEXEC);
	if (fd < 0)
		fail("내장 저장소에 쓸 수 없어요. (p%d)", n);
	return fd;
}

static void part_close_write(int n, int fd)
{
	if (fsync(fd))
		fail("내장 저장소에 쓰지 못했어요. (p%d)", n);
	close(fd);
	part_set_ro(n, 1);
}

static int read_at(int fd, void *data, size_t len, uint64_t off)
{
	for (size_t done = 0; done < len;) {
		ssize_t n = pread(fd, (uint8_t *)data + done, len - done, off + done);

		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			return -1;
		done += n;
	}
	return 0;
}

/* 비교하고, 다르면 쓰고, 다시 읽어 확인한다. data와 len은 512의 배수로 맞춰져 있어야 한다. 쓴 바이트 수를 돌려준다. */
static uint64_t put(int n, int fd, const uint8_t *data, size_t len, uint64_t off)
{
	if (read_at(fd, buf_b, len, off))
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", n);
	if (!memcmp(buf_b, data, len))
		return 0;
	for (size_t done = 0; done < len;) {
		ssize_t w = pwrite(fd, data + done, len - done, off + done);

		if (w < 0 && errno == EINTR)
			continue;
		if (w <= 0)
			fail("내장 저장소에 쓰다가 오류가 났어요. (p%d)", n);
		done += w;
	}
	if (read_at(fd, buf_b, len, off) || memcmp(buf_b, data, len))
		fail("쓴 내용을 다시 읽었더니 달라요. (p%d, %llu MB)", n, (unsigned long long)(off >> 20));
	return len;
}

static void part_sha(int n, uint64_t off, uint64_t len, char out[65])
{
	struct sha256 s;
	int fd = part_open_read(n);

	sha256_init(&s);
	for (uint64_t done = 0; done < len;) {
		size_t want = len - done < BLOCK ? len - done : BLOCK, aligned = (want + 4095) & ~4095ul;

		if (read_at(fd, buf_a, aligned, off + done))
			fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", n);
		sha256_add(&s, buf_a, want);
		done += want;
	}
	close(fd);
	sha256_hex(&s, out);
}

static int all_zero(const uint8_t *p, size_t len)
{
	return !len || (!p[0] && !memcmp(p, p + 1, len - 1));
}

/* ---- USB의 작은 파일 ---- */
static char *slurp(const char *path)
{
	struct stat st;
	char *data;
	int fd = open(path, O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return NULL;
	if (fstat(fd, &st) || st.st_size > 4 * (off_t)MIB || !(data = calloc(1, st.st_size + 1)) ||
	    read_at(fd, data, st.st_size, 0)) {
		close(fd);
		return NULL;
	}
	close(fd);
	return data;
}

/* 새 파일에 쓰고 이름을 바꾼다. 도중에 전원이 나가도 옛 파일이나 새 파일 중 하나는 온전하다. */
static void spit(const char *path, const char *data)
{
	char tmp[256];
	int fd;
	size_t len = strlen(data);

	snprintf(tmp, sizeof(tmp), "%s.new", path);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
	if (fd < 0 || write(fd, data, len) != (ssize_t)len || fsync(fd))
		fail("USB에 쓸 수 없어요. 쓰기 잠금과 남은 공간을 확인하세요.");
	close(fd);
	if (rename(tmp, path))
		fail("USB에 쓸 수 없어요. 쓰기 잠금과 남은 공간을 확인하세요.");
	sync();
}

/* manifest.txt 한 줄: "<sha256> <크기> <이름>" */
static int payload(const char *name, char sha[65], uint64_t *size)
{
	char *all = slurp(KTTV "/manifest.txt"), *save = NULL;
	int found = 0;

	for (char *l = all ? strtok_r(all, "\r\n", &save) : NULL; l; l = strtok_r(NULL, "\r\n", &save)) {
		char file[64], hash[65];
		unsigned long long bytes;

		if (sscanf(l, "%64[0-9a-f] %llu %63s", hash, &bytes, file) == 3 && !strcmp(file, name) && strlen(hash) == 64) {
			strcpy(sha, hash);
			*size = bytes;
			found = 1;
		}
	}
	free(all);
	return found;
}

static int payload_open(const char *name, char sha[65], uint64_t *size)
{
	char path[128];
	struct stat st;
	int fd;

	if (!payload(name, sha, size))
		fail("USB의 설치 파일 목록에 %s이 없어요.\nUSB를 다시 만들어 주세요.", name);
	snprintf(path, sizeof(path), KTTV "/%s", name);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0 || fstat(fd, &st) || (uint64_t)st.st_size != *size)
		fail("USB의 %s이 없거나 크기가 달라요.\nUSB를 다시 만들어 주세요.", name);
	return fd;
}

static void payload_check(const char *name)
{
	char want[65], got[65], title[128];
	struct sha256 s;
	uint64_t size;
	int fd = payload_open(name, want, &size);

	snprintf(title, sizeof(title), "USB의 설치 파일을 확인하고 있어요 (%s)", name);
	step(title);
	sha256_init(&s);
	for (uint64_t done = 0; done < size;) {
		size_t len = size - done < BLOCK ? size - done : BLOCK;

		if (read_at(fd, buf_a, len, done))
			fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
		sha256_add(&s, buf_a, len);
		done += len;
		progress(done, size);
	}
	/* 쓸 때 메모리에 남은 내용이 아니라 USB를 다시 읽게 한다 */
	posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
	close(fd);
	sha256_hex(&s, got);
	if (strcmp(want, got))
		fail("USB의 %s이 손상됐어요.\nUSB를 다시 만들어 주세요.", name);
	say("payload %s ok", name);
}

/* ---- 기기 확인 ---- */
enum env_state { ENV_OTHER, ENV_STOCK, ENV_OURS };
enum sys_state { SYS_UNKNOWN, SYS_STOCK, SYS_OURS };
static enum env_state env_now;
static enum sys_state sys_now;
static int edition_now, edition_usb;	/* 설치된 것과 USB의 것이 태블릿 구성인가. TV 구성과 데이터가 호환되지 않는다 */

/*
 * 커널에 내장된 bootconfig에 태블릿 표시가 있는지 본다 (kt-table-tv의 tools/kernel/build.sh, KTTV_EDITION=tablet).
 * 표시가 없으면 TV 구성이다. 이 표시가 생기기 전의 커널은 모두 TV 구성이다.
 */
static int is_tablet(int fd, uint64_t size)
{
	static const char mark[] = "androidboot.kttv.edition = \"tablet\"";

	if (size > KERNEL_MAX)
		size = KERNEL_MAX;
	if (read_at(fd, chunk_buf, size, 0))
		return -1;
	return memmem(chunk_buf, size, mark, strlen(mark)) != NULL;
}

static enum env_state env_read(uint8_t *copy)
{
	char sha[65];
	int fd = part_open_read(P_ENV2);

	if (read_at(fd, buf_a, 2 * ENV_BYTES, 0))
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", P_ENV2);
	close(fd);
	if (copy)
		memcpy(copy, buf_a, ENV_BYTES);
	sha256_of(buf_a + ENV_BYTES, ENV_BYTES, sha);
	if (strcmp(sha, FACT_P2_SIG))
		return ENV_OTHER;
	sha256_of(buf_a, ENV_BYTES, sha);
	return !strcmp(sha, FACT_ENV_STOCK) ? ENV_STOCK : !strcmp(sha, FACT_ENV_OURS) ? ENV_OURS : ENV_OTHER;
}

static void check_device(void)
{
	char sha[65];
	unsigned mac[6];
	int fd;

	for (int tries = 0; tries < 60 && !part_bytes(PARTS); tries++)
		usleep(500000);
	for (int n = 1; n <= PARTS; n++) {
		uint64_t size = part_bytes(n);

		if (layout[n].mib ? size != (uint64_t)layout[n].mib * MIB : size < 2048ull * MIB)
			fail("내장 저장소의 구성이 달라요. 이 기기는 지원하지 않아요. (p%d)", n);
	}
	part_sha(P_ENV1, 0, 2 * ENV_BYTES, sha);
	if (strcmp(sha, FACT_P1_HEAD))
		fail("지원하지 않는 펌웨어예요. (p%d)", P_ENV1);
	part_sha(P_TEE, 0, FACT_P13_BYTES, sha);
	if (strcmp(sha, FACT_P13))
		fail("지원하지 않는 펌웨어예요. (p%d)", P_TEE);
	part_sha(P_KERNEL, 0, FACT_P18_BYTES, sha);
	if (strcmp(sha, FACT_P18))
		fail("지원하지 않는 펌웨어예요. (p%d)", P_KERNEL);
	env_now = env_read(NULL);
	if (env_now == ENV_OTHER)
		fail("부팅 설정이 예상과 달라요. 이 기기는 지원하지 않아요.");

	/* 기기 번호: p3 맨 앞의 MAC 주소를 해시한 값. 주소 자체는 USB에 남기지 않는다. */
	fd = part_open_read(P_INFO);
	if (read_at(fd, buf_a, 4096, 0))
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", P_INFO);
	close(fd);
	if (sscanf((char *)buf_a, "%2x:%2x:%2x:%2x:%2x:%2x", &mac[0], &mac[1], &mac[2], &mac[3], &mac[4], &mac[5]) != 6)
		fail("기기 정보를 읽을 수 없어요. (p%d)", P_INFO);
	for (int i = 0; i < 17; i++)
		buf_a[i] = tolower(buf_a[i]);
	sha256_of(buf_a, 17, sha);
	snprintf(device_id, sizeof(device_id), "%.12s", sha);
	snprintf(serial, sizeof(serial), "CT1105%.6s", sha);
	for (char *c = serial; *c; c++)
		*c = toupper(*c);
	snprintf(backup_dir, sizeof(backup_dir), KTTV "/backup/%s", device_id);

	/* system 자리에 무엇이 있나: erofs면 우리 것, ext4면 순정 */
	fd = part_open_read(P_SYSTEM);
	if (read_at(fd, buf_a, 4096, 0))
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", P_SYSTEM);
	close(fd);
	sys_now = !memcmp(buf_a + 1024, "\xe2\xe1\xf5\xe0", 4) ? SYS_OURS :
		  !memcmp(buf_a + 1080, "\x53\xef", 2) ? SYS_STOCK : SYS_UNKNOWN;
	fd = part_open_read(P_BOOT);
	edition_now = is_tablet(fd, KERNEL_MAX);
	close(fd);
	if (edition_now < 0)
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", P_BOOT);
	say("device %s env=%d system=%d tablet=%d userdata=%llu MiB", device_id, env_now, sys_now, edition_now,
	    (unsigned long long)(part_bytes(P_DATA) >> 20));
}

/* ---- 부트 환경변수 ---- */

/*
 * 우리가 넣은 환경변수를 순정으로 되돌린 사본을 만든다. 앱(EnvPlan.java)이 한 일의 반대다.
 * 결과의 해시가 순정과 같을 때만 쓴다. 그래서 백업에 순정 p2를 넣을 수 있다.
 */
static uint32_t crc32_of(const uint8_t *p, size_t len)
{
	uint32_t c = ~0u;

	while (len--) {
		c ^= *p++;
		for (int i = 0; i < 8; i++)
			c = c >> 1 ^ (0xedb88320u & -(c & 1));
	}
	return ~c;
}

static void env_to_stock(uint8_t *env)
{
	static const char stock_cmd[] = "bootcmd=mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;"
					"mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0";
	static const char redirect[] = "1M(spare),1M(bootargs)", stock_mtd[] = "1M(bootargs)", mark[] = " kttv_env=2";
	uint8_t *out = calloc(1, ENV_BYTES);
	char sha[65];
	size_t at = 4;

	if (!out)
		fail("메모리가 부족해요.");
	for (const char *e = (char *)env + 4; *e && (uint8_t *)e < env + ENV_BYTES - 1; e += strlen(e) + 1) {
		size_t len = strlen(e);
		char *hit;

		if (at + len + 2 > ENV_BYTES)
			fail("부팅 설정이 예상과 달라요. 이 기기는 지원하지 않아요.");
		if (!strncmp(e, "bootcmd=", 8)) {
			strcpy((char *)out + at, stock_cmd);
		} else {
			strcpy((char *)out + at, e);
			if (!strncmp(e, "bootargs=", 9)) {
				char *dst = (char *)out + at;

				hit = strstr(dst, redirect);
				if (hit)
					memmove(hit, hit + strlen(redirect) - strlen(stock_mtd),
						strlen(hit + strlen(redirect) - strlen(stock_mtd)) + 1);
				len = strlen(dst);
				if (len > strlen(mark) && !strcmp(dst + len - strlen(mark), mark))
					dst[len - strlen(mark)] = 0;
			}
		}
		at += strlen((char *)out + at);
		out[at++] = 0;
	}
	/* 뒤에 남은 글자를 지운다 (짧아진 항목의 꼬리) */
	memset(out + at, 0, ENV_BYTES - at);
	*(uint32_t *)out = crc32_of(out + 4, ENV_BYTES - 4);
	sha256_of(out, ENV_BYTES, sha);
	if (strcmp(sha, FACT_ENV_STOCK))
		fail("순정 부팅 설정을 되살릴 수 없어요.");
	memcpy(env, out, ENV_BYTES);
	free(out);
}

/* ---- 백업 ----
 * kttv/backup/<기기 번호>/backup.txt  한 줄에 하나: "<파티션> <번호> <바이트> <sha256 또는 zero>". 다 끝난 뒤에만 이 이름이 된다.
 * kttv/backup/<기기 번호>/pNN.CCC     64 MiB씩 나눈 내용. 전부 0인 조각은 파일을 만들지 않는다.
 * 파티션 번호는 우리 커널의 것이다(p19 = 순정 p19 + p20, p20 = 순정 p21, p21 = 순정 p22).
 * p2에는 순정 환경변수를 넣는다.
 */
#define BACKUP_HEAD "kttv-backup 1 " FACT_MODEL " " FACT_FIRMWARE

struct record { uint32_t bytes; char sha[65]; };
static struct record *records[PARTS + 1];
static int record_count[PARTS + 1];

static void backup_plan(void)
{
	for (int n = 1; n <= PARTS; n++) {
		record_count[n] = (part_bytes(n) + CHUNK - 1) / CHUNK;
		free(records[n]);
		records[n] = calloc(record_count[n], sizeof(struct record));
		if (!records[n])
			fail("메모리가 부족해요.");
	}
}

/* 기록을 읽는다. 모든 조각이 있으면 1 */
static int backup_load(const char *name)
{
	char path[256], *all, *save = NULL;
	int complete = 1, first = 1;

	backup_plan();
	snprintf(path, sizeof(path), "%s/%s", backup_dir, name);
	all = slurp(path);
	if (!all)
		return 0;
	for (char *l = strtok_r(all, "\r\n", &save); l; l = strtok_r(NULL, "\r\n", &save)) {
		int n, c;
		unsigned bytes;
		char sha[65];

		if (first) {
			first = 0;
			if (strcmp(l, BACKUP_HEAD))
				break;
			continue;
		}
		if (sscanf(l, "%d %d %u %64s", &n, &c, &bytes, sha) == 4 && n >= 1 && n <= PARTS && c >= 0 &&
		    c < record_count[n] && (strlen(sha) == 64 || !strcmp(sha, "zero"))) {
			records[n][c].bytes = bytes;
			strcpy(records[n][c].sha, sha);
		}
	}
	free(all);
	for (int n = 1; n <= PARTS; n++)
		for (int c = 0; c < record_count[n]; c++) {
			uint64_t left = part_bytes(n) - c * CHUNK;

			if (!records[n][c].sha[0] || records[n][c].bytes != (left < CHUNK ? left : CHUNK))
				complete = 0;
		}
	return complete;
}

static void chunk_path(char *path, size_t size, int n, int c)
{
	snprintf(path, size, "%s/p%02d.%03d", backup_dir, n, c);
}

static int chunk_present(int n, int c)
{
	char path[256];
	struct stat st;

	if (!strcmp(records[n][c].sha, "zero"))
		return 1;
	chunk_path(path, sizeof(path), n, c);
	return stat(path, &st) == 0 && st.st_size == records[n][c].bytes;
}

static int backup_ready(void)
{
	if (!backup_load("backup.txt"))
		return 0;
	for (int n = 1; n <= PARTS; n++)
		for (int c = 0; c < record_count[n]; c++)
			if (!chunk_present(n, c))
				return 0;
	return 1;
}

static void chunk_save(int n, int c, size_t len, const char *sha)
{
	char path[256], got[65];
	int fd;

	chunk_path(path, sizeof(path), n, c);
	fd = open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
	if (fd < 0)
		fail("USB에 쓸 수 없어요. 쓰기 잠금과 남은 공간을 확인하세요.");
	for (size_t done = 0; done < len;) {
		ssize_t w = write(fd, chunk_buf + done, len - done);

		if (w <= 0)
			fail("USB에 백업을 쓰지 못했어요. 남은 공간을 확인하세요.");
		done += w;
	}
	if (fsync(fd))
		fail("USB에 백업을 쓰지 못했어요. 남은 공간을 확인하세요.");
	posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
	if (read_at(fd, chunk_buf, len, 0))
		fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
	close(fd);
	sha256_of(chunk_buf, len, got);
	if (strcmp(got, sha))
		fail("백업을 다시 읽었더니 달라요. 다른 USB를 써 보세요.");
}

static void backup(void)
{
	char part[256], done_path[256], line[128];
	uint64_t total = 0, done = 0, stored = 0;
	struct statvfs vfs;
	int out;

	if (backup_ready()) {
		say("backup already complete");
		return;
	}
	if (sys_now != SYS_STOCK)
		fail("순정 시스템이 남아 있지 않아서 백업할 수 없어요.");
	mkdir(KTTV "/backup", 0755);
	mkdir(backup_dir, 0755);
	backup_load("backup.part");
	for (int n = 1; n <= PARTS; n++) {
		total += part_bytes(n);
		for (int c = 0; c < record_count[n]; c++)
			if (records[n][c].sha[0] && chunk_present(n, c))
				stored += records[n][c].bytes;
	}
	if (statvfs(USB, &vfs) || (uint64_t)vfs.f_bavail * vfs.f_bsize + stored < total + 64 * MIB)
		fail("USB의 남은 공간이 부족해요.\n순정 백업에 %llu MB가 필요해요. 16 GB 이상의 USB를 쓰세요.",
		     (unsigned long long)((total - stored) >> 20) + 64);

	step("순정 시스템을 USB에 백업하고 있어요");
	snprintf(part, sizeof(part), "%s/backup.part", backup_dir);
	snprintf(done_path, sizeof(done_path), "%s/backup.txt", backup_dir);
	out = open(part, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
	if (out < 0)
		fail("USB에 쓸 수 없어요. 쓰기 잠금과 남은 공간을 확인하세요.");
	if (lseek(out, 0, SEEK_END) == 0)
		dprintf(out, "%s\n", BACKUP_HEAD);
	for (int n = 1; n <= PARTS; n++) {
		int fd = part_open_read(n);

		for (int c = 0; c < record_count[n]; c++) {
			uint64_t left = part_bytes(n) - c * CHUNK;
			uint32_t len = left < CHUNK ? left : CHUNK;
			struct record *r = &records[n][c];
			char sha[65] = "zero";

			if (read_at(fd, chunk_buf, len, c * CHUNK))
				fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", n);
			if (n == P_ENV2 && env_now == ENV_OURS)
				env_to_stock(chunk_buf);
			if (!all_zero(chunk_buf, len))
				sha256_of(chunk_buf, len, sha);
			/* 이어서 할 때: 지난번 뒤로 내용이 바뀌었으면(순정으로 한 번 부팅했으면) 그 조각만 다시 뜬다 */
			if (strcmp(r->sha, sha) || r->bytes != len || !chunk_present(n, c)) {
				if (strcmp(sha, "zero"))
					chunk_save(n, c, len, sha);
				r->bytes = len;
				strcpy(r->sha, sha);
				snprintf(line, sizeof(line), "%d %d %u %s\n", n, c, len, sha);
				if (write(out, line, strlen(line)) != (ssize_t)strlen(line) || fsync(out))
					fail("USB에 백업을 쓰지 못했어요. 남은 공간을 확인하세요.");
			}
			done += len;
			progress(done, total);
		}
		close(fd);
	}
	close(out);
	if (rename(part, done_path))
		fail("USB에 백업을 쓰지 못했어요. 남은 공간을 확인하세요.");
	sync();
	if (!backup_ready())
		fail("백업을 다시 읽었더니 달라요. 다른 USB를 써 보세요.");
	say("backup complete");
}

/* ---- 설치 ---- */
static void install_file(const char *name, int n, const char *title)
{
	char want[65], got[65];
	struct sha256 s;
	uint64_t size, wrote = 0;
	int src = payload_open(name, want, &size), dst;

	if (size > part_bytes(n))
		fail("USB의 %s이 너무 커요.", name);
	step(title);
	dst = part_open_write(n);
	sha256_init(&s);
	for (uint64_t done = 0; done < size;) {
		size_t len = size - done < BLOCK ? size - done : BLOCK, aligned = (len + 4095) & ~4095ul;

		if (read_at(src, buf_a, len, done))
			fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
		sha256_add(&s, buf_a, len);
		memset(buf_a + len, 0, aligned - len);
		wrote += put(n, dst, buf_a, aligned, done);
		done += len;
		progress(done, size);
	}
	part_close_write(n, dst);
	close(src);
	sha256_hex(&s, got);
	if (strcmp(want, got))
		fail("USB의 %s을 읽을 때마다 내용이 달라요. 다른 USB를 써 보세요.", name);
	say("p%d <- %s ok, wrote %llu of %llu", n, name, (unsigned long long)wrote, (unsigned long long)size);
}

static uint32_t be32(const uint8_t *p)
{
	return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
}

static void put_be32(uint8_t *p, uint32_t v)
{
	p[0] = v >> 24;
	p[1] = v >> 16;
	p[2] = v >> 8;
	p[3] = v;
}

/* 커널을 메모리에 올려 이 기기의 시리얼을 넣고 p8에 쓴다. 시리얼 자리는 bootconfig의 정해진 문구다. */
static void install_kernel(void)
{
	static const char key[] = "androidboot.serialno = \"CT1105BW0001\"";
	char want[65], got[65];
	uint64_t size;
	int src = payload_open("kernel.img", want, &size), dst;
	size_t aligned = (size + 4095) & ~4095ul, kernel, bl33;
	uint8_t *k = chunk_buf, *u, *hit;

	step("커널을 설치하고 있어요");
	if (size < MIB || size > KERNEL_MAX)
		fail("USB의 kernel.img 크기가 이상해요.");
	if (read_at(src, k, size, 0))
		fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
	close(src);
	memset(k + size, 0, aligned - size);
	sha256_of(k, size, got);
	if (strcmp(want, got))
		fail("USB의 %s이 손상됐어요.\nUSB를 다시 만들어 주세요.", "kernel.img");
	/* Android 헤더 → FIP → BL33(uImage). 자리는 tools/kernel/pack_boot.py가 정한 것이다. */
	sha256_of(k + FACT_BL31_OFFSET, FACT_BL31_BYTES, got);
	bl33 = FACT_BL31_OFFSET + FACT_BL31_BYTES;
	u = k + bl33;
	if (memcmp(k, "ANDROID!", 8) || strcmp(got, FACT_BL31) || be32(u) != 0x27051956)
		fail("USB의 kernel.img 형식이 이상해요.");
	kernel = be32(u + 12);
	if (bl33 + 64 + kernel > size || crc32_of(u + 64, kernel) != be32(u + 24))
		fail("USB의 kernel.img 형식이 이상해요.");
	hit = memmem(u + 64, kernel, key, strlen(key));
	if (!hit || memmem(hit + 1, u + 64 + kernel - hit - 1, key, strlen(key)))
		fail("USB의 kernel.img 형식이 이상해요.");
	memcpy(hit + strlen("androidboot.serialno = \""), serial, 12);
	put_be32(u + 24, crc32_of(u + 64, kernel));
	put_be32(u + 4, 0);
	put_be32(u + 4, crc32_of(u, 64));

	dst = part_open_write(P_BOOT);
	for (size_t done = 0; done < aligned;) {
		size_t len = aligned - done < BLOCK ? aligned - done : BLOCK;

		memcpy(buf_a, k + done, len);
		put(P_BOOT, dst, buf_a, len, done);
		done += len;
		progress(done, aligned);
	}
	part_close_write(P_BOOT, dst);
	say("p8 <- kernel.img ok, serial %s", serial);
}

static void run(char *const argv[])
{
	int status = -1;
	pid_t pid = fork();

	if (pid == 0) {
		setenv("MKE2FS_CONFIG", "/etc/mke2fs.conf", 1);
		execv(argv[0], argv);
		_exit(127);
	}
	if (pid < 0 || waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status))
		fail("데이터 영역을 만들지 못했어요. (%d)", status);
}

static void format_ext4(int n, const char *label)
{
	char path[32];
	int fd;

	strcpy(path, part_path(n));
	part_set_ro(n, 0);
	run((char *[]){ "/bin/mke2fs", "-q", "-F", "-t", "ext4", "-L", (char *)label, "-m", "0", path, NULL });
	sync();
	fd = part_open_read(n);
	if (read_at(fd, buf_a, 4096, 0) || memcmp(buf_a + 1080, "\x53\xef", 2) || strcmp((char *)buf_a + 1024 + 120, label))
		fail("데이터 영역을 만들지 못했어요. (%d)", n);
	close(fd);
	say("p%d formatted %s", n, label);
}

/* 쓰면 안 되는 자리가 그대로인지 마지막에 다시 본다. */
static void recheck(void)
{
	char id[13];

	strcpy(id, device_id);
	step("설치한 내용을 확인하고 있어요");
	check_device();
	if (strcmp(id, device_id))
		fail("기기 정보가 바뀌었어요.");
}

static void edition_check(void)
{
	char sha[65];
	uint64_t size;
	int fd = payload_open("kernel.img", sha, &size);

	edition_usb = is_tablet(fd, size);
	close(fd);
	if (edition_usb < 0)
		fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
}

static void install(int keep_data)
{
	char sha[65];
	uint64_t size;
	int logo = payload("logo.img", sha, &size);

	page(keep_data ? "업데이트하고 있어요" : "설치하고 있어요");
	lines(240, C_DIM, "끝날 때까지 전원과 USB를 뽑지 마세요.");
	if (env_now != ENV_OURS)
		fail("부팅 설정이 순정 상태예요. 먼저 순정 복원을 끝내 주세요.");
	/* 커널을 맨 끝에 쓰므로, 끊긴 업데이트를 이어서 할 때도 기기의 표시는 업데이트하기 전의 것이다 */
	edition_check();
	if (keep_data && edition_usb != edition_now)
		fail("설치된 LineageOS와 종류가 달라서 업데이트할 수 없어요.");
	/* 하나라도 잘못됐으면 아무것도 쓰기 전에 멈춘다 */
	payload_check("system.img");
	payload_check("kernel.img");
	if (logo)
		payload_check("logo.img");
	/* 순정 시스템이 있으면 백업부터 한다. 이미 우리 시스템이면 순정은 남아 있지 않으므로 건너뛴다. */
	if (sys_now == SYS_STOCK)
		backup();
	else if (sys_now == SYS_UNKNOWN && !backup_ready())
		fail("시스템 자리의 내용을 알 수 없고 순정 백업도 없어요.");
	install_file("system.img", P_SYSTEM, "시스템을 설치하고 있어요");
	if (!keep_data) {
		step("데이터 영역을 만들고 있어요");
		format_ext4(P_META, "kttv_metadata");
		format_ext4(P_DATA, "kttv_userdata");
	}
	if (logo)
		install_file("logo.img", P_LOGO, "부팅 로고를 설치하고 있어요");
	/* 커널은 맨 끝이다. 이게 있어야 USB 없이 부팅되므로, 앞이 다 끝난 뒤에만 쓴다. */
	install_kernel();
	recheck();
}

/* ---- 순정 복원 ---- */
static void write_misc(void)
{
	static const char cmd[] = "boot-kernel", state[] = "install-success-2";
	int fd = part_open_write(P_MISC);

	memset(buf_a, 0, 8192);
	if (read_at(fd, buf_b, 8192, 0))
		fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", P_MISC);
	memcpy(buf_a, cmd, strlen(cmd));
	memcpy(buf_a + 32, state, strlen(state));
	/* 비어 있거나, 바로 이 명령이 이미 들어 있을 때만 쓴다 */
	if (!all_zero(buf_b, MISC_BYTES) && memcmp(buf_b, buf_a, MISC_BYTES))
		fail("다른 부팅 명령이 걸려 있어요. (p%d)", P_MISC);
	memcpy(buf_a + MISC_BYTES, buf_b + MISC_BYTES, 8192 - MISC_BYTES);
	put(P_MISC, fd, buf_a, 8192, 0);
	part_close_write(P_MISC, fd);
}

static void restore(void)
{
	static const int order[] = { P_SYSTEM, P_META, P_DATA, P_LOGO, P_BOOT };
	uint64_t total = 0, done = 0;
	char sha[65], path[256];

	page("순정으로 되돌리고 있어요");
	lines(240, C_DIM, "끝날 때까지 전원과 USB를 뽑지 마세요.");
	if (!backup_ready())
		fail("이 기기의 순정 백업이 USB에 없어요.");

	step("백업을 확인하고 있어요");
	for (int n = 1; n <= PARTS; n++)
		total += part_bytes(n);
	for (int n = 1; n <= PARTS; n++)
		for (int c = 0; c < record_count[n]; c++) {
			struct record *r = &records[n][c];
			int fd;

			if (strcmp(r->sha, "zero")) {
				chunk_path(path, sizeof(path), n, c);
				fd = open(path, O_RDONLY | O_CLOEXEC);
				if (fd < 0 || read_at(fd, chunk_buf, r->bytes, 0))
					fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
				posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
				close(fd);
				sha256_of(chunk_buf, r->bytes, sha);
				if (strcmp(sha, r->sha))
					fail("백업이 손상됐어요. (p%02d.%03d)", n, c);
				if (n == P_ENV2) {
					sha256_of(chunk_buf, ENV_BYTES, sha);
					if (strcmp(sha, FACT_ENV_STOCK))
						fail("백업의 부팅 설정이 순정이 아니에요.");
				}
			} else if (n == P_ENV2) {
				fail("백업의 부팅 설정이 순정이 아니에요.");
			}
			done += r->bytes;
			progress(done, total);
		}
	/* 우리가 쓰지 않는 파티션은 지금 내용이 백업과 같아야 한다. 부팅에 쓰이는 것이 다르면 멈춘다. */
	for (int n = 1; n <= PARTS; n++) {
		int differ = 0;

		if (writable(n))
			continue;
		for (int c = 0; c < record_count[n]; c++) {
			int fd = part_open_read(n);

			if (read_at(fd, chunk_buf, records[n][c].bytes, c * CHUNK))
				fail("내장 저장소를 읽다가 오류가 났어요. (p%d)", n);
			close(fd);
			strcpy(sha, "zero");
			if (!all_zero(chunk_buf, records[n][c].bytes))
				sha256_of(chunk_buf, records[n][c].bytes, sha);
			differ |= strcmp(sha, records[n][c].sha) != 0;
		}
		if (differ && (n == P_ENV1 || n == P_INFO || n == P_TEE || n == P_KERNEL))
			fail("백업이 이 기기의 것이 아니에요. (p%d)", n);
		if (differ)
			say("p%d differs from backup; left as is", n);
	}

	step("순정 시스템을 쓰고 있어요");
	total = done = 0;
	for (unsigned i = 0; i < sizeof(order) / sizeof(order[0]); i++)
		total += part_bytes(order[i]);
	for (unsigned i = 0; i < sizeof(order) / sizeof(order[0]); i++) {
		int n = order[i], dst = part_open_write(n);

		for (int c = 0; c < record_count[n]; c++) {
			struct record *r = &records[n][c];
			struct sha256 s;
			int fd = -1;

			if (strcmp(r->sha, "zero")) {
				chunk_path(path, sizeof(path), n, c);
				fd = open(path, O_RDONLY | O_CLOEXEC);
				if (fd < 0)
					fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
			}
			sha256_init(&s);
			for (uint32_t at = 0; at < r->bytes;) {
				uint32_t len = r->bytes - at < BLOCK ? r->bytes - at : BLOCK;

				if (fd < 0)
					memset(buf_a, 0, len);
				else if (read_at(fd, buf_a, len, at))
					fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
				sha256_add(&s, buf_a, len);
				put(n, dst, buf_a, len, c * CHUNK + at);
				at += len;
				done += len;
				progress(done, total);
			}
			if (fd >= 0) {
				close(fd);
				sha256_hex(&s, sha);
				if (strcmp(sha, r->sha))
					fail("백업을 읽을 때마다 내용이 달라요. 다른 USB를 써 보세요.");
			}
		}
		part_close_write(n, dst);
		say("p%d restored", n);
	}

	/* 부팅 설정은 맨 끝이다. 여기까지는 USB로 다시 들어올 수 있다. */
	step("부팅 설정을 순정으로 되돌리고 있어요");
	if (env_now == ENV_OURS) {
		int fd;

		chunk_path(path, sizeof(path), P_ENV2, 0);
		fd = open(path, O_RDONLY | O_CLOEXEC);
		if (fd < 0 || read_at(fd, buf_a, ENV_BYTES, 0))
			fail("USB를 읽다가 오류가 났어요. 다른 USB를 써 보세요.");
		close(fd);
		sha256_of(buf_a, ENV_BYTES, sha);
		if (strcmp(sha, FACT_ENV_STOCK))
			fail("백업의 부팅 설정이 순정이 아니에요.");
		fd = part_open_write(P_ENV2);
		put(P_ENV2, fd, buf_a, ENV_BYTES, 0);
		part_close_write(P_ENV2, fd);
	}
	if (env_read(NULL) != ENV_STOCK)
		fail("부팅 설정을 되돌리지 못했어요.");
	write_misc();
	say("restore complete");
}

/* ---- 시작과 끝 ---- */
static int usb_mount(void)
{
	mkdir(USB, 0755);
	for (int tries = 0; tries < 120; tries++) {
		/* 부트로더는 첫 USB 메모리의 첫 파티션에서 커널을 읽는다. 설치 파일이 있는 것을 찾는다. */
		for (char d = 'a'; d <= 'd'; d++) {
			snprintf(usb_dev, sizeof(usb_dev), "/dev/sd%c1", d);
			if (access(usb_dev, F_OK) || mount(usb_dev, USB, "vfat", MS_NOATIME, "utf8=1"))
				continue;
			if (access(KTTV "/manifest.txt", F_OK) == 0)
				return 0;
			umount(USB);
		}
		usleep(500000);
	}
	return -1;
}

/* USB를 뽑으면 재부팅한다. */
static void __attribute__((noreturn)) finish(const char *title, const char *body)
{
	page(title);
	rect(140, 220, 120, 8, C_OK);
	lines(280, C_TEXT, body);
	flush();
	usb_release();
	while (access(usb_dev, F_OK) == 0)
		usleep(300000);
	page("다시 시작하고 있어요");
	flush();
	sleep(3);
	sync();
	reboot(RB_AUTOBOOT);
	for (;;)
		sleep(60);
}

static int confirm(const char *title, const char *body, const char *go, uint32_t color)
{
	struct button b[] = { { "취소", C_PANEL, 1 }, { go, color, 1 } };

	page(title);
	lines(260, C_TEXT, body);
	return ask(b, 2) == 1;
}

static void backup_only(void)
{
	page("순정 시스템을 백업하고 있어요");
	lines(240, C_DIM, "끝날 때까지 전원과 USB를 뽑지 마세요. 기기의 내용은 바꾸지 않아요.");
	backup();
}

static void work(const char *job)
{
	spit(KTTV "/job.txt", job);
	if (!strncmp(job, "backup", 6))
		backup_only();
	else if (!strncmp(job, "restore", 7))
		restore();
	else
		install(!strncmp(job, "update", 6));
	unlink(KTTV "/job.txt");
	sync();
	if (!strncmp(job, "backup", 6))
		finish("백업이 끝났어요",
		       "이제 USB를 빼세요. 빼면 자동으로 다시 시작해요.\n"
		       "USB의 kttv/backup 폴더를 컴퓨터에도 복사해 두세요.\n"
		       "설치하려면 USB를 꽂고 다시 켜세요.");
	if (!strncmp(job, "restore", 7))
		finish("순정으로 되돌렸어요",
		       "이제 USB를 빼세요. 빼면 자동으로 다시 시작해요.\n"
		       "다시 켜지는 동안에는 전원을 뽑지 마세요.");
	finish("설치가 끝났어요", "이제 USB를 빼세요. 빼면 자동으로 다시 시작해요.\n처음 켜질 때는 1~2분 걸려요.");
}

static void menu(void)
{
	char job[64], info[512], sha[65], *version = slurp(KTTV "/version.txt");
	uint64_t size;
	int have = payload("system.img", sha, &size) && payload("kernel.img", sha, &size), saved = backup_ready();

	if (have)
		edition_check();
	if (version)
		strtok(version, "\r\n");
	for (;;) {
		int other = have && sys_now == SYS_OURS && edition_usb != edition_now;

		snprintf(info, sizeof(info), "지금 상태: %s\n설치할 버전: %s%s\n순정 백업: %s%s",
			 sys_now == SYS_OURS ? edition_now ? "LineageOS 태블릿 버전이 설치돼 있어요" : "LineageOS가 설치돼 있어요" : sys_now == SYS_STOCK ? "순정" : "알 수 없음",
			 have ? (version ? version : "-") : "설치 파일이 없어요", have && edition_usb ? " (태블릿 버전)" : "",
			 saved ? "있어요" : "없어요",
			 other ? "\n\n설치된 것과 종류가 달라서 업데이트할 수 없어요.\n바꾸려면 처음부터 설치하세요. 앱과 데이터가 모두 지워져요." : "");
		page("기가지니 테이블TV 설치");
		lines(260, C_TEXT, info);
		if (sys_now == SYS_STOCK) {
			/* 가운데 버튼은 이 기기의 백업이 없으면 백업, 있으면 복원이다 */
			struct button b[] = { { "설치", C_ACCENT, have && env_now == ENV_OURS },
					      { saved ? "순정 복원" : "순정 백업", C_PANEL, 1 }, { "끝내기", C_PANEL, 1 } };
			int pick = ask(b, 3);

			if (pick == 0 &&
			    confirm("LineageOS를 설치할까요?",
				    saved ? "순정 시스템과 앱, 데이터가 모두 지워져요.\n순정 백업은 USB에 이미 있는 것을 그대로 써요."
					  : "순정 시스템과 앱, 데이터가 모두 지워져요.\n지우기 전에 USB에 백업해서 나중에 되돌릴 수 있어요.\n"
					    "USB가 느리면 30분 넘게 걸릴 수 있어요.",
				    "지우고 설치", C_DANGER))
				snprintf(job, sizeof(job), "install %s\n", device_id), work(job);
			if (pick == 1 && !saved && confirm("순정 시스템을 백업할까요?",
						 "USB에 백업만 하고 설치하지 않아요.\nUSB가 느리면 30분 넘게 걸릴 수 있어요.",
						 "백업하기", C_ACCENT))
				snprintf(job, sizeof(job), "backup %s\n", device_id), work(job);
			if (pick == 1 && saved && confirm("순정으로 되돌릴까요?", "백업한 때의 상태로 돌아가요.", "되돌리기", C_DANGER))
				snprintf(job, sizeof(job), "restore %s\n", device_id), work(job);
			if (pick == 2)
				break;
		} else {
			struct button b[] = { { "업데이트", C_ACCENT, have && sys_now == SYS_OURS && !other }, { "처음부터 설치", C_PANEL, have },
					      { "순정 복원", C_PANEL, saved }, { "끝내기", C_PANEL, 1 } };
			int pick = ask(b, 4);

			if (pick == 0 && confirm("업데이트할까요?", "앱과 데이터는 그대로 남아요.", "업데이트", C_ACCENT))
				snprintf(job, sizeof(job), "update %s\n", device_id), work(job);
			if (pick == 1 && confirm("처음부터 설치할까요?", "앱과 데이터가 모두 지워져요.", "지우고 설치", C_DANGER))
				snprintf(job, sizeof(job), "install %s\n", device_id), work(job);
			if (pick == 2 && confirm("순정으로 되돌릴까요?",
						 "LineageOS와 앱, 데이터가 모두 지워지고\n백업한 때의 순정 상태로 돌아가요.",
						 "지우고 되돌리기", C_DANGER))
				snprintf(job, sizeof(job), "restore %s\n", device_id), work(job);
			if (pick == 3)
				break;
		}
	}
	finish("바꾼 것이 없어요", "USB를 빼세요. 빼면 자동으로 다시 시작해요.");
}

int main(void)
{
	char *job;

	mkdir("/dev", 0755);
	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	signal(SIGPIPE, SIG_IGN);
	say("start");
	if (posix_memalign((void **)&buf_a, 4096, BLOCK) || posix_memalign((void **)&buf_b, 4096, BLOCK) ||
	    posix_memalign((void **)&chunk_buf, 4096, CHUNK))
		hang();
	ui_open();
	page("준비하고 있어요");
	flush();
	if (usb_mount())
		fail("설치 파일이 든 USB를 찾지 못했어요.");
	log_fd = open(KTTV "/log.txt", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
	say("usb %s", usb_dev);
	check_device();

	job = slurp(KTTV "/job.txt");
	if (job) {
		char kind[16], id[13];

		/* 다른 기기에서 하던 작업이면 무시한다 */
		if (sscanf(job, "%15s %12s", kind, id) == 2 && !strcmp(id, device_id) &&
		    (!strcmp(kind, "install") || !strcmp(kind, "update") || !strcmp(kind, "restore") || !strcmp(kind, "backup"))) {
			say("resume %s", kind);
			work(job);
		}
		free(job);
	}
	menu();
}
