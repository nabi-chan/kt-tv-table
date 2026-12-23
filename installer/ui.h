/* SPDX-License-Identifier: GPL-2.0 */
/*
 * 화면과 입력. DRM dumb 버퍼 한 장에 그리고, /dev/input의 터치·버튼·리모컨을 읽는다.
 * 화면이 없어도(열기 실패) 프로그램은 계속 돈다. 그때는 커널 로그에만 남는다.
 */
#ifndef KTTV_UI_H
#define KTTV_UI_H
#include <dirent.h>
#include <drm/drm.h>
#include <drm/drm_fourcc.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define UI_W 1920
#define UI_H 1080
#define C_BG 0x101418
#define C_TEXT 0xf2f4f6
#define C_DIM 0x9aa4ae
#define C_ACCENT 0x3b82f6
#define C_PANEL 0x232a32
#define C_DANGER 0xd93a3a
#define C_OK 0x35b36b

extern const uint8_t font_start[], font_end[];
void say(const char *format, ...);

/* 글꼴 파일 (gen_font.py): "KFNT", 크기 수, 그다음 크기마다 {px, 위쪽, 줄높이, 글자 수, 글자표 위치} */
struct font_size { uint32_t px, ascent, line, count, table; };
struct glyph { uint32_t cp; uint16_t w, h; int16_t x, y; uint16_t adv, pad; uint32_t off; };

static struct {
	int fd;
	uint32_t *px, stride, fb;
} scr = { .fd = -1 };

static double now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

static const struct font_size *font_pick(int px)
{
	const struct font_size *sizes = (const void *)(font_start + 8), *best = sizes;
	uint32_t n = *(const uint32_t *)(font_start + 4);

	for (uint32_t i = 0; i < n; i++)
		if (abs((int)sizes[i].px - px) < abs((int)best->px - px))
			best = &sizes[i];
	return best;
}

static const struct glyph *font_glyph(const struct font_size *f, uint32_t cp)
{
	const struct glyph *g = (const void *)(font_start + f->table);
	int lo = 0, hi = (int)f->count - 1;

	while (lo <= hi) {
		int mid = (lo + hi) / 2;

		if (g[mid].cp == cp)
			return &g[mid];
		if (g[mid].cp < cp)
			lo = mid + 1;
		else
			hi = mid - 1;
	}
	return cp == '?' ? NULL : font_glyph(f, '?');
}

static uint32_t utf8(const char **s)
{
	const uint8_t *p = (const uint8_t *)*s;
	uint32_t c = *p++;
	int more = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : c >= 0xc0 ? 1 : 0;

	if (more)
		c &= 0x3f >> more;
	while (more-- && (*p & 0xc0) == 0x80)
		c = c << 6 | (*p++ & 0x3f);
	*s = (const char *)p;
	return c;
}

static int text_width(int px, const char *s)
{
	const struct font_size *f = font_pick(px);
	int w = 0;

	while (*s) {
		const struct glyph *g = font_glyph(f, utf8(&s));

		w += g ? g->adv : 0;
	}
	return w;
}

static void rect(int x, int y, int w, int h, uint32_t color)
{
	if (!scr.px)
		return;
	for (int j = y < 0 ? 0 : y; j < y + h && j < UI_H; j++)
		for (int i = x < 0 ? 0 : x; i < x + w && i < UI_W; i++)
			scr.px[j * scr.stride + i] = color;
}

static void text(int x, int y, int px, uint32_t color, const char *s)
{
	const struct font_size *f = font_pick(px);

	if (!scr.px)
		return;
	while (*s) {
		const struct glyph *g = font_glyph(f, utf8(&s));

		if (!g)
			continue;
		for (int j = 0; j < g->h; j++) {
			int py = y + g->y + j;

			for (int i = 0; i < g->w; i++) {
				int qx = x + g->x + i;
				uint32_t a = font_start[g->off + j * g->w + i], *p, out = 0;

				if (!a || qx < 0 || qx >= UI_W || py < 0 || py >= UI_H)
					continue;
				p = &scr.px[py * scr.stride + qx];
				for (int k = 0; k < 24; k += 8)
					out |= (((color >> k & 255) * a + (*p >> k & 255) * (255 - a)) / 255) << k;
				*p = out;
			}
		}
		x += g->adv;
	}
}

