#include "pe_sha256.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct pe_sha256_ctx_t {
    uint32_t state[8];
    uint64_t bit_count;
    unsigned char block[64];
    size_t block_size;
} pe_sha256_ctx_t;

static const uint32_t pe_sha256_round_constants[64] = {
    UINT32_C(0x428a2f98), UINT32_C(0x71374491), UINT32_C(0xb5c0fbcf),
    UINT32_C(0xe9b5dba5), UINT32_C(0x3956c25b), UINT32_C(0x59f111f1),
    UINT32_C(0x923f82a4), UINT32_C(0xab1c5ed5), UINT32_C(0xd807aa98),
    UINT32_C(0x12835b01), UINT32_C(0x243185be), UINT32_C(0x550c7dc3),
    UINT32_C(0x72be5d74), UINT32_C(0x80deb1fe), UINT32_C(0x9bdc06a7),
    UINT32_C(0xc19bf174), UINT32_C(0xe49b69c1), UINT32_C(0xefbe4786),
    UINT32_C(0x0fc19dc6), UINT32_C(0x240ca1cc), UINT32_C(0x2de92c6f),
    UINT32_C(0x4a7484aa), UINT32_C(0x5cb0a9dc), UINT32_C(0x76f988da),
    UINT32_C(0x983e5152), UINT32_C(0xa831c66d), UINT32_C(0xb00327c8),
    UINT32_C(0xbf597fc7), UINT32_C(0xc6e00bf3), UINT32_C(0xd5a79147),
    UINT32_C(0x06ca6351), UINT32_C(0x14292967), UINT32_C(0x27b70a85),
    UINT32_C(0x2e1b2138), UINT32_C(0x4d2c6dfc), UINT32_C(0x53380d13),
    UINT32_C(0x650a7354), UINT32_C(0x766a0abb), UINT32_C(0x81c2c92e),
    UINT32_C(0x92722c85), UINT32_C(0xa2bfe8a1), UINT32_C(0xa81a664b),
    UINT32_C(0xc24b8b70), UINT32_C(0xc76c51a3), UINT32_C(0xd192e819),
    UINT32_C(0xd6990624), UINT32_C(0xf40e3585), UINT32_C(0x106aa070),
    UINT32_C(0x19a4c116), UINT32_C(0x1e376c08), UINT32_C(0x2748774c),
    UINT32_C(0x34b0bcb5), UINT32_C(0x391c0cb3), UINT32_C(0x4ed8aa4a),
    UINT32_C(0x5b9cca4f), UINT32_C(0x682e6ff3), UINT32_C(0x748f82ee),
    UINT32_C(0x78a5636f), UINT32_C(0x84c87814), UINT32_C(0x8cc70208),
    UINT32_C(0x90befffa), UINT32_C(0xa4506ceb), UINT32_C(0xbef9a3f7),
    UINT32_C(0xc67178f2)
};

static uint32_t pe_sha256_rotr(uint32_t value, unsigned shift)
{
    return (value >> shift) | (value << (32u - shift));
}

static uint32_t pe_sha256_read_u32_be(const unsigned char *bytes)
{
    return ((uint32_t)bytes[0] << 24) | ((uint32_t)bytes[1] << 16) |
           ((uint32_t)bytes[2] << 8) | (uint32_t)bytes[3];
}

static void pe_sha256_write_u32_be(unsigned char *bytes, uint32_t value)
{
    bytes[0] = (unsigned char)(value >> 24);
    bytes[1] = (unsigned char)(value >> 16);
    bytes[2] = (unsigned char)(value >> 8);
    bytes[3] = (unsigned char)value;
}

