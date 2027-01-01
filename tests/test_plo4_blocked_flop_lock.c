/* Restricted PLO4-high flop control for #789. Each hand contains one
   candidate turn and one candidate river card. A disjoint private pair has
   two legal candidates at each street, selected uniformly. No rake, 10 BB
   initial pot, 5 BB contributed by each player, 100 BB behind. Checks,
   pot-sized bets, folds and calls are offered. Seat 0 is OOP. No raises
   are offered in this control. The locked policy folds after check/check
   on the flop and turn, then OOP check and IP pot on the river. The CLI
   prints solver-normalized EV in BB and conditional street values in BB.
   The independent evaluator enumerates private pairs and legal runouts
   using the same action tree. This is a restricted game. */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "plo4_blocked_oracle_values.h"
#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#endif

static const char *hands[2][2][4]={
    {{"Kc","Kh","9c","9h"},{"Kd","Ad","Qd","Jc"}},
    {{"Ah","Qc","Jd","Tc"},{"3c","4h","7s","8h"}}};
static const char *flop[]={"Ks","9d","6d"};
static const char *turn[]={"Kc","Kd","Ah","3c"};
static const char *river[]={"Kh","Ad","Qc","4h"};
static double share[4][4][2][2];
static double learned[100000][2][2];
static double root_check[2][2];
static double (*locked_history)[2][4];
static pe_solver_t *stop_solver;
static pe_solver_status_t stop_status;
typedef struct node {
    int kind,street,actor,t,r,winner,target,target_terminal,checks,facing;
    double pot,spent[2];
    struct node *child[4];
} node;
static node nodes[100000];
static int used,failures;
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
static int has(int p,int h,const char *c)
{
    for (int k=0;k<4;++k) if (!strcmp(hands[p][h][k],c)) return 1;
    return 0;
}
static uint64_t fixture_digest(void)
{
    uint64_t hash=UINT64_C(14695981039346656037);
    const char *description="PLO4-high;pot=10;initial=5,5;stack=100;rake=0;"
                            "check,pot,fold,call;uniform-legal-ordered-runouts";
    for (const char *s=description;*s;++s)
        hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int p=0;p<2;++p) for (int h=0;h<2;++h) for (int c=0;c<4;++c)
        for (const char *s=hands[p][h][c];*s;++s)
            hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int c=0;c<3;++c) for (const char *s=flop[c];*s;++s)
        hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int c=0;c<4;++c) for (const char *s=turn[c];*s;++s)
        hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int c=0;c<4;++c) for (const char *s=river[c];*s;++s)
        hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int t=0;t<4;++t) for (int r=0;r<4;++r)
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            hash=(hash^(unsigned char)(2*share[t][r][i][j]))*UINT64_C(1099511628211);
    return hash;
}
static int available(const void *s,uint8_t p,pe_combo_id_t h,void *u)
{
    const node *n=s;(void)u;
    if (p>=2 || h>=2) return -1;
    return (n->t<0 || !has(p,h,turn[n->t])) &&
           (n->r<0 || !has(p,h,river[n->r]));
}
static int compatible(const void *s,uint8_t p,pe_combo_id_t h,uint8_t q,
                      pe_combo_id_t j,void *u)
{
    if (!available(s,p,h,u) || !available(s,q,j,u)) return 0;
    for (int a=0;a<4;++a) for (int b=0;b<4;++b)
        if (!strcmp(hands[p][h][a],hands[q][j][b])) return 0;
    return 1;
}
static node *allocate(void)
{
    if (used==(int)(sizeof(nodes)/sizeof(nodes[0]))) exit(2);
    node *n=&nodes[used++];
    n->t=n->r=-1;n->winner=-1;
    return n;
}
static node *decision(int,int,int,double,double,double,double,int,int,const char *);
static node *advance(int street,double pot,double a,double b,int t,int r,const char *hist)
{
    node *n=allocate();
    n->street=street;n->t=t;n->r=r;n->pot=pot;n->spent[0]=a;n->spent[1]=b;
    if (street==2) { n->kind=2;return n; }
    n->kind=1;
    for (int k=0;k<4;++k)
        n->child[k]=decision(street+1,0,0,0,pot,a,b,street==0?k:t,street==1?k:r,hist);
    return n;
}
static node *fold(int street,int actor,double pot,double a,double b,int t,int r)
{
    node *n=allocate();
    n->kind=2;n->street=street;n->t=t;n->r=r;n->winner=1-actor;
    n->pot=pot;n->spent[0]=a;n->spent[1]=b;
    return n;
}
static node *decision(int street,int actor,int checks,double owed,double pot,double a,
                      double b,int t,int r,const char *hist)
{
    node *n=allocate();
    char h[32];
    n->street=street;n->actor=actor;n->t=t;n->r=r;
    n->checks=checks;n->facing=owed>0;
    n->target=street==2 && actor==0 && owed>0 && !strcmp(hist,"CCCCCB");
    if (owed>0) {
        n->child[0]=fold(street,actor,pot,a,b,t,r);
        snprintf(h,sizeof(h),"%sK",hist);
        n->child[1]=advance(street,pot+owed,a+(actor==0?owed:0),
                            b+(actor==1?owed:0),t,r,h);
        if (n->target) n->child[0]->target_terminal=n->child[1]->target_terminal=1;
    } else {
        snprintf(h,sizeof(h),"%sC",hist);
        /* A second check closes the street. */
        n->child[0]=checks?advance(street,pot,a,b,t,r,h):
            decision(street,1-actor,1,0,pot,a,b,t,r,h);
        double bet=fmin(pot,fmin(100-a,100-b));
        if (!(bet>0)) { fprintf(stderr,"empty stack\n");exit(2); }
        snprintf(h,sizeof(h),"%sB",hist);
        n->child[1]=decision(street,1-actor,0,bet,pot+bet,
                             a+(actor==0?bet:0),b+(actor==1?bet:0),t,r,h);
    }
    return n;
}
static int terminal(const void *s,void *u) { (void)u;return ((const node *)s)->kind==2; }
static int chance(const void *s,void *u) { (void)u;return ((const node *)s)->kind==1; }
static int actor(const void *s,void *u) { (void)u;return ((const node *)s)->actor; }
static uint16_t actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint16_t outcomes(const void *s,void *u) { (void)s;(void)u;return 4; }
static double weight(const void *s,uint16_t o,void *u) { (void)s;(void)o;(void)u;return 1; }
static double denominator(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint64_t key(const void *s,void *u) { (void)u;return (uint64_t)(((const node *)s)-nodes)+1; }
static const void *step(const void *s,uint16_t a,void *u)
{ (void)u;return a<2?((const node *)s)->child[a]:NULL; }
static const void *deal(const void *s,int o,void *u)
{ (void)u;return o>=0 && o<4?((const node *)s)->child[o]:NULL; }
static double terminal_pair(const node *n,int i,int j)
{
    double s=n->winner>=0?(n->winner==0?1:0):share[n->t][n->r][i][j];
    return s*n->pot-n->spent[0]-5;
}
static int values(const void *s,const pe_reach_vec_t *reach,pe_value_vec_t *out,
                  uint8_t players,void *u)
{
    const node *n=s;(void)u;if (players!=2) return -1;
    if (stop_solver) {
        pe_solver_t *solver=stop_solver;
        stop_solver=NULL;stop_status=pe_solver_stop(solver);
    }
    for (uint8_t p=0;p<2;++p) for (pe_combo_id_t c=0;c<2;++c) {
        double mass=0,v=0;
        for (pe_combo_id_t d=0;d<2;++d) if (compatible(s,p,c,1-p,d,NULL)) {
            double w=reach[1-p].v[d],x=terminal_pair(n,p?d:c,p?c:d);
            mass+=w;v+=w*(p?-x:x);
        }
        out[p].v[c]=mass>0?v/mass:0;
    }
    return 0;
}
/* Exhaustive private-pair reference, with independent legal-card filtering.
   The policy is uniform except at the selected river node. */
static double reference(const node *n,int i,int j,int locked)
{
    if (n->kind==2) return terminal_pair(n,i,j);
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<4;++k) {
            const char *c=n->street==0?turn[k]:river[k];
            if (!has(0,i,c) && !has(1,j,c)) v+=reference(n->child[k],i,j,locked)/2;
        }
        return v;
    }
    if (locked && n->target) return reference(n->child[0],i,j,locked);
    return .5*(reference(n->child[0],i,j,locked)+reference(n->child[1],i,j,locked));
}
/* Aggregate the hidden hand before maximizing at a response decision. */
static double response(const node *n,int hero,int hand,const double w[2],
                       int locked,int restricted)
{
    if (n->kind==2) {
        double v=0;
        for (int j=0;j<2;++j) {
            double x=terminal_pair(n,hero?j:hand,hero?hand:j);
            v+=w[j]*(hero?-x:x);
        }
        return v;
    }
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<4;++k) {
            const char *c=n->street==0?turn[k]:river[k];
            double next[2]={w[0],w[1]};
            if (has(hero,hand,c)) continue;
            for (int j=0;j<2;++j) if (has(1-hero,j,c)) next[j]=0;
            v+=response(n->child[k],hero,hand,next,locked,restricted)/2;
        }
        return v;
    }
    double v[2];
    for (int a=0;a<2;++a) {
        double next[2]={w[0],w[1]};
        if (n->actor!=hero)
            for (int j=0;j<2;++j)
                next[j]*=locked && n->target?(a==0?1:0):.5;
        v[a]=response(n->child[a],hero,hand,next,locked,restricted);
    }
    if (n->actor==hero && restricted && locked && n->target) return v[0];
    return n->actor==hero?fmax(v[0],v[1]):v[0]+v[1];
}
/* Independent public-state recursion. It never uses the solver's nodes,
   transition functions or terminal_pair. Opponent hands are summed before
   maximizing, so a response cannot observe the opponent's private hand. */
