/* AI-assisted synthetic restricted PLO4 control for #789. Uniform 2x2
 * disjoint ranges, restricted ordered public cards, no rake or raises.
 * Reference: research/node_lock_wave1/plo4_vector_control.py.
 */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;
#define CHECK(c, msg) do { if (!(c)) { fprintf(stderr,"FAIL %s:%d %s\n",__FILE__,__LINE__,msg); ++failures; } } while (0)
static const char *hands[2][2][4] = {
    {{"Kc","Kh","9c","9h"},{"Kd","Ad","Qd","Jc"}},
    {{"Ah","Qc","Jd","Tc"},{"3c","4h","7s","8h"}}
};
static const char *board[7] = {"Ks","9d","6d","2d","2s","3d","3s"};
static int card(const char *s)
{
    const char *ranks = "23456789TJQKA";
    const char *r = strchr(ranks,s[0]);
    const char *suits = "hdcs";
    const char *u = strchr(suits,s[1]);
    return r && u ? StdDeck_MAKE_CARD((int)(r-ranks), (int)(u-suits)) : -1;
}
static StdDeck_CardMask mask(const char **cards, int n)
{
    StdDeck_CardMask m;
    StdDeck_CardMask_RESET(m);
    for (int i=0;i<n;++i) StdDeck_CardMask_SET(m,card(cards[i]));
    return m;
}
typedef struct node {
    int kind, street, actor, t, r, winner, target;
    char history[32];
    double pot, spent[2];
    struct node *child[2];
} node;
static node nodes[50000];
static int used;
static double shares[2][2][2][2], lock_fold[2];
static int fail_terminal;
static node *alloc_node(void)
{
    if (used >= (int)(sizeof(nodes)/sizeof(nodes[0]))) { fprintf(stderr,"node overflow\n"); exit(2); }
    return &nodes[used++];
}
static node *build(int,int,int,double,double,double,double,int,int,const char *);
static node *close_street(int street,double pot,double a,double b,int t,int r,const char *hist)
{
    node *n;
    if (street == 2) {
        n=alloc_node(); n->kind=2; n->winner=-1; n->t=t; n->r=r;
        n->pot=pot; n->spent[0]=a; n->spent[1]=b; return n;
    }
    n=alloc_node(); n->kind=1; n->street=street;
    for (int k=0;k<2;++k)
        n->child[k]=build(street+1,0,0,0,pot,a,b,
                            street==0?k:t,street==1?k:r,hist);
    return n;
}
static node *build(int street,int actor,int checks,double owed,double pot,
                   double a,double b,int t,int r,const char *hist)
{
    node *n=alloc_node();
    char h[32];
    n->street=street; n->actor=actor; n->kind=0; n->t=t; n->r=r; n->winner=owed>0;
    snprintf(n->history,sizeof(n->history),"%s",hist);
    n->target=street==2 && t==0 && actor==0 && strcmp(hist,"CCCCCB")==0;
    snprintf(h,sizeof(h),"%s%c",hist,owed>0?'F':'C');
    if (owed>0) {
        node *fold=alloc_node(); fold->kind=2; fold->winner=1-actor;
        fold->pot=pot; fold->spent[0]=a; fold->spent[1]=b;
        n->child[0]=fold;
        snprintf(h,sizeof(h),"%sK",hist);
        n->child[1]=close_street(street,pot+owed,a+(actor==0?owed:0),
                                 b+(actor==1?owed:0),t,r,h);
    } else {
        n->child[0]=checks ? close_street(street,pot,a,b,t,r,h)
                           : build(street,1-actor,1,0,pot,a,b,t,r,h);
        snprintf(h,sizeof(h),"%sB",hist);
        n->child[1]=build(street,1-actor,0,pot,2*pot,
                          a+(actor==0?pot:0),b+(actor==1?pot:0),t,r,h);
    }
    return n;
}
static int isterm(const void *s,void *u) { (void)u; return ((const node*)s)->kind==2; }
static int ischance(const void *s,void *u) { (void)u; return ((const node*)s)->kind==1; }
static uint16_t count(const void *s,void *u) { (void)s;(void)u;return 2; }
static double weight(const void *s,uint16_t a,void *u) { (void)s;(void)a;(void)u;return 1; }
static const void *step(const void *s,uint16_t a,void *u)
{ (void)u;return a<2?((const node*)s)->child[a]:NULL; }
static const void *chance_step(const void *s,int a,void *u) { return a>=0 && a<2 ? step(s,(uint16_t)a,u) : NULL; }
static int actor(const void *s,void *u) { (void)u;return ((const node*)s)->actor; }
static uint64_t key(const void *s,void *u) { (void)u;return (uint64_t)(((const node*)s)-nodes)+1; }
static int policy(const void *s,uint64_t k,uint16_t a,pe_value_vec_t *v,void *u)
{
    const node *n=s; (void)k;(void)u;
    for (int i=0;i<2;++i) {
        double p=n->target?.123:(n->actor==0||n->actor==1 ?
          /* Facing a bet is identifiable by unequal contributions within
             this street, so store its indicator in winner at decisions. */
          (n->winner ? (i==0?.4:.6) : (i==0?.25:.75)) : 0);
        v->v[i]=a==0?p:1-p;
    }
    return 0;
}
/* The evaluator reads callbacks only, so supply the intended stored
   policy separately when measuring the locked profile. */