static void flush(void)
{
	struct drm_mode_fb_dirty_cmd dirty = { .fb_id = scr.fb };

	if (scr.fd >= 0)
		ioctl(scr.fd, DRM_IOCTL_MODE_DIRTYFB, &dirty); /* 필요 없는 드라이버는 오류를 준다. 괜찮다 */
}

static int ui_try(const char *path)
{
	uint32_t conn[8], crtc[8], enc[8];
	struct drm_mode_card_res res = { 0 };
	int fd = open(path, O_RDWR | O_CLOEXEC);

	if (fd < 0)
		return -1;
	res.connector_id_ptr = (uintptr_t)conn;
	res.crtc_id_ptr = (uintptr_t)crtc;
	res.encoder_id_ptr = (uintptr_t)enc;
	res.count_connectors = res.count_crtcs = res.count_encoders = 8;
	if (ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) || !res.count_connectors || !res.count_crtcs)
		goto bad;
	for (uint32_t i = 0; i < res.count_connectors && i < 8; i++) {
		struct drm_mode_modeinfo modes[64];
		uint32_t props[64], cenc[8];
		uint64_t vals[64];
		struct drm_mode_get_connector c = { .connector_id = conn[i] };

		if (ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &c) || c.connection == 2 || c.count_modes > 64 ||
		    c.count_props > 64 || c.count_encoders > 8)
			continue;
		c.modes_ptr = (uintptr_t)modes;
		c.props_ptr = (uintptr_t)props;
		c.prop_values_ptr = (uintptr_t)vals;
		c.encoders_ptr = (uintptr_t)cenc;
		if (ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &c))
			continue;
		for (uint32_t m = 0; m < c.count_modes; m++) {
			struct drm_mode_create_dumb make = { .width = UI_W, .height = UI_H, .bpp = 32 };
			struct drm_mode_fb_cmd2 fb = { .width = UI_W, .height = UI_H, .pixel_format = DRM_FORMAT_XRGB8888 };
			struct drm_mode_map_dumb map = { 0 };
			struct drm_mode_crtc set = { .crtc_id = crtc[0], .count_connectors = 1, .mode_valid = 1 };

			if (modes[m].hdisplay != UI_W || modes[m].vdisplay != UI_H)
				continue;
			if (ioctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &make))
				goto bad;
			fb.handles[0] = make.handle;
			fb.pitches[0] = make.pitch;
			map.handle = make.handle;
			if (ioctl(fd, DRM_IOCTL_MODE_ADDFB2, &fb) || ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map))
				goto bad;
			scr.px = mmap(NULL, make.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
			if (scr.px == MAP_FAILED) {
				scr.px = NULL;
				goto bad;
			}
			scr.stride = make.pitch / 4;
			scr.fb = fb.fb_id;
			scr.fd = fd;
			rect(0, 0, UI_W, UI_H, C_BG);
			set.set_connectors_ptr = (uintptr_t)&conn[i];
			set.fb_id = fb.fb_id;
			set.mode = modes[m];
			if (ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &set)) {
				say("SETCRTC failed: %s", strerror(errno));
				scr.px = NULL;
				scr.fd = -1;
				goto bad;
			}
			return 0;
		}
	}
bad:
	close(fd);
	return -1;
}

static int ui_open(void)
{
	char path[32];

	/* GPU(card0)에는 화면 출력이 없어서 건너뛴다. 화면 드라이버가 늦게 뜰 수 있어 10초 기다린다. */
	for (int tries = 0; tries < 40; tries++) {
		for (int i = 0; i < 4; i++) {
			snprintf(path, sizeof(path), "/dev/dri/card%d", i);
			if (ui_try(path) == 0) {
				say("display: %s", path);
				return 0;
			}
		}
		usleep(250000);
	}
	say("display not found");
	return -1;
}

/* ---- 입력 ---- */
struct input_dev {
	int fd, touch;
	int min_x, max_x, min_y, max_y, x, y;
};
static struct input_dev inputs[16];
static int input_count;

/*
 * 커널이 기억하는 마지막 좌표. 커널은 앞과 같은 좌표를 다시 보내지 않으므로, 0에서 시작하면
 * 앞 화면과 같은 높이를 누른 터치를 놓친다 (QEMU 시험에서 확인).
 */
