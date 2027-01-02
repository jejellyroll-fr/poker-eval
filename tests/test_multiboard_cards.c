#include <poker_eval/solver/pe_multiboard_cards.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct {
    pe_mb_cards_t cards;
    uint64_t high[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint64_t low[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint32_t qualified[PE_MB_SETTLE_BOARDS];
} card_case_t;
#include "multiboard_cards_fixture.h"

static int order(uint64_t a, uint64_t b) { return (a > b) - (a < b); }

static int check_weighted_cards(void)
{
    const pe_mb_cards_t *cards = &card_cases[0].cards;
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 7, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_board_weights_t rows[2] = {{{3, 1}}, {{0, 1}}};
    pe_mb_multi_deal_t derived, saved;
    uint32_t weight = 1;
    pe_mb_multi_ranks_t ranks;
    pe_mb_settle_input_t input = {0};
    pe_mb_settle_result_t result;
    CHECK(!pe_mb_multi_rank_cards(cards, &ranks));
    input.players = 3; input.boards = 2; input.button = 0;
    for (int p = 0; p < 3; ++p) input.contributions[p] = rules.stacks[p];
    for (int b = 0; b < 2; ++b) for (int p = 0; p < 3; ++p)
        input.high[b][p] = ranks.high[b][p];
    CHECK(!pe_mb_settle_weighted(&input, rows, 2, &result));
    memset(&derived, 0x5a, sizeof(derived)); saved = derived;
    CHECK(!pe_mb_multi_create_cards_weighted(&rules, cards, &weight, 1, NULL, 2, &derived, NULL, NULL));
    CHECK(!pe_mb_multi_create_cards_weighted(&rules, cards, &weight, 1, rows, 1, &derived, NULL, NULL));
    CHECK(!memcmp(&derived, &saved, sizeof(saved)));
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_cards_weighted(
        &rules, cards, &weight, 1, rows, 2, &derived, NULL, NULL);
    CHECK(ctx && derived.weight == 1);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *s = g->apply_chance(g->root, 0, g->user);
    s = g->apply_action(s, 0, g->user);
    for (int i = 0; i < 3; ++i) s = g->apply_action(s, 1, g->user);
    CHECK(g->is_terminal(s, g->user));
    for (int p = 0; p < 3; ++p)
        CHECK(fabs(g->terminal_value(s, p, g->user) - (result.awards[p] - input.contributions[p])) < 1e-12);
    s = g->apply_chance(g->root, 0, g->user);
    s = g->apply_action(s, 1, g->user);
    CHECK(g->acting_player(s, g->user) == 2 && g->action_count(s, g->user) == 2);
    pe_mb_multi_destroy(ctx);

    /* Seat 1 jams seven chips. Seat 2 has ten behind and owes five,
       so an ordinary call is available only in the unrestricted game. */
    ctx = pe_mb_multi_create_cards_weighted_restricted(&rules, cards, &weight, 1,
        rows, 2, &derived, NULL, NULL, PE_MB_RESTRICT_FOLD_OR_ALLIN);
    CHECK(ctx);
    g = pe_mb_multi_game(ctx); s = g->apply_chance(g->root, 0, g->user);
    s = g->apply_action(s, 1, g->user);
    CHECK(g->acting_player(s, g->user) == 2 && g->action_count(s, g->user) == 1);
    pe_mb_multi_destroy(ctx);
    saved = derived;
    CHECK(!pe_mb_multi_create_cards_weighted_restricted(&rules, cards, &weight, 1,
        rows, 2, &derived, NULL, NULL, 2u));
    CHECK(!memcmp(&derived, &saved, sizeof(saved)));

    /* Check through all streets; only the main pot is settled. */
    input.contributions[0] = input.contributions[1] = input.contributions[2] = 2;
    CHECK(!pe_mb_settle_weighted(&input, rows, 1, &result));
    ctx = pe_mb_multi_create_street_cards_weighted_restricted(
        &rules, cards, &weight, 1, rows, 2, &derived, NULL, NULL, 0);
    CHECK(ctx);
    g = pe_mb_multi_game(ctx); s = g->apply_chance(g->root, 0, g->user);
    for (int i = 0; i < 9; ++i) s = g->apply_action(s, 0, g->user);
    CHECK(g->is_terminal(s, g->user));
    for (int p = 0; p < 3; ++p)
        CHECK(fabs(g->terminal_value(s, p, g->user) - (result.awards[p] - 2)) < 1e-12);
    pe_mb_multi_destroy(ctx);
    saved = derived; rows[1].board[0] = rows[1].board[1] = 0;
    CHECK(!pe_mb_multi_create_street_cards_weighted_restricted(
        &rules, cards, &weight, 1, rows, 2, &derived, NULL, NULL, 0));
    CHECK(!memcmp(&derived, &saved, sizeof(saved)));
    return 0;
}

static void tree_size(const pe_external_game_t *g, const void *s, size_t *nodes, size_t *terminals)
{
    ++*nodes;
    if (g->is_terminal(s,g->user)) { ++*terminals; return; }
    for (uint16_t a=0;a<g->action_count(s,g->user);++a)
        tree_size(g,g->apply_action(s,a,g->user),nodes,terminals);
}

static double check_boards_policy(int player, uint8_t type, uint64_t history, int street,
                                  const uint8_t visible[8], void *user)
{
    int *state=user;
    (void)player; (void)type; (void)history;
    if (street < 0 || street > 2) { state[1]=1; return 0.5; }
    ++state[2+street];
    for (int b=0;b<4;++b)
        if (((b >= state[0] || street < 1) != (visible[b] == 255)) ||
            ((b >= state[0] || street < 2) != (visible[b+4] == 255))) state[1]=1;
    return 0.5;
}

static int check_joint_street_boards(void)
{
    pe_mb_multi_rules_t rules={3,0,2,{12,12,12},0,PE_MB_MULTI_NL};
    pe_mb_cards_t flops={0};
    uint8_t deck[52], schedule[8];
    for (int i=0;i<52;++i) deck[i]=(uint8_t)i;
    flops.variant=PE_MB_CARDS_NLHE; flops.players=3;
    for (int p=0;p<3;++p) for (int h=0;h<2;++h) flops.private_cards[p][h]=(uint8_t)(2*p+h);
    for (int b=0;b<4;++b) {
        for (int k=0;k<3;++k) flops.board_cards[b][k]=(uint8_t)(6+3*b+k);
    }
    for (int boards=2;boards<=4;++boards) {
        flops.boards=boards;
        for (int b=0;b<boards;++b) schedule[b]=schedule[b+boards]=(uint8_t)b;
        pe_mb_board_weights_t allocation={0};
        for (int b=0;b<boards;++b) allocation.board[b]=(uint64_t)(b+1);
        pe_mb_joint_game_options_t options={1,1,2,42,2,&allocation,1,PE_MB_RESTRICT_FOLD_OR_ALLIN};
        pe_mb_scheduled_deal_t deals[2]={0}, replay[2]={0};
        pe_mb_multi_deal_t derived[2]={0};
        size_t count=0, repeated=0; uint64_t ordered=0;
        int state[5]={boards,0,0,0,0};
        pe_mb_multi_context_t *ctx=pe_mb_multi_create_joint_street_boards(&rules,&flops,
            deck,52,schedule,(size_t)(2*boards),&options,deals,derived,&count,&ordered,
            check_boards_policy,state);
        CHECK(ctx && count==2 && ordered==2 && !state[1] && state[2] && state[3] && state[4]);
        const pe_external_game_t *g=pe_mb_multi_game(ctx);
        for (size_t d=0;d<count;++d) {
            uint32_t weight=1;
            pe_mb_multi_context_t *single=pe_mb_multi_create_street_cards_boards_restricted(
                &rules,&deals[d].cards,&weight,1,&allocation,1,NULL,NULL,NULL,options.restrictions);
            CHECK(single && derived[d].weight==deals[d].weight);
            const pe_external_game_t *one=pe_mb_multi_game(single);
            const void *a=g->apply_chance(g->root,(int)d,g->user);
            const void *r=one->apply_chance(one->root,0,one->user);
            for (int i=0;i<9;++i) { a=g->apply_action(a,0,g->user); r=one->apply_action(r,0,one->user); }
            CHECK(g->is_terminal(a,g->user) && one->is_terminal(r,one->user));
            for (int p=0;p<3;++p) CHECK(g->terminal_value(a,p,g->user)==one->terminal_value(r,p,one->user));
            pe_mb_multi_destroy(single);
        }
        pe_mb_multi_destroy(ctx);
        ctx=pe_mb_multi_create_joint_street_boards(&rules,&flops,deck,52,schedule,(size_t)(2*boards),
            &options,replay,NULL,&repeated,NULL,NULL,NULL);
        CHECK(ctx && repeated==count && !memcmp(deals,replay,count*sizeof(*deals)));
        pe_mb_multi_destroy(ctx);
        options.capacity=1; count=99; ordered=99;
        CHECK(!pe_mb_multi_create_joint_street_boards(&rules,&flops,deck,52,schedule,(size_t)(2*boards),
            &options,NULL,NULL,&count,&ordered,NULL,NULL));
        CHECK(count==99 && ordered==99);
    }
    {
        /* Six remaining cards give 6! ordered three-board runouts. In
           particular, observation 256 must not alias observation 0. */
        pe_mb_multi_rules_t heads_up={2,0,2,{3,3},0,PE_MB_MULTI_NL};
        pe_mb_cards_t small={0};
        uint8_t reduced[19], order[6]={0,1,2,0,1,2};
        for (int i=0;i<19;++i) reduced[i]=(uint8_t)i;
        small.variant=PE_MB_CARDS_NLHE; small.players=2; small.boards=3;
        for (int p=0;p<2;++p) for (int h=0;h<2;++h) small.private_cards[p][h]=(uint8_t)(2*p+h);
        for (int b=0;b<3;++b) for (int h=0;h<3;++h) small.board_cards[b][h]=(uint8_t)(4+3*b+h);
        pe_mb_joint_game_options_t options={0,1,720,0,720,NULL,0,0};
        size_t count=0; uint64_t ordered=0;
        pe_mb_multi_context_t *ctx=pe_mb_multi_create_joint_street_boards(&heads_up,&small,
            reduced,19,order,6,&options,NULL,NULL,&count,&ordered,NULL,NULL);
        CHECK(ctx && count==720 && ordered==720);
        const pe_external_game_t *g=pe_mb_multi_game(ctx);
        const void *a=g->apply_chance(g->root,0,g->user), *b=g->apply_chance(g->root,256,g->user);
        CHECK(g->infoset_key(a,g->user)==g->infoset_key(b,g->user));
        for (int i=0;i<4;++i) { a=g->apply_action(a,0,g->user); b=g->apply_action(b,0,g->user); }
        CHECK(g->infoset_key(a,g->user)!=g->infoset_key(b,g->user));
        pe_mb_multi_destroy(ctx);
        options.budget=719; count=99; ordered=99;
        CHECK(!pe_mb_multi_create_joint_street_boards(&heads_up,&small,reduced,19,order,6,
            &options,NULL,NULL,&count,&ordered,NULL,NULL));
        CHECK(count==99 && ordered==99);
    }
    return 0;
}

static int check_joint_weighted(const pe_mb_multi_rules_t *rules, const pe_mb_cards_t *flops,
    const uint8_t *deck, size_t deck_count, const uint8_t *schedule, const uint8_t remaining[4])
{
    pe_mb_board_weights_t rows[2] = {{{3, 1}}, {{0, 1}}};
    pe_mb_joint_game_options_t options = {0, 0, 24, 42, 32, rows, 2, 0};
    pe_mb_scheduled_deal_t deals[32] = {0}, saved[32];
    pe_mb_multi_deal_t derived[32] = {0};
    size_t count = 0;
    uint64_t ordered = 0;
    for (int streets = 0; streets <= 1; ++streets) for (int sampled = 0; sampled <= 1; ++sampled) {
        options.streets = streets; options.sampled = sampled; options.budget = sampled ? 6 : 24;
        options.restrictions = PE_MB_RESTRICT_FOLD_OR_ALLIN;
        pe_mb_multi_context_t *ctx = pe_mb_multi_create_joint_weighted(rules, flops, deck,
            deck_count, schedule, 4, &options, deals, derived, &count, &ordered, NULL, NULL, NULL);
        CHECK(ctx && count > 0 && ordered == options.budget);
        if (!sampled) {
            unsigned expected[32] = {0};
            CHECK(count == (size_t)(streets ? 24 : 6));
            for (int a=0;a<4;++a) for (int b=0;b<4;++b) if (b!=a)
                for (int c=0;c<4;++c) if (c!=a && c!=b)
                    for (int d=0;d<4;++d) if (d!=a && d!=b && d!=c) {
                        size_t matches=0;
                        for (size_t k=0;k<count;++k) {
                            const uint8_t (*board)[PE_MB_JOINT_BOARD_SIZE]=deals[k].cards.board_cards;
                            int first=board[0][3]==remaining[a] && board[0][4]==remaining[b];
                            int second=board[1][3]==remaining[c] && board[1][4]==remaining[d];
                            if (!streets) {
                                first |= board[0][3]==remaining[b] && board[0][4]==remaining[a];
                                second |= board[1][3]==remaining[d] && board[1][4]==remaining[c];
                            }
                            if (first && second) { ++matches; ++expected[k]; }
                        }
                        CHECK(matches==1);
                    }
            for (size_t k=0;k<count;++k) CHECK(deals[k].weight==expected[k]);
        }
        const pe_external_game_t *g = pe_mb_multi_game(ctx);
        size_t outcome = 0;
        for (size_t d = 0; d < count; ++d) {
            uint32_t weight = 1;
            pe_mb_multi_context_t *single = streets
                ? pe_mb_multi_create_street_cards_weighted_restricted(rules, &deals[d].cards,
                    &weight, 1, rows, 2, NULL, NULL, NULL, options.restrictions)
                : pe_mb_multi_create_cards_weighted_restricted(rules, &deals[d].cards, &weight, 1,
                    rows, 2, NULL, NULL, NULL, options.restrictions);
            CHECK(single && derived[d].weight == deals[d].weight);
            const pe_external_game_t *one = pe_mb_multi_game(single);
            const void *reference = one->apply_chance(one->root, 0, one->user);
            for (int a = 0; a < (streets ? 9 : 3); ++a) reference = one->apply_action(reference, 0, one->user);
            CHECK(one->is_terminal(reference, one->user));
            for (uint32_t k = 0; k < deals[d].weight; ++k) {
                const void *s = g->apply_chance(g->root, (int)outcome++, g->user);
                for (int a = 0; a < (streets ? 9 : 3); ++a) s = g->apply_action(s, 0, g->user);
                CHECK(g->is_terminal(s, g->user));
                for (int p = 0; p < 3; ++p)
                    CHECK(fabs(g->terminal_value(s, p, g->user) - one->terminal_value(reference, p, one->user)) < 1e-12);
            }
            pe_mb_multi_destroy(single);
        }
        CHECK(outcome == ordered);
        pe_mb_multi_destroy(ctx);
    }
    memcpy(saved, deals, sizeof(saved)); count = 99; ordered = 99;
    rows[1].board[1] = 0;
    CHECK(!pe_mb_multi_create_joint_weighted(rules, flops, deck, deck_count, schedule, 4,
        &options, deals, derived, &count, &ordered, NULL, NULL, NULL));
    CHECK(count == 99 && ordered == 99 && !memcmp(saved, deals, sizeof(saved)));
    options.board_weights = NULL;
    CHECK(!pe_mb_multi_create_joint_weighted(rules, flops, deck, deck_count, schedule, 4,
        &options, deals, derived, &count, &ordered, NULL, NULL, NULL));
    return 0;
}

static int check_scheduled_game(void)
{
    CHECK(!check_joint_street_boards());
    pe_mb_cards_t flops = {0};
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_scheduled_deal_t deals[PE_MB_MULTI_MAX_DEALS] = {0}, saved[PE_MB_MULTI_MAX_DEALS];
    pe_mb_multi_deal_t derived[PE_MB_MULTI_MAX_DEALS] = {0};
    uint8_t deck[] = {9,3,7,23,10,13,19,45,38,24,18,2,6,8,22,48,31,0};
    uint8_t remaining[] = {6,8,22,48}, schedule[] = {0, 1, 0, 1}, bad[] = {0, 1, 1, 1};
    size_t count = 99;
    uint64_t ordered = 99;
    double expected[3] = {0}, actual[3] = {0};
    flops.variant = PE_MB_CARDS_NLHE; flops.players = 3; flops.boards = 2;
    flops.dead_count = 1; flops.dead[0] = 31;
    for (int p = 0; p < 3; ++p) for (int h = 0; h < 2; ++h)
        flops.private_cards[p][h] = deck[2*p+h];
    for (int b = 0; b < 2; ++b) for (int h = 0; h < 3; ++h)
        flops.board_cards[b][h] = deck[6+3*b+h];
    CHECK(!check_joint_weighted(&rules, &flops, deck, 17, schedule, remaining));
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_scheduled(&rules, &flops, deck, 17,
        schedule, 4, 24, deals, derived, &count, &ordered, NULL, NULL);
    CHECK(ctx && count == 6 && ordered == 24);
    for (size_t d = 0; d < count; ++d) CHECK(deals[d].weight == 4 && derived[d].weight == 4);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    CHECK(g->chance_outcome_count(g->root, g->user) == 24);
    for (int d = 0; d < 24; ++d) {
        const void *s = g->apply_chance(g->root, d, g->user);
        for (int p = 0; p < 3; ++p) s = g->apply_action(s, 0, g->user);
        CHECK(g->is_terminal(s, g->user));
        for (int p = 0; p < 3; ++p) actual[p] += g->terminal_value(s, p, g->user) / 24;
    }
    /* Independently enumerate the six unordered allocations of four cards. */
    double first[3] = {0};
    int varied=0;
    for (int a = 0; a < 4; ++a) for (int b = a+1; b < 4; ++b) {
        pe_mb_cards_t cards = flops;
        uint32_t weight = 1;
        cards.board_cards[0][3] = remaining[a]; cards.board_cards[0][4] = remaining[b];
        int j = 3;
        for (int k = 0; k < 4; ++k) if (k != a && k != b)
            cards.board_cards[1][j++] = remaining[k];
        pe_mb_multi_context_t *single = pe_mb_multi_create_cards(&rules, &cards, &weight, 1, NULL, NULL, NULL);
        CHECK(single);
        const pe_external_game_t *one = pe_mb_multi_game(single);
        const void *s = one->apply_chance(one->root, 0, one->user);
        for (int p = 0; p < 3; ++p) s = one->apply_action(s, 0, one->user);
        size_t d=0;
        while (d<count && memcmp(cards.board_cards,deals[d].cards.board_cards,sizeof(cards.board_cards))) ++d;
        CHECK(d<count);
        for (int p = 0; p < 3; ++p) {
            double value=one->terminal_value(s,p,one->user);
            if (a==0 && b==1) first[p]=value;
            else if (fabs(value-first[p])>1e-12) varied=1;
            expected[p]+=value/6;
            for (int k=0;k<4;++k) {
                const void *sample=g->apply_chance(g->root,(int)(4*d+k),g->user);
                for (int action=0;action<3;++action) sample=g->apply_action(sample,0,g->user);
                CHECK(fabs(g->terminal_value(sample,p,g->user)-value)<1e-12);
            }
        }
        pe_mb_multi_destroy(single);
    }
    CHECK(varied);
    for (int p = 0; p < 3; ++p) CHECK(fabs(expected[p]-actual[p]) < 1e-12);
    pe_mb_multi_destroy(ctx);
    {
        uint8_t grouped[] = {0, 0, 1, 1};
        pe_mb_scheduled_deal_t other[PE_MB_MULTI_MAX_DEALS] = {0};
        size_t other_count = 0;
        ctx = pe_mb_multi_create_scheduled(&rules, &flops, deck, 17, grouped, 4, 24,
            other, NULL, &other_count, NULL, NULL, NULL);
        CHECK(ctx && other_count == count);
        for (size_t d = 0; d < count; ++d) {
            size_t k = 0;
            while (k < other_count && memcmp(deals[d].cards.board_cards,
                   other[k].cards.board_cards, sizeof(deals[d].cards.board_cards))) ++k;
            CHECK(k < other_count && other[k].weight == deals[d].weight);
        }
        pe_mb_multi_destroy(ctx);
    }
    memcpy(saved, deals, sizeof(saved));
    count = 99; ordered = 99;
    CHECK(!pe_mb_multi_create_scheduled(&rules, &flops, deck, 17, schedule, 4, 23,
        deals, derived, &count, &ordered, NULL, NULL));
    CHECK(!pe_mb_multi_create_scheduled(&rules, &flops, deck, 17, bad, 4, 24,
        deals, derived, &count, &ordered, NULL, NULL));
    CHECK(!pe_mb_multi_create_scheduled(&rules, &flops, deck, 18, schedule, 4, 120,
        deals, derived, &count, &ordered, NULL, NULL));
    CHECK(count == 99 && ordered == 99 && !memcmp(saved, deals, sizeof(saved)));
    {
        uint8_t full_deck[52];
        pe_mb_scheduled_deal_t repeat[PE_MB_MULTI_MAX_DEALS] = {0};
        size_t repeat_count=0;
        uint32_t weight_sum=0;
        for (int i=0;i<52;++i) full_deck[i]=(uint8_t)i;
        ctx=pe_mb_multi_create_sampled(&rules,&flops,full_deck,52,schedule,4,8,123,
                                      deals,derived,&count,NULL,NULL);
        CHECK(ctx && count>0 && count<=8);
        for (size_t d=0;d<count;++d) {
            pe_mb_multi_ranks_t ranks;
            weight_sum+=deals[d].weight;
            CHECK(!pe_mb_multi_rank_cards(&deals[d].cards,&ranks));
        }
        CHECK(weight_sum==8);
        pe_mb_multi_destroy(ctx);
        ctx=pe_mb_multi_create_sampled(&rules,&flops,full_deck,52,schedule,4,8,123,
                                      repeat,NULL,&repeat_count,NULL,NULL);
        CHECK(ctx && repeat_count==count);
        CHECK(!memcmp(deals,repeat,count*sizeof(*deals)));
        pe_mb_multi_destroy(ctx);
        memcpy(saved,deals,sizeof(saved)); count=99;
        CHECK(!pe_mb_multi_create_sampled(&rules,&flops,full_deck,52,schedule,4,9,123,
                                         deals,derived,&count,NULL,NULL));
        CHECK(count==99 && !memcmp(saved,deals,sizeof(saved)));
        {
            enum { N=64 };
            pe_mb_scheduled_deal_t *many=calloc(N,sizeof(*many));
            pe_mb_multi_deal_t *types=calloc(N,sizeof(*types));
            CHECK(many && types);
            size_t n=0; uint32_t sum=0;
            ctx=pe_mb_multi_create_sampled_extended(&rules,&flops,full_deck,52,schedule,4,
                N,123,N,many,types,&n,NULL,NULL);
            CHECK(ctx && n==N);
            const pe_external_game_t *game=pe_mb_multi_game(ctx);
            CHECK(game->chance_outcome_count(game->root,game->user)==N);
            double empirical[3]={0}, independent[3]={0};
            for (int d=0;d<N;++d) {
                sum+=many[d].weight;
                const void *s=game->apply_chance(game->root,d,game->user);
                for (int p=0;p<3;++p) s=game->apply_action(s,0,game->user);
                for (int p=0;p<3;++p) empirical[p]+=game->terminal_value(s,p,game->user)/N;
                uint32_t one_weight=1;
                pe_mb_multi_context_t *one=pe_mb_multi_create_cards(&rules,&many[d].cards,
                    &one_weight,1,NULL,NULL,NULL);
                CHECK(one);
                const pe_external_game_t *g1=pe_mb_multi_game(one);
                s=g1->apply_chance(g1->root,0,g1->user);
                for (int p=0;p<3;++p) s=g1->apply_action(s,0,g1->user);
                for (int p=0;p<3;++p) independent[p]+=g1->terminal_value(s,p,g1->user)*many[d].weight/N;
                pe_mb_multi_destroy(one);
            }
            CHECK(sum==N);
            for (int p=0;p<3;++p) CHECK(fabs(empirical[p]-independent[p])<1e-12);
            {
                uint32_t weight=1;
                pe_mb_multi_context_t *one=pe_mb_multi_create_cards(&rules,&many[0].cards,&weight,1,
                    NULL,NULL,NULL);
                CHECK(one);
                const pe_external_game_t *g1=pe_mb_multi_game(one);
                size_t nodes=0, terminals=0;
                tree_size(g1,g1->apply_chance(g1->root,0,g1->user),&nodes,&terminals);
                size_t per_deal=nodes*2*sizeof(uint16_t)+terminals*rules.players*sizeof(double);
                CHECK(game->footprint_bytes(game->user)-g1->footprint_bytes(g1->user)==(N-1)*per_deal);
                pe_mb_multi_destroy(one);
                pe_mb_multi_rules_t ante=rules;
                for (int p=0;p<ante.players;++p) ante.stacks[p]=ante.ante;
                one=pe_mb_multi_create_cards(&ante,&many[0].cards,&weight,1,NULL,NULL,NULL);
                pe_mb_multi_context_t *all=pe_mb_multi_create_sampled_extended(&ante,&flops,
                    full_deck,52,schedule,4,N,123,N,NULL,NULL,&n,NULL,NULL);
                CHECK(one && all);
                g1=pe_mb_multi_game(one);
                const pe_external_game_t *ga=pe_mb_multi_game(all);
                CHECK(ga->footprint_bytes(ga->user)-g1->footprint_bytes(g1->user)==
                    (n-1)*(2*sizeof(uint16_t)+ante.players*sizeof(double)));
                CHECK(ga->is_terminal(ga->apply_chance(ga->root,0,ga->user),ga->user));
                pe_mb_multi_destroy(all); pe_mb_multi_destroy(one);
            }
            pe_mb_multi_destroy(ctx);
            n=99; many[0].weight=999;
            CHECK(!pe_mb_multi_create_sampled_extended(&rules,&flops,full_deck,52,schedule,4,
                N,123,N-1,many,types,&n,NULL,NULL));
            CHECK(n==99 && many[0].weight==999);
            CHECK(!pe_mb_multi_create_sampled_extended(&rules,&flops,full_deck,52,schedule,4,
                N,123,PE_MB_MULTI_EXT_MAX_DEALS+1,many,types,&n,NULL,NULL));
            free(types); free(many);
            ctx=pe_mb_multi_create_sampled_extended(&rules,&flops,full_deck,52,schedule,4,
                PE_MB_MULTI_EXT_MAX_DEALS,123,PE_MB_MULTI_EXT_MAX_DEALS,NULL,NULL,&n,NULL,NULL);
            CHECK(ctx && n>PE_MB_MULTI_EXT_MAX_DEALS-4 && n<=PE_MB_MULTI_EXT_MAX_DEALS);
            game=pe_mb_multi_game(ctx);
            CHECK(game->chance_outcome_count(game->root,game->user)==PE_MB_MULTI_EXT_MAX_DEALS);
            CHECK(game->apply_chance(game->root,PE_MB_MULTI_EXT_MAX_DEALS-1,game->user));
            pe_mb_multi_destroy(ctx);
            {
                pe_mb_scheduled_deal_t small[PE_MB_MULTI_MAX_DEALS]={0};
                n=0; sum=0;
                ctx=pe_mb_multi_create_sampled_extended(&rules,&flops,deck,17,schedule,4,
                    PE_MB_MULTI_MAX_WEIGHT,123,PE_MB_MULTI_MAX_DEALS,small,NULL,&n,NULL,NULL);
                CHECK(ctx && n==6);
                for (size_t d=0;d<n;++d) sum+=small[d].weight;
                CHECK(sum==PE_MB_MULTI_MAX_WEIGHT);
                game=pe_mb_multi_game(ctx);
                CHECK(game->chance_outcome_count(game->root,game->user)==PE_MB_MULTI_MAX_WEIGHT);
                pe_mb_multi_destroy(ctx);
            }
        }
    }
    return 0;
}

static int check_card_solver(void)
{
    pe_mb_cards_t cards[3] = {card_cases[0].cards, card_cases[0].cards, card_cases[0].cards};
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t derived[3] = {0}, saved[3];
    uint32_t weights[3] = {2, 1, 3};
    uint8_t tmp = cards[1].private_cards[0][0];
    cards[1].private_cards[0][0] = cards[1].private_cards[0][1];
    cards[1].private_cards[0][1] = tmp;
    tmp = cards[1].board_cards[0][0];
    cards[1].board_cards[0][0] = cards[1].board_cards[0][1];
    cards[1].board_cards[0][1] = tmp;
    tmp = cards[1].board_cards[1][3];
    cards[1].board_cards[1][3] = cards[1].board_cards[1][4];
    cards[1].board_cards[1][4] = tmp;
    tmp = cards[2].private_cards[0][0];
    cards[2].private_cards[0][0] = cards[2].private_cards[1][0];
    cards[2].private_cards[1][0] = tmp;
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL);
    CHECK(ctx);
    CHECK(derived[0].type[0] == derived[1].type[0] && derived[0].type[1] == derived[1].type[1]);
    CHECK(derived[0].type[0] != derived[2].type[0] && derived[0].type[1] != derived[2].type[1]);
    CHECK(derived[0].type[2] == derived[2].type[2] && derived[2].weight == 3);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *a = g->apply_chance(g->root, 0, g->user);
    const void *b = g->apply_chance(g->root, 2, g->user);
    const void *c = g->apply_chance(g->root, 3, g->user);
    CHECK(g->infoset_key(a, g->user) == g->infoset_key(b, g->user));
    CHECK(g->infoset_key(a, g->user) != g->infoset_key(c, g->user));
    pe_mb_multi_destroy(ctx);
    memcpy(saved, derived, sizeof(saved));
    cards[1].dead_count = 1; cards[1].dead[0] = 0;
    CHECK(!pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL));
    CHECK(!memcmp(saved, derived, sizeof(saved)));
    cards[1].dead_count = 0;
    tmp = cards[1].board_cards[0][0];
    cards[1].board_cards[0][0] = cards[1].board_cards[0][3];
    cards[1].board_cards[0][3] = tmp;
    CHECK(!pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL));
    CHECK(!memcmp(saved, derived, sizeof(saved)));
    return 0;
}

