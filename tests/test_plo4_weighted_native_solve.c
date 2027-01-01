/* Native CFR+ on a restricted, weighted PLO4 public-card game.
 * The independent evaluator sums hidden opponent hands before maximising.
 */
#define PE_WEIGHTED_NATIVE_EMBEDDED
#include "test_plo4_weighted_native_full.c"
#include "plo4_weighted_solve_expected.h"

static int turns[2], rivers[2];
static const pe_storage_ops_t *storage_ops;
static void *storage;
static int lock_enabled;

static int find_card(const char *name)
{
    for (int i=0;i<49;++i) if (!strcmp(cards[i],name)) return i;
    return -1;
}
static uint16_t two_outcomes(const void *s,void *u)
{ (void)s;(void)u;return 2; }
static double unit_weight(const void *s,uint16_t o,void *u)
{ (void)s;(void)u;return o<2?1.:0.; }
static double two_denominator(const void *s,void *u)
{ (void)s;(void)u;return 2.; }
static const void *two_deal(const void *ptr,int o,void *u)
{
    const state *s=ptr;(void)u;
    if (o<0 || o>=2) return NULL;
    return get(s->node->child[0],s->node->street==0?turns[o]:s->t,
               s->node->street==1?rivers[o]:s->r);
}
static int fixed(const tree_node *n,int t)
{ return lock_enabled && n->target && t==turns[0]; }

static void probabilities(const tree_node *n,int t,int r,int hand,double p[2])
{
    if (fixed(n,t)) { p[0]=folds[hand];p[1]=1-p[0];return; }
    const state *s=get(&tree[n-tree],t,r);
    pe_infoset_id_t id=storage_ops->find(storage,key(s,NULL));
    const double *avg=id==PE_INFOSET_ID_INVALID?NULL:
        storage_ops->values_const(storage,id,PE_VALUES_AVERAGE,NULL);
    double sum=avg?avg[hand]+avg[4+hand]:0.;
    p[0]=sum>0?avg[hand]/sum:.5;p[1]=1-p[0];
}

/* Opponent weights include private priors, blockers and its action reach.
 * Chance is uniform because all four selected cards are outside both ranges.
 */
static double evaluate(tree_node *n,int t,int r,int hero,int hand,
                       const double w[4],int response,int constrained)
{
    if (n->kind==2) {
        double v=0;
        for (int j=0;j<4;++j) if (w[j]>0) {
            double sh=n->winner>=0?(n->winner==0?1.:0.):
                shares[t][r][hero?j:hand][hero?hand:j];
            double x=sh*n->pot-n->spent[0]-5.;
            v+=w[j]*(hero?-x:x);
        }
        return v;
    }
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<2;++k)
            v+=.5*evaluate(n->child[0],n->street==0?turns[k]:t,
                           n->street==1?rivers[k]:r,hero,hand,w,response,constrained);
        return v;
    }
    if (n->actor==hero) {
        double a=evaluate(n->child[0],t,r,hero,hand,w,response,constrained);
        double b=evaluate(n->child[1],t,r,hero,hand,w,response,constrained);
        if (response && !(constrained && hero==0 && fixed(n,t))) return fmax(a,b);
        double p[2];probabilities(n,t,r,hand,p);
        return p[0]*a+p[1]*b;
    }
    double v=0;
    for (int a=0;a<2;++a) {
        double next[4];
        for (int j=0;j<4;++j) {
            double p[2];probabilities(n,t,r,j,p);
            next[j]=w[j]*p[a];
        }
        v+=evaluate(n->child[a],t,r,hero,hand,next,response,constrained);
    }
    return v;
}
static double measure(tree_node *root,int hero,int response,int constrained)
{
    state initial={root,-1,-1};
    double total=0,v=0;
    for (int h=0;h<4;++h) {
        double w[4]={0};
        for (int j=0;j<4;++j) if (compatible(&initial,(uint8_t)hero,(pe_combo_id_t)h,(uint8_t)(1-hero),(pe_combo_id_t)j,NULL)==1) {
            w[j]=priors[1-hero][j];
            total+=priors[hero][h]*w[j];
        }
        v+=priors[hero][h]*evaluate(root,-1,-1,hero,h,w,response,constrained);
    }
    return v/total;
}
static int solve_native(pe_vector_game_t game,tree_node *root,int locked)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};pe_update_batch_t batch={0};
    int ok=0,iter=0;double gap[2]={0};
    lock_enabled=locked;
    storage_ops=pe_storage_ram_ops();storage=NULL;
    if (storage_ops->create(&storage,128) || !storage) return 1;
    if (locked) for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<2;++r) {
            const state *s=get(&tree[k],turns[0],rivers[r]);
            pe_infoset_id_t id=storage_ops->resolve(storage,key(s,NULL),2,4,PE_STREET_UNKNOWN);
            double *v=storage_ops->values(storage,id,PE_VALUES_LOCKED,NULL);
            if (!v) goto done;
            for (int h=0;h<4;++h) { v[h]=folds[h];v[4+h]=1-folds[h]; }
            if (storage_ops->set_flags(storage,id,PE_INFOSET_LOCKED,0)) goto done;
        }
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,storage_ops,storage)) goto done;
    for (iter=1;iter<=5000;++iter) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(&ctx,iter) || pe_traversal_set_root_priors(&ctx) ||
            ops->run_iteration(&ctx,&batch) || ops->end_iteration(&ctx,iter)) goto done;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            double *reg=storage_ops->values(storage,group.infoset,PE_VALUES_REGRET,NULL);
            double *avg=storage_ops->values(storage,group.infoset,PE_VALUES_AVERAGE,NULL);
            if (!reg || !avg || group.actions!=2 || group.combos!=4) goto done;
            for (int k=0;k<8;++k) {
                reg[k]=fmax(0,reg[k]+batch.soa.deltas[group.offset+k]);
                avg[k]+=batch.soa.average_deltas[group.offset+k];
            }
        }
        if (iter%25==0) {
            for (int p=0;p<2;++p)
                gap[p]=measure(root,p,1,1)-measure(root,p,0,1);
            if (gap[0]<=.05 && gap[1]<=.05 && gap[0]>=-1e-8 && gap[1]>=-1e-8) {
                ok=1;break;
            }
        }
    }
    if (ok) {
        double ev=measure(root,0,0,0), free_gain=measure(root,0,1,0)-ev;
        printf("weighted restricted mode %s iterations %d EV %.9f gaps %.9f %.9f free gain %.9f\n",
               locked?"B":"A",iter,ev,gap[0],gap[1],free_gain);
        CHECK(isfinite(ev) && free_gain>=-1e-8);
        CHECK(fabs(ev-expected_solve_ev[locked])<=.05);
        if (locked) CHECK(free_gain>gap[0]+.1);
        if (!locked) CHECK(fabs(free_gain-gap[0])<1e-8);
    }
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);
    storage_ops->destroy(storage);storage=NULL;
    return ok?0:1;
}