static int evaluated_policy(const void *s,uint64_t k,uint16_t a,pe_value_vec_t *v,void *u)
{
    const node *n=s;
    if (!n->target) return policy(s,k,a,v,u);
    for (int i=0;i<2;++i) v->v[i]=a==0?lock_fold[i]:1-lock_fold[i];
    return 0;
}
static int compatible(const void *s,uint8_t p,pe_combo_id_t i,uint8_t q,pe_combo_id_t j,void *u)
{ (void)s;(void)p;(void)i;(void)q;(void)j;(void)u;return 1; }
/* Evaluation seeds both independent ranges; the evaluator divides by
 * combo_count once, so scale each prior by 1/sqrt(combo_count). */
static int prior(uint8_t p,pe_combo_id_t i,double *w,void *u)
{ (void)p;(void)i;(void)u;*w=sqrt(.5);return 0; }

static int training_prior(uint8_t p,pe_combo_id_t i,double *w,void *u)
{
    (void)u;
    if (p>=2 || i>=2) return -1;
    *w=p==0?(i?2.:1.):(i?1.:9.);
    return 0;
}

/* Independent fixed-uniform continuation for one concrete private pair. */
static double uniform_pair_value(const node *n,int i,int j)
{
    if (n->kind==2) {
        double share=n->winner>=0?(n->winner==0?1.:0.):shares[n->t][n->r][i][j];
        return share*n->pot-n->spent[0]-5.;
    }
    return .5*(uniform_pair_value(n->child[0],i,j)+uniform_pair_value(n->child[1],i,j));
}

static void check_weighted_plo4_root(pe_vector_game_t game)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    void *storage=NULL;
    const node *root=game.root;
    game.strategy=NULL;
    game.combo_prior=training_prior;
    if (store->create(&storage,128) || !storage) { CHECK(0,"weighted storage");return; }
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0 &&
          pe_traversal_ctx_set_storage(&ctx,store,storage)==0,"weighted context");
    CHECK(ops->begin_iteration(&ctx,1)==0 && pe_traversal_set_root_priors(&ctx)==0 &&
          ops->run_iteration(&ctx,&batch)==0,"weighted PLO4 traversal");
    pe_infoset_id_t root_id=store->find(storage,key(root,NULL));
    int found=0;
    for (size_t g=0;g<batch.soa.group_count;++g) {
        pe_update_group_t group=batch.soa.groups[g];
        if (group.infoset!=root_id) continue;
        found=1;
        for (int i=0;i<2;++i) {
            double q0=0,q1=0;
            for (int j=0;j<2;++j) {
                double w=j?1.:9.;
                q0+=w*uniform_pair_value(root->child[0],i,j);
                q1+=w*uniform_pair_value(root->child[1],i,j);
            }
            const double *delta=batch.soa.deltas+group.offset;
            CHECK(fabs(delta[i]-(q0-q1)/2)<1e-8 &&
                  fabs(delta[2+i]-(q1-q0)/2)<1e-8,"weighted PLO4 root regret");
            const double *avg=batch.soa.average_deltas+group.offset;
            CHECK(fabs(avg[i]-(i?1.:.5))<1e-8,"weighted PLO4 root average");
        }
    }
    CHECK(found,"weighted PLO4 root group");
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    store->destroy(storage);
}
static int terminal(const void *s,const pe_reach_vec_t *reach,pe_value_vec_t *v,
                    uint8_t players,void *u)
{
    const node *n=s; (void)u;
    if (players!=2 || fail_terminal) return -1;
    for (int p=0;p<2;++p) for (int i=0;i<2;++i) {
        double mass=0,val=0;
        for (int j=0;j<2;++j) {
            double w=reach[1-p].v[j];
            double share=n->winner>=0 ? (n->winner==0?1:0)
                : shares[n->t][n->r][p==0?i:j][p==0?j:i];
            double x=share*n->pot-n->spent[0]-5;
            mass+=w; val+=w*(p==0?x:-x);
        }
        v[p].v[i]=mass>0?val/mass:0;
    }
    return 0;
}