int main(void)
{
    CHECK(!check_scheduled_game());
    CHECK(!check_card_solver());
    CHECK(!check_weighted_cards());
    for (size_t i = 0; i < sizeof(card_cases) / sizeof(card_cases[0]); ++i) {
        const card_case_t *c = &card_cases[i];
        pe_mb_multi_ranks_t ranks, unchanged;
        CHECK(!pe_mb_multi_rank_cards(&c->cards, &ranks));
        for (int b = 0; b < c->cards.boards; ++b) {
            CHECK(ranks.low_qualified[b] == c->qualified[b]);
            for (int p = 0; p < c->cards.players; ++p)
                for (int q = 0; q < c->cards.players; ++q) {
                    CHECK(order(ranks.high[b][p], ranks.high[b][q]) == order(c->high[b][p], c->high[b][q]));
                    if ((c->qualified[b] & (1u << p)) && (c->qualified[b] & (1u << q)))
                        CHECK(order(ranks.low[b][p], ranks.low[b][q]) == order(c->low[b][p], c->low[b][q]));
                }
        }
        pe_mb_cards_t bad = c->cards;
        bad.dead_count = 1; bad.dead[0] = bad.private_cards[0][0];
        unchanged = ranks;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        CHECK(!memcmp(&ranks, &unchanged, sizeof(ranks)));
        bad.dead[0] = 52;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        bad = c->cards; bad.board_cards[1][0] = bad.board_cards[0][0];
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        bad = c->cards; bad.variant = (pe_mb_cards_variant_t)99;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
    }
    /* Connect actual evaluated cards to the native betting and payout tree. */
    pe_mb_multi_ranks_t ranks;
    CHECK(!pe_mb_multi_rank_cards(&card_cases[0].cards, &ranks));
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deal = {{0, 0, 0}, 1};
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_ranked(&rules, &deal, &ranks, 1, 2, 0, NULL, NULL);
    CHECK(ctx);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *s = g->apply_chance(g->root, 0, g->user);
    for (int p = 0; p < 3; ++p) s = g->apply_action(s, 0, g->user);
    CHECK(g->is_terminal(s, g->user));
    CHECK(fabs(g->terminal_value(s, 0, g->user) - 1) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 1, g->user) - 1) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 2, g->user) + 2) < 1e-12);
    pe_mb_multi_destroy(ctx);
    return 0;
}
