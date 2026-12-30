#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_best_response.h>
#include <math.h>
#include <stdio.h>

/* Four single-card private hands, one public card, two betting decisions.
   The independent reference below enumerates disjoint private/public triples. */
typedef struct { int kind, card, action; } state;
static const state root={0,-1,-1}, chance={1,-1,-1};
static const state decisions[5]={{2,0,-1},{2,1,-1},{2,2,-1},{2,3,-1},{2,4,-1}};
static const state leaves[5][2]={
    {{3,0,0},{3,0,1}},{{3,1,0},{3,1,1}},
    {{3,2,0},{3,2,1}},{{3,3,0},{3,3,1}},{{3,4,0},{3,4,1}}};
static const state stop={3,-1,1};
static int terminal(const void *s,void *u) { (void)u;return ((const state *)s)->kind==3; }
static int is_chance(const void *s,void *u) { (void)u;return ((const state *)s)->kind==1; }
static int actor(const void *s,void *u) { (void)s;(void)u;return 0; }
static uint16_t actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint64_t key(const void *s,void *u)
{ (void)u;return ((const state *)s)->kind==0?1u:(uint64_t)(2+((const state *)s)->card); }
static const void *step(const void *s,uint16_t a,void *u)
{
    const state *v=s;(void)u;
    if (a>=2) return NULL;
    if (v->kind==0) return a?(const void *)&chance:(const void *)&stop;
    return &leaves[v->card][a];
}
static uint16_t outcomes(const void *s,void *u) { (void)s;(void)u;return 5; }
static double weight(const void *s,uint16_t o,void *u) { (void)s;(void)u;return o==4?99:1; }
static double denominator(const void *s,void *u) { (void)s;(void)u;return 2; }
static const void *deal(const void *s,int o,void *u)
{ (void)s;(void)u;return o>=0 && o<5?&decisions[o]:NULL; }
static int sample(const void *s,pe_rng_t *rng,pe_chance_sample_t *out,void *u)
{ (void)s;(void)rng;(void)out;(void)u;return -1; }
static int available(const void *s,uint8_t p,pe_combo_id_t c,void *u)
{ (void)p;(void)u;return c<4 && ((const state *)s)->card!=4 && ((const state *)s)->card!=(int)c; }
static int compatible(const void *s,uint8_t p,pe_combo_id_t c,uint8_t q,
                      pe_combo_id_t d,void *u)
{ (void)p;(void)q;return c!=d && available(s,p,c,u) && available(s,q,d,u); }
static int prior(uint8_t p,pe_combo_id_t c,double *out,void *u)
{ (void)u;*out=p?(double)(c+1):(double)(4-c);return 0; }
static int uniform_strategy(const void *s,uint64_t k,uint16_t a,pe_value_vec_t *out,void *u)
{
    (void)s;(void)k;(void)a;(void)u;
    for (size_t c=0;c<out->n;++c) out->v[c]=.5;
    return 0;
}
static double payoff(int own,int opponent,int card)
{ return (double)(2*own+card-opponent-2); }
static int terminal_values(const void *s,const pe_reach_vec_t *reach,
                           pe_value_vec_t *out,uint8_t players,void *u)
{
    const state *v=s;(void)players;(void)u;
    for (int p=0;p<2;++p) for (int c=0;c<4;++c) {
        double sum=0,mass=0;
        if (v->card>=0 && v->action==0)
            for (int d=0;d<4;++d) if (c!=d && c!=v->card && d!=v->card) {
                double w=reach[1-p].v[d];
                sum+=w*(p?-payoff(d,c,v->card):payoff(c,d,v->card));
                mass+=w;
            }
        out[p].v[c]=mass>0?sum/mass:0;
    }
    return 0;
}
static int failures;
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#c); ++failures; } } while (0)
static void run_case(int locked)
{
    pe_vector_game_t game={0};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    pe_solver_t *solver;
    double expected_gap=0,locked_adjustment=0;
    game.root=&root;game.player_count=2;game.combo_count=4;
    game.is_terminal=terminal;game.is_chance=is_chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=outcomes;game.chance_outcome_weight=weight;
    game.apply_chance=deal;game.terminal_values=terminal_values;
    game.combo_compatible=compatible;game.combo_prior=prior;
    game.combo_available=available;game.chance_weight_denominator=denominator;
    if (locked==2) game.strategy=uniform_strategy;
    {
        pe_chance_vector_ctx_t sampled={0};
        CHECK(pe_chance_vector_ctx_init(&sampled,&game,sample,deal,1)!=0);
    }
    {
        pe_best_response_vector_config_t br_cfg=pe_best_response_vector_config_default();
        pe_best_response_vector_result_t result={0};
        pe_exploitability_vector_result_t metrics={0};
        double policy=0, best=0;
        /* Enumerate private pairs and public cards independently. The
           response chooses after summing hidden opponent hands. */
        for (int c=0;c<4;++c) {
            double continuation=0;
            for (int card=0;card<4;++card) if (card!=c) {
                double action=0;
                for (int d=0;d<4;++d) if (d!=c && d!=card)
                    action+=(d+1)*payoff(c,d,card);
                policy+=(4-c)*action/32;
                if (card==0) locked_adjustment+=(4-c)*action/32;
                continuation+=fmax(0,action)/2;
            }
            best+=(4-c)*continuation/4;
        }
        CHECK(pe_best_response_vector(&game,0,&br_cfg,&result)==PE_SOLVER_OK);
        CHECK(result.converged && fabs(result.value-best)<1e-10);
        CHECK(pe_exploitability_vector(&game,&br_cfg,&metrics)==PE_SOLVER_OK);
        CHECK(metrics.converged);
        CHECK(fabs(metrics.policy_value[0]-policy)<1e-10);
        CHECK(fabs(metrics.policy_value[1]+policy)<1e-10);
        CHECK(fabs(metrics.br_value[0]-best)<1e-10);
        CHECK(fabs(metrics.br_value[1]+policy)<1e-10);
        expected_gap=best-policy;
    }
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=5;cfg.problem.expected_actions=2;
    cfg.problem.expected_combos=4;cfg.max_iterations=1;
    cfg.exploitability_interval=1;
    deps.vector_game=&game;
    solver=pe_solver_create(&cfg,&deps);
    CHECK(solver!=NULL);
    if (!solver) return;
    CHECK(pe_solver_set_weighted_priors(solver,1)==PE_SOLVER_OK);
    if (locked) {
        const pe_storage_ops_t *store=pe_solver_get_storage(solver);
        void *storage=pe_solver_get_storage_instance(solver);
        pe_infoset_id_t id=store->resolve(storage,2,2,4,PE_STREET_UNKNOWN);
        double *policy=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        double *average=store->values(storage,id,PE_VALUES_AVERAGE,NULL);
        CHECK(id!=PE_INFOSET_ID_INVALID && policy!=NULL && average!=NULL);
        if (!policy || !average) { pe_solver_destroy(solver);return; }
        for (int c=0;c<4;++c) {
            policy[c]=1;policy[4+c]=0;
            /* A stale average must not override the active fixed policy. */
            average[c]=0;average[4+c]=10;
        }
        CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0);
    }
    CHECK(pe_solver_run(solver)==PE_SOLVER_OK);
    {
        pe_metrics_t metrics={0};
        CHECK(pe_solver_metrics(solver,&metrics)==PE_SOLVER_OK);
        CHECK(fabs(metrics.exploitability_raw -
                   (expected_gap-(locked?locked_adjustment:0)))<1e-10);
    }
    {
        const pe_storage_ops_t *store=pe_solver_get_storage(solver);
        void *storage=pe_solver_get_storage_instance(solver);
        for (int node=0;node<5;++node) {
            pe_infoset_id_t id=store->find(storage,(uint64_t)(node+1));
            const double *reg;
            CHECK(id!=PE_INFOSET_ID_INVALID);
            if (id==PE_INFOSET_ID_INVALID) continue;
            reg=store->values_const(storage,id,PE_VALUES_REGRET,NULL);
            CHECK(reg!=NULL);
            if (!reg) continue;
            for (int c=0;c<4;++c) {
                double expected=0;
                for (int d=0;d<4;++d) if (d!=c)
                    for (int card=0;card<4;++card) if (card!=c && card!=d &&
                            (node==0 || card==node-1)) {
                        double v=(d+1)*payoff(c,d,card);
                        if (node==0) expected-=v/8.0*(locked && card==0?2:1);
                        else if (!(locked && node==1)) expected+=v/4.0;
                    }
                /* Root action 0 stops; public decisions action 0 pays. */
                CHECK(fabs(reg[c]-expected)<1e-10);
                CHECK(fabs(reg[4+c]+expected)<1e-10);
            }
        }
    }
    pe_solver_destroy(solver);
}
/* Independent private dimensions and an impossible public outcome. */
static int root_chance(const void *s,void *u) { (void)u;return s==&root; }
static uint16_t two_outcomes(const void *s,void *u) { (void)s;(void)u;return 2; }
static double one_outcome(const void *s,uint16_t o,void *u)
{ (void)s;(void)u;return o ? 1.0 : 0.0; }
static double unit_denominator(const void *s,void *u)
{ (void)s;(void)u;return 1.0; }
static const void *possible_deal(const void *s,int o,void *u)
{ (void)s;(void)u;return o==1 ? &decisions[0] : NULL; }
static int all_available(const void *s,uint8_t p,pe_combo_id_t c,void *u)
{ (void)s;(void)p;(void)c;(void)u;return 1; }
static int constant_values(const void *s,const pe_reach_vec_t *r,
                           pe_value_vec_t *v,uint8_t n,void *u)
{
    (void)s;(void)r;(void)u;
    for (uint8_t p=0;p<n;++p)
        for (size_t c=0;c<v[p].n;++c) v[p].v[c]=p ? -1.0 : 1.0;
    return 0;
}
static void independent_public_case(void)
{
    pe_vector_game_t game={0};
    pe_best_response_vector_config_t cfg=pe_best_response_vector_config_default();
    pe_best_response_vector_result_t result={0};
    pe_exploitability_vector_result_t metrics={0};
    game.root=&root;game.player_count=2;game.combo_count=2;
    game.is_terminal=terminal;game.is_chance=root_chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=two_outcomes;game.chance_outcome_weight=one_outcome;
    game.apply_chance=possible_deal;game.terminal_values=constant_values;
    game.combo_available=all_available;game.chance_weight_denominator=unit_denominator;
    game.strategy=uniform_strategy;
    CHECK(pe_best_response_vector(&game,0,&cfg,&result)==PE_SOLVER_OK);
    CHECK(result.converged && fabs(result.value-2.0)<1e-10);
    CHECK(pe_exploitability_vector(&game,&cfg,&metrics)==PE_SOLVER_OK);
    CHECK(metrics.converged && fabs(metrics.policy_value[0]-2.0)<1e-10);
    CHECK(fabs(metrics.br_value[0]-2.0)<1e-10);
}
int main(void)
{
    independent_public_case();
    run_case(0);
    run_case(1);
    run_case(2);
    return failures?1:0;
}
