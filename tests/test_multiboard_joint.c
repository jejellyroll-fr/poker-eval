#include <poker_eval/solver/pe_multiboard_joint.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { int calls, cancel, bad; } visit_t;
static int visit(const pe_mb_joint_boards_t *b, void *user)
{
    visit_t *v = user;
    int index = v->calls++, expected = 0;
    /* Independent lexicographic permutations of the four remaining cards. */
    for (int a = 5; a <= 8; ++a) for (int c = 5; c <= 8; ++c)
        for (int d = 5; d <= 8; ++d) {
            if (a == c || a == d || c == d) continue;
            if (expected++ == index && (b->board_count != 2 || b->count[0] != 3 || b->count[1] != 2 ||
                b->cards[0][0] != 3 || b->cards[0][1] != a || b->cards[0][2] != c ||
                b->cards[1][0] != 4 || b->cards[1][1] != d)) v->bad = 1;
        }
    return v->cancel && v->calls == v->cancel;
}
static int visit_interleaved(const pe_mb_joint_boards_t *b, void *user)
{
    visit_t *v = user;
    int index = v->calls++, expected = 0;
    for (int a = 5; a <= 8; ++a) for (int c = 5; c <= 8; ++c)
        for (int d = 5; d <= 8; ++d) {
            if (a == c || a == d || c == d) continue;
            if (expected++ == index && (b->board_count != 2 || b->count[0] != 3 || b->count[1] != 2 ||
                b->cards[0][0] != 3 || b->cards[0][1] != a || b->cards[0][2] != d ||
                b->cards[1][0] != 4 || b->cards[1][1] != c)) v->bad = 1;
        }
    return 0;
}
int main(void)
{
    pe_mb_joint_config_t c = {0}, bad;
    visit_t v = {0};
    uint64_t count = 999;
    c.deck_count = 9; c.private_count = 2; c.dead_count = 1; c.board_count = 2;
    for (unsigned i = 0; i < c.deck_count; ++i) c.deck[i] = (uint8_t)i;
    c.private_cards[0] = 0; c.private_cards[1] = 1; c.dead[0] = 2;
    c.prefix_count[0] = c.prefix_count[1] = 1;
    c.prefix[0][0] = 3; c.prefix[1][0] = 4;
    c.draw_count[0] = 2; c.draw_count[1] = 1;
    CHECK(pe_mb_joint_enumerate(&c, 24, visit, &v, &count) == PE_MB_JOINT_OK);
    CHECK(count == 24 && v.calls == 24 && !v.bad);
    CHECK(pe_mb_joint_enumerate(&c, 24, NULL, NULL, &count) == PE_MB_JOINT_OK && count == 24);
    {
        const uint8_t schedule[] = {0, 1, 0}, duplicate[] = {0, 1, 1}, invalid[] = {0, 2, 0};
        visit_t interleaved = {0};
        CHECK(pe_mb_joint_enumerate_scheduled(&c, schedule, 3, 24, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_OK);
        CHECK(count == 24 && interleaved.calls == 24 && !interleaved.bad);
        interleaved.calls = 0; count = 999;
        CHECK(pe_mb_joint_enumerate_scheduled(&c, schedule, 2, 24, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_INVALID);
        CHECK(pe_mb_joint_enumerate_scheduled(&c, NULL, 3, 24, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_INVALID);
        CHECK(pe_mb_joint_enumerate_scheduled(&c, duplicate, 3, 24, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_INVALID);
        CHECK(pe_mb_joint_enumerate_scheduled(&c, invalid, 3, 24, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_INVALID);
        CHECK(pe_mb_joint_enumerate_scheduled(&c, schedule, 3, 23, visit_interleaved,
              &interleaved, &count) == PE_MB_JOINT_BUDGET);
        CHECK(!interleaved.calls && count == 999);
    }
    v.calls = 0; count = 999;
    CHECK(pe_mb_joint_enumerate(&c, 23, visit, &v, &count) == PE_MB_JOINT_BUDGET);
    CHECK(!v.calls && count == 999);
    v.cancel = 2;
    CHECK(pe_mb_joint_enumerate(&c, 24, visit, &v, &count) == PE_MB_JOINT_CANCELLED);
    CHECK(v.calls == 2 && count == 999);
    bad = c; bad.dead[0] = 0;
    CHECK(pe_mb_joint_enumerate(&bad, 24, visit, &v, &count) == PE_MB_JOINT_INVALID && v.calls == 2);
    bad = c; bad.deck[8] = 7;
    CHECK(pe_mb_joint_enumerate(&bad, 24, NULL, NULL, &count) == PE_MB_JOINT_INVALID);
    bad = c; bad.prefix[1][0] = 52;
    CHECK(pe_mb_joint_enumerate(&bad, 24, NULL, NULL, &count) == PE_MB_JOINT_INVALID);
    bad = c; bad.draw_count[0] = 5;
    CHECK(pe_mb_joint_enumerate(&bad, 24, NULL, NULL, &count) == PE_MB_JOINT_INVALID);
    bad = c; bad.deck_count = 5;
    CHECK(pe_mb_joint_enumerate(&bad, 24, NULL, NULL, &count) == PE_MB_JOINT_INVALID);
    bad = c; bad.draw_count[0] = bad.draw_count[1] = 0;
    CHECK(pe_mb_joint_enumerate(&bad, 1, NULL, NULL, &count) == PE_MB_JOINT_OK && count == 1);
    CHECK(pe_mb_joint_enumerate_scheduled(&bad, NULL, 0, 1, NULL, NULL, &count) == PE_MB_JOINT_OK && count == 1);
    return 0;
}
