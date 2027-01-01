#include <poker_eval/solver/pe_multiboard_joint.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { int calls, cancel, bad; } visit_t;
typedef struct { unsigned counts[64]; uint8_t sequence[24000]; int calls, bad; } sample_t;

static int visit_sample(const pe_mb_joint_boards_t *b, void *user)
{
    sample_t *s=user;
    int a=b->cards[0][1], c=b->cards[1][1], d=b->cards[0][2];
    if (b->board_count!=2 || b->count[0]!=3 || b->count[1]!=2 ||
        b->cards[0][0]!=3 || b->cards[1][0]!=4 ||
        a<5 || a>8 || c<5 || c>8 || d<5 || d>8 || a==c || a==d || c==d) {
        s->bad=1;
        return 1;
    }
    if (s->calls >= (int)sizeof(s->sequence)) { s->bad=1; return 1; }
    int id=(a-5)*16+(c-5)*4+d-5;
    s->sequence[s->calls]=(uint8_t)id;
    ++s->counts[id];
    ++s->calls;
    return 0;
}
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
typedef struct { uint64_t seen[10]; unsigned calls; int bad; unsigned first[4]; } four_board_visit_t;

static int visit_four_boards(const pe_mb_joint_boards_t *boards, void *user)
{
    four_board_visit_t *v = user;
    unsigned code = 0, used = 0;
    if (boards->board_count != 4) { v->bad = 1; return 1; }
    for (unsigned b = 0; b < 4; ++b) {
        if (boards->count[b] != 1) { v->bad = 1; return 1; }
        unsigned card = boards->cards[b][0];
        if (!v->calls) v->first[b] = card;
        if (card < 2 || card > 6) { v->bad = 1; return 1; }
        unsigned bit = 1u << (card - 2);
        if (used & bit) { v->bad = 1; return 1; }
        used |= bit;
        code = code * 5 + (card - 2);
    }
    uint64_t bit = UINT64_C(1) << (code % 64);
    if (v->seen[code / 64] & bit) v->bad = 1;
    v->seen[code / 64] |= bit;
    ++v->calls;
    return 0;
}

static int test_four_board_schedule(void)
{
    pe_mb_joint_config_t config = {0};
    four_board_visit_t normal = {{0}, 0, 0}, scheduled = {{0}, 0, 0};
    const uint8_t schedule[] = {3, 1, 0, 2};
    uint64_t count = 0;
    config.deck_count = 7; config.private_count = 1; config.dead_count = 1;
    config.board_count = 4;
    for (unsigned i = 0; i < 7; ++i) config.deck[i] = (uint8_t)i;
    config.private_cards[0] = 0; config.dead[0] = 1;
    /* Five available cards give 5P4 distinct ordered assignments. */
    for (unsigned b = 0; b < 4; ++b) config.draw_count[b] = 1;
    CHECK(pe_mb_joint_enumerate(&config, 120, visit_four_boards, &normal, &count)
          == PE_MB_JOINT_OK);
    CHECK(count == 120 && normal.calls == 120 && !normal.bad);
    CHECK(pe_mb_joint_enumerate_scheduled(&config, schedule, 4, 120,
          visit_four_boards, &scheduled, &count) == PE_MB_JOINT_OK);
    CHECK(count == 120 && scheduled.calls == 120 && !scheduled.bad);
    CHECK(!memcmp(normal.seen, scheduled.seen, sizeof(normal.seen)));
    CHECK(normal.first[0] == 2 && normal.first[1] == 3 && normal.first[2] == 4 && normal.first[3] == 5);
    CHECK(scheduled.first[3] == 2 && scheduled.first[1] == 3 && scheduled.first[0] == 4 && scheduled.first[2] == 5);
    count = 999;
    CHECK(pe_mb_joint_enumerate_scheduled(&config, schedule, 4, 119,
          NULL, NULL, &count) == PE_MB_JOINT_BUDGET && count == 999);
    return 0;
}

int main(void)
{
    CHECK(!test_four_board_schedule());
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
        {
            sample_t first={0}, repeat={0}, different={0};
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,24000,123,visit_sample,&first,&count)==0);
            CHECK(count==24000 && first.calls==24000 && !first.bad);
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,24000,123,visit_sample,&repeat,&count)==0);
            CHECK(!memcmp(&first,&repeat,sizeof(first)));
            CHECK(!memcmp(first.sequence,repeat.sequence,24000));
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,24000,456,visit_sample,&different,&count)==0);
            CHECK(memcmp(first.counts,different.counts,sizeof(first.counts)));
            for (int a=0;a<4;++a) for (int b=0;b<4;++b) for (int d=0;d<4;++d) {
                unsigned hits=first.counts[a*16+b*4+d];
                if (a==b || a==d || b==d) CHECK(!hits);
                else CHECK(hits>840 && hits<1160);
            }
            count=999;
            CHECK(pe_mb_joint_sample_scheduled(&c,duplicate,3,10,0,visit_sample,&repeat,&count)==PE_MB_JOINT_INVALID);
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,0,0,NULL,NULL,&count)==PE_MB_JOINT_INVALID);
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,PE_MB_JOINT_MAX_DEALS+1,0,
                  NULL,NULL,&count)==PE_MB_JOINT_INVALID);
            CHECK(count==999 && repeat.calls==24000);
            visit_t cancelled={0}; cancelled.cancel=2;
            CHECK(pe_mb_joint_sample_scheduled(&c,schedule,3,10,0,visit,
                  &cancelled,&count)==PE_MB_JOINT_CANCELLED);
            CHECK(cancelled.calls==2 && count==999);
        }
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
