/* Full public-card, weighted blocked PLO4 fixed-profile traversal for #789. */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#include "plo4_weighted_native_expected.h"

static const char *hands[2][4][4]={
    {{"Kc","Kh","9c","9h"},{"Kd","Ad","Qd","Jc"},
     {"Qs","Js","Tc","8c"},{"2c","3h","5s","7c"}},
    {{"Kd","Kc","Ac","2d"},{"Ah","Qc","Jd","Tc"},
     {"As","Ad","Qd","Td"},{"3c","4h","7s","8h"}}};
static const double priors[2][4]={{3,2,2,1},{2,3,2,1}};
static const double folds[4]={.8,.2,.6,.4};
static const char *flop[]={"Ks","9d","6d"};
static char cards[49][3];
static double shares[49][49][4][4];
static int target_turn=-1, used, failures;
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#c); ++failures; } } while (0)

typedef struct tree_node {
    int kind, street, actor, winner, target;
    double pot, spent[2];
    struct tree_node *child[2];
} tree_node;
typedef struct { tree_node *node; int t,r; } state;
static tree_node tree[512];
static state states[512][50][50];

static tree_node *allocate(int kind,int street,double pot,double a,double b)
{
    if (used>=512) return NULL;
    tree_node *n=&tree[used++];
    n->kind=kind;n->street=street;n->pot=pot;n->spent[0]=a;n->spent[1]=b;n->winner=-1;
    return n;
}
static tree_node *decision(int,int,int,double,double,double,double,const char *);
static tree_node *close_street(int street,double pot,double a,double b,const char *hist)
{
    tree_node *n=allocate(street==2?2:1,street,pot,a,b);
    if (n && street<2) n->child[0]=decision(street+1,0,0,0,pot,a,b,hist);
    return n;
}
static tree_node *decision(int street,int actor,int checks,double owed,double pot,
                           double a,double b,const char *hist)
{
    tree_node *n=allocate(0,street,pot,a,b);
    char h[32];
    if (!n || strlen(hist)+2>=sizeof(h)) return NULL;
    n->actor=actor;
    n->target=street==2 && actor==0 && owed>0 && !strcmp(hist,"CCCCCB");
    if (owed>0) {
        n->child[0]=allocate(2,street,pot,a,b);
        if (!n->child[0]) return NULL;
        n->child[0]->winner=1-actor;
        snprintf(h,sizeof(h),"%sK",hist);
        n->child[1]=close_street(street,pot+owed,a+(actor==0?owed:0),
                                  b+(actor==1?owed:0),h);
    } else {
        snprintf(h,sizeof(h),"%sC",hist);
        n->child[0]=checks?close_street(street,pot,a,b,h):
            decision(street,1-actor,1,0,pot,a,b,h);
        double bet=fmin(pot,fmin(100-a,100-b));
        if (!(bet>0)) return NULL;
        snprintf(h,sizeof(h),"%sB",hist);
        n->child[1]=decision(street,1-actor,0,bet,pot+bet,
                             a+(actor==0?bet:0),b+(actor==1?bet:0),h);
    }
    return n;
}
static state *get(tree_node *n,int t,int r)
{
    if (!n || t < -1 || t>=49 || r < -1 || r>=49) return NULL;
    state *s=&states[n-tree][t+1][r+1];
    s->node=n;s->t=t;s->r=r;
    return s;
}
static int contains(int p,int h,const char *c)
{
    for (int k=0;k<4;++k) if (!strcmp(hands[p][h][k],c)) return 1;
    return 0;
}
static int available(const void *ptr,uint8_t p,pe_combo_id_t h,void *u)
{
    const state *s=ptr;(void)u;
    if (p>=2 || h>=4) return -1;
    return (s->t<0 || !contains(p,h,cards[s->t])) &&
           (s->r<0 || !contains(p,h,cards[s->r]));
}
static int compatible(const void *s,uint8_t p,pe_combo_id_t h,
                      uint8_t q,pe_combo_id_t j,void *u)
{
    if (available(s,p,h,u)!=1 || available(s,q,j,u)!=1) return 0;
    for (int a=0;a<4;++a) for (int b=0;b<4;++b)
        if (!strcmp(hands[p][h][a],hands[q][j][b])) return 0;
    return 1;
}
static int terminal(const void *s,void *u) { (void)u;return ((const state *)s)->node->kind==2; }
static int chance(const void *s,void *u) { (void)u;return ((const state *)s)->node->kind==1; }
static int actor(const void *s,void *u) { (void)u;return ((const state *)s)->node->actor; }
static uint16_t actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint16_t outcomes(const void *s,void *u) { (void)s;(void)u;return 49; }
static double weight(const void *ptr,uint16_t o,void *u)
{
    const state *s=ptr;(void)u;
    return o<49 && !(s->node->street==1 && o==s->t)?1.:0.;
}
static double denominator(const void *s,void *u)
{ (void)u;return ((const state *)s)->node->street==0?41.:40.; }
static uint64_t key(const void *ptr,void *u)
{
    const state *s=ptr;(void)u;
    return 1+(uint64_t)(s->node-tree)*2500+(uint64_t)(s->t+1)*50+(s->r+1);
}
static const void *step(const void *ptr,uint16_t a,void *u)
{
    const state *s=ptr;(void)u;
    return a<2?get(s->node->child[a],s->t,s->r):NULL;
}
static const void *deal(const void *ptr,int o,void *u)
{
    const state *s=ptr;(void)u;
    if (o<0 || o>=49 || (s->node->street==1 && o==s->t)) return NULL;
    return get(s->node->child[0],s->node->street==0?o:s->t,
               s->node->street==1?o:s->r);
}
static int prior(uint8_t p,pe_combo_id_t h,double *out,void *u)
{
    (void)u;
    if (p>=2 || h>=4) return -1;
    *out=priors[p][h];return 0;
}
static int values(const void *ptr,const pe_reach_vec_t *reach,pe_value_vec_t *out,
                  uint8_t players,void *u)
{
    const state *s=ptr;(void)u;
    if (players!=2) return -1;
    for (int p=0;p<2;++p) for (int h=0;h<4;++h) {
        double mass=0,v=0;
        for (int j=0;j<4;++j) if (compatible(s,(uint8_t)p,(pe_combo_id_t)h,
                                             (uint8_t)(1-p),(pe_combo_id_t)j,NULL)) {
            double w=reach[1-p].v[j], share=s->node->winner>=0?
                (s->node->winner==0?1.:0.):shares[s->t][s->r][p?j:h][p?h:j];
            double x=share*s->node->pot-s->node->spent[0]-5.;
            mass+=w;v+=w*(p?-x:x);
        }
        out[p].v[h]=mass>0?v/mass:0;
    }
    return 0;
}
static int card(const char *s)
{
    const char *r="23456789TJQKA",*u="hdcs";
    return StdDeck_MAKE_CARD((int)(strchr(r,s[0])-r),(int)(strchr(u,s[1])-u));
}
static StdDeck_CardMask mask(const char **c,int count)
{
    StdDeck_CardMask m;StdDeck_CardMask_RESET(m);
    for (int i=0;i<count;++i) StdDeck_CardMask_SET(m,card(c[i]));
    return m;
}
static void init_cards(void)
{
    const char *r="23456789TJQKA",*s="cdhs";
    int n=0,legal_deals=0,legal_pairs=0;
    for (int i=0;i<13;++i) for (int j=0;j<4;++j) {
        char c[3]={r[i],s[j],0};
        if (!strcmp(c,flop[0]) || !strcmp(c,flop[1]) || !strcmp(c,flop[2])) continue;
        memcpy(cards[n],c,3);
        if (!strcmp(c,"2d")) target_turn=n;
        ++n;
    }
    CHECK(n==49 && target_turn>=0);
    {
        state root={NULL,-1,-1};
        for (int i=0;i<4;++i) for (int j=0;j<4;++j)
            legal_pairs+=compatible(&root,0,i,1,j,NULL);
        CHECK(legal_pairs==12);
    }
    for (int t=0;t<49;++t) for (int r=0;r<49;++r) if (t!=r) {
        const char *board[]={flop[0],flop[1],flop[2],cards[t],cards[r]};
        StdDeck_CardMask bm=mask(board,5);
        state s={NULL,t,r};
        for (int i=0;i<4;++i) for (int j=0;j<4;++j) {
            if (!compatible(&s,0,i,1,j,NULL)) continue;
            ++legal_deals;
            HandVal a,b;
            int x=StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&a);
            int y=StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&b);
            CHECK(x==0 && y==0);
            shares[t][r][i][j]=a>b?1.:a<b?0.:.5;
        }
    }
    CHECK(legal_deals==19680);
}
static void check_run(pe_vector_game_t game,int locked)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};pe_update_batch_t batch={0};void *storage=NULL;
    CHECK(store->create(&storage,128)==0);
    if (!storage) return;
    if (locked) for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<49;++r) if (r!=target_turn) {
            const state *s=get(&tree[k],target_turn,r);
            pe_infoset_id_t id=store->resolve(storage,key(s,NULL),2,4,PE_STREET_UNKNOWN);
            double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
            CHECK(v!=NULL);
            if (!v) continue;
            for (int h=0;h<4;++h) { v[h]=folds[h];v[4+h]=1-folds[h]; }
            CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0);
        }
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0);
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx,store,storage)==0);
    CHECK(ops->begin_iteration(&ctx,1)==0 && pe_traversal_set_root_priors(&ctx)==0);
    CHECK(ops->run_iteration(&ctx,&batch)==0);
    pe_infoset_id_t root=store->find(storage,key(game.root,NULL));
    int found=0;
    for (size_t g=0;g<batch.soa.group_count;++g) {
        pe_update_group_t group=batch.soa.groups[g];
        if (group.infoset!=root) continue;
        found=1;
        const double *delta=batch.soa.deltas+group.offset;
        for (int h=0;h<4;++h) {
            CHECK(fabs(delta[h]-expected_delta[locked][h])<1e-8);
            CHECK(fabs(delta[4+h]+expected_delta[locked][h])<1e-8);
        }
    }
    CHECK(found);
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);store->destroy(storage);
}
#ifndef PE_WEIGHTED_NATIVE_EMBEDDED
#include "plo4_weighted_full_br_expected.h"