static int set_locks(const pe_storage_ops_t *store, void *storage, double a, double b)
{
    lock_fold[0]=a; lock_fold[1]=b;
    for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,2,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        if (!v) return -1;
        v[0]=a; v[1]=b; v[2]=1-a; v[3]=1-b;
        if (store->set_flags(storage,id,PE_INFOSET_LOCKED,0)) return -1;
    }
    return 0;
}

static int iterate_game(pe_vector_game_t game, const pe_storage_ops_t *store,
                        void *storage, unsigned iteration)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    int rc=-1;
    if (pe_traversal_ctx_init(&ctx,&game) || pe_traversal_ctx_set_storage(&ctx,store,storage))
        goto done;
    if (ops->begin_iteration(&ctx,iteration) || ops->run_iteration(&ctx,&batch) ||
        ops->end_iteration(&ctx,iteration)) goto done;
    for (size_t j=0;j<batch.soa.group_count;++j) {
        pe_update_group_t g=batch.soa.groups[j];
        size_t count=(size_t)g.actions*g.combos;
        double *v=store->values(storage,g.infoset,PE_VALUES_REGRET,NULL);
        if (!v) goto done;
        for (size_t k=0;k<count;++k) v[k]+=batch.soa.deltas[g.offset+k];
        v=store->values(storage,g.infoset,PE_VALUES_AVERAGE,NULL);
        if (!v) goto done;
        for (size_t k=0;k<count;++k) v[k]+=batch.soa.average_deltas[g.offset+k];
    }
    rc=0;
done:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    return rc;
}

static int vector_snapshot(const pe_storage_ops_t *store, void *storage, uint64_t k, double out[8])
{
    pe_infoset_id_t id=store->find(storage,k);
    if (id==PE_INFOSET_ID_INVALID) return -1;
    const double *v=store->values_const(storage,id,PE_VALUES_REGRET,NULL);
    if (!v) return -1;
    memcpy(out,v,4*sizeof(double));
    v=store->values_const(storage,id,PE_VALUES_AVERAGE,NULL);
    if (!v) return -1;
    memcpy(out+4,v,4*sizeof(double));
    return 0;
}

static void reset_history(const pe_storage_ops_t *store, void *storage)
{
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        pe_infoset_id_t id=store->find(storage,(uint64_t)i+1);
        if (id==PE_INFOSET_ID_INVALID) continue;
        double *v=store->values(storage,id,PE_VALUES_REGRET,NULL);
        CHECK(v!=NULL,"reset regret");
        if (v) memset(v,0,4*sizeof(double));
        v=store->values(storage,id,PE_VALUES_AVERAGE,NULL);
        CHECK(v!=NULL,"reset average");
        if (v) memset(v,0,4*sizeof(double));
    }
}

static int solve_iterations(pe_vector_game_t game, const pe_storage_ops_t *store,
                            void *storage, unsigned first, unsigned count)
{
    for (unsigned i=0;i<count;++i)
        if (iterate_game(game,store,storage,first+i)) return -1;
    return 0;
}