static int advance_native(pe_vector_game_t game,void *store,unsigned iteration)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    int rc=-1;
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,storage_ops,store) ||
        ops->begin_iteration(&ctx,iteration) || pe_traversal_set_root_priors(&ctx) ||
        ops->run_iteration(&ctx,&batch) || ops->end_iteration(&ctx,iteration)) goto done;
    for (size_t j=0;j<batch.soa.group_count;++j) {
        pe_update_group_t g=batch.soa.groups[j];
        size_t count=(size_t)g.actions*g.combos;
        double *reg=storage_ops->values(store,g.infoset,PE_VALUES_REGRET,NULL);
        double *avg=storage_ops->values(store,g.infoset,PE_VALUES_AVERAGE,NULL);
        if (!reg || !avg) goto done;
        for (size_t k=0;k<count;++k) {
            reg[k]=fmax(0,reg[k]+batch.soa.deltas[g.offset+k]);
            avg[k]+=batch.soa.average_deltas[g.offset+k];
        }
    }
    rc=0;
done:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    return rc;
}

static void check_weighted_lifecycle(pe_vector_game_t game)
{
    void *scenario=NULL,*fresh=NULL;
    pe_traversal_ctx_t ctx={0};
    const pe_storage_ops_t *store=storage_ops;
    uint64_t targets[2]={0};
    double policy[8]={.8,.2,.6,.4,.2,.8,.4,.6}, saved[8], zero[8]={0};
    for (int k=0;k<used;++k) if (tree[k].target) {
        for (int r=0;r<2;++r) targets[r]=key(get(&tree[k],turns[0],rivers[r]),NULL);
        break;
    }
    CHECK(targets[0] && targets[1] && targets[0]!=targets[1]);
    if (!targets[0] || !targets[1] || store->create(&scenario,128) ||
        store->create(&fresh,128)) { CHECK(0); goto done; }
    CHECK(advance_native(game,scenario,1)==0 && advance_native(game,scenario,2)==0);
    uint64_t root_key=key(game.root,NULL);
    pe_infoset_id_t root_id=store->find(scenario,root_key);
    CHECK(root_id!=PE_INFOSET_ID_INVALID);
    if (root_id==PE_INFOSET_ID_INVALID) goto done;
    const double *avg=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(avg!=NULL);
    if (!avg) goto done;
    memcpy(saved,avg,sizeof(saved));
    pe_vector_game_t river=game;
    for (int k=0;k<used;++k) if (tree[k].target) {
        river.root=get(&tree[k],turns[0],rivers[0]); break;
    }
    CHECK(advance_native(river,scenario,3)==0);
    avg=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(avg && !memcmp(saved,avg,sizeof(saved)));
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store,scenario)) { CHECK(0); goto done; }
    for (int r=0;r<2;++r) {
        CHECK(pe_traversal_set_lock_and_reset(&ctx,targets[r],policy,8)==0);
        pe_infoset_id_t id=store->resolve(fresh,targets[r],2,4,PE_STREET_UNKNOWN);
        double *locked=store->values(fresh,id,PE_VALUES_LOCKED,NULL);
        CHECK(locked!=NULL);
        if (!locked) goto done;
        memcpy(locked,policy,sizeof(policy));
        CHECK(store->set_flags(fresh,id,PE_INFOSET_LOCKED,0)==0);
    }
    avg=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(avg && !memcmp(avg,zero,sizeof(zero)));
    pe_traversal_ctx_destroy(&ctx);
    CHECK(advance_native(game,scenario,1)==0 && advance_native(game,fresh,1)==0);
    CHECK(advance_native(game,scenario,2)==0 && advance_native(game,fresh,2)==0);
    for (int k=0;k<used;++k) if (tree[k].kind==0)
        for (int ti=-1;ti<2;++ti) for (int ri=-1;ri<2;++ri) {
            if ((tree[k].street==0 && (ti!=-1 || ri!=-1)) ||
                (tree[k].street==1 && (ti<0 || ri!=-1)) ||
                (tree[k].street==2 && (ti<0 || ri<0))) continue;
            uint64_t key_id=key(get(&tree[k],ti<0?-1:turns[ti],ri<0?-1:rivers[ri]),NULL);
            pe_infoset_id_t a=store->find(scenario,key_id),b=store->find(fresh,key_id);
            CHECK((a==PE_INFOSET_ID_INVALID)==(b==PE_INFOSET_ID_INVALID));
            if (a==PE_INFOSET_ID_INVALID || b==PE_INFOSET_ID_INVALID) continue;
            for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
                size_t na=0,nb=0;
                const double *x=store->values_const(scenario,a,(pe_value_array_t)kind,&na);
                const double *y=store->values_const(fresh,b,(pe_value_array_t)kind,&nb);
                CHECK(x && y && na==nb && !memcmp(x,y,na*sizeof(double)));
            }
        }
    pe_infoset_id_t root=store->find(scenario,root_key);
    const double *reg=store->values_const(scenario,root,PE_VALUES_REGRET,NULL);
    double magnitude=0;
    if (reg) for (int k=0;k<8;++k) magnitude+=fabs(reg[k]);
    CHECK(reg && magnitude>1e-10);
    for (int r=0;r<2;++r) {
        pe_infoset_id_t id=store->find(scenario,targets[r]);
        CHECK(id!=PE_INFOSET_ID_INVALID);
        if (id==PE_INFOSET_ID_INVALID) continue;
        const double *locked=store->values_const(scenario,id,PE_VALUES_LOCKED,NULL);
        const double *history=store->values_const(scenario,id,PE_VALUES_REGRET,NULL);
        CHECK(locked && !memcmp(locked,policy,sizeof(policy)));
        CHECK(history && !memcmp(history,zero,sizeof(zero)));
    }