static int full_br_strategy(const void *ptr,uint64_t k,uint16_t a,
                            pe_value_vec_t *out,void *user)
{
    const state *s=ptr;(void)k;(void)user;
    for (int h=0;h<4;++h) {
        double p=s->node->actor==0
            ? (s->node->target && s->t==target_turn ? folds[h] : 1.) : .5;
        out->v[h]=a==0?p:1-p;
    }
    return 0;
}
static int full_br_fixed(uint64_t k,uint8_t player,uint32_t hand,void *user)
{
    (void)user;
    if (player!=0) return 0;
    uint64_t slot=k-1;
    size_t index=(size_t)(slot/2500);
    int turn=(int)((slot%2500)/50)-1;
    if (index>=(size_t)used || hand>=4) return -1;
    /* All earlier OOP actions follow action 0. On the target river
       combo 0 may optimise, and the other combos use the mixed lock. */
    return !(tree[index].target && turn==target_turn && hand==0);
}
static double independent_full_br(tree_node *n,int t,int r,int hand,
                                  const double weights[4],int fixed_mode)
{
    if (n->kind==2) {
        double value=0;
        for (int j=0;j<4;++j) if (weights[j]>0) {
            double sh=n->winner>=0?(n->winner==0?1.:0.):shares[t][r][hand][j];
            value+=weights[j]*(sh*n->pot-n->spent[0]-5.);
        }
        return value;
    }
    if (n->kind==1) {
        double value=0;
        for (int c=0;c<49;++c) {
            if (c==t || contains(0,hand,cards[c])) continue;
            double next[4];
            for (int j=0;j<4;++j)
                next[j]=contains(1,j,cards[c])?0:weights[j]/(n->street==0?41.:40.);
            value+=independent_full_br(n->child[0],n->street==0?c:t,
                                       n->street==1?c:r,hand,next,fixed_mode);
        }
        return value;
    }
    if (n->actor==0) {
        double a=independent_full_br(n->child[0],t,r,hand,weights,fixed_mode);
        double b=independent_full_br(n->child[1],t,r,hand,weights,fixed_mode);
        if (fixed_mode && !(n->target && t==target_turn && hand==0)) {
            if (n->target && t==target_turn)
                return folds[hand]*a+(1-folds[hand])*b;
            return a;
        }
        return fmax(a,b);
    }
    double next[4];
    for (int j=0;j<4;++j) next[j]=weights[j]*.5;
    return independent_full_br(n->child[0],t,r,hand,next,fixed_mode)+
           independent_full_br(n->child[1],t,r,hand,next,fixed_mode);
}
static double independent_full_root(tree_node *root,int fixed_mode)
{
    state initial={root,-1,-1};
    double value=0,total=0;
    for (int h=0;h<4;++h) {
        double w[4]={0};
        for (int j=0;j<4;++j)
            if (compatible(&initial,0,h,1,j,NULL)) {
                w[j]=priors[1][j];
                total+=priors[0][h]*w[j];
            }
        value+=priors[0][h]*independent_full_br(root,-1,-1,h,w,fixed_mode);
    }
    return value/total;
}
static void check_full_br(pe_vector_game_t game,tree_node *root)
{
    pe_best_response_vector_config_t config=pe_best_response_vector_config_default();
    pe_best_response_vector_result_t result={0};
    game.strategy=full_br_strategy;
    for (int mode=0;mode<2;++mode) {
        pe_solver_status_t status=mode
            ? pe_best_response_vector_fixed(&game,0,&config,full_br_fixed,NULL,&result)
            : pe_best_response_vector(&game,0,&config,&result);
        CHECK(status==PE_SOLVER_OK);
        if (status!=PE_SOLVER_OK) continue;
        double normalized=result.value*4/expected_full_br_mass;
        double independent=independent_full_root(root,mode);
        CHECK(fabs(independent-expected_full_br[mode])<1e-8);
        CHECK(result.converged && fabs(normalized-expected_full_br[mode])<1e-8);
        printf("full-chance response %s %.12f expected %.12f iterations %u\n",
               mode?"fixed":"free",normalized,expected_full_br[mode],result.iterations);
    }
}