static void check_lifecycle(pe_vector_game_t game)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_persist_ops_t *persist=pe_persist_checkpoint_ops();
    const char *path="test_plo4_multistreet_vector_checkpoint.bin";
    pe_persist_target_t target={path,789u,2u,NULL,0u};
    pe_persist_source_t source={path,789u,2u,NULL,0u,NULL};
    pe_solver_config_t config=pe_solver_config_default();
    void *base=NULL,*scenario=NULL,*fresh=NULL,*restored=NULL;
    double before[8]={0}, after[8]={0}, other[8]={0};
    uint64_t root=key(game.root,NULL), river=0, iteration=0;
    for (int i=0;i<used && !river;++i)
        if (nodes[i].kind==0 && nodes[i].street==2) river=(uint64_t)i+1;
    CHECK(river!=0,"river root");
    if (store->create(&base,128) || store->create(&scenario,128) ||
        store->create(&fresh,128) || store->create(&restored,128)) {
        CHECK(0,"create lifecycle stores"); goto done;
    }
    CHECK(set_locks(store,base,.5,.5)==0,"baseline locks");
    CHECK(solve_iterations(game,store,base,1,8)==0,"baseline solve");
    CHECK(vector_snapshot(store,base,root,before)==0,"baseline snapshot");
    CHECK(persist->save(NULL,&target,&config,store,base,8)==0,"baseline save");
    CHECK(persist->load(NULL,&source,&config,store,scenario,&iteration)==0 && iteration==8,
          "isolated scenario load");
    CHECK(set_locks(store,scenario,.8,.2)==0,"scenario locks");
    CHECK(vector_snapshot(store,scenario,root,after)==0,"ancestor snapshot");
    {
        pe_vector_game_t river_game=game;
        river_game.root=&nodes[river-1];
        CHECK(iterate_game(river_game,store,scenario,9)==0,"river-only iteration");
        CHECK(vector_snapshot(store,scenario,root,other)==0 &&
              memcmp(after,other,sizeof(after))==0,"river-only changed root");
    }
    reset_history(store,scenario);
    CHECK(set_locks(store,fresh,.8,.2)==0,"clean locks");
    CHECK(solve_iterations(game,store,scenario,1,8)==0 &&
          solve_iterations(game,store,fresh,1,8)==0,"flop re-solve and clean solve");
    CHECK(vector_snapshot(store,scenario,root,after)==0 && vector_snapshot(store,fresh,root,other)==0 &&
          memcmp(after,other,sizeof(after))==0,"clean rerun differs");
    CHECK(fabs(after[0])+fabs(after[1])+fabs(after[2])+fabs(after[3])>1e-12,
          "unlocked root did not update");
    CHECK(fabs(before[0]-after[0])+fabs(before[1]-after[1])+
          fabs(before[2]-after[2])+fabs(before[3]-after[3])>1e-8,
          "changed lock did not propagate to root regrets");
    CHECK(vector_snapshot(store,base,root,after)==0 && memcmp(before,after,sizeof(before))==0,
          "baseline changed");
    for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
        CHECK(vector_snapshot(store,scenario,(uint64_t)i+1,after)==0,"locked snapshot");
        for (int k=0;k<4;++k) CHECK(fabs(after[k])<1e-12,"locked regret");
    }
    CHECK(persist->save(NULL,&target,&config,store,scenario,8)==0,"scenario save");
    CHECK(persist->load(NULL,&source,&config,store,restored,&iteration)==0 && iteration==8,
          "scenario reload");
    CHECK(iterate_game(game,store,scenario,9)==0 &&
          iterate_game(game,store,restored,9)==0,"resume iteration");
    CHECK(vector_snapshot(store,scenario,root,after)==0 && vector_snapshot(store,restored,root,other)==0 &&
          memcmp(after,other,sizeof(after))==0,"resumed root differs");
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        uint64_t k=(uint64_t)i+1;
        CHECK(vector_snapshot(store,scenario,k,after)==0 && vector_snapshot(store,restored,k,other)==0 &&
              memcmp(after,other,sizeof(after))==0,"resumed information set differs");
    }
    {
        pe_traversal_ctx_t ctx={0};
        pe_update_batch_t batch={0};
        const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
        CHECK(pe_traversal_ctx_init(&ctx,&game)==0,"cancel context");
        if (ctx.initialized) {
            CHECK(pe_traversal_ctx_set_storage(&ctx,store,restored)==0,"cancel storage");
            fail_terminal=1;
            CHECK(ops->begin_iteration(&ctx,10)==0 && ops->run_iteration(&ctx,&batch)!=0,
                  "terminal failure ignored");
            fail_terminal=0;
            CHECK(vector_snapshot(store,scenario,root,other)==0 && vector_snapshot(store,restored,root,after)==0 &&
                  memcmp(after,other,sizeof(after))==0,"partial updates applied");
        }
        pe_update_batch_destroy(&batch);
        pe_traversal_ctx_destroy(&ctx);
    }