static void pe_sha256_transform(pe_sha256_ctx_t *ctx,
                                const unsigned char block[64])
{
    uint32_t words[64];
    uint32_t a, b, c, d, e, f, g, h;
    for (size_t i = 0u; i < 16u; ++i)
        words[i] = pe_sha256_read_u32_be(block + i * 4u);
    for (size_t i = 16u; i < 64u; ++i)
    {
        uint32_t x = words[i - 15u];
        uint32_t y = words[i - 2u];
        uint32_t s0 = pe_sha256_rotr(x, 7u) ^ pe_sha256_rotr(x, 18u) ^ (x >> 3);
        uint32_t s1 = pe_sha256_rotr(y, 17u) ^ pe_sha256_rotr(y, 19u) ^ (y >> 10);
        words[i] = words[i - 16u] + s0 + words[i - 7u] + s1;
    }

    a = ctx->state[0]; b = ctx->state[1]; c = ctx->state[2]; d = ctx->state[3];
    e = ctx->state[4]; f = ctx->state[5]; g = ctx->state[6]; h = ctx->state[7];
    for (size_t i = 0u; i < 64u; ++i)
    {
        uint32_t s1 = pe_sha256_rotr(e, 6u) ^ pe_sha256_rotr(e, 11u) ^
                      pe_sha256_rotr(e, 25u);
        uint32_t choose = (e & f) ^ (~e & g);
        uint32_t t1 = h + s1 + choose + pe_sha256_round_constants[i] + words[i];
        uint32_t s0 = pe_sha256_rotr(a, 2u) ^ pe_sha256_rotr(a, 13u) ^
                      pe_sha256_rotr(a, 22u);
        uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = s0 + majority;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    ctx->state[0] += a; ctx->state[1] += b; ctx->state[2] += c;
    ctx->state[3] += d; ctx->state[4] += e; ctx->state[5] += f;
    ctx->state[6] += g; ctx->state[7] += h;
}

static void pe_sha256_init(pe_sha256_ctx_t *ctx)
{
    static const uint32_t initial_state[8] = {
        UINT32_C(0x6a09e667), UINT32_C(0xbb67ae85), UINT32_C(0x3c6ef372),
        UINT32_C(0xa54ff53a), UINT32_C(0x510e527f), UINT32_C(0x9b05688c),
        UINT32_C(0x1f83d9ab), UINT32_C(0x5be0cd19)
    };
    for (size_t i = 0u; i < 8u; ++i)
        ctx->state[i] = initial_state[i];
    ctx->bit_count = 0u;
    ctx->block_size = 0u;
}

static void pe_sha256_update(pe_sha256_ctx_t *ctx,
                             const unsigned char *data, size_t size)
{
    for (size_t i = 0u; i < size; ++i)
    {
        ctx->block[ctx->block_size++] = data[i];
        if (ctx->block_size == sizeof(ctx->block))
        {
            pe_sha256_transform(ctx, ctx->block);
            ctx->bit_count += UINT64_C(512);
            ctx->block_size = 0u;
        }
    }
}

static void pe_sha256_final(pe_sha256_ctx_t *ctx, unsigned char digest[32])
{
    uint64_t total_bits = ctx->bit_count + (uint64_t)ctx->block_size * 8u;
    ctx->block[ctx->block_size++] = 0x80u;
    if (ctx->block_size > 56u)
    {
        memset(ctx->block + ctx->block_size, 0,
               sizeof(ctx->block) - ctx->block_size);
        pe_sha256_transform(ctx, ctx->block);
        ctx->block_size = 0u;
    }
    memset(ctx->block + ctx->block_size, 0, 56u - ctx->block_size);
    for (size_t i = 0u; i < 8u; ++i)
        ctx->block[63u - i] = (unsigned char)(total_bits >> (i * 8u));
    pe_sha256_transform(ctx, ctx->block);
    for (size_t i = 0u; i < 8u; ++i)
        pe_sha256_write_u32_be(digest + i * 4u, ctx->state[i]);
}

int pe_sha256_file(const char *path, char out_hash[72])
{
    static const char hex[] = "0123456789abcdef";
    pe_sha256_ctx_t ctx;
    unsigned char digest[32];
    unsigned char buffer[16384];
    FILE *file;
    if (!path || !out_hash)
        return -1;
    file = fopen(path, "rb");
    if (!file)
        return -1;
    pe_sha256_init(&ctx);
    for (;;)
    {
        size_t read_size = fread(buffer, 1u, sizeof(buffer), file);
        if (read_size > 0u)
            pe_sha256_update(&ctx, buffer, read_size);
        if (read_size < sizeof(buffer))
        {
            if (ferror(file))
            {
                (void)fclose(file);
                return -1;
            }
            break;
        }
    }
    if (fclose(file) != 0)
        return -1;
    pe_sha256_final(&ctx, digest);
    out_hash[0] = 's';
    out_hash[1] = 'h';
    out_hash[2] = 'a';
    out_hash[3] = '2';
    out_hash[4] = '5';
    out_hash[5] = '6';
    out_hash[6] = ':';
    for (size_t i = 0u; i < sizeof(digest); ++i)
    {
        out_hash[7u + i * 2u] = hex[digest[i] >> 4];
        out_hash[8u + i * 2u] = hex[digest[i] & 0x0fu];
    }
    out_hash[71] = '\0';
    return 0;
}

int pe_sha256_bytes(const void *data, size_t size, char out_hash[72])
{
    static const char hex[] = "0123456789abcdef";
    pe_sha256_ctx_t ctx;
    unsigned char digest[32];

    if ((!data && size != 0u) || !out_hash ||
        (uint64_t)size > UINT64_MAX / 8u)
        return -1;
    pe_sha256_init(&ctx);
    if (size != 0u)
        pe_sha256_update(&ctx, (const unsigned char *)data, size);
    pe_sha256_final(&ctx, digest);
    out_hash[0] = 's';
    out_hash[1] = 'h';
    out_hash[2] = 'a';
    out_hash[3] = '2';
    out_hash[4] = '5';
    out_hash[5] = '6';
    out_hash[6] = ':';
    for (size_t i = 0u; i < sizeof(digest); ++i)
    {
        out_hash[7u + i * 2u] = hex[digest[i] >> 4];
        out_hash[8u + i * 2u] = hex[digest[i] & 0x0fu];
    }
    out_hash[71] = '\0';
    return 0;
}