typedef struct {
    int street, actor, checks, phase, turn, river, winner, length;
    double pot, spent[2], owed;
    char history[24];
} ref_state;
static double independent_value(ref_state s,int hero,int hand,const double w[2],
                                int locked,int optimize,int restricted)
{
    if (s.phase==2) {
        double total=0;
        for (int other=0;other<2;++other) {
            int i=hero?other:hand,j=hero?hand:other;
            double equity=s.winner>=0?(s.winner==0?1:0):share[s.turn][s.river][i][j];
            double value=equity*s.pot-s.spent[0]-5;
            total+=w[other]*(hero?-value:value);
        }
        return total;
    }
    if (s.phase==1) {
        double total=0;
        for (int card_index=0;card_index<4;++card_index) {
            const char *card_name=s.street==0?turn[card_index]:river[card_index];
            double next_w[2]={w[0],w[1]};
            ref_state next=s;
            if (has(hero,hand,card_name)) continue;
            for (int other=0;other<2;++other)
                next_w[other]=has(1-hero,other,card_name)?0:next_w[other]/2;
            if (s.street==0) next.turn=card_index; else next.river=card_index;
            next.street++;next.actor=0;next.checks=0;next.owed=0;next.phase=0;
            total+=independent_value(next,hero,hand,next_w,locked,optimize,restricted);
        }
        return total;
    }
    {
        double v[2];
        int target=s.street==2 && s.actor==0 && s.owed>0 &&
                   !strcmp(s.history,"CCCCCB");
        for (int action=0;action<2;++action) {
            ref_state next=s;
            double next_w[2]={w[0],w[1]};
            char symbol;
            if (s.actor!=hero) {
                double probability=locked && target?(action==0?1:0):.5;
                next_w[0]*=probability;next_w[1]*=probability;
            }
            if (s.owed>0) {
                if (action==0) {
                    symbol='F';next.phase=2;next.winner=1-s.actor;
                } else {
                    symbol='K';next.pot+=s.owed;next.spent[s.actor]+=s.owed;
                    next.phase=s.street==2?2:1;next.winner=-1;
                }
            } else if (action==0) {
                symbol='C';
                if (s.checks) { next.phase=s.street==2?2:1;next.winner=-1; }
                else { next.checks=1;next.actor=1-s.actor; }
            } else {
                double bet=fmin(s.pot,fmin(100-s.spent[0],100-s.spent[1]));
                symbol='B';next.pot+=bet;next.spent[s.actor]+=bet;
                next.owed=bet;next.actor=1-s.actor;
            }
            if (next.length+1>=(int)sizeof(next.history)) exit(2);
            next.history[next.length++]=symbol;next.history[next.length]=0;
            v[action]=independent_value(next,hero,hand,next_w,locked,optimize,restricted);
        }
        if (optimize && s.actor==hero)
            return restricted && locked && target?v[0]:fmax(v[0],v[1]);
        if (locked && target && s.actor==hero) return v[0];
        return s.actor==hero?.5*(v[0]+v[1]):v[0]+v[1];
    }
}
static double independent_root(int hero,int locked,int optimize,int restricted)
{
    ref_state root={0};
    double total=0;
    root.pot=10;root.turn=root.river=root.winner=-1;
    for (int hand=0;hand<2;++hand) {
        double w[2]={1,1};
        total+=independent_value(root,hero,hand,w,locked,optimize,restricted)/2;
    }
    return total;
}
static int fixed_profile(const void *s,uint64_t k,uint16_t a,pe_value_vec_t *out,void *u)
{
    const node *n=s;int locked=*(const int *)u;(void)k;
    for (size_t c=0;c<out->n;++c)
        out->v[c]=locked && n->target?(a==0?1:0):.5;
    return 0;
}
static void check_measurement(const node *root,pe_vector_game_t game,int locked)
{
    pe_best_response_vector_config_t cfg=pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t result={0};
    double policy=0,best[2]={0},admissible=0,root_action[2]={0};
    game.user=&locked;game.strategy=fixed_profile;
    for (int i=0;i<2;++i) {
        double w[2]={1,1};
        best[0]+=response(root,0,i,w,locked,0)/2;
        best[1]+=response(root,1,i,w,locked,0)/2;
        admissible+=response(root,0,i,w,locked,1)/2;
        for (int j=0;j<2;++j) {
            policy+=reference(root,i,j,locked)/2;
            for (int a=0;a<2;++a)
                root_action[a]+=reference(root->child[a],i,j,locked)/2;
        }
    }
    CHECK(pe_exploitability_vector(&game,&cfg,&result)==PE_SOLVER_OK);
    CHECK(result.converged);
    CHECK(fabs(independent_root(0,locked,0,0)-policy)<1e-8);
    CHECK(fabs(independent_root(0,locked,1,0)-best[0])<1e-8);
    CHECK(fabs(independent_root(1,locked,1,0)-best[1])<1e-8);
    CHECK(fabs(independent_root(0,locked,1,1)-admissible)<1e-8);
    CHECK(fabs(result.policy_value[0]-policy)<1e-8);
    CHECK(fabs(result.policy_value[1]+policy)<1e-8);
    CHECK(fabs(result.br_value[0]-best[0])<1e-8);
    CHECK(fabs(result.br_value[1]-best[1])<1e-8);
    CHECK(admissible<=best[0]+1e-8 && admissible>=policy-1e-8);
    CHECK(fabs(policy-(locked?27.8515625:28.1640625))<1e-8);
    printf("locked=%d policy=%.9f flop_check=%.9f flop_bet=%.9f "
           "hero_admissible_gain=%.9f hero_unrestricted_gain=%.9f "
           "opponent_unrestricted_gain=%.9f BB\n",locked,policy,
           root_action[0],root_action[1],admissible-policy,best[0]-policy,
           best[1]+policy);
}
static int avoiding_policy(const void *s,uint64_t k,uint16_t a,pe_value_vec_t *out,void *u)
{
    const node *n=s;(void)k;
    int avoid=*(const int *)u && n->street==0 && n->actor==1 &&
              n->checks && !n->facing;
    for (size_t c=0;c<out->n;++c) out->v[c]=avoid?(a==1?1:0):.5;
    return 0;
}
typedef struct { double total, slice[2][2]; } path_stats;
static int observe_path(const void *s,const pe_reach_vec_t *reach,uint8_t players,
                        double chance_reach,uint64_t iteration,void *u)
{
    const node *n=s;path_stats *stats=u;(void)iteration;
    if (players!=2) return -1;
    if (n->target_terminal)
        for (pe_combo_id_t i=0;i<2;++i) for (pe_combo_id_t j=0;j<2;++j)
            if (compatible(s,0,i,1,j,NULL)) {
                double w=chance_reach*reach[0].v[i]*reach[1].v[j];
                stats->total+=w;
                if (n->t==0 && n->r==2) stats->slice[i][j]+=w;
            }
    return 0;
}
static double path_mass(pe_vector_game_t game,int avoid)
{
    pe_traversal_ctx_t ctx={0};
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    path_stats stats={0};
    game.user=&avoid;game.strategy=avoiding_policy;
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0);
    if (!ctx.initialized) return NAN;
    ctx.on_terminal_reach=observe_path;ctx.terminal_reach_user=&stats;
    CHECK(ops->begin_iteration(&ctx,1)==0);
    CHECK(ops->run_iteration(&ctx,NULL)==0);
    pe_traversal_ctx_destroy(&ctx);
    if (!avoid) {
        double slice=stats.slice[0][0]+stats.slice[0][1]+
                     stats.slice[1][0]+stats.slice[1][1];
        CHECK(fabs(slice-1.0/256)<1e-10);
        CHECK(fabs(stats.slice[1][1]-slice)<1e-10);
        double tv[2]={0,0};
        for (int seat=0;seat<2;++seat)
            for (int hand=0;hand<2;++hand) {
                double marginal=0;
                for (int other=0;other<2;++other)
                    marginal+=seat?stats.slice[other][hand]:stats.slice[hand][other];
                /* The unconditioned private prior is uniform in this fixture. */
                tv[seat]+=.5*fabs(marginal/slice-.5);
            }
        CHECK(fabs(tv[0]-.5)<1e-10 && fabs(tv[1]-.5)<1e-10);
        printf("target_mass=%.9f selected_runout_mass=%.9f "
               "selected_runout_range_TV_oop=%.9f selected_runout_range_TV_ip=%.9f\n",
               stats.total,slice,tv[0],tv[1]);
    }
    return stats.total;
}
static double conditional_value(const node *n,int locked)
{
    double v=0,count=0;
    for (int i=0;i<2;++i) for (int j=0;j<2;++j)
        if (compatible(n,0,i,1,j,NULL)) {
            v+=reference(n,i,j,locked);count++;
        }
    return count>0?v/count:NAN;
}
static double run(const node *root,pe_vector_game_t game,int locked)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    void *storage=NULL;
    double difference=0;
    CHECK(store->create(&storage,128)==0);
    if (!storage) return NAN;
    if (locked) for (int k=0;k<used;++k) if (nodes[k].target) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)k+1,2,2,PE_STREET_UNKNOWN);
        double *p=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        CHECK(p!=NULL);
        if (!p) goto done;
        p[0]=p[1]=1;p[2]=p[3]=0;
        CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0);
    }
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0);
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx,store,storage)==0);
    CHECK(ops->begin_iteration(&ctx,1)==0);
    CHECK(ops->run_iteration(&ctx,&batch)==0);
    {
        const pe_compute_ops_t *compute=pe_compute_cpu_ref_ops();
        pe_compute_config_t cfg={0};
        void *engine=NULL;
        cfg.storage=store;cfg.storage_self=storage;cfg.deterministic=1;
        cfg.regret_mode=PE_REGRET_VANILLA;
        CHECK(compute->create(&engine,&cfg)==0);
        if (engine) {
            batch.iteration=1;
            CHECK(compute->apply_update_batch(engine,&batch)==0);
            compute->destroy(engine);
        }
    }
    {
        pe_infoset_id_t id=store->find(storage,key(root,NULL));
        const double *reg=id!=PE_INFOSET_ID_INVALID?
            store->values_const(storage,id,PE_VALUES_REGRET,NULL):NULL;
        CHECK(reg!=NULL);
        if (reg) for (int i=0;i<2;++i) {
            double expected=0;
            for (int j=0;j<2;++j) if (compatible(root,0,i,1,j,NULL))
                expected+=(reference(root->child[0],i,j,locked)-
                           reference(root->child[1],i,j,locked))/2;
            CHECK(fabs(reg[i]-expected)<1e-8);
            CHECK(fabs(reg[i]-oracle_regret[locked][i])<1e-8);
            CHECK(fabs(reg[2+i]+expected)<1e-8);
            difference+=reg[i];
        }
        if (locked) for (int k=0;k<used;++k) if (nodes[k].target) {
            pe_infoset_id_t target=store->find(storage,(uint64_t)k+1);
            const double *r=target!=PE_INFOSET_ID_INVALID?
                store->values_const(storage,target,PE_VALUES_REGRET,NULL):NULL;
            CHECK(r!=NULL);
            if (r) for (int i=0;i<4;++i) CHECK(fabs(r[i])<1e-12);
        }
    }
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);
    store->destroy(storage);
    return difference;
}
static int learned_strategy(const void *s,uint64_t k,uint16_t a,
                            pe_value_vec_t *out,void *u)
{
    const node *n=s;(void)k;(void)u;
    if (a>=2 || out->n!=2) return -1;
    for (int h=0;h<2;++h) out->v[h]=learned[n-nodes][h][a];
    return 0;
}
static double learned_value(const node *n,int i,int j)
{
    if (n->kind==2) return terminal_pair(n,i,j);
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<4;++k) {
            const char *c=n->street==0?turn[k]:river[k];
            if (!has(0,i,c) && !has(1,j,c)) v+=learned_value(n->child[k],i,j)/2;
        }
        return v;
    }
    double v=0;
    for (int a=0;a<2;++a)
        v+=learned[n-nodes][n->actor?j:i][a]*learned_value(n->child[a],i,j);
    return v;
}
static double learned_response(const node *n,int hero,int hand,const double w[2],
                               int restricted,int locked)
{
    if (n->kind==2) {
        double v=0;
        for (int j=0;j<2;++j) {
            double x=terminal_pair(n,hero?j:hand,hero?hand:j);
            v+=w[j]*(hero?-x:x);
        }
        return v;
    }
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<4;++k) {
            const char *c=n->street==0?turn[k]:river[k];
            double next[2]={w[0],w[1]};
            if (has(hero,hand,c)) continue;
            for (int j=0;j<2;++j) if (has(1-hero,j,c)) next[j]=0;
            v+=learned_response(n->child[k],hero,hand,next,restricted,locked)/2;
        }
        return v;
    }
    double v[2];
    for (int a=0;a<2;++a) {
        double next[2]={w[0],w[1]};
        if (n->actor!=hero)
            for (int j=0;j<2;++j) next[j]*=learned[n-nodes][j][a];
        v[a]=learned_response(n->child[a],hero,hand,next,restricted,locked);
    }
    if (n->actor!=hero) return v[0]+v[1];
    if (restricted && locked && n->target) return v[0];
    return fmax(v[0],v[1]);
}
typedef struct {
    double mass[3],ev[3],check[3],target[2][2];
} learned_stats;
static void collect_learned(const node *n,int i,int j,double reach,learned_stats *stats)
{
    if (reach==0 || n->kind==2) return;
    if (n->kind==1) {
        for (int k=0;k<4;++k) {
            const char *c=n->street==0?turn[k]:river[k];
            if (!has(0,i,c) && !has(1,j,c))
                collect_learned(n->child[k],i,j,reach/2,stats);
        }
        return;
    }
    if (n->actor==0 && !n->checks && !n->facing) {
        int street=n->street;
        stats->mass[street]+=reach;
        stats->ev[street]+=reach*learned_value(n,i,j);
        stats->check[street]+=reach*learned[n-nodes][i][0];
    }
    if (n->target) stats->target[i][j]+=reach;
    for (int a=0;a<2;++a)
        collect_learned(n->child[a],i,j,
                        reach*learned[n-nodes][n->actor?j:i][a],stats);
}
/* Reserve a unique file so concurrent tests cannot overwrite each other. */
static int checkpoint_path(char *path,size_t capacity)
{
#ifdef _WIN32
    char dir[MAX_PATH];
    if (capacity<MAX_PATH || !GetTempPathA(MAX_PATH,dir)) return -1;
    return GetTempFileNameA(dir,"p4l",0,path)?0:-1;
#else
    const char *dir=getenv("TMPDIR");
    if (!dir || !*dir) dir="/tmp";
    int n=snprintf(path,capacity,"%s/plo4_lock_XXXXXX",dir);
    if (n<0 || (size_t)n>=capacity) return -1;
    int fd=mkstemp(path);
    if (fd<0) return -1;
    close(fd);
    return 0;
#endif
}
static double solve_profile(const node *root,pe_vector_game_t game,int locked)
{
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=(uint64_t)used;
    cfg.problem.expected_actions=2;cfg.problem.expected_combos=2;
    cfg.max_iterations=250;cfg.exploitability_interval=0;
    deps.vector_game=&game;
    deps.persist=pe_persist_checkpoint_ops();
    pe_solver_t *solver=pe_solver_create(&cfg,&deps);
    CHECK(solver!=NULL);if (!solver) return NAN;
    const pe_storage_ops_t *store=pe_solver_get_storage(solver);
    void *storage=pe_solver_get_storage_instance(solver);
    if (locked) for (int k=0;k<used;++k) if (nodes[k].target) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)k+1,2,2,PE_STREET_UNKNOWN);
        double *p=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        CHECK(p!=NULL);
        if (!p) { pe_solver_destroy(solver);return NAN; }
        p[0]=p[1]=1;p[2]=p[3]=0;
        CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0);
    }
    CHECK(pe_solver_run(solver)==PE_SOLVER_OK);
    {
        char path[1024];
        if (checkpoint_path(path,sizeof(path))) {
            CHECK(0 && "cannot reserve checkpoint path");
            pe_solver_destroy(solver);return NAN;
        }
        pe_persist_target_t target={path,fixture_digest(),UINT64_C(0x789),NULL,0,0};
        pe_persist_source_t source={path,fixture_digest(),UINT64_C(0x789),NULL,0,NULL,0};
        pe_solver_t *restored=pe_solver_create(&cfg,&deps);
        CHECK(restored!=NULL);
        CHECK(pe_solver_save(solver,&target)==PE_SOLVER_OK);
        if (restored) {
            CHECK(pe_solver_load(restored,&source)==PE_SOLVER_OK);
            const pe_storage_ops_t *other=pe_solver_get_storage(restored);
            void *other_storage=pe_solver_get_storage_instance(restored);
            for (int k=0;k<used;++k) if (nodes[k].kind==0) {
                pe_infoset_id_t x=store->find(storage,(uint64_t)k+1);
                pe_infoset_id_t y=other->find(other_storage,(uint64_t)k+1);
                CHECK(x!=PE_INFOSET_ID_INVALID && y!=PE_INFOSET_ID_INVALID);
                if (x==PE_INFOSET_ID_INVALID || y==PE_INFOSET_ID_INVALID) continue;
                uint8_t xf=0,yf=0;
                CHECK(store->get_flags(storage,x,&xf)==0 &&
                      other->get_flags(other_storage,y,&yf)==0 && xf==yf);
                for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
                    size_t nx=0,ny=0;
                    const double *vx=store->values_const(storage,x,(pe_value_array_t)kind,&nx);
                    const double *vy=other->values_const(other_storage,y,(pe_value_array_t)kind,&ny);
                    CHECK(vx && vy && nx==ny && !memcmp(vx,vy,nx*sizeof(double)));
                }
                if (xf & PE_INFOSET_LOCKED) {
                    size_t nx=0,ny=0;
                    const double *vx=store->values_const(storage,x,PE_VALUES_LOCKED,&nx);
                    const double *vy=other->values_const(other_storage,y,PE_VALUES_LOCKED,&ny);
                    CHECK(vx && vy && nx==ny && !memcmp(vx,vy,nx*sizeof(double)));
                }
            }
            pe_solver_destroy(restored);
        }
        remove(path);
    }
    for (int k=0;k<used;++k) if (nodes[k].kind==0) {
        pe_infoset_id_t id=store->find(storage,(uint64_t)k+1);
        const double *avg=id!=PE_INFOSET_ID_INVALID?
            store->values_const(storage,id,PE_VALUES_AVERAGE,NULL):NULL;
        const double *fixed=locked && nodes[k].target && id!=PE_INFOSET_ID_INVALID?
            store->values_const(storage,id,PE_VALUES_LOCKED,NULL):NULL;
        CHECK(avg!=NULL);
        if (locked && locked_history && avg) {
            const double *reg=store->values_const(storage,id,PE_VALUES_REGRET,NULL);
            CHECK(reg!=NULL);
            if (reg) {
                memcpy(locked_history[k][0],reg,4*sizeof(double));
                memcpy(locked_history[k][1],avg,4*sizeof(double));
            }
        }
        for (int h=0;h<2;++h) {
            double total=avg?avg[h]+avg[2+h]:0;
            for (int a=0;a<2;++a)
                learned[k][h][a]=fixed?fixed[2*a+h]:total>0?avg[2*a+h]/total:.5;
        }
    }
    double policy=0,best[2]={0},admissible=0;
    for (int i=0;i<2;++i) {
        double w[2]={1,1};
        best[0]+=learned_response(root,0,i,w,0,locked)/4;
        best[1]+=learned_response(root,1,i,w,0,locked)/4;
        admissible+=learned_response(root,0,i,w,1,locked)/4;
        for (int j=0;j<2;++j) policy+=learned_value(root,i,j)/4;
    }
    {
        pe_best_response_vector_config_t br=pe_best_response_vector_config_default();
        pe_exploitability_vector_result_t result={0};
        game.strategy=learned_strategy;
        CHECK(pe_exploitability_vector(&game,&br,&result)==PE_SOLVER_OK);
        CHECK(result.converged);
        CHECK(fabs(result.policy_value[0]/2-policy)<1e-8);
        CHECK(fabs(result.br_value[0]/2-best[0])<1e-8);
        CHECK(fabs(result.br_value[1]/2-best[1])<1e-8);
    }
    CHECK(admissible<=best[0]+1e-8 && admissible>=policy-1e-8);
    /* Bounded regression thresholds, not an equilibrium certificate. */
    CHECK(admissible-policy<.2 && best[1]+policy<.5);
    if (locked) CHECK(best[0]-policy>1);
    else CHECK(best[0]-policy<.5);
    for (int h=0;h<2;++h) root_check[locked][h]=learned[0][h][0];
    {
        learned_stats stats={0};
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            collect_learned(root,i,j,.25,&stats);
        CHECK(fabs(stats.ev[0]-policy)<1e-8);
        for (int street=0;street<3;++street) {
            CHECK(stats.mass[street]>0);
            printf("solve_locked=%d street=%d reach=%.9f conditional_ev=%.9f "
                   "oop_check=%.9f BB\n",locked,street,stats.mass[street],
                   stats.ev[street]/stats.mass[street],
                   stats.check[street]/stats.mass[street]);
        }
        double mass=stats.target[0][0]+stats.target[0][1]+
                    stats.target[1][0]+stats.target[1][1];
        double drift0=mass>0?fabs((stats.target[0][0]+stats.target[0][1])/mass-.5):0;
        double drift1=mass>0?fabs((stats.target[0][0]+stats.target[1][0])/mass-.5):0;
        printf("solve_locked=%d target_reach=%.9f range_TV=%.9f,%.9f\n",
               locked,mass,drift0,drift1);
    }
    printf("solve_locked=%d iterations=250 pair_normalized_policy=%.9f "
           "hero_admissible_gain=%.9f hero_unrestricted_gain=%.9f "
           "opponent_unrestricted_gain=%.9f root_check=%.9f,%.9f BB\n",
           locked,policy,admissible-policy,best[0]-policy,best[1]+policy,
           learned[0][0][0],learned[0][1][0]);
    pe_solver_destroy(solver);
    return policy;
}
static void check_stop_resume(pe_vector_game_t game)
{
    char path[1024];
    if (checkpoint_path(path,sizeof(path))) {
        CHECK(0 && "cannot reserve resume checkpoint path");
        return;
    }
    pe_persist_target_t target={path,fixture_digest(),UINT64_C(0x789),NULL,0,0};
    pe_persist_source_t source={path,fixture_digest(),UINT64_C(0x789),NULL,0,NULL,0};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=(uint64_t)used;
    cfg.problem.expected_actions=2;cfg.problem.expected_combos=2;
    cfg.max_iterations=250;cfg.exploitability_interval=0;
    deps.vector_game=&game;deps.persist=pe_persist_checkpoint_ops();
    pe_solver_t *stopped=pe_solver_create(&cfg,&deps),*resumed=NULL;
    CHECK(stopped!=NULL);
    if (!stopped) { remove(path);return; }
    const pe_storage_ops_t *store=pe_solver_get_storage(stopped);
    void *storage=pe_solver_get_storage_instance(stopped);
    for (int k=0;k<used;++k) if (nodes[k].target) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)k+1,2,2,PE_STREET_UNKNOWN);
        double *p=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        CHECK(p!=NULL);
        if (!p) goto done;
        p[0]=p[1]=1;p[2]=p[3]=0;
        CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0);
    }
    stop_status=PE_SOLVER_ERR_INVALID_STATE;stop_solver=stopped;
    CHECK(pe_solver_run(stopped)==PE_SOLVER_OK);
    CHECK(!stop_solver && stop_status==PE_SOLVER_OK);
    stop_solver=NULL;
    {
        pe_progress_t progress={0};
        CHECK(pe_solver_progress(stopped,&progress)==PE_SOLVER_OK &&
              progress.iteration==1 && progress.stop_cause==PE_STOP_REQUESTED);
    }
    CHECK(pe_solver_save(stopped,&target)==PE_SOLVER_OK);
    resumed=pe_solver_create(&cfg,&deps);
    CHECK(resumed!=NULL);
    if (!resumed) goto done;
    CHECK(pe_solver_load(resumed,&source)==PE_SOLVER_OK);
    CHECK(pe_solver_run(resumed)==PE_SOLVER_OK);
    store=pe_solver_get_storage(resumed);
    storage=pe_solver_get_storage_instance(resumed);
    for (int k=0;k<used;++k) if (nodes[k].kind==0) {
        pe_infoset_id_t id=store->find(storage,(uint64_t)k+1);
        CHECK(id!=PE_INFOSET_ID_INVALID);
        if (id==PE_INFOSET_ID_INVALID) continue;
        for (int a=0;a<2;++a) {
            const double *v=store->values_const(storage,id,
                a?PE_VALUES_AVERAGE:PE_VALUES_REGRET,NULL);
            CHECK(v!=NULL);
            if (v) for (int slot=0;slot<4;++slot)
                CHECK(fabs(v[slot]-locked_history[k][a][slot])<1e-10);
        }
    }
