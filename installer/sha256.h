/* SPDX-License-Identifier: GPL-2.0 */
/*
 * 작은 SHA-256. 외부 라이브러리 없이 정적 프로그램 하나로 만들려고 직접 둔다.
 * CPU에 SHA-2 명령이 있으면 쓰고, 없으면 C로 계산한다. 둘 다 test/sha256_test.py가 확인한다.
 */
#ifndef KTTV_SHA256_H
#define KTTV_SHA256_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef __aarch64__
#include <arm_neon.h>
#include <sys/auxv.h>
#ifndef HWCAP_SHA2
#define HWCAP_SHA2 (1 << 6)
#endif
#endif

struct sha256 {
	uint32_t h[8];
	uint64_t n;
	uint8_t b[64];
};

static const uint32_t sha_k[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

static void sha256_init(struct sha256 *s)
{
	static const uint32_t iv[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
					0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };

	memcpy(s->h, iv, sizeof(iv));
	s->n = 0;
}

#ifdef __aarch64__
__attribute__((target("+crypto")))
static void sha256_blocks_arm(uint32_t h[8], const uint8_t *p, size_t count)
{
	uint32x4_t abcd = vld1q_u32(h), efgh = vld1q_u32(h + 4);

	for (; count; count--, p += 64) {
		uint32x4_t abcd0 = abcd, efgh0 = efgh, w[4];

		for (int i = 0; i < 4; i++)
			w[i] = vreinterpretq_u32_u8(vrev32q_u8(vld1q_u8(p + 16 * i)));
		for (int i = 0; i < 16; i++) {
			uint32x4_t k = vaddq_u32(w[i & 3], vld1q_u32(sha_k + 4 * i)), old = abcd;

			abcd = vsha256hq_u32(abcd, efgh, k);
			efgh = vsha256h2q_u32(efgh, old, k);
			if (i < 12)
				w[i & 3] = vsha256su1q_u32(vsha256su0q_u32(w[i & 3], w[(i + 1) & 3]), w[(i + 2) & 3], w[(i + 3) & 3]);
		}
		abcd = vaddq_u32(abcd, abcd0);
		efgh = vaddq_u32(efgh, efgh0);
	}
	vst1q_u32(h, abcd);
	vst1q_u32(h + 4, efgh);
}
#endif

static void sha256_block(struct sha256 *s, const uint8_t *p)
{
#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))
	uint32_t w[64], a = s->h[0], b = s->h[1], c = s->h[2], d = s->h[3];
	uint32_t e = s->h[4], f = s->h[5], g = s->h[6], h = s->h[7];
	int i;

	for (i = 0; i < 16; i++, p += 4)
		w[i] = (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
	for (; i < 64; i++) {
		uint32_t x = w[i - 15], y = w[i - 2];

		w[i] = w[i - 16] + w[i - 7] + (ROR(x, 7) ^ ROR(x, 18) ^ (x >> 3)) + (ROR(y, 17) ^ ROR(y, 19) ^ (y >> 10));
	}
	for (i = 0; i < 64; i++) {
		uint32_t t = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + sha_k[i] + w[i];
		uint32_t u = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));

		h = g; g = f; f = e; e = d + t; d = c; c = b; b = a; a = t + u;
	}
	s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d;
	s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
#undef ROR
}

static void sha256_add(struct sha256 *s, const void *data, size_t len)
{
	const uint8_t *p = data;
	size_t have = s->n & 63;

	s->n += len;
	if (have) {
		size_t take = 64 - have < len ? 64 - have : len;

		memcpy(s->b + have, p, take);
		p += take;
		len -= take;
		if (have + take < 64)
			return;
		sha256_block(s, s->b);
	}
#if defined(__aarch64__) && !defined(KTTV_SHA_C_ONLY)
	if (len >= 64 && getauxval(AT_HWCAP) & HWCAP_SHA2) {
		sha256_blocks_arm(s->h, p, len / 64);
		p += len & ~(size_t)63;
		len &= 63;
	}
#endif
	for (; len >= 64; p += 64, len -= 64)
		sha256_block(s, p);
	memcpy(s->b, p, len);
}

static void sha256_raw(struct sha256 *s, uint8_t out[32])
{
	uint64_t bits = s->n * 8;
	uint8_t pad[72] = { 0x80 }, len[8];
	int i;

	for (i = 0; i < 8; i++)
		len[i] = bits >> (56 - 8 * i);
	sha256_add(s, pad, 1 + ((119 - (s->n & 63)) & 63));
	sha256_add(s, len, 8);
	for (i = 0; i < 32; i++)
		out[i] = s->h[i / 4] >> (24 - 8 * (i % 4));
}

static void sha256_hex(struct sha256 *s, char out[65])
{
	uint8_t raw[32];

	sha256_raw(s, raw);
	for (int i = 0; i < 32; i++)
		sprintf(out + 2 * i, "%02x", raw[i]);
}

static void sha256_of(const void *data, size_t len, char out[65])
{
	struct sha256 s;

	sha256_init(&s);
	sha256_add(&s, data, len);
	sha256_hex(&s, out);
}
#endif