done:
    if (base) store->destroy(base);
    if (scenario) store->destroy(scenario);
    if (fresh) store->destroy(fresh);
    if (restored) store->destroy(restored);
    remove(path);
}
static int solver_average_policy(const void *state,uint64_t k,uint16_t action,
                                 pe_value_vec_t *out,void *user)
{
    pe_solver_t *solver=user;
    const pe_storage_ops_t *store=pe_solver_get_storage(solver);
    void *storage=pe_solver_get_storage_instance(solver);
    pe_infoset_id_t id=store->find(storage,k);
    const double *v=NULL;
    if (id!=PE_INFOSET_ID_INVALID) {
        uint8_t flags=0;
        if (store->get_flags(storage,id,&flags)) return -1;
        v=store->values_const(storage,id,(flags & PE_INFOSET_LOCKED)
                              ? PE_VALUES_LOCKED : PE_VALUES_AVERAGE,NULL);
    }
    (void)state;
    for (int i=0;i<2;++i) {
        double sum=v ? v[i]+v[2+i] : 0;
        out->v[i]=sum>0 ? v[action*2+i]/sum : .5;
    }
    return 0;
}

static void check_solver_lifecycle(pe_vector_game_t game)
{
    const char *path="test_plo4_solver_lifecycle.bin";
    pe_persist_target_t target={path,790u,2u,NULL,0u};
    pe_persist_source_t source={path,790u,2u,NULL,0u,NULL};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    pe_solver_t *base=NULL,*scenario=NULL,*resumed=NULL,*fresh=NULL,*failed=NULL;
    double before[8]={0}, after[8]={0}, other[8]={0};
    uint64_t root=key(game.root,NULL);
    game.strategy=NULL;
    deps.vector_game=&game;
    deps.persist=pe_persist_checkpoint_ops();
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=(unsigned)used;
    cfg.problem.expected_actions=2u;
    cfg.problem.expected_combos=2u;
    cfg.max_iterations=8u;
    base=pe_solver_create(&cfg,&deps);
    scenario=pe_solver_create(&cfg,&deps);
    CHECK(base && scenario,"create native solvers");
    if (!base || !scenario) goto done;
    CHECK(set_locks(pe_solver_get_storage(base),pe_solver_get_storage_instance(base),.5,.5)==0,
          "native baseline lock");
    CHECK(pe_solver_run(base)==PE_SOLVER_OK,"native baseline solve");
    CHECK(vector_snapshot(pe_solver_get_storage(base),pe_solver_get_storage_instance(base),root,before)==0,
          "native baseline snapshot");
    CHECK(set_locks(pe_solver_get_storage(scenario),pe_solver_get_storage_instance(scenario),.8,.2)==0,
          "native scenario lock");
    CHECK(pe_solver_run(scenario)==PE_SOLVER_OK,"native scenario solve");
    CHECK(vector_snapshot(pe_solver_get_storage(scenario),pe_solver_get_storage_instance(scenario),root,after)==0,
          "native scenario snapshot");
    CHECK(fabs(before[0]-after[0])+fabs(before[1]-after[1])+
          fabs(before[2]-after[2])+fabs(before[3]-after[3])>1e-8,
          "native lock did not propagate to root");
    for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
        CHECK(vector_snapshot(pe_solver_get_storage(scenario),pe_solver_get_storage_instance(scenario),
                       (uint64_t)i+1,other)==0,"native locked snapshot");
        for (int k=0;k<4;++k) CHECK(fabs(other[k])<1e-12,"native locked regret");
    }
    CHECK(pe_solver_save(scenario,&target)==PE_SOLVER_OK,"native scenario save");
    cfg.max_iterations=9u;
    resumed=pe_solver_create(&cfg,&deps);
    fresh=pe_solver_create(&cfg,&deps);
    CHECK(resumed && fresh,"create native resume controls");
    if (!resumed || !fresh) goto done;
    CHECK(pe_solver_load(resumed,&source)==PE_SOLVER_OK,"native scenario load");
    CHECK(set_locks(pe_solver_get_storage(fresh),pe_solver_get_storage_instance(fresh),.8,.2)==0,
          "native fresh lock");
    CHECK(pe_solver_run(resumed)==PE_SOLVER_OK && pe_solver_run(fresh)==PE_SOLVER_OK,
          "native resumed and fresh solve");
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        uint64_t k=(uint64_t)i+1;
        CHECK(vector_snapshot(pe_solver_get_storage(resumed),pe_solver_get_storage_instance(resumed),k,after)==0 &&
              vector_snapshot(pe_solver_get_storage(fresh),pe_solver_get_storage_instance(fresh),k,other)==0 &&
              memcmp(after,other,sizeof(after))==0,"native resumed state differs");
    }
    failed=pe_solver_create(&cfg,&deps);
    CHECK(failed!=NULL,"create native failure control");
    if (failed) {
        pe_progress_t progress={0};
        CHECK(pe_solver_load(failed,&source)==PE_SOLVER_OK,"load native failure control");
        fail_terminal=1;
        pe_solver_status_t status=pe_solver_run(failed);
        fail_terminal=0;
        CHECK(status==PE_SOLVER_ERR_EXECUTION,"native traversal failure ignored");
        CHECK(pe_solver_progress(failed,&progress)==PE_SOLVER_OK && progress.iteration==8u,
              "failed native iteration advanced");
        for (int i=0;i<used;++i) if (nodes[i].kind==0) {
            uint64_t k=(uint64_t)i+1;
            CHECK(vector_snapshot(pe_solver_get_storage(failed),pe_solver_get_storage_instance(failed),k,after)==0 &&
                  vector_snapshot(pe_solver_get_storage(scenario),pe_solver_get_storage_instance(scenario),k,other)==0 &&
                  memcmp(after,other,sizeof(after))==0,"failed native iteration changed state");
        }
    }
    CHECK(vector_snapshot(pe_solver_get_storage(base),pe_solver_get_storage_instance(base),root,after)==0 &&
          memcmp(before,after,sizeof(before))==0,"native baseline changed");
    {
        pe_solver_t *converged;
        pe_exploitability_vector_result_t ev={0};
        pe_best_response_vector_config_t br=pe_best_response_vector_config_default();
        pe_vector_game_t evaluated=game;
        cfg.max_iterations=4096u;
        converged=pe_solver_create(&cfg,&deps);
        CHECK(converged!=NULL,"create native convergence control");
        if (converged) {
            CHECK(set_locks(pe_solver_get_storage(converged),pe_solver_get_storage_instance(converged),
                            .8,.2)==0,"native convergence lock");
            CHECK(pe_solver_run(converged)==PE_SOLVER_OK,"native convergence solve");
            evaluated.strategy=solver_average_policy;
            evaluated.user=converged;
            CHECK(pe_exploitability_vector(&evaluated,&br,&ev)==PE_SOLVER_OK,"native policy evaluation");
            fprintf(stderr,"native locked policy value %.12f\n",ev.policy_value[0]);
            /* Independent sequence-form B value is 5 BB. This checks policy
             * value only, and does not certify the constrained deviation gap. */
            CHECK(fabs(ev.policy_value[0]-5.0)<.02,"native locked value differs from sequence-form optimum");
            pe_solver_destroy(converged);
        }
    }