done:
    pe_traversal_ctx_destroy(&ctx);
    if (scenario) store->destroy(scenario);
    if (fresh) store->destroy(fresh);
}
/* Independent fixed-opponent response oracle. The opponent is uniform.
 * OOP follows action 0 outside the target river; combo 1 is also frozen
 * at the target. Other target combos remain free. */
static uint64_t fixed_keys[2];
static int fixed_native_policy(const void *ptr,uint64_t k,uint16_t a,
                               pe_value_vec_t *out,void *user)
{
    const state *s=ptr;(void)k;(void)user;
    for (int h=0;h<4;++h) {
        double p=s->node->actor==0
            ? (fixed(s->node,s->t)?folds[h]:1.) : .5;
        out->v[h]=a==0?p:1-p;
    }
    return 0;
}
static int fixed_native_mask(uint64_t k,uint8_t p,uint32_t h,void *user)
{
    (void)user;
    return p==0 && ((k!=fixed_keys[0] && k!=fixed_keys[1]) || h==1);
}
static double fixed_evaluate(tree_node *n,int t,int r,int hand,
                             const double w[4],int constrain)
{
    if (n->kind==2) {
        double v=0;
        for (int j=0;j<4;++j) if (w[j]>0) {
            double sh=n->winner>=0?(n->winner==0?1.:0.):shares[t][r][hand][j];
            v+=w[j]*(sh*n->pot-n->spent[0]-5.);
        }
        return v;
    }
    if (n->kind==1) {
        double v=0;
        for (int k=0;k<2;++k)
            v+=.5*fixed_evaluate(n->child[0],n->street==0?turns[k]:t,
                                 n->street==1?rivers[k]:r,hand,w,constrain);
        return v;
    }
    if (n->actor==0) {
        double a=fixed_evaluate(n->child[0],t,r,hand,w,constrain);
        double b=fixed_evaluate(n->child[1],t,r,hand,w,constrain);
        if (constrain && !fixed(n,t)) return a;
        if (constrain && hand==1)
            return folds[hand]*a+(1-folds[hand])*b;
        return fmax(a,b);
    }
    double v=0, next[4];
    for (int j=0;j<4;++j) next[j]=.5*w[j];
    for (int a=0;a<2;++a)
        v+=fixed_evaluate(n->child[a],t,r,hand,next,constrain);
    return v;
}
static void check_fixed_native_response(pe_vector_game_t game,tree_node *root)
{
    pe_best_response_vector_config_t config=pe_best_response_vector_config_default();
    pe_best_response_vector_result_t free_br={0}, fixed_br={0};
    state initial={root,-1,-1};
    double total=0, expected[2]={0};
    for (int k=0;k<used;++k) if (tree[k].target) {
        for (int r=0;r<2;++r) fixed_keys[r]=key(get(&tree[k],turns[0],rivers[r]),NULL);
        break;
    }
    CHECK(fixed_keys[0] && fixed_keys[1] && fixed_keys[0]!=fixed_keys[1]);
    lock_enabled=1;
    game.strategy=fixed_native_policy;
    for (int h=0;h<4;++h) {
        double w[4]={0};
        for (int j=0;j<4;++j)
            if (compatible(&initial,0,(pe_combo_id_t)h,1,(pe_combo_id_t)j,NULL)) {
                w[j]=priors[1][j];
                total+=priors[0][h]*w[j];
            }
        for (int mode=0;mode<2;++mode)
            expected[mode]+=priors[0][h]*fixed_evaluate(root,-1,-1,h,w,mode);
    }
    CHECK(total>0);
    CHECK(pe_best_response_vector(&game,0,&config,&free_br)==PE_SOLVER_OK);
    CHECK(pe_best_response_vector_fixed(&game,0,&config,fixed_native_mask,NULL,&fixed_br)==PE_SOLVER_OK);
    CHECK(free_br.converged && fixed_br.converged);
    /* Native values divide by combo_count; the independent oracle uses
       compatible joint mass as its denominator. */
    CHECK(fabs(free_br.value*4-expected[0])<1e-8);
    CHECK(fabs(fixed_br.value*4-expected[1])<1e-8);
    CHECK(free_br.value>fixed_br.value+1e-4);
    printf("weighted fixed-opponent BR free %.9f constrained %.9f mass %.0f\n",
           free_br.value*4/total,fixed_br.value*4/total,total);
    lock_enabled=0;
}

int main(void)
{
    init_cards();
    turns[0]=find_card("4d");turns[1]=find_card("4s");
    rivers[0]=find_card("5d");rivers[1]=find_card("5h");
    for (int k=0;k<2;++k) {
        CHECK(turns[k]>=0 && rivers[k]>=0);
        if (failures) return 1;
        for (int p=0;p<2;++p) for (int h=0;h<4;++h)
            CHECK(!contains(p,h,cards[turns[k]]) && !contains(p,h,cards[rivers[k]]));
    }
    tree_node *root=decision(0,0,0,0,10,0,0,"");
    if (!root || failures) return 1;
    pe_vector_game_t game={0};game.root=get(root,-1,-1);
    game.player_count=2;game.combo_count=4;
    game.is_terminal=terminal;game.is_chance=chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=two_outcomes;game.chance_outcome_weight=unit_weight;
    game.apply_chance=two_deal;game.terminal_values=values;game.combo_compatible=compatible;
    game.combo_available=available;game.chance_weight_denominator=two_denominator;
    game.combo_prior=prior;
    int a=solve_native(game,root,0),b=solve_native(game,root,1);
    check_weighted_lifecycle(game);
    check_fixed_native_response(game,root);
    return a||b||failures;
}
