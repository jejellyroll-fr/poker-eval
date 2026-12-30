#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_ports.h>
#include <math.h>
#include <float.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int failures, invalid;
#define CHECK(c, msg) do { if (!(c)) { fprintf(stderr,"FAIL %s: %s\n",#c,msg); ++failures; } } while (0)
typedef struct { int action; } state;
static const state root={-1}, leaves[]={{0},{1}};
static int terminal(const void *s,void *u) { (void)u;return ((const state *)s)->action>=0; }
static int actor(const void *s,void *u) { (void)s;(void)u;return 0; }
static uint16_t actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint64_t key(const void *s,void *u) { (void)s;(void)u;return 1; }
static const void *step(const void *s,uint16_t a,void *u)
{ (void)s;(void)u;return a<2?&leaves[a]:NULL; }
static int prior(uint8_t p,pe_combo_id_t i,double *out,void *u)
{
    (void)u;
    if (p>=2 || i>=2) return -1;
    if (p==1 && i==1) {
        if (invalid==1) { *out=-1;return 0; }
        if (invalid==2) { *out=NAN;return 0; }
        if (invalid==3) return -1;
    }
    if (invalid==4 && p==1) { *out=0;return 0; }
    if (invalid==5 && p==1) { *out=DBL_MAX;return 0; }
    if (invalid==6 && p==0) { *out=DBL_MAX/2;return 0; }
    *out=p==0?(i?2.:1.):(i?1.:9.);
    return 0;
}
static int payoff(const void *s,const pe_reach_vec_t *reach,pe_value_vec_t *values,
                  uint8_t players,void *u)
{
    (void)u;
    if (players!=2) return -1;
    int a=((const state *)s)->action;
    double mass=reach[1].v[0]+reach[1].v[1];
    double value=mass>0?(reach[1].v[0]-reach[1].v[1])/mass:0;
    for (int i=0;i<2;++i) {
        values[0].v[i]=a?-value:value;
        values[1].v[i]=(a?1.:-1.)*(i?-1.:1.);
    }
    return 0;
}
static pe_vector_game_t game(void)
{
    pe_vector_game_t g={0};
    g.root=&root;g.player_count=2;g.combo_count=2;
    g.is_terminal=terminal;g.acting_player=actor;g.action_count=actions;
    g.infoset_key=key;g.apply_action=step;g.terminal_values=payoff;g.combo_prior=prior;
    return g;
}
static pe_solver_t *create(pe_vector_game_t *g,unsigned iterations)
{
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=1;cfg.problem.expected_actions=2;
    cfg.problem.expected_combos=2;cfg.max_iterations=iterations;
    deps.vector_game=g;deps.persist=pe_persist_checkpoint_ops();
    return pe_solver_create(&cfg,&deps);
}
static void check_values(pe_solver_t *s,int weighted)
{
    const pe_storage_ops_t *store=pe_solver_get_storage(s);
    void *storage=pe_solver_get_storage_instance(s);
    pe_infoset_id_t id=store->find(storage,1);
    CHECK(id!=PE_INFOSET_ID_INVALID,"root exists");
    if (id==PE_INFOSET_ID_INVALID) return;
    const double *reg=store->values_const(storage,id,PE_VALUES_REGRET,NULL);
    const double *avg=store->values_const(storage,id,PE_VALUES_AVERAGE,NULL);
    CHECK(reg && avg,"root values");
    if (!reg || !avg) return;
    const double expected_reg[]={8,8,-8,-8};
    const double expected_avg[]={.5,1,.5,1};
    for (int i=0;i<4;++i) {
        CHECK(fabs(reg[i]-(weighted?expected_reg[i]:0))<1e-10,"weighted regret");
        CHECK(fabs(avg[i]-(weighted?expected_avg[i]:.5))<1e-10,"weighted average");
    }
}
int main(void)
{
    pe_vector_game_t g=game();
    pe_solver_t *unit=create(&g,1),*weighted=create(&g,1),*resume=create(&g,2);
    pe_solver_t *wrong=create(&g,2),*fresh=create(&g,2),*bad=create(&g,1);
    const char *path="test_vector_weighted_priors.bin";
    pe_persist_target_t target={path,123,456,NULL,0,0};
    pe_persist_source_t source={path,123,456,NULL,0,NULL,0};
    CHECK(unit && weighted && resume && wrong && fresh && bad,"create solvers");
    if (!unit || !weighted || !resume || !wrong || !fresh || !bad) goto done;
    CHECK(pe_solver_set_weighted_priors(weighted,1)==PE_SOLVER_OK,"enable weights");
    CHECK(pe_solver_run(unit)==PE_SOLVER_OK,"unit solve");
    CHECK(pe_solver_run(weighted)==PE_SOLVER_OK,"weighted solve");
    check_values(unit,0);check_values(weighted,1);
    CHECK(pe_solver_set_weighted_priors(weighted,0)==PE_SOLVER_ERR_INVALID_STATE,
          "cannot change running history");
    CHECK(pe_solver_save(weighted,&target)==PE_SOLVER_OK,"save weighted");
    CHECK(pe_solver_load(wrong,&source)!=PE_SOLVER_OK,"reject unit resume");
    {
        pe_persist_source_t collision=source;
        collision.game_hash ^= UINT64_C(0x775052494f525331);
        CHECK(pe_solver_load(wrong,&collision)!=PE_SOLVER_OK,
              "distinct game hash cannot alias weighted mode");
    }
    CHECK(pe_solver_set_weighted_priors(resume,1)==PE_SOLVER_OK &&
          pe_solver_load(resume,&source)==PE_SOLVER_OK,"weighted resume");
    CHECK(pe_solver_set_weighted_priors(resume,0)==PE_SOLVER_ERR_INVALID_STATE,
          "cannot change loaded history");
    CHECK(pe_solver_run(resume)==PE_SOLVER_OK,"continue weighted");
    CHECK(pe_solver_set_weighted_priors(fresh,1)==PE_SOLVER_OK &&
          pe_solver_run(fresh)==PE_SOLVER_OK,"fresh weighted control");
    {
        const pe_storage_ops_t *a=pe_solver_get_storage(resume);
        const pe_storage_ops_t *b=pe_solver_get_storage(fresh);
        void *sa=pe_solver_get_storage_instance(resume),*sb=pe_solver_get_storage_instance(fresh);
        pe_infoset_id_t ia=a->find(sa,1),ib=b->find(sb,1);
        CHECK(ia!=PE_INFOSET_ID_INVALID && ib!=PE_INFOSET_ID_INVALID,"resumed root");
        if (ia!=PE_INFOSET_ID_INVALID && ib!=PE_INFOSET_ID_INVALID)
            for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
                size_t na=0,nb=0;
                const double *x=a->values_const(sa,ia,(pe_value_array_t)kind,&na);
                const double *y=b->values_const(sb,ib,(pe_value_array_t)kind,&nb);
                CHECK(x && y && na==nb && !memcmp(x,y,na*sizeof(double)),
                      "resumed weighted state matches fresh");
            }
    }
    for (invalid=1;invalid<=6;++invalid) {
        pe_traversal_ctx_t ctx={0};
        const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
        CHECK(pe_traversal_ctx_init(&ctx,&g)==0,"init context");
        CHECK(ops->begin_iteration(&ctx,1)==0,"begin context");
        CHECK(pe_traversal_set_root_priors(&ctx)!=0,"invalid prior rejected");
        for (int p=0;p<2;++p) for (int i=0;i<2;++i)
            CHECK(fabs(ctx.reach[p].v[i]-1.)<1e-10,"failed load is atomic");
        pe_traversal_ctx_destroy(&ctx);
    }
    {
        const pe_persist_ops_t *v2=pe_persist_checkpoint_ops_versioned(2);
        const pe_storage_ops_t *ops=pe_solver_get_storage(unit);
        void *storage=pe_solver_get_storage_instance(unit);
        pe_solver_t *old_unit=create(&g,2),*old_weighted=create(&g,2);
        pe_solver_config_t cfg=pe_solver_config_default();
        cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
        cfg.problem.expected_infosets=1;cfg.problem.expected_actions=2;
        cfg.problem.expected_combos=2;cfg.max_iterations=1;
        CHECK(v2 && v2->save(NULL,&(pe_persist_target_t){path,123,456,NULL,0,1},
                              &cfg,ops,storage,1)!=0,
              "old writer rejects weighted mode");
        CHECK(v2 && v2->save(NULL,&target,&cfg,ops,storage,1)==0,
              "write historical unit checkpoint");
        CHECK(old_unit && pe_solver_load(old_unit,&source)==PE_SOLVER_OK,
              "historical unit checkpoint loads");
        CHECK(old_weighted && pe_solver_set_weighted_priors(old_weighted,1)==PE_SOLVER_OK &&
              pe_solver_load(old_weighted,&source)!=PE_SOLVER_OK,
              "historical checkpoint cannot become weighted");
        {
            FILE *f=fopen(path,"wb");
            uint32_t version=1,reserved=0;
            uint64_t capacity=1,count=0,iteration=0;
            CHECK(f!=NULL,"open legacy fixture");
            if (f) {
                CHECK(fwrite("CFRCHKPT",1,8,f)==8 &&
                      fwrite(&version,sizeof(version),1,f)==1 &&
                      fwrite(&reserved,sizeof(reserved),1,f)==1 &&
                      fwrite(&capacity,sizeof(capacity),1,f)==1 &&
                      fwrite(&count,sizeof(count),1,f)==1 &&
                      fwrite(&iteration,sizeof(iteration),1,f)==1,
                      "write legacy fixture");
                fclose(f);
                CHECK(old_weighted && pe_solver_load(old_weighted,&source)!=PE_SOLVER_OK,
                      "legacy checkpoint cannot become weighted");
            }
        }
        pe_solver_destroy(old_unit);pe_solver_destroy(old_weighted);
    }
    invalid=2;
    CHECK(pe_solver_set_weighted_priors(bad,1)==PE_SOLVER_OK &&
          pe_solver_run(bad)==PE_SOLVER_ERR_EXECUTION,"invalid weights stop solve");
    g.combo_prior=NULL;
    {
        pe_solver_t *missing=create(&g,1);
        CHECK(missing && pe_solver_set_weighted_priors(missing,1)==PE_SOLVER_ERR_INVALID_CONFIG,
              "missing callback rejected");
        pe_solver_destroy(missing);
    }
done:
    pe_solver_destroy(unit);pe_solver_destroy(weighted);
    pe_solver_destroy(resume);pe_solver_destroy(wrong);
    pe_solver_destroy(fresh);pe_solver_destroy(bad);
    remove(path);
    return failures?1:0;
}