done:
    pe_solver_destroy(base); pe_solver_destroy(scenario);
    pe_solver_destroy(resumed); pe_solver_destroy(fresh); pe_solver_destroy(failed);
    remove(path);
}
#ifndef PE_WAVE1_EMBEDDED
int main(void)
{
    pe_vector_game_t game={0};
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_best_response_vector_config_t cfg=pe_best_response_vector_config_default();
    void *storage=NULL;
    for (int t=0;t<2;++t) for (int r=0;r<2;++r) {
        const char *b[]={board[0],board[1],board[2],board[3+t],board[5+r]};
        StdDeck_CardMask bm=mask(b,5);
        for (int i=0;i<2;++i) for (int j=0;j<2;++j) {
            HandVal x=0,y=0;
            int xrc=StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&x);
            int yrc=StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&y);
            CHECK(xrc==0 && yrc==0,"Omaha evaluation");
            if (xrc!=0 || yrc!=0) return 1;
            shares[t][r][i][j]=x>y?1:x<y?0:.5;
        }
    }
    /* Build public tree. Each history has its own node and infoset key. */
    node *root=build(0,0,0,0,10,0,0,0,0,"");
    game.root=root; game.player_count=2; game.combo_count=2;
    game.is_chance=ischance; game.chance_outcome_count=count;
    game.chance_outcome_weight=weight; game.apply_chance=chance_step;
    game.is_terminal=isterm; game.acting_player=actor; game.action_count=count;
    game.infoset_key=key; game.apply_action=step; game.strategy=policy;
    game.terminal_values=terminal; game.combo_compatible=compatible; game.combo_prior=prior;
    check_weighted_plo4_root(game);
    CHECK(store->create(&storage,128)==0,"storage create");
    if (!storage) return 1;
    for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,2,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        CHECK(v!=NULL,"lock allocation");
        if (v) CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0,"lock flag");
    }
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0,"context init");
    CHECK(pe_traversal_ctx_set_storage(&ctx,store,storage)==0,"storage attach");
    /* Root traversal deltas are scaled by the two equally weighted opponent
     * combos, so their action differences are compared with 2 * qdiff.
     * Third case fixes different probabilities for each private combo.
     * Exact independent values come from plo4_vector_control.evaluate. */
    const double folds[][2]={{.5,.5},{.8,.8},{.8,.2}};
    const double expected[]={15.83603515625,15.77451171875,15.8931640625};
    const double qdiff[3][2]={{26.190625-20.844140625,11.56328125-5.236328125},
                             {26.190625-20.8265625,11.56328125-5.078125},
                             {3433.0/640,987.0/160}};
    for (int run=0;run<3;++run) {
        lock_fold[0]=folds[run][0]; lock_fold[1]=folds[run][1];
        for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
            pe_infoset_id_t id=store->find(storage,(uint64_t)i+1);
            double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
            if (v) {for (int h=0;h<2;++h) { v[h]=lock_fold[h]; v[2+h]=1-lock_fold[h]; }}
        }
        pe_update_batch_clear(&batch);
        CHECK(ops->begin_iteration(&ctx,run+1)==0 && ops->run_iteration(&ctx,&batch)==0,"traversal");
        pe_infoset_id_t rid=store->find(storage,key(root,NULL));
        int found=0, locked=0;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g]; uint64_t k=0;
            store->key_at(storage,group.infoset,&k);
            const double *d=batch.soa.deltas+group.offset;
            if (group.infoset==rid) {
                found=1;
                for (int i=0;i<2;++i)
                    {
                    if (fabs((d[2+i]-d[i])-2*qdiff[run][i])>=1e-8)
                        fprintf(stderr,"run %d hand %d got %.12f expected %.12f\n",
                                run,i,d[2+i]-d[i],2*qdiff[run][i]);
                    CHECK(fabs((d[2+i]-d[i])-2*qdiff[run][i])<1e-8,"root action gap");
                }
            }
            if (k && k<=(uint64_t)used && nodes[k-1].target) {
                ++locked;
                for (int i=0;i<4;++i) CHECK(fabs(d[i])<1e-12,"locked regret");
            }
        }
        CHECK(found && locked==2,"root and targeted infosets");
        CHECK(ops->end_iteration(&ctx,run+1)==0,"end");
        pe_exploitability_vector_result_t ev={0};
        pe_vector_game_t evaluated=game;
        evaluated.strategy=evaluated_policy;
        CHECK(pe_exploitability_vector(&evaluated,&cfg,&ev)==PE_SOLVER_OK,"evaluate policy");
        CHECK(fabs(ev.policy_value[0]-expected[run])<1e-8,"independent root EV");
        /* Exact legal responses from plo4_best_response.py. The opponent's
         * private hand is hidden when each action is selected. */
        CHECK(ev.converged,"best response convergence");
        CHECK(fabs(ev.br_value[0]-383.0/8)<1e-8,"independent OOP best response");
        CHECK(fabs(ev.br_value[1]+5409.0/1600)<1e-8,"independent IP best response");
        printf("lock %.1f/%.1f root %.12f\n",lock_fold[0],lock_fold[1],ev.policy_value[0]);
    }
    check_lifecycle(game);
    check_solver_lifecycle(game);
    pe_update_batch_destroy(&batch); pe_traversal_ctx_destroy(&ctx); store->destroy(storage);
    return failures?1:0;
}
#endif