typedef struct {
    const pe_storage_ops_t *ops;
    void *storage;
} full_solve_store;

static int average_strategy(const void *state_ptr,uint64_t k,uint16_t a,
                            pe_value_vec_t *out,void *user)
{
    full_solve_store *s=user;(void)state_ptr;
    pe_infoset_id_t id=s->ops->find(s->storage,k);
    uint8_t flags=0;
    const double *v=NULL;
    if (id!=PE_INFOSET_ID_INVALID) {
        if (s->ops->get_flags(s->storage,id,&flags)) return -1;
        v=s->ops->values_const(s->storage,id,
            (flags&PE_INFOSET_LOCKED)?PE_VALUES_LOCKED:PE_VALUES_AVERAGE,NULL);
        if (!v && (flags&PE_INFOSET_LOCKED)) return -1;
    }
    for (int h=0;h<4;++h) {
        double mass=v?v[h]+v[4+h]:0.;
        if (!isfinite(mass) || mass<0) return -1;
        out->v[h]=mass>0?v[a*4+h]/mass:.5;
        if (!isfinite(out->v[h]) || out->v[h]<0 || out->v[h]>1) return -1;
    }
    return 0;
}
typedef struct {
    double mass, value, action_mass[2], action_value[2];
} street_stats;
typedef struct {
    street_stats street[2][3];
    double target_mass, target_hands[2][4];
} replay_stats;

