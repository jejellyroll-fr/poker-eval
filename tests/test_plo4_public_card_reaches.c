/* Restricted turn-to-river PLO4 control. Each private hand contains exactly
   one of the four candidate river cards. Each pair therefore has two legal
   rivers, chosen uniformly. The river decision faces a 10 BB pot bet into
   10 BB. The original 5 BB contribution is included in net payoffs. */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static const char *hands[2][2][4]={
    {{"Kc","Kh","9c","9h"},{"Kd","Ad","Qd","Jc"}},
    {{"Ah","Qc","Jd","Tc"},{"3c","4h","7s","8h"}}};
static const char *board[]={"Ks","9d","6d","2d"};
static const char *rivers[]={"Kc","Kd","Ah","3c"};
static int root, decisions[4], leaves[4][2];
static double call_value[4][2][2];
static int failures;
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#c); ++failures; } } while (0)
static int card(const char *s)
{
    const char *ranks="23456789TJQKA",*suits="hdcs";
    return StdDeck_MAKE_CARD((int)(strchr(ranks,s[0])-ranks),
                             (int)(strchr(suits,s[1])-suits));
}
static StdDeck_CardMask mask(const char **cards,int n)
{
    StdDeck_CardMask m;
    StdDeck_CardMask_RESET(m);
    for (int i=0;i<n;++i) StdDeck_CardMask_SET(m,card(cards[i]));
    return m;
}
static int terminal(const void *s,void *u)
{
    (void)u;
    for (int r=0;r<4;++r) for (int a=0;a<2;++a)
        if (s==&leaves[r][a]) return 1;
    return 0;
}
static int chance(const void *s,void *u) { (void)u;return s==&root; }
static int actor(const void *s,void *u) { (void)s;(void)u;return 0; }
static uint16_t actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint16_t outcomes(const void *s,void *u) { (void)s;(void)u;return 4; }
static double weight(const void *s,uint16_t o,void *u) { (void)s;(void)o;(void)u;return 1; }
static double denominator(const void *s,void *u) { (void)s;(void)u;return 2; }
static const void *deal(const void *s,int o,void *u)
{ (void)s;(void)u;return o>=0 && o<4?&decisions[o]:NULL; }
static const void *step(const void *s,uint16_t a,void *u)
{
    (void)u;
    for (int r=0;r<4;++r) if (s==&decisions[r] && a<2) return &leaves[r][a];
    return NULL;
}
static uint64_t key(const void *s,void *u)
{ (void)u;for (int r=0;r<4;++r) if (s==&decisions[r]) return (uint64_t)r+1;return 0; }
static int river_index(const void *s)
{
    for (int r=0;r<4;++r) {
        if (s==&decisions[r]) return r;
        for (int a=0;a<2;++a) if (s==&leaves[r][a]) return r;
    }
    return -1;
}
static int available(const void *s,uint8_t p,pe_combo_id_t c,void *u)
{
    int r=river_index(s);(void)u;
    if (p>=2 || c>=2) return -1;
    if (r<0) return 1;
    for (int k=0;k<4;++k) if (!strcmp(hands[p][c][k],rivers[r])) return 0;
    return 1;
}
static int compatible(const void *s,uint8_t p,pe_combo_id_t c,uint8_t q,
                      pe_combo_id_t d,void *u)
{
    if (!available(s,p,c,u) || !available(s,q,d,u)) return 0;
    for (int a=0;a<4;++a) for (int b=0;b<4;++b)
        if (!strcmp(hands[p][c][a],hands[q][d][b])) return 0;
    return 1;
}
static int terminal_values(const void *s,const pe_reach_vec_t *reach,
                           pe_value_vec_t *out,uint8_t players,void *u)
{
    int r=river_index(s),call=r>=0 && s==&leaves[r][1];
    (void)u;if (r<0 || players!=2) return -1;
    for (int p=0;p<2;++p) for (int c=0;c<2;++c) {
        double mass=0,v=0;
        if (available(s,(uint8_t)p,(pe_combo_id_t)c,NULL))
            for (int d=0;d<2;++d) if (compatible(s,(uint8_t)p,(pe_combo_id_t)c,
                                                 (uint8_t)(1-p),(pe_combo_id_t)d,NULL)) {
                double w=reach[1-p].v[d],x=call?call_value[r][p?d:c][p?c:d]:-5;
                mass+=w;v+=w*(p?-x:x);
            }
        out[p].v[c]=mass>0?v/mass:0;
    }
    return 0;
}
int main(void)
{
    pe_vector_game_t game={0};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    pe_solver_t *solver;
    for (int r=0;r<4;++r) {
        const char *cards[]={board[0],board[1],board[2],board[3],rivers[r]};
        StdDeck_CardMask bm=mask(cards,5);
        for (int i=0;i<2;++i) for (int j=0;j<2;++j) {
            HandVal x,y;
            if (!available(&decisions[r],0,i,NULL) ||
                !available(&decisions[r],1,j,NULL)) continue;
            int x_status=StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&x);
            int y_status=StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&y);
            CHECK(x_status==0 && y_status==0);
            if (x_status || y_status) return 1;
            call_value[r][i][j]=x>y?15:x<y?-15:0;
        }
    }
    game.root=&root;game.player_count=2;game.combo_count=2;
    game.is_terminal=terminal;game.is_chance=chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=outcomes;game.chance_outcome_weight=weight;
    game.apply_chance=deal;game.terminal_values=terminal_values;
    game.combo_compatible=compatible;game.combo_available=available;
    game.chance_weight_denominator=denominator;
    {
        pe_best_response_vector_config_t br=pe_best_response_vector_config_default();
        pe_exploitability_vector_result_t metrics={0};
        double policy=0,best=0;
        for (int r=0;r<4;++r) for (int i=0;i<2;++i) {
            double fold=0,call=0;
            if (!available(&decisions[r],0,i,NULL)) continue;
            for (int j=0;j<2;++j) if (compatible(&decisions[r],0,i,1,j,NULL)) {
                fold-=5;
                call+=call_value[r][i][j];
            }
            policy+=(fold+call)/8;
            best+=fmax(fold,call)/4;
        }
        CHECK(pe_exploitability_vector(&game,&br,&metrics)==PE_SOLVER_OK);
        CHECK(metrics.converged);
        CHECK(fabs(metrics.policy_value[0]-policy)<1e-10);
        CHECK(fabs(metrics.policy_value[1]+policy)<1e-10);
        CHECK(fabs(metrics.br_value[0]-best)<1e-10);
        CHECK(fabs(metrics.br_value[1]+policy)<1e-10);
    }
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=4;cfg.problem.expected_actions=2;
    cfg.problem.expected_combos=2;cfg.max_iterations=1;
    deps.vector_game=&game;
    solver=pe_solver_create(&cfg,&deps);
    CHECK(solver!=NULL);if (!solver) return 1;
    CHECK(pe_solver_run(solver)==PE_SOLVER_OK);
    {
        const pe_storage_ops_t *store=pe_solver_get_storage(solver);
        void *storage=pe_solver_get_storage_instance(solver);
        for (int r=0;r<4;++r) {
            pe_infoset_id_t id=store->find(storage,(uint64_t)r+1);
            const double *reg;
            CHECK(id!=PE_INFOSET_ID_INVALID);
            if (id==PE_INFOSET_ID_INVALID) continue;
            reg=store->values_const(storage,id,PE_VALUES_REGRET,NULL);
            CHECK(reg!=NULL);if (!reg) continue;
            for (int i=0;i<2;++i) {
                double expected=0;
                if (available(&decisions[r],0,i,NULL))
                    for (int j=0;j<2;++j)
                        if (compatible(&decisions[r],0,i,1,j,NULL))
                            expected+=(-5-call_value[r][i][j])/4;
                CHECK(fabs(reg[i]-expected)<1e-10);
                CHECK(fabs(reg[2+i]+expected)<1e-10);
            }
        }
    }
    pe_solver_destroy(solver);
    return failures?1:0;
}