static int last_position(int fd, int mt_code, int code)
{
	struct { uint32_t code; int32_t value[32]; } slots = { .code = mt_code };
	struct input_absinfo slot, abs;

	if (ioctl(fd, EVIOCGABS(ABS_MT_SLOT), &slot) == 0 && slot.value >= 0 && slot.value < 32 &&
	    ioctl(fd, EVIOCGMTSLOTS(sizeof(slots)), &slots) >= 0)
		return slots.value[slot.value];
	return ioctl(fd, EVIOCGABS(code), &abs) == 0 ? abs.value : 0;
}

static void input_scan(void)
{
	input_count = 0;
	for (int i = 0; i < 16; i++) {
		struct input_dev *d = &inputs[input_count];
		struct input_absinfo ax, ay;
		char path[32];

		snprintf(path, sizeof(path), "/dev/input/event%d", i);
		memset(d, 0, sizeof(*d));
		d->fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
		if (d->fd < 0)
			continue;
		if ((ioctl(d->fd, EVIOCGABS(ABS_MT_POSITION_X), &ax) == 0 && ioctl(d->fd, EVIOCGABS(ABS_MT_POSITION_Y), &ay) == 0 &&
		     ax.maximum > ax.minimum) ||
		    (ioctl(d->fd, EVIOCGABS(ABS_X), &ax) == 0 && ioctl(d->fd, EVIOCGABS(ABS_Y), &ay) == 0 && ax.maximum > ax.minimum)) {
			d->touch = 1;
			d->min_x = ax.minimum;
			d->max_x = ax.maximum;
			d->min_y = ay.minimum;
			d->max_y = ay.maximum;
			d->x = last_position(d->fd, ABS_MT_POSITION_X, ABS_X);
			d->y = last_position(d->fd, ABS_MT_POSITION_Y, ABS_Y);
		}
		input_count++;
	}
	say("input devices: %d", input_count);
}

static void input_close(void)
{
	while (input_count)
		close(inputs[--input_count].fd);
}

struct button { const char *label; uint32_t color; int enabled; int x, y, w, h; };

/*
 * 버튼 하나를 고를 때까지 기다린다. 손가락을 뗄 때 고른다.
 * 볼륨·방향 키로 옮기고 OK(또는 전원 버튼)로 고를 수도 있다. 터치가 안 될 때를 위한 것이다.
 */