/* Independent replay of the stored average policy, summing private pairs
 * before public chance. Record own-reach street values and target range. */
static double replay_pair(tree_node *n,int t,int r,int i,int j,
                          full_solve_store *store,replay_stats *stats,double reach)
{
    if (n->kind==2) {
        double share=n->winner>=0?(n->winner==0?1.:0.):shares[t][r][i][j];
        return share*n->pot-n->spent[0]-5.;
    }
    if (n->kind==1) {
        double value=0,denom=n->street==0?41.:40.;
        for (int c=0;c<49;++c) {
            if (c==t || contains(0,i,cards[c]) || contains(1,j,cards[c])) continue;
            value+=replay_pair(n->child[0],n->street==0?c:t,n->street==1?c:r,
                               i,j,store,stats,reach/denom)/denom;
        }
        return value;
    }
    state st={n,t,r};
    double probabilities[2][4],q[2],value=0;
    for (int a=0;a<2;++a) {
        pe_value_vec_t out={probabilities[a],4};
        if (average_strategy(&st,key(&st,NULL),(uint16_t)a,&out,store)) return NAN;
    }
    for (int a=0;a<2;++a) {
        double p=probabilities[a][n->actor?j:i];
        q[a]=replay_pair(n->child[a],t,r,i,j,store,stats,reach*p);
        value+=p*q[a];
    }
    street_stats *row=&stats->street[n->actor][n->street];
    double sign=n->actor?-1.:1.;
    row->mass+=reach;row->value+=reach*sign*value;
    for (int a=0;a<2;++a) {
        row->action_mass[a]+=reach*probabilities[a][n->actor?j:i];
        row->action_value[a]+=reach*sign*q[a];
    }
    if (n->target && t==target_turn) {
        stats->target_mass+=reach;
        stats->target_hands[0][i]+=reach;
        stats->target_hands[1][j]+=reach;
    }
    return value;
}
static double replay_root(tree_node *root,full_solve_store *store,replay_stats *stats)
{
    state st={root,-1,-1};
    double value=0,mass=0;
    for (int i=0;i<4;++i) for (int j=0;j<4;++j)
        if (compatible(&st,0,i,1,j,NULL)) mass+=priors[0][i]*priors[1][j];
    if (fabs(mass-expected_full_br_mass)>1e-9) return NAN;
    for (int i=0;i<4;++i) for (int j=0;j<4;++j)
        if (compatible(&st,0,i,1,j,NULL)) {
            double w=priors[0][i]*priors[1][j]/mass;
            value+=w*replay_pair(root,-1,-1,i,j,store,stats,w);
        }
    return value;
}
static void print_replay_stats(const replay_stats *stats)
{
    for (int p=0;p<2;++p) for (int street=0;street<3;++street) {
        const street_stats *row=&stats->street[p][street];
        if (row->mass<=0) continue;
        printf("street player=%d street=%d reach=%.17g EV=%.17g action0=%.17g Q0=%.17g Q1=%.17g\n",
               p,street,row->mass,row->value/row->mass,row->action_mass[0]/row->mass,
               row->action_value[0]/row->mass,row->action_value[1]/row->mass);
    }
    printf("target reach %.17g",stats->target_mass);
    for (int p=0;p<2;++p) {
        printf(" player%d",p);
        for (int h=0;h<4;++h)
            printf(" %.17g",stats->target_mass>0?stats->target_hands[p][h]/stats->target_mass:0.);
    }
    puts("");
}
static int target_fixed(uint64_t k,uint8_t player,uint32_t hand,void *user)
{
    (void)hand;(void)user;
    if (player!=0 || !k) return 0;
    uint64_t slot=k-1;
    size_t index=(size_t)(slot/2500);
    int turn=(int)((slot%2500)/50)-1;
    if (index>=(size_t)used) return -1;
    return tree[index].target && turn==target_turn;
}