done:
    stop_solver=NULL;
    pe_solver_destroy(stopped);pe_solver_destroy(resumed);remove(path);
}
int main(int argc,char **argv)
{
    pe_vector_game_t game={0};
    node *root=decision(0,0,0,0,10,0,0,-1,-1,"");
    for (int t=0;t<4;++t) for (int r=0;r<4;++r)
        for (int i=0;i<2;++i) for (int j=0;j<2;++j) {
            const char *cards[]={flop[0],flop[1],flop[2],turn[t],river[r]};
            node board={0};HandVal x,y;
            board.t=t;board.r=r;
            if (!compatible(&board,0,i,1,j,NULL)) continue;
            StdDeck_CardMask bm=mask(cards,5);
            int sx=StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&x);
            int sy=StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&y);
            CHECK(sx==0 && sy==0);
            if (sx || sy) return 1;
            share[t][r][i][j]=x>y?1:x<y?0:.5;
            CHECK(share[t][r][i][j]==oracle_share[t][r][i][j]);
        }
    game.root=root;game.player_count=2;game.combo_count=2;
    game.is_terminal=terminal;game.is_chance=chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=outcomes;game.chance_outcome_weight=weight;
    game.apply_chance=deal;game.terminal_values=values;game.combo_compatible=compatible;
    game.combo_available=available;game.chance_weight_denominator=denominator;
    int targets=0,legal=0;
    for (int k=0;k<used;++k) targets+=nodes[k].target;
    for (int t=0;t<4;++t) for (int r=0;r<4;++r)
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            legal+=compatible(&(node){.t=t,.r=r},0,i,1,j,NULL)>0;
    CHECK(targets==16);
    CHECK(legal==16);
    CHECK(fixture_digest()==UINT64_C(0x66b19c76dbe91abb));
    printf("fixture=%016" PRIx64 " nodes=%d targets=%d legal_pair_runouts=%d "
           "solver_values_use_combo_count_normalization\n",fixture_digest(),used,targets,legal);
    if (argc>1 && !strcmp(argv[1],"--solve")) {
        locked_history=calloc((size_t)used,sizeof(*locked_history));
        CHECK(locked_history!=NULL);
        if (!locked_history) return 1;
        double a=solve_profile(root,game,0),b=solve_profile(root,game,1);
        CHECK(isfinite(a) && isfinite(b));
        CHECK(fabs(root_check[0][0]-root_check[1][0])>.1);
        check_stop_resume(game);
        free(locked_history);locked_history=NULL;
        return failures?1:0;
    }
    CHECK(fabs(path_mass(game,0)-4.0/64)<1e-10);
    CHECK(fabs(path_mass(game,1))<1e-10);
    check_measurement(root,game,0);
    check_measurement(root,game,1);
    {
        const node *turn_node=root->child[0]->child[0]->child[0];
        const node *river_node=NULL;
        for (int k=0;k<used;++k)
            if (nodes[k].target && nodes[k].t==0 && nodes[k].r==2)
                river_node=&nodes[k];
        CHECK(river_node!=NULL);
        if (river_node)
            printf("conditional_check_through_turn_unlocked=%.9f "
                   "conditional_check_through_turn_locked=%.9f "
                   "selected_river_unlocked=%.9f selected_river_locked=%.9f BB\n",
                   conditional_value(turn_node,0),conditional_value(turn_node,1),
                   conditional_value(river_node,0),
                   conditional_value(river_node,1));
    }
    double a=run(root,game,0),b=run(root,game,1);
    CHECK(isfinite(a) && isfinite(b) && fabs(a-b)>1e-8);
    return failures?1:0;
}
