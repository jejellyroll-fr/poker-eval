/* Offline bounded HU NLHE river lock experiment (#788). */
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/core/eval_context.h>
#include <poker_eval/core/modern_cardmask.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { int stage, hero, villain; } state_t;
static state_t states[4][6];
static double payoff[2][2];
static mask_t card(int r, int s) { return mask_set(MASK_EMPTY, MODERN_MAKE_CARD(r, s)); }
static int stage(uint64_t k) { return ((const state_t *)(uintptr_t)k)->stage; }
static int terminal(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return stage(k) >= 3; }
static int chance(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return stage(k) == 0; }
static int outcomes(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)k; (void)u; return 4; }
static uint64_t deal(cfr_game_t *g, uint64_t k, int a, void *u)
{ (void)g; (void)k; (void)u; return (uint64_t)(uintptr_t)&states[a][1]; }
static int actor(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return stage(k) == 1 ? 0 : 1; }
static int actions(cfr_game_t *g, uint64_t k, int *out, int max, void *u)
{ (void)g; (void)k; (void)u; if (max < 2) return 0; out[0] = 0; out[1] = 1; return 2; }
static uint64_t step(cfr_game_t *g, uint64_t k, int a, void *u)
{
    const state_t *s = (const state_t *)(uintptr_t)k;
    int d = s->hero * 2 + s->villain;
    (void)g; (void)u;
    return (uint64_t)(uintptr_t)&states[d][s->stage == 1 ? (a ? 2 : 3) : (a ? 5 : 4)];
}
static uint64_t infoset(const void *p)
{
    const state_t *s = p;
    return s->stage == 1 ? 100u + (uint64_t)s->hero : 200u + (uint64_t)s->villain;
}
static double utility(cfr_game_t *g, uint64_t k, int p, void *u)
{
    const state_t *s = (const state_t *)(uintptr_t)k;
    double v = s->stage == 4 ? 5.0 : payoff[s->hero][s->villain] * (s->stage == 3 ? 5.0 : 10.0);
    (void)g; (void)u;
    return p == 0 ? v : -v;
}
static double value(const double p[4], int h, int v)
{
    double b = p[h], c = p[2 + v], q = payoff[h][v];
    return (1-b)*q*5 + b*((1-c)*5 + c*q*10);
}
static double expected(const double p[4])
{
    double x = 0;
    for (int h=0; h<2; ++h) for (int v=0; v<2; ++v) x += value(p,h,v)*0.25;
    return x;
}
/* Enumerate pure policies, retaining fixed actions for constrained responses. */
static double gap(const double p[4], const double locks[4], int constrained)
{
    double best[2] = {-1e30,-1e30};
    for (int side=0; side<2; ++side) for (int bits=0; bits<4; ++bits) {
        double q[4]; memcpy(q,p,sizeof(q));
        for (int i=0; i<2; ++i) {
            int n=side*2+i;
            q[n] = constrained && locks[n]>=0 ? locks[n] : (double)((bits>>i)&1);
        }
        double x = expected(q)*(side ? -1 : 1);
        if (x > best[side]) best[side] = x;
    }
    return best[0]+best[1];
}
static int solve(cfr_game_t *game, const double locks[4], double out[4])
{
    cfr_storage_t *s = cfr_storage_create();
    cfr_config_t cfg = {0};
    double expl = 0;
    if (!s) return -1;
    for (int i=0; i<4; ++i) if (locks[i] >= 0) {
        double p[2] = {1-locks[i],locks[i]};
        uint64_t k = i<2 ? 100u+(unsigned)i : 200u+(unsigned)(i-2);
        if (cfr_storage_set_locked_strategy(s,k,p,2)) { cfr_storage_destroy(s); return -1; }
    }
    cfg.max_iterations = 2000;
    if (cfr_solve(game,s,&cfg,&expl) < 0) { cfr_storage_destroy(s); return -1; }
    for (int i=0; i<4; ++i) {
        double p[2] = {0};
        uint64_t k = i<2 ? 100u+(unsigned)i : 200u+(unsigned)(i-2);
        if (locks[i]>=0) out[i]=locks[i];
        else { cfr_storage_get_avg_strategy(s,k,2,p); out[i]=p[1]; }
        if (!isfinite(out[i]) || out[i]<0 || out[i]>1) { cfr_storage_destroy(s); return -1; }
    }
    cfr_storage_destroy(s);
    return 0;
}
static void print_result(const double p[4], const double locks[4])
{
    printf("{\"mix\":[%.12g,%.12g,%.12g,%.12g],\"root_ev\":%.12g,"
           "\"unrestricted_nashconv\":%.12g,\"constrained_nashconv\":%.12g,\"hero_action_ev\":[",
           p[0],p[1],p[2],p[3],expected(p),gap(p,locks,0),gap(p,locks,1));
    for (int h=0; h<2; ++h) {
        double check=0, bet=0;
        for (int v=0; v<2; ++v) {
            check += payoff[h][v]*2.5;
            bet += ((1-p[2+v])*5+p[2+v]*payoff[h][v]*10)*0.5;
        }
        printf("%s[%.12g,%.12g]",h?",":"",check,bet);
    }
    printf("],\"villain_action_ev\":[");
    for (int v=0; v<2; ++v) {
        double mass=p[0]+p[1], call=0;
        if (v) printf(",");
        if (mass <= 1e-12) { printf("null"); continue; }
        for (int h=0; h<2; ++h) call -= p[h]*payoff[h][v]*10;
        printf("[-5,%.12g]",call/mass);
    }
    printf("]}");
}
int main(int argc, char **argv)
{
    double locks[4]={-1,-1,-1,-1}, none[4]={-1,-1,-1,-1}, base[4], result[4];
    EvalConfig cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&cfg);
    mask_t board = card(MODERN_RANK_2,MODERN_SUIT_CLUBS)|card(MODERN_RANK_7,MODERN_SUIT_DIAMONDS)|
        card(MODERN_RANK_T,MODERN_SUIT_HEARTS)|card(MODERN_RANK_J,MODERN_SUIT_SPADES)|card(MODERN_RANK_Q,MODERN_SUIT_CLUBS);
    mask_t hero[2]={card(MODERN_RANK_A,MODERN_SUIT_SPADES)|card(MODERN_RANK_K,MODERN_SUIT_SPADES),
                    card(MODERN_RANK_2,MODERN_SUIT_HEARTS)|card(MODERN_RANK_2,MODERN_SUIT_SPADES)};
    mask_t villain[2]={card(MODERN_RANK_K,MODERN_SUIT_CLUBS)|card(MODERN_RANK_9,MODERN_SUIT_DIAMONDS),
                       card(MODERN_RANK_A,MODERN_SUIT_HEARTS)|card(MODERN_RANK_A,MODERN_SUIT_DIAMONDS)};
    cfr_game_t game = {0};
    if (!ctx || (argc != 1 && argc != 5)) return 2;
    for (int i=0; i<4 && argc==5; ++i) {
        char *end=NULL; locks[i]=strtod(argv[i+1],&end);
        if (!end || end == argv[i+1] || *end || !isfinite(locks[i]) ||
            locks[i] < -1 || (locks[i] > -1 && locks[i] < 0) || locks[i] > 1) return 2;
    }
    for (int h=0; h<2; ++h) for (int v=0; v<2; ++v) {
        int d=h*2+v;
        eval_t a=pe_eval_7c(ctx,board|hero[h]), b=pe_eval_7c(ctx,board|villain[v]);
        if (!a || !b) return 3;
        payoff[h][v] = a>b ? 1 : a<b ? -1 : 0;
        for (int t=1; t<6; ++t) states[d][t]=(state_t){t,h,v};
    }
    game.initial_state=&states[0][0]; game.num_players=2;
    game.is_terminal=terminal; game.is_chance=chance; game.get_chance_outcomes=outcomes;
    game.apply_chance=deal; game.current_player=actor; game.get_actions=actions;
    game.apply_action=step; game.get_infoset_key=infoset; game.get_utility=utility;
    if (solve(&game,none,base) || solve(&game,locks,result)) return 4;
    printf("{\"schema\":\"pe-studio-lock-result/v1\",\"baseline\":");
    print_result(base,none); printf(",\"constrained\":"); print_result(result,locks); puts("}");
    eval_context_destroy(ctx);
    return 0;
}