/* Opt-in long solve. A finite iteration budget never implies convergence. */
static int full_solve(pe_vector_game_t game,int locked,unsigned limit,unsigned interval)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    full_solve_store store={pe_storage_ram_ops(),NULL};
    pe_traversal_ctx_t ctx={0};pe_update_batch_t batch={0};
    pe_best_response_vector_config_t config=pe_best_response_vector_config_default();
    int result=2;
    if (!limit || !interval || store.ops->create(&store.storage,128)) return 1;
    if (locked) for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<49;++r) if (r!=target_turn) {
            const state *st=get(&tree[k],target_turn,r);
            pe_infoset_id_t id=store.ops->resolve(store.storage,key(st,NULL),2,4,PE_STREET_UNKNOWN);
            double *v=id==PE_INFOSET_ID_INVALID?NULL:
                store.ops->values(store.storage,id,PE_VALUES_LOCKED,NULL);
            if (!v) { result=1;goto done; }
            for (int h=0;h<4;++h) { v[h]=folds[h];v[4+h]=1-folds[h]; }
            if (store.ops->set_flags(store.storage,id,PE_INFOSET_LOCKED,0)) { result=1;goto done; }
        }
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store.ops,store.storage)) { result=1;goto done; }
    for (unsigned iter=1;iter<=limit;++iter) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(&ctx,iter) || pe_traversal_set_root_priors(&ctx) ||
            ops->run_iteration(&ctx,&batch) || ops->end_iteration(&ctx,iter)) {
            result=1;goto done;
        }
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            double *reg=store.ops->values(store.storage,group.infoset,PE_VALUES_REGRET,NULL);
            double *avg=store.ops->values(store.storage,group.infoset,PE_VALUES_AVERAGE,NULL);
            if (!reg || !avg || group.actions!=2 || group.combos!=4) { result=1;goto done; }
            for (int k=0;k<8;++k) {
                reg[k]=fmax(0.,reg[k]+batch.soa.deltas[group.offset+k]);
                avg[k]+=batch.soa.average_deltas[group.offset+k];
            }
        }
        if (iter%interval==0 || iter==limit) {
            pe_exploitability_vector_result_t ev={0};
            pe_best_response_vector_result_t fixed_br={0};
            pe_vector_game_t policy=game;
            policy.strategy=average_strategy;policy.user=&store;
            if (pe_exploitability_vector(&policy,&config,&ev)!=PE_SOLVER_OK || !ev.converged) {
                result=1;goto done;
            }
            double scale=4./expected_full_br_mass;
            replay_stats stats={0};
            double replay=replay_root(((const state *)game.root)->node,&store,&stats);
            if (!isfinite(replay) || fabs(replay-ev.policy_value[0]*scale)>1e-8) {
                result=1;goto done;
            }
            double gap0=ev.br_gap[0]*scale, gap1=ev.br_gap[1]*scale;
            if (locked) {
                if (pe_best_response_vector_fixed(&policy,0,&config,target_fixed,NULL,&fixed_br)!=PE_SOLVER_OK ||
                    !fixed_br.converged) { result=1;goto done; }
                gap0=(fixed_br.value-ev.policy_value[0])*scale;
            }
            printf("full native %s iter %u EV %.17g admissible gaps %.17g %.17g free OOP %.17g\n",
                   locked?"B":"A",iter,ev.policy_value[0]*scale,gap0,gap1,ev.br_gap[0]*scale);
            print_replay_stats(&stats);
            fflush(stdout);
            if (gap0>=-1e-8 && gap1>=-1e-8 && gap0<=.05 && gap1<=.05) {
                result=0;break;
            }
        }
    }
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);
    if (store.storage) store.ops->destroy(store.storage);
    return result;
}