static int choose(struct button *b, int n)
{
	int focus = -1, down = -1;

	input_close();	/* 앞 화면에서 쌓인 입력은 버린다 */
	input_scan();
	for (;;) {
		struct pollfd p[16];

		for (int i = 0; i < n; i++) {
			struct button *k = &b[i];

			rect(k->x - 6, k->y - 6, k->w + 12, k->h + 12, i == focus ? C_TEXT : C_BG);
			rect(k->x, k->y, k->w, k->h, !k->enabled ? C_PANEL : i == down ? C_TEXT : k->color);
			text(k->x + (k->w - text_width(40, k->label)) / 2, k->y + (k->h - 54) / 2, 40,
			     !k->enabled ? C_DIM : i == down ? C_BG : C_TEXT, k->label);
		}
		flush();
		for (int i = 0; i < input_count; i++)
			p[i] = (struct pollfd){ inputs[i].fd, POLLIN, 0 };
		if (poll(p, input_count, 2000) <= 0) {
			if (!input_count)
				input_scan();
			continue;
		}
		for (int i = 0; i < input_count; i++) {
			struct input_dev *d = &inputs[i];
			struct input_event ev;

			if (p[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
				input_close();
				input_scan();
				break;
			}
			while (read(d->fd, &ev, sizeof(ev)) == sizeof(ev)) {
				int hit = -1;

				if (ev.type == EV_ABS && (ev.code == ABS_MT_POSITION_X || ev.code == ABS_X))
					d->x = ev.value;
				if (ev.type == EV_ABS && (ev.code == ABS_MT_POSITION_Y || ev.code == ABS_Y))
					d->y = ev.value;
				if (d->touch) {
					int x = (int64_t)(d->x - d->min_x) * UI_W / (d->max_x - d->min_x + 1);
					int y = (int64_t)(d->y - d->min_y) * UI_H / (d->max_y - d->min_y + 1);

					for (int k = 0; k < n; k++)
						if (b[k].enabled && x >= b[k].x && x < b[k].x + b[k].w && y >= b[k].y && y < b[k].y + b[k].h)
							hit = k;
				}
				if (ev.type != EV_KEY || ev.value > 1)
					continue;
				if (ev.code == BTN_TOUCH || ev.code == BTN_LEFT) {
					/* 좌표가 같은 묶음의 뒤에 올 수 있어서 누를 때는 표시하지 않고 뗄 때 판정한다 */
					if (!ev.value && hit >= 0)
						return hit;
					continue;
				}
				if (!ev.value)
					continue;
				if (ev.code == KEY_VOLUMEDOWN || ev.code == KEY_DOWN || ev.code == KEY_RIGHT) {
					for (int k = 0; k < n; k++) {
						focus = (focus + 1) % n;
						if (b[focus].enabled)
							break;
					}
				} else if (ev.code == KEY_VOLUMEUP || ev.code == KEY_UP || ev.code == KEY_LEFT) {
					for (int k = 0; k < n; k++) {
						focus = (focus < 0 ? n - 1 : focus + n - 1) % n;
						if (b[focus].enabled)
							break;
					}
				} else if ((ev.code == KEY_OK || ev.code == KEY_ENTER || ev.code == KEY_SELECT || ev.code == KEY_POWER) &&
					   focus >= 0 && b[focus].enabled) {
					return focus;
				}
			}
		}
	}
}

/* ---- 화면 ---- */
static void page(const char *title)
{
	rect(0, 0, UI_W, UI_H, C_BG);
	text(140, 110, 64, C_TEXT, title);
	say("page: %s", title);
}

/* 줄바꿈(\n)이 든 글. 다음 y를 돌려준다. */
static int lines(int y, uint32_t color, const char *s)
{
	char line[512];

	while (*s) {
		size_t n = strcspn(s, "\n");

		snprintf(line, sizeof(line), "%.*s", (int)n, s);
		text(140, y, 40, color, line);
		y += 62;
		s += n + (s[n] == '\n');
	}
	return y;
}

/* 아래쪽에 버튼을 나란히 놓고 고르게 한다. */
static int ask(struct button *b, int n)
{
	int gap = 32, w = (UI_W - 280 - gap * (n - 1)) / n;

	for (int i = 0; i < n; i++) {
		b[i].x = 140 + i * (w + gap);
		b[i].y = 830;
		b[i].w = w;
		b[i].h = 130;
	}
	text(140, 990, 40, C_DIM, "터치하거나, 리모컨 방향키로 고르고 확인을 누르세요.");
	n = choose(b, n);
	say("chose: %s", b[n].label);
	return n;
}

static double bar_last, bar_start, bar_time, bar_rate;
static uint64_t bar_done;
static void step(const char *what)
{
	rect(0, 420, UI_W, 300, C_BG);
	text(140, 440, 40, C_TEXT, what);
	bar_last = bar_rate = 0;
	bar_start = bar_time = now();
	bar_done = 0;
	flush();
	say("step: %s", what);
}

static void progress(uint64_t done, uint64_t total)
{
	double t = now(), dt = t - bar_time;
	char num[96];
	int w, n;

	if (t - bar_last < 0.2 && done < total)
		return;
	bar_last = t;
	/* 속도는 최근 몇 초의 평균이다. 한 번에 부르는 양과 간격이 달라도 튀지 않게 걸린 시간만큼 섞는다. */
	if (dt >= 0.2) {
		double rate = (done - bar_done) / 1048576.0 / dt;

		bar_rate = bar_rate ? bar_rate + (rate - bar_rate) * dt / (dt + 3) : rate;
		bar_time = t;
		bar_done = done;
	}
	if (!total)
		total = 1;
	w = (int)((UI_W - 280) * (double)done / total);
	rect(140, 530, UI_W - 280, 28, C_PANEL);
	rect(140, 530, w, 28, C_ACCENT);
	rect(140, 590, UI_W - 280, 60, C_BG);
	n = snprintf(num, sizeof(num), "%d%%   %llu / %llu MB", (int)(done * 100 / total),
		 (unsigned long long)(done >> 20), (unsigned long long)(total >> 20));
	if (t - bar_start >= 1)
		snprintf(num + n, sizeof(num) - n, bar_rate < 10 ? "   %.1f MB/s" : "   %.0f MB/s", bar_rate);
	text(140, 590, 40, C_DIM, num);
	flush();
}
#endif
