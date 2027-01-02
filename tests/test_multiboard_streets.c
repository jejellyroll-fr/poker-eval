#include <poker_eval/solver/pe_multiboard_cards.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_storage.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct {
    pe_mb_cards_t cards;
    uint64_t high[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint64_t low[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint32_t qualified[PE_MB_SETTLE_BOARDS];
} card_case_t;
#include "multiboard_cards_fixture.h"

/* Independent layered settlement with a fixed strength order 0 > 1 > 2. */
static int settle(size_t deal, const int64_t *c, uint32_t folded, double *awards, void *u)
{
    int64_t previous = 0;
    (void)deal; (void)u;
    for (int p = 0; p < 3; ++p) awards[p] = 0;
    for (;;) {
        int64_t level = INT64_MAX;
        int count = 0, winner = -1;
        for (int p = 0; p < 3; ++p) if (c[p] > previous && c[p] < level) level = c[p];
        if (level == INT64_MAX) return 0;
        for (int p = 0; p < 3; ++p) if (c[p] >= level) {
            ++count;
            if (!(folded & (1u << p)) && winner < 0) winner = p;
        }
        if (winner < 0) return -1;
        awards[winner] += (double)((level - previous) * count);
        previous = level;
    }
}

static double policy(int p, uint8_t t, uint64_t h, int street,
                     const uint8_t visible[4], void *user)
{
    int *bad = user;
    (void)p; (void)t; (void)h;
    if (street < 0 || street > 2 ||
        (street == 0 && (visible[0] != 255 || visible[1] != 255)) ||
        (street < 2 && (visible[2] != 255 || visible[3] != 255))) *bad = 1;
    return street ? (visible[0] == 1 ? 0.25 : 0.75) : 0.5;
}

typedef struct { int boards, bad, calls[3]; } board_policy_check_t;
static double boards_policy(int p, uint8_t t, uint64_t h, int street,
                            const uint8_t visible[8], void *user)
{
    board_policy_check_t *check = user;
    (void)p; (void)t; (void)h;
    if (street < 0 || street > 2) { check->bad = 1; return 0.5; }
    ++check->calls[street];
    for (int b = 0; b < 4; ++b) {
        if ((b >= check->boards || street < 1) != (visible[b] == 255) ||
            (b >= check->boards || street < 2) != (visible[b+4] == 255)) check->bad = 1;
    }
    return 0.5;
}

static const void *checks(const pe_external_game_t *g, const void *s, int n)
{
    while (n--) s = g->apply_action(s, 0, g->user);
    return s;
}

/* With one deterministic deal all information sets have perfect information.
   Independently maximize the updating player's actions and average opponents. */
static double brute(const pe_external_game_t *g, const void *s, int player)
{
    if (g->is_terminal(s, g->user)) return g->terminal_value(s, player, g->user);
    int actor = g->acting_player(s, g->user);
    int count = g->action_count(s, g->user);
    double result = actor == player ? -INFINITY : 0;
    for (int a = 0; a < count; ++a) {
        double v = brute(g, g->apply_action(s, (uint16_t)a, g->user), player);
        if (actor == player) { if (v > result) result = v; }
        else result += v / count;
    }
    return result;
}

/* Independent belief-tree recursion over the three supplied deals. At a
   responding player's node, group histories by the visible information key
   before maximizing. Opponent probabilities update the deal weights. */
static double belief_br(const pe_external_game_t *g, const void **states,
                        const double *weights, int n, int player)
{
    if (g->is_terminal(states[0],g->user)) {
        double v=0;
        for (int i=0;i<n;++i) v+=weights[i]*g->terminal_value(states[i],player,g->user);
        return v;
    }
    int actor=g->acting_player(states[0],g->user);
    int count=g->action_count(states[0],g->user);
    double total=0;
    if (actor == player) {
        int used[3]={0};
        for (int i=0;i<n;++i) if (!used[i]) {
            uint64_t key=g->infoset_key(states[i],g->user);
            const void *group[3]; double mass[3]; int size=0;
            for (int j=i;j<n;++j) if (!used[j] && g->infoset_key(states[j],g->user)==key) {
                used[j]=1; group[size]=states[j]; mass[size++]=weights[j];
            }
            double best=-INFINITY;
            for (int a=0;a<count;++a) {
                const void *child[3];
                for (int j=0;j<size;++j) child[j]=g->apply_action(group[j],(uint16_t)a,g->user);
                double v=belief_br(g,child,mass,size,player);
                if (v>best) best=v;
            }
            total+=best;
        }
    } else for (int a=0;a<count;++a) {
        const void *child[3]; double mass[3];
        for (int i=0;i<n;++i) {
            uint64_t key=g->infoset_key(states[i],g->user);
            child[i]=g->apply_action(states[i],(uint16_t)a,g->user);
            mass[i]=weights[i]*g->action_probability(states[i],key,(uint16_t)a,g->user);
        }
        total+=belief_br(g,child,mass,n,player);
    }
    return total;
}

int main(void)
{
    {
        pe_mb_multi_rules_t heads_up = {2,0,10,{60,60},0,PE_MB_MULTI_NL};
        pe_mb_multi_deal_t deals2[2] = {{{0,0},1},{{0,0},1}};
        pe_mb_multi_boards_runout_t runouts2[2] = {
            {{1,2,3,4},{5,6,7,8}}, {{1,2,3,4},{5,6,7,9}}};
        pe_mb_multi_ranks_t ranks[2] = {0};
        for (int d=0; d<2; ++d) for (int b=0; b<4; ++b) {
            ranks[d].high[b][0] = b != 2 ? 2 : 1;
            ranks[d].high[b][1] = b != 2 ? 1 : 2;
        }
        for (int boards=2; boards<=4; ++boards) {
            board_policy_check_t check={boards,0,{0,0,0}};
            pe_mb_multi_context_t *multi=pe_mb_multi_create_streets_ranked_boards_restricted(
                &heads_up,deals2,runouts2,ranks,2,boards,0,NULL,0,boards_policy,&check,0);
            CHECK(multi && !check.bad && check.calls[0] && check.calls[1] && check.calls[2]);
            const pe_external_game_t *g=pe_mb_multi_game(multi);
            const void *a=g->apply_chance(g->root,0,g->user);
            const void *b=g->apply_chance(g->root,1,g->user);
            CHECK(g->infoset_key(a,g->user)==g->infoset_key(b,g->user));
            a=checks(g,a,2); b=checks(g,b,2);
            CHECK(g->infoset_key(a,g->user)==g->infoset_key(b,g->user));
            a=checks(g,a,2); b=checks(g,b,2);
            CHECK((g->infoset_key(a,g->user)==g->infoset_key(b,g->user)) == (boards<4));
            a=checks(g,a,2);
            CHECK(g->is_terminal(a,g->user));
            double expected=boards==2 ? 10 : boards==3 ? 4 : 5;
            CHECK(fabs(g->terminal_value(a,0,g->user)-expected)<1e-10);
            CHECK(fabs(g->terminal_value(a,1,g->user)+expected)<1e-10);
            pe_mb_multi_destroy(multi);
        }
        pe_mb_board_weights_t weights={ {1,0,0,0} };
        pe_mb_multi_context_t *multi=pe_mb_multi_create_streets_ranked_boards_restricted(
            &heads_up,deals2,runouts2,ranks,2,4,0,&weights,1,NULL,NULL,0);
        CHECK(multi);
        const pe_external_game_t *g=pe_mb_multi_game(multi);
        const void *s=checks(g,g->apply_chance(g->root,0,g->user),6);
        CHECK(g->is_terminal(s,g->user) && g->terminal_value(s,0,g->user)==10);
        pe_mb_multi_destroy(multi);
        {
            pe_mb_multi_runout_t legacy[2]={{{1,2},{5,6}},{{1,2},{5,6}}};
            pe_mb_multi_context_t *old=pe_mb_multi_create_streets_ranked_restricted(
                &heads_up,deals2,legacy,ranks,2,0,NULL,NULL,0);
            multi=pe_mb_multi_create_streets_ranked_boards_restricted(
                &heads_up,deals2,runouts2,ranks,2,2,0,NULL,0,NULL,NULL,0);
            CHECK(old && multi);
            pe_external_br_config_t config=pe_external_br_config_default();
            for (int p=0;p<2;++p) {
                pe_external_br_result_t x,y;
                CHECK(pe_external_best_response_exact(pe_mb_multi_game(old),(uint8_t)p,&config,&x)==PE_BR_OK);
                CHECK(pe_external_best_response_exact(pe_mb_multi_game(multi),(uint8_t)p,&config,&y)==PE_BR_OK);
                CHECK(fabs(x.br_value-y.br_value)<1e-10);
            }
            pe_mb_multi_destroy(old); pe_mb_multi_destroy(multi);
        }
        CHECK(!pe_mb_multi_create_streets_ranked_boards_restricted(
            &heads_up,deals2,runouts2,ranks,2,5,0,NULL,0,NULL,NULL,0));
        runouts2[1].river[3]=runouts2[1].turn[0];
        CHECK(!pe_mb_multi_create_streets_ranked_boards_restricted(
            &heads_up,deals2,runouts2,ranks,2,4,0,NULL,0,NULL,NULL,0));
    }
    {
        pe_mb_multi_rules_t heads_up={2,0,10,{60,60},0,PE_MB_MULTI_NL};
        pe_mb_cards_t cards=card_cases[0].cards;
        cards.players=2;
        uint64_t used=0;
        for (int p=0;p<2;++p) for (int h=0;h<2;++h)
            used |= UINT64_C(1)<<cards.private_cards[p][h];
        for (int b=0;b<2;++b) for (int k=0;k<5;++k)
            used |= UINT64_C(1)<<cards.board_cards[b][k];
        int next=0;
        for (int b=2;b<4;++b) for (int k=0;k<5;++k) {
            while (used & (UINT64_C(1)<<next)) ++next;
            cards.board_cards[b][k]=(uint8_t)next;
            used |= UINT64_C(1)<<next;
        }
        uint32_t weight=1;
        for (int boards=3;boards<=4;++boards) {
            cards.boards=boards;
            board_policy_check_t check={boards,0,{0,0,0}};
            pe_mb_multi_ranks_t ranks;
            CHECK(!pe_mb_multi_rank_cards(&cards,&ranks));
            pe_mb_multi_context_t *multi=pe_mb_multi_create_street_cards_boards_restricted(
                &heads_up,&cards,&weight,1,NULL,0,NULL,boards_policy,&check,0);
            CHECK(multi && !check.bad && check.calls[2]);
            const pe_external_game_t *g=pe_mb_multi_game(multi);
            const void *s=checks(g,g->apply_chance(g->root,0,g->user),6);
            int64_t expected=-10;
            for (int b=0;b<boards;++b) {
                int share=20/boards + (b<20%boards);
                expected += ranks.high[b][0] > ranks.high[b][1] ? share :
                            ranks.high[b][0] == ranks.high[b][1] ? share/2 : 0;
            }
            CHECK(g->is_terminal(s,g->user) && g->terminal_value(s,0,g->user)==(double)expected);
            pe_mb_multi_destroy(multi);
        }
        cards.board_cards[3][4]=cards.private_cards[0][0];
        CHECK(!pe_mb_multi_create_street_cards_boards_restricted(
            &heads_up,&cards,&weight,1,NULL,0,NULL,NULL,NULL,0));
    }
    pe_mb_multi_rules_t rules = {3, 0, 10, {60,60,35}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deals[3] = {{{0,0,0},1}, {{0,0,1},1}, {{0,0,0},1}};
    pe_mb_multi_runout_t runouts[3] = {{{1,2},{3,4}}, {{1,2},{5,6}}, {{7,8},{9,10}}};
    int bad = 0;
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_streets(&rules, deals, runouts, 3,
                                                            settle, NULL, policy, &bad);
    CHECK(ctx && !bad);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *s[3];
    for (int i = 0; i < 3; ++i) s[i] = g->apply_chance(g->root, i, g->user);
    CHECK(g->infoset_key(s[0],g->user) == g->infoset_key(s[1],g->user));
    CHECK(g->infoset_key(s[0],g->user) == g->infoset_key(s[2],g->user));
    for (int i = 0; i < 3; ++i) {
        s[i] = checks(g, s[i], 3);
        CHECK(g->street_of(s[i],g->user) == 2);
    }
    CHECK(g->infoset_key(s[0],g->user) == g->infoset_key(s[1],g->user));
    CHECK(g->infoset_key(s[0],g->user) != g->infoset_key(s[2],g->user));
    CHECK(fabs(g->action_probability(s[0],g->infoset_key(s[0],g->user),1,g->user)-0.25)<1e-10);
    CHECK(fabs(g->action_probability(s[2],g->infoset_key(s[2],g->user),1,g->user)-0.75)<1e-10);
    for (int i = 0; i < 3; ++i) {
        s[i] = checks(g, s[i], 3);
        CHECK(g->street_of(s[i],g->user) == 3);
    }
    CHECK(g->infoset_key(s[0],g->user) != g->infoset_key(s[1],g->user));
    const void *end = checks(g, s[0], 3);
    CHECK(g->is_terminal(end,g->user));
    CHECK(fabs(g->terminal_value(end,0,g->user)-20) < 1e-10);
    CHECK(fabs(g->terminal_value(end,1,g->user)+10) < 1e-10);
    {
        const void *short_call=checks(g,g->apply_chance(g->root,0,g->user),3);
        short_call=g->apply_action(short_call,1,g->user); /* Seat 1 jams. */
        short_call=g->apply_action(short_call,1,g->user); /* Seat 2 calls short. */
        short_call=g->apply_action(short_call,0,g->user); /* Seat 0 folds. */
        CHECK(g->is_terminal(short_call,g->user));
        CHECK(fabs(g->terminal_value(short_call,0,g->user)+10)<1e-10);
        CHECK(fabs(g->terminal_value(short_call,1,g->user)-45)<1e-10);
        CHECK(fabs(g->terminal_value(short_call,2,g->user)+35)<1e-10);
    }
    {
        const void *roots[3]; double weights[3]={1.0/3,1.0/3,1.0/3};
        pe_external_br_config_t config=pe_external_br_config_default();
        config.max_br_nodes=1000000;
        for (int i=0;i<3;++i) roots[i]=g->apply_chance(g->root,i,g->user);
        for (int p=0;p<3;++p) {
            pe_external_br_result_t result;
            CHECK(pe_external_best_response_exact(g,(uint8_t)p,&config,&result)==PE_BR_OK);
            CHECK(fabs(result.br_value-belief_br(g,roots,weights,3,p))<1e-8);
        }
        pe_storage_t *storage=pe_storage_create(256);
        pe_external_sampling_ctx_t traversal;
        pe_update_batch_t batch={0};
        CHECK(storage);
        CHECK(pe_external_sampling_ctx_init(&traversal,g,pe_storage_ram_ops(),storage,0,123)==0);
        CHECK(pe_external_sampling_run(&traversal,&batch)==0 && batch.count>0);
        CHECK(traversal.visits_by_street[1]>0);
        pe_update_batch_destroy(&batch);
        pe_external_sampling_ctx_destroy(&traversal);
        pe_storage_destroy(storage);
    }
    pe_mb_multi_destroy(ctx);

    ctx = pe_mb_multi_create_streets(&rules, deals, runouts, 1, settle, NULL, NULL, NULL);
    CHECK(ctx); g = pe_mb_multi_game(ctx);
    const void *root = g->apply_chance(g->root,0,g->user);
    pe_external_br_config_t config = pe_external_br_config_default();
    config.max_br_nodes = 1000000;
    for (int p = 0; p < 3; ++p) {
        pe_external_br_result_t result;
        CHECK(pe_external_best_response_exact(g,(uint8_t)p,&config,&result) == PE_BR_OK);
        CHECK(fabs(result.br_value - brute(g,root,p)) < 1e-8);
    }
    pe_mb_multi_destroy(ctx);
    {
        pe_mb_multi_rules_t weighted_rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
        pe_mb_multi_runout_t runout = {{1, 2}, {3, 4}};
        pe_mb_multi_ranks_t ranks = {0};
        pe_mb_board_weights_t weight = {{0, 1, 0, 0}};
        ranks.high[0][0] = 5; ranks.high[1][2] = 5;
        ctx = pe_mb_multi_create_streets_ranked_weighted_restricted(
            &weighted_rules, deals, &runout, &ranks, 1, 0, &weight, 1, NULL, NULL, 0);
        CHECK(ctx);
        const pe_external_game_t *game = pe_mb_multi_game(ctx);
        const void *state = game->apply_chance(game->root, 0, game->user);
        state = checks(game, state, 9);
        CHECK(game->is_terminal(state, game->user));
        CHECK(fabs(game->terminal_value(state, 0, game->user) + 2) < 1e-12);
        CHECK(fabs(game->terminal_value(state, 1, game->user) + 2) < 1e-12);
        CHECK(fabs(game->terminal_value(state, 2, game->user) - 4) < 1e-12);
        pe_mb_multi_destroy(ctx);
        weight.board[1] = 0;
        CHECK(!pe_mb_multi_create_streets_ranked_weighted_restricted(
            &weighted_rules, deals, &runout, &ranks, 1, 0, &weight, 1, NULL, NULL, 0));
    }
    runouts[0].river[0] = runouts[0].turn[0];
    CHECK(!pe_mb_multi_create_streets(&rules,deals,runouts,1,settle,NULL,NULL,NULL));
    CHECK(!pe_mb_multi_create_streets(&rules,deals,NULL,1,settle,NULL,NULL,NULL));
    {
        pe_mb_cards_t cards = {PE_MB_CARDS_NLHE,3,2,0,
            {{51,25},{50,24},{47,21}}, {{26,14,2,45,33},{37,11,41,32,20}}, {0}};
        uint32_t weight = 1;
        pe_mb_multi_context_t *street = pe_mb_multi_create_street_cards(&rules,&cards,&weight,1,NULL,NULL,NULL);
        pe_mb_multi_context_t *flop = pe_mb_multi_create_cards(&rules,&cards,&weight,1,NULL,NULL,NULL);
        CHECK(street && flop);
        const pe_external_game_t *a = pe_mb_multi_game(street), *b = pe_mb_multi_game(flop);
        const void *sa = checks(a,a->apply_chance(a->root,0,a->user),9);
        const void *sb = checks(b,b->apply_chance(b->root,0,b->user),3);
        CHECK(a->is_terminal(sa,a->user) && b->is_terminal(sb,b->user));
        for (int p=0;p<3;++p)
            CHECK(fabs(a->terminal_value(sa,p,a->user)-b->terminal_value(sb,p,b->user))<1e-10);
        pe_mb_multi_destroy(street); pe_mb_multi_destroy(flop);
        cards.board_cards[1][4] = cards.private_cards[0][0];
        CHECK(!pe_mb_multi_create_street_cards(&rules,&cards,&weight,1,NULL,NULL,NULL));
    }
    {
        pe_mb_multi_rules_t six={6,0,10,{1000,1000,1000,1000,1000,1000},0,PE_MB_MULTI_PL};
        uint32_t weight=1;
        pe_mb_multi_context_t *street=pe_mb_multi_create_street_cards(&six,&card_cases[3].cards,
                                                                     &weight,1,NULL,NULL,NULL);
        CHECK(street);
        const pe_external_game_t *a=pe_mb_multi_game(street);
        const void *state=checks(a,a->apply_chance(a->root,0,a->user),18);
        CHECK(a->is_terminal(state,a->user));
        double sum=0;
        for (int p=0;p<6;++p) sum+=a->terminal_value(state,p,a->user);
        CHECK(fabs(sum)<1e-10);
        pe_mb_multi_destroy(street);
    }
    {
        /* Independent Python showdown values are checked in
           research/multiboard/test_street_hilo_payoff.py. */
        pe_mb_multi_rules_t hilo={3,0,10,{60,35,60},0,PE_MB_MULTI_NL};
        uint32_t weight=1;
        pe_mb_multi_context_t *street=pe_mb_multi_create_street_cards(
            &hilo,&card_cases[4].cards,&weight,1,NULL,NULL,NULL);
        CHECK(street);
        const pe_external_game_t *a=pe_mb_multi_game(street);
        const void *root=a->apply_chance(a->root,0,a->user);
        const void *state=checks(a,root,9);
        const double check_values[3]={8,-2,-6};
        CHECK(a->is_terminal(state,a->user));
        for (int p=0;p<3;++p)
            CHECK(fabs(a->terminal_value(state,p,a->user)-check_values[p])<1e-10);
        state=a->apply_action(root,0,a->user); /* Seat 1 checks. */
        state=a->apply_action(state,1,a->user); /* Seat 2 jams. */
        state=a->apply_action(state,1,a->user); /* Seat 0 calls. */
        state=a->apply_action(state,1,a->user); /* Seat 1 calls short. */
        const double side_values[3]={41,-8,-33};
        CHECK(a->is_terminal(state,a->user));
        for (int p=0;p<3;++p)
            CHECK(fabs(a->terminal_value(state,p,a->user)-side_values[p])<1e-10);
        state=a->apply_action(root,1,a->user); /* Seat 1 jams. */
        state=a->apply_action(state,1,a->user); /* Seat 2 calls. */
        state=a->apply_action(state,0,a->user); /* Seat 0 folds. */
        const double folded_values[3]={-10,25,-15};
        CHECK(a->is_terminal(state,a->user));
        for (int p=0;p<3;++p)
            CHECK(fabs(a->terminal_value(state,p,a->user)-folded_values[p])<1e-10);
        pe_mb_multi_destroy(street);
    }
    {
        pe_mb_multi_rules_t hu={2,0,10,{20,20},0,PE_MB_MULTI_NL};
        pe_mb_cards_t cards[2]={card_cases[0].cards,card_cases[0].cards};
        uint32_t weights[2]={1,2};
        cards[0].players=cards[1].players=2;
        cards[1].board_cards[0][4]=0; /* Different hidden river, same turn. */
        pe_mb_multi_context_t *street=pe_mb_multi_create_street_cards(&hu,cards,weights,2,NULL,NULL,NULL);
        CHECK(street);
        const pe_external_game_t *a=pe_mb_multi_game(street);
        const void *roots[3]={a->apply_chance(a->root,0,a->user),
                              a->apply_chance(a->root,1,a->user),NULL};
        double mass[3]={1.0/3,2.0/3,0};
        CHECK(a->infoset_key(roots[0],a->user)==a->infoset_key(roots[1],a->user));
        const void *turn0=checks(a,roots[0],2), *turn1=checks(a,roots[1],2);
        CHECK(a->infoset_key(turn0,a->user)==a->infoset_key(turn1,a->user));
        const void *river0=checks(a,turn0,2), *river1=checks(a,turn1,2);
        CHECK(a->infoset_key(river0,a->user)!=a->infoset_key(river1,a->user));
        pe_external_br_config_t config=pe_external_br_config_default();
        config.max_br_nodes=1000000;
        for (int p=0;p<2;++p) {
            pe_external_br_result_t result;
            CHECK(pe_external_best_response_exact(a,(uint8_t)p,&config,&result)==PE_BR_OK);
            CHECK(fabs(result.br_value-belief_br(a,roots,mass,2,p))<1e-8);
        }
        pe_mb_multi_destroy(street);
        CHECK(!pe_mb_multi_create_cards(&hu,cards,weights,2,NULL,NULL,NULL));
    }
    {
        pe_mb_multi_rules_t restricted={3,0,10,{80,60,35},0,PE_MB_MULTI_NL};
        pe_mb_multi_runout_t valid={ {1,2}, {3,4} };
        CHECK(!pe_mb_multi_create_streets_restricted(&restricted,deals,&valid,1,
              settle,NULL,NULL,NULL,2u));
        pe_mb_multi_context_t *limited=pe_mb_multi_create_streets_restricted(
            &restricted,deals,&valid,1,settle,NULL,NULL,NULL,PE_MB_RESTRICT_FOLD_OR_ALLIN);
        CHECK(limited);
        const pe_external_game_t *a=pe_mb_multi_game(limited);
        const void *s=a->apply_chance(a->root,0,a->user);
        CHECK(a->acting_player(s,a->user)==1 && a->action_count(s,a->user)==2);
        s=a->apply_action(s,1,a->user); /* Seat 1 jams. */
        CHECK(a->acting_player(s,a->user)==2 && a->action_count(s,a->user)==2);
        s=a->apply_action(s,1,a->user); /* Seat 2 calls all-in. */
        CHECK(a->acting_player(s,a->user)==0 && a->action_count(s,a->user)==1);
        CHECK(a->action_probability(s,a->infoset_key(s,a->user),0,a->user)==1);
        CHECK(!a->apply_action(s,1,a->user));
        s=a->apply_action(s,0,a->user); /* Seat 0 must fold. */
        CHECK(a->is_terminal(s,a->user));
        CHECK(fabs(a->terminal_value(s,0,a->user)+10)<1e-10);
        CHECK(fabs(a->terminal_value(s,1,a->user)-45)<1e-10);
        CHECK(fabs(a->terminal_value(s,2,a->user)+35)<1e-10);
        pe_mb_multi_destroy(limited);
        limited=pe_mb_multi_create_streets_restricted(&restricted,deals,&valid,1,
            settle,NULL,NULL,NULL,0u);
        CHECK(limited);
        a=pe_mb_multi_game(limited);
        s=a->apply_chance(a->root,0,a->user);
        s=a->apply_action(s,1,a->user);
        s=a->apply_action(s,1,a->user);
        CHECK(a->action_count(s,a->user)==2);
        pe_mb_multi_destroy(limited);
        uint32_t weight=1;
        CHECK(!pe_mb_multi_create_street_cards_restricted(&restricted,&card_cases[4].cards,
              &weight,1,NULL,NULL,NULL,2u));
        limited=pe_mb_multi_create_street_cards_restricted(&restricted,&card_cases[4].cards,
            &weight,1,NULL,NULL,NULL,PE_MB_RESTRICT_FOLD_OR_ALLIN);
        CHECK(limited);
        a=pe_mb_multi_game(limited);
        s=a->apply_chance(a->root,0,a->user);
        s=a->apply_action(s,1,a->user);
        s=a->apply_action(s,1,a->user);
        CHECK(a->action_count(s,a->user)==1 && !a->apply_action(s,1,a->user));
        pe_mb_multi_destroy(limited);
    }
    puts("Multi-board multi-street information sets and exact BR passed");
    return 0;
}