static int parse_budget(const char *text,unsigned *out)
{
    char *end=NULL;
    errno=0;
    unsigned long value=strtoul(text,&end,10);
    if (errno || !*text || *end || !value || value>100000ul) return -1;
    *out=(unsigned)value;
    return 0;
}

int main(int argc,char **argv)
{
    init_cards();
    for (int h=0;h<4;++h)
        CHECK(fabs(expected_delta[0][h]-expected_delta[1][h])>1e-8);
    tree_node *root=decision(0,0,0,0,10,0,0,"");
    CHECK(root!=NULL);
    if (!root || failures) return 1;
    pe_vector_game_t game={0};
    game.root=get(root,-1,-1);game.player_count=2;game.combo_count=4;
    game.is_terminal=terminal;game.is_chance=chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=outcomes;game.chance_outcome_weight=weight;
    game.apply_chance=deal;game.terminal_values=values;game.combo_compatible=compatible;
    game.combo_available=available;game.chance_weight_denominator=denominator;
    game.combo_prior=prior;
    if (argc>1) {
        if (argc!=5 || strcmp(argv[1],"--solve") ||
            (strcmp(argv[2],"A") && strcmp(argv[2],"B"))) {
            fprintf(stderr,"usage: %s --solve A|B max_iterations measure_interval\n",argv[0]);
            return 1;
        }
        unsigned limit,interval;
        if (parse_budget(argv[3],&limit) || parse_budget(argv[4],&interval)) {
            fprintf(stderr,"budgets must be integers from 1 to 100000\n");
            return 1;
        }
        return full_solve(game,!strcmp(argv[2],"B"),limit,interval);
    }
    check_run(game,0);check_run(game,1);
    check_full_br(game,root);
    printf("weighted full public chance: 19680 legal deals, %d betting nodes, failures=%d\n",
           used,failures);
    return failures?1:0;
}

#endif
