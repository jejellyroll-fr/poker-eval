/* Full public-card, weighted blocked PLO4 fixed-profile traversal for #789. */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#include "plo4_weighted_native_expected.h"
#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#endif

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
static int target_turn=-1, used, failures, raise_scope;
static int observe_all_in, observed_all_in;
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#c); ++failures; } } while (0)

typedef struct tree_node {
    int kind, street, actor, winner, target, actions, raise_blocked;
    double pot, spent[2];
    struct tree_node *child[3];
} tree_node;
typedef struct { tree_node *node; int t,r; } state;
#define TREE_CAP 1024
static tree_node tree[TREE_CAP];
static state states[TREE_CAP][50][50];

static tree_node *allocate(int kind,int street,double pot,double a,double b)
{
    if (used>=TREE_CAP) return NULL;
    tree_node *n=&tree[used++];
    n->kind=kind;n->street=street;n->pot=pot;n->spent[0]=a;n->spent[1]=b;n->winner=-1;
    return n;
}
static tree_node *decision(int,int,int,double,double,double,double,const char *);
static tree_node *close_street(int street,double pot,double a,double b,const char *hist)
{
    tree_node *n=allocate(street==2?2:1,street,pot,a,b);
    if (n && street<2) {
        /* Matched all-ins run out the remaining board without a decision. */
        n->child[0]=fmin(100-a,100-b)<=1e-9
            ?close_street(street+1,pot,a,b,hist)
            :decision(street+1,0,0,0,pot,a,b,hist);
    }
    return n;
}
static tree_node *decision(int street,int actor,int checks,double owed,double pot,
                           double a,double b,const char *hist)
{
    tree_node *n=allocate(0,street,pot,a,b);
    char h[32];
    if (!n || strlen(hist)+2>=sizeof(h)) return NULL;
    n->actor=actor;
    n->actions=2;
    n->target=street==2 && actor==0 && owed>0 && !strcmp(hist,"CCCCCB");
    if (owed>0) {
        n->child[0]=allocate(2,street,pot,a,b);
        if (!n->child[0]) return NULL;
        n->child[0]->winner=1-actor;
        snprintf(h,sizeof(h),"%sK",hist);
        n->child[1]=close_street(street,pot+owed,a+(actor==0?owed:0),
                                  b+(actor==1?owed:0),h);
        /* One full pot raise on an enabled street. Its response is fold/call.
         * The effective-stack bound keeps this abstraction fully matched. */
        double payment=pot+2*owed;
        double left=actor==0?100-a:100-b;
        double other_left=actor==0?100-b:100-a;
        if (street==2 && payment>left && strchr(hist,'K')) {
            int bets=0;
            for (const char *p=hist;*p;++p) if (*p=='B') ++bets;
            n->raise_blocked=bets==2;
        }
        if (raise_scope && (raise_scope==2 || street==2) &&
            payment<=left && pot+owed<=other_left) {
            double aa=a+(actor==0?payment:0),bb=b+(actor==1?payment:0);
            tree_node *response=allocate(0,street,pot+payment,aa,bb);
            if (!response) return NULL;
            response->actor=1-actor; response->actions=2;
            response->child[0]=allocate(2,street,pot+payment,aa,bb);
            if (!response->child[0]) return NULL;
            response->child[0]->winner=actor;
            snprintf(h,sizeof(h),"%sRK",hist);
            response->child[1]=close_street(street,pot+payment+pot+owed,
                aa+(actor==1?pot+owed:0),bb+(actor==0?pot+owed:0),h);
            n->child[2]=response; n->actions=3;
        }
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
static uint16_t actions(const void *s,void *u) { (void)u;return (uint16_t)((const state *)s)->node->actions; }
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
/* A blocked private hand has no live action. Action 0 is its inert storage
 * placeholder; assigning any mass to action 1 would describe an illegal lock. */
static int live_action_legal(const void *ptr,uint8_t player,uint16_t action,
                             pe_combo_id_t combo,void *u)
{
    const state *s=ptr;(void)u;
    if (!s || s->node->kind!=0 || s->node->actor!=player || player>=2 ||
        combo>=4 || action>=s->node->actions) return -1;
    return available(s,player,combo,NULL)==1 || action==0;
}
static int keyed_action_legal(uint64_t k,uint16_t action,pe_combo_id_t combo,void *u)
{
    (void)u;
    if (!k) return -1;
    uint64_t slot=k-1;
    size_t index=(size_t)(slot/2500);
    int t=(int)((slot%2500)/50)-1,r=(int)(slot%50)-1;
    if (index>=(size_t)used || tree[index].kind!=0 || t>=49 || r>=49) return -1;
    const state *s=get(&tree[index],t,r);
    return s && key(s,NULL)==k ? live_action_legal(s,(uint8_t)tree[index].actor,action,combo,NULL) : -1;
}
static void target_policy(const state *s,double policy[8])
{
    for (int h=0;h<4;++h) {
        double p=available(s,0,(pe_combo_id_t)h,NULL)==1?folds[h]:1.;
        policy[h]=p;policy[4+h]=1.-p;
    }
}
static const void *step(const void *ptr,uint16_t a,void *u)
{
    const state *s=ptr;(void)u;
    return a<s->node->actions?get(s->node->child[a],s->t,s->r):NULL;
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
            if (observe_all_in && w>0. && s->node->winner<0 &&
                s->t>=0 && s->r>=0 && s->t!=s->r &&
                s->node->spent[0]>=100.-1e-9 && s->node->spent[1]>=100.-1e-9)
                observed_all_in=1;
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
            target_policy(s,v);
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
    if (!k || (k-1)/2500>=(uint64_t)used) return -1;
    size_t index=(size_t)((k-1)/2500);
    int actions=tree[index].actions;
    if (actions<2 || actions>3 || a>=actions) return -1;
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
        double mass=0.;
        if (v) for (int action=0;action<actions;++action) mass+=v[action*4+h];
        if (!isfinite(mass) || mass<0) return -1;
        out->v[h]=mass>0?v[a*4+h]/mass:1./actions;
        if (!isfinite(out->v[h]) || out->v[h]<0 || out->v[h]>1) return -1;
    }
    return 0;
}
/* A legal OOP response chooses one action per public history and own hand.
 * Its counterfactual reach includes the frozen IP policy and public chance,
 * and excludes OOP's own previous actions. */
typedef unsigned char response_policy[TREE_CAP][50][50][4];

static int response_visit(tree_node *n,int t,int r,full_solve_store *store,
                          response_policy *policy,const double reach[4][4],
                          double result[4][4])
{
    memset(result,0,16*sizeof(double));
    if (n->kind==2) {
        for (int i=0;i<4;++i) for (int j=0;j<4;++j) {
            double share=n->winner>=0?(n->winner==0?1.:0.):shares[t][r][i][j];
            result[i][j]=share*n->pot-n->spent[0]-5.;
        }
        return 0;
    }
    if (n->kind==1) {
        double denom=n->street==0?41.:40.;
        for (int c=0;c<49;++c) {
            if (c==t) continue;
            double next[4][4],child[4][4];
            for (int i=0;i<4;++i) for (int j=0;j<4;++j)
                next[i][j]=(contains(0,i,cards[c]) || contains(1,j,cards[c]))?0.:reach[i][j]/denom;
            if (response_visit(n->child[0],n->street==0?c:t,n->street==1?c:r,
                               store,policy,next,child)) return -1;
            for (int i=0;i<4;++i) for (int j=0;j<4;++j)
                if (!contains(0,i,cards[c]) && !contains(1,j,cards[c]))
                    result[i][j]+=child[i][j]/denom;
        }
        return 0;
    }
    double probs[3][4]={{0}},q[3][4][4];
    state st={n,t,r};
    if (n->actor==1) for (int a=0;a<n->actions;++a) {
        pe_value_vec_t out={probs[a],4};
        if (average_strategy(&st,key(&st,NULL),(uint16_t)a,&out,store)) return -1;
    }
    for (int a=0;a<n->actions;++a) {
        double next[4][4];
        for (int i=0;i<4;++i) for (int j=0;j<4;++j)
            next[i][j]=reach[i][j]*(n->actor==1?probs[a][j]:1.);
        if (response_visit(n->child[a],t,r,store,policy,next,q[a])) return -1;
    }
    if (n->actor==0) {
        for (int i=0;i<4;++i) {
            double best=-INFINITY;
            int a=0;
            for (int candidate=0;candidate<n->actions;++candidate) {
                double value=0.;
                for (int j=0;j<4;++j) value+=reach[i][j]*q[candidate][i][j];
                if (value>best) { best=value; a=candidate; }
            }
            (*policy)[n-tree][t+1][r+1][i]=(unsigned char)a;
            for (int j=0;j<4;++j) result[i][j]=q[a][i][j];
        }
    } else {
        for (int i=0;i<4;++i) for (int j=0;j<4;++j)
            for (int a=0;a<n->actions;++a) result[i][j]+=probs[a][j]*q[a][i][j];
    }
    return 0;
}

static double build_response(tree_node *root,full_solve_store *store,response_policy *policy)
{
    double reach[4][4]={{0}},result[4][4],value=0;
    state st={root,-1,-1};
    for (int i=0;i<4;++i) for (int j=0;j<4;++j)
        if (compatible(&st,0,i,1,j,NULL))
            reach[i][j]=priors[0][i]*priors[1][j]/expected_full_br_mass;
    if (response_visit(root,-1,-1,store,policy,reach,result)) return NAN;
    for (int i=0;i<4;++i) for (int j=0;j<4;++j) value+=reach[i][j]*result[i][j];
    return value;
}

typedef struct {
    double mass, value, action_mass[3], action_value[3];
} street_stats;
typedef struct {
    street_stats street[2][3];
    double target_mass, target_hands[2][4];
} replay_stats;

/* Independent replay of the stored average policy, summing private pairs
 * before public chance. Record own-reach street values and target range. */
static double replay_pair(tree_node *n,int t,int r,int i,int j,
                          full_solve_store *store,replay_stats *stats,double reach,response_policy *response)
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
                               i,j,store,stats,reach/denom,response)/denom;
        }
        return value;
    }
    state st={n,t,r};
    double probabilities[3][4],q[3],value=0;
    for (int a=0;a<n->actions;++a) {
        if (response && n->actor==0) {
            for (int h=0;h<4;++h)
                probabilities[a][h]=(*response)[n-tree][t+1][r+1][h]==a?1.:0.;
        } else {
            pe_value_vec_t out={probabilities[a],4};
            if (average_strategy(&st,key(&st,NULL),(uint16_t)a,&out,store)) return NAN;
        }
    }
    for (int a=0;a<n->actions;++a) {
        double p=probabilities[a][n->actor?j:i];
        q[a]=replay_pair(n->child[a],t,r,i,j,store,stats,reach*p,response);
        value+=p*q[a];
    }
    street_stats *row=&stats->street[n->actor][n->street];
    double sign=n->actor?-1.:1.;
    row->mass+=reach;row->value+=reach*sign*value;
    for (int a=0;a<n->actions;++a) {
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
static double replay_root(tree_node *root,full_solve_store *store,replay_stats *stats,response_policy *response)
{
    state st={root,-1,-1};
    double value=0,mass=0;
    for (int i=0;i<4;++i) for (int j=0;j<4;++j)
        if (compatible(&st,0,i,1,j,NULL)) mass+=priors[0][i]*priors[1][j];
    if (fabs(mass-expected_full_br_mass)>1e-9) return NAN;
    for (int i=0;i<4;++i) for (int j=0;j<4;++j)
        if (compatible(&st,0,i,1,j,NULL)) {
            double w=priors[0][i]*priors[1][j]/mass;
            value+=w*replay_pair(root,-1,-1,i,j,store,stats,w,response);
        }
    return value;
}
/* Cross-check the independently constructed C policy against the solver's
 * unrestricted response value and a second, forward policy replay. */
static int checked_response(tree_node *root,full_solve_store *store,double expected,
                            replay_stats *stats,double *value)
{
    response_policy *response=calloc(1,sizeof(*response));
    if (!response) return -1;
    *value=build_response(root,store,response);
    double replay=replay_root(root,store,stats,response);
    free(response);
    return !isfinite(*value) || !isfinite(replay) ||
        fabs(*value-replay)>1e-8 || fabs(*value-expected)>1e-8 ? -1:0;
}

static void print_replay_stats(const replay_stats *stats)
{
    for (int p=0;p<2;++p) for (int street=0;street<3;++street) {
        const street_stats *row=&stats->street[p][street];
        if (row->mass<=0) continue;
        printf("street player=%d street=%d reach=%.17g EV=%.17g action0=%.17g Q0=%.17g Q1=%.17g\n",
               p,street,row->mass,row->value/row->mass,row->action_mass[0]/row->mass,
               row->action_value[0]/row->mass,row->action_value[1]/row->mass);
        if (raise_scope==2)
            printf("street raise player=%d street=%d frequency=%.17g Q=%.17g\n",
                   p,street,row->action_mass[2]/row->mass,row->action_value[2]/row->mass);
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

static int install_target(full_solve_store *store)
{
    for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<49;++r) if (r!=target_turn) {
            const state *st=get(&tree[k],target_turn,r);
            int actions=tree[k].actions;
            pe_infoset_id_t id=store->ops->resolve(store->storage,key(st,NULL),
                                                  (uint16_t)actions,4,PE_STREET_UNKNOWN);
            double *v=id==PE_INFOSET_ID_INVALID?NULL:
                store->ops->values(store->storage,id,PE_VALUES_LOCKED,NULL);
            if (!v) return -1;
            if (actions==2) target_policy(st,v);
            else if (actions==3) {
                for (int h=0;h<4;++h) {
                    int live=available(st,0,(pe_combo_id_t)h,NULL);
                    v[h]=live?folds[h]-.1:1.;
                    v[4+h]=live?1.-folds[h]:0.;
                    v[8+h]=live?.1:0.;
                }
            } else return -1;
            if (store->ops->set_flags(store->storage,id,PE_INFOSET_LOCKED,0)) return -1;
        }
    return 0;
}

static int advance_full(pe_traversal_ctx_t *ctx,full_solve_store *store,
                        unsigned iter,pe_update_batch_t *batch)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_update_batch_clear(batch);
    if (ops->begin_iteration(ctx,iter) || pe_traversal_set_root_priors(ctx) ||
        ops->run_iteration(ctx,batch) || ops->end_iteration(ctx,iter)) return -1;
    for (size_t g=0;g<batch->soa.group_count;++g) {
        pe_update_group_t group=batch->soa.groups[g];
        double *reg=store->ops->values(store->storage,group.infoset,PE_VALUES_REGRET,NULL);
        double *avg=store->ops->values(store->storage,group.infoset,PE_VALUES_AVERAGE,NULL);
        if (!reg || !avg || group.actions<2 || group.actions>3 || group.combos!=4) return -1;
        for (int k=0;k<group.actions*4;++k) {
            reg[k]=fmax(0.,reg[k]+batch->soa.deltas[group.offset+k]);
            avg[k]+=batch->soa.average_deltas[group.offset+k];
        }
    }
    return 0;
}

static int combo_legality(pe_vector_game_t game)
{
    full_solve_store store={pe_storage_ram_ops(),NULL};
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    int result=1, node=-1, river=-1, hand=-1;
    for (int k=0;k<used && node<0;++k) if (tree[k].target) node=k;
    for (int r=0;r<49 && river<0;++r) if (r!=target_turn)
        for (int h=0;h<4;++h)
            if (!available(&(state){NULL,target_turn,r},0,(pe_combo_id_t)h,NULL)) {
                river=r;hand=h;break;
            }
    if (node<0 || river<0 || hand<0 || store.ops->create(&store.storage,128) ||
        pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store.ops,store.storage)) goto done;
    const state *target=get(&tree[node],target_turn,river);
    uint64_t k=key(target,NULL);
    pe_infoset_id_t root=store.ops->resolve(store.storage,key(game.root,NULL),2,4,PE_STREET_UNKNOWN);
    pe_infoset_id_t id=store.ops->resolve(store.storage,k,2,4,PE_STREET_UNKNOWN);
    if (root==PE_INFOSET_ID_INVALID || id==PE_INFOSET_ID_INVALID) goto done;
    double *reg=store.ops->values(store.storage,root,PE_VALUES_REGRET,NULL);
    if (!reg) goto done;
    reg[0]=42.;
    double good[8],bad[8];
    target_policy(target,good);
    memcpy(bad,good,sizeof(bad));
    bad[hand]=.75;bad[4+hand]=.25;
    if (!pe_traversal_set_lock_and_reset_checked(&ctx,k,bad,8,keyed_action_legal,NULL)) goto done;
    reg=store.ops->values(store.storage,root,PE_VALUES_REGRET,NULL);
    if (!reg || fabs(reg[0]-42.)>1e-12 ||
        pe_traversal_set_lock_and_reset_checked(&ctx,k,good,8,keyed_action_legal,NULL)) goto done;
    double *locked=store.ops->values(store.storage,id,PE_VALUES_LOCKED,NULL);
    if (!locked) goto done;
    memcpy(locked,bad,sizeof(bad));
    if (!advance_full(&ctx,&store,1,&batch)) goto done;
    locked=store.ops->values(store.storage,id,PE_VALUES_LOCKED,NULL);
    if (!locked) goto done;
    memcpy(locked,good,sizeof(good));
    if (advance_full(&ctx,&store,1,&batch)) goto done;
    result=0;
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);
    if (store.storage) store.ops->destroy(store.storage);
    printf("weighted PLO4 blocked-combo lock legality: %s\n",result?"failed":"passed");
    return result;
}

/* One complete native flop iteration with legal pot raises. The target
 * river lock uses fold/call/raise rows, including blocked private hands. */
static int raise_smoke(pe_vector_game_t game)
{
    full_solve_store store={pe_storage_ram_ops(),NULL};
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    int result=1, target=-1, river=-1, blocked=-1, raises[3]={0}, all_in_runouts=0, blocked_raises=0;
    const char *stage="tree";
    for (int k=0;k<used;++k) if (tree[k].kind==0) {
        if (tree[k].actions==3) ++raises[tree[k].street];
        if (tree[k].target && tree[k].actions==3) target=k;
        if (tree[k].raise_blocked) {
            if (tree[k].actions!=2 || tree[k].child[2]) goto done;
            ++blocked_raises;
        }
    }
    for (int k=0;k<used;++k)
        if (tree[k].kind==1 && fmin(100-tree[k].spent[0],100-tree[k].spent[1])<=1e-9)
            ++all_in_runouts;
    if (!raises[2] || !blocked_raises || (raise_scope==2 && (!raises[0] || !raises[1] || !all_in_runouts)) ||
        target<0 || !tree[target].child[2]) goto done;
    stage="lock setup";
    for (int r=0;r<49 && river<0;++r) if (r!=target_turn)
        for (int h=0;h<4;++h)
            if (!available(&(state){NULL,target_turn,r},0,(pe_combo_id_t)h,NULL)) {
                river=r; blocked=h; break;
            }
    if (river<0 || store.ops->create(&store.storage,128) ||
        pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store.ops,store.storage)) goto done;
    const state *target_state=get(&tree[target],target_turn,river);
    uint64_t k=key(target_state,NULL);
    pe_infoset_id_t id=store.ops->resolve(store.storage,k,3,4,PE_STREET_UNKNOWN);
    if (id==PE_INFOSET_ID_INVALID) goto done;
    double good[12]={0},bad[12]={0};
    for (int h=0;h<4;++h) {
        int live=available(target_state,0,(pe_combo_id_t)h,NULL);
        good[h]=live?folds[h]-.1:1.;
        good[4+h]=live?1.-folds[h]:0.;
        good[8+h]=live?.1:0.;
    }
    memcpy(bad,good,sizeof(bad));
    bad[blocked]=.5; bad[8+blocked]=.5;
    stage="reject blocked lock";
    if (!pe_traversal_set_lock_and_reset_checked(&ctx,k,bad,12,keyed_action_legal,NULL)) goto done;
    stage="install lock";
    if (pe_traversal_set_lock_and_reset_checked(&ctx,k,good,12,keyed_action_legal,NULL)) goto done;
    stage="begin iteration";
    if (ops->begin_iteration(&ctx,1) || pe_traversal_set_root_priors(&ctx)) goto done;
    stage="run iteration";
    observe_all_in=raise_scope==2;
    observed_all_in=0;
    int iteration_status=ops->run_iteration(&ctx,&batch);
    observe_all_in=0;
    if (iteration_status || (raise_scope==2 && !observed_all_in)) goto done;
    stage="end iteration";
    if (ops->end_iteration(&ctx,1)) goto done;
    int found=0, three_actions=0, raise_updated[3]={0}, locked_raise_observed=0;
    stage="updates";
    for (size_t g=0;g<batch.soa.group_count;++g) {
        pe_update_group_t group=batch.soa.groups[g];
        if (group.actions==3) {
            ++three_actions;
            uint64_t group_key=0;
            if (store.ops->key_at(store.storage,group.infoset,&group_key) || !group_key) goto done;
            size_t index=(size_t)((group_key-1)/2500);
            if (index>=(size_t)used) goto done;
            if (group.infoset!=id)
                for (int h=0;h<4;++h)
                    if (fabs(batch.soa.deltas[group.offset+8+h])>1e-10)
                        raise_updated[tree[index].street]=1;
        }
        if (group.infoset==id) {
            if (group.actions!=3 || group.combos!=4) goto done;
            for (int i=0;i<12;++i) if (batch.soa.deltas[group.offset+i]!=0.) goto done;
            for (int h=0;h<4;++h) {
                double mass=0.;
                for (int a=0;a<3;++a) mass+=batch.soa.average_deltas[group.offset+4*a+h];
                if (!available(target_state,0,(pe_combo_id_t)h,NULL)) {
                    if (mass!=0.) goto done;
                    continue;
                }
                if (mass<=1e-12) goto done;
                for (int a=0;a<3;++a)
                    if (fabs(batch.soa.average_deltas[group.offset+4*a+h]-mass*good[4*a+h])>1e-9)
                        goto done;
                if (good[8+h]>0) locked_raise_observed=1;
            }
            found=1;
        }
    }
    /* Each public runout must update the fold/call response to the raise. */
    for (int r=0;r<49;++r) if (r!=target_turn) {
        uint64_t response_key=key(get(tree[target].child[2],target_turn,r),NULL);
        pe_infoset_id_t response_id=store.ops->find(store.storage,response_key);
        int observed=0;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            if (group.infoset==response_id && group.actions==2 && group.combos==4)
                observed=1;
        }
        if (response_id==PE_INFOSET_ID_INVALID || !observed) goto done;
    }
    if (found && three_actions && raise_updated[2] && locked_raise_observed &&
        (raise_scope!=2 || (raise_updated[0] && raise_updated[1]))) { result=0; stage="complete"; }
    if (result) fprintf(stderr,"raise updates: found=%d groups=%d updated=%d/%d/%d locked=%d\n",
                        found,three_actions,raise_updated[0],raise_updated[1],raise_updated[2],locked_raise_observed);
done:
    pe_update_batch_destroy(&batch); pe_traversal_ctx_destroy(&ctx);
    if (store.storage) store.ops->destroy(store.storage);
    printf("weighted full native raise smoke: %s (%s, flop/turn/river branches %d/%d/%d)\n",
           result?"failed":"passed",stage,raises[0],raises[1],raises[2]);
    return result;
}

/* Opt-in long solve. A finite iteration budget never implies convergence. */
static int full_solve(pe_vector_game_t game,int locked,unsigned limit,unsigned interval)
{
    puts(raise_scope==2 ? "fixture native-plo4-full-raises/v1" : "fixture native-plo4-full/v1");
    full_solve_store store={pe_storage_ram_ops(),NULL};
    pe_traversal_ctx_t ctx={0};pe_update_batch_t batch={0};
    pe_best_response_vector_config_t config=pe_best_response_vector_config_default();
    int result=2;
    if (!limit || !interval || store.ops->create(&store.storage,128)) return 1;
    if (locked && install_target(&store)) { result=1;goto done; }
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store.ops,store.storage)) { result=1;goto done; }
    for (unsigned iter=1;iter<=limit;++iter) {
        if (advance_full(&ctx,&store,iter,&batch)) { result=1;goto done; }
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
            double replay=replay_root(((const state *)game.root)->node,&store,&stats,NULL);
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
            if (locked) {
                replay_stats response_stats={0};
                double response_value=0;
                tree_node *root=((const state *)game.root)->node;
                if (checked_response(root,&store,ev.br_value[0]*scale,&response_stats,&response_value)) {
                    result=1;goto done;
                }
                printf("response native C iter %u EV %.17g\n",iter,response_value);
                print_replay_stats(&response_stats);
            }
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

static int response_check(pe_vector_game_t game)
{
    const pe_storage_ops_t *ops=pe_storage_ram_ops();
    full_solve_store store={ops,NULL};
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    pe_best_response_vector_result_t br={0};
    pe_best_response_vector_config_t config=pe_best_response_vector_config_default();
    replay_stats stats={0};
    double value=0,probs[4];
    int result=1,nonuniform=0;
    if (ops->create(&store.storage,128) || install_target(&store) ||
        pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,ops,store.storage)) goto done;
    for (unsigned iter=1;iter<=3;++iter)
        if (advance_full(&ctx,&store,iter,&batch)) goto done;
    /* Ensure this test exercises a learned, nonuniform frozen opponent. */
    for (size_t i=0;i<ops->count(store.storage);++i) {
        uint64_t k=0;
        if (ops->key_at(store.storage,(pe_infoset_id_t)i,&k) || !k) goto done;
        size_t index=(size_t)((k-1)/2500);
        if (index>=(size_t)used || tree[index].kind!=0 || tree[index].actor!=1) continue;
        pe_value_vec_t out={probs,4};
        if (average_strategy(NULL,k,0,&out,&store)) goto done;
        for (int h=0;h<4;++h) if (fabs(probs[h]-.5)>1e-6) nonuniform=1;
    }
    if (!nonuniform) goto done;
    pe_vector_game_t policy=game;
    policy.strategy=average_strategy;policy.user=&store;
    if (pe_best_response_vector(&policy,0,&config,&br)!=PE_SOLVER_OK || !br.converged ||
        checked_response(((const state *)game.root)->node,&store,
                         br.value*4./expected_full_br_mass,&stats,&value)) goto done;
    printf("weighted full native response: EV %.17g, target reach %.17g\n",value,stats.target_mass);
    result=0;
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);
    if (store.storage) ops->destroy(store.storage);
    if (result) fprintf(stderr,"weighted full native response check failed\n");
    return result;
}

static int cancel_evaluation;
static int cancellable_values(const void *state_ptr,const pe_reach_vec_t *reach,
                              pe_value_vec_t *out,uint8_t players,void *user)
{
    return cancel_evaluation?-1:values(state_ptr,reach,out,players,user);
}

static int checkpoint_path(char *path,size_t capacity)
{
#ifdef _WIN32
    char dir[MAX_PATH];
    if (capacity<MAX_PATH || !GetTempPathA(MAX_PATH,dir)) return -1;
    return GetTempFileNameA(dir,"p4n",0,path)?0:-1;
#else
    const char *dir=getenv("TMPDIR");
    if (!dir || !*dir) dir="/tmp";
    int n=snprintf(path,capacity,"%s/plo4_native_XXXXXX",dir);
    if (n<0 || (size_t)n>=capacity) return -1;
    int fd=mkstemp(path);
    if (fd<0) return -1;
    close(fd);
    return 0;
#endif
}

/* Compare histories by key because restored storage may use different IDs. */
static int same_history(full_solve_store *a,full_solve_store *b)
{
    if (a->ops->count(a->storage)!=b->ops->count(b->storage)) return 0;
    for (size_t i=0;i<a->ops->count(a->storage);++i) {
        uint64_t k=0;
        uint8_t af=0,bf=0;
        if (a->ops->key_at(a->storage,(pe_infoset_id_t)i,&k)) return 0;
        pe_infoset_id_t j=b->ops->find(b->storage,k);
        if (j==PE_INFOSET_ID_INVALID ||
            a->ops->get_flags(a->storage,(pe_infoset_id_t)i,&af) ||
            b->ops->get_flags(b->storage,j,&bf) || af!=bf) return 0;
        for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_LOCKED;++kind) {
            if (kind!=PE_VALUES_REGRET && kind!=PE_VALUES_AVERAGE &&
                (kind!=PE_VALUES_LOCKED || !(af&PE_INFOSET_LOCKED))) continue;
            size_t na=0,nb=0;
            const double *x=a->ops->values_const(a->storage,(pe_infoset_id_t)i,(pe_value_array_t)kind,&na);
            const double *y=b->ops->values_const(b->storage,j,(pe_value_array_t)kind,&nb);
            if (!x || !y || na!=nb || memcmp(x,y,na*sizeof(*x))) return 0;
        }
    }
    return 1;
}

static int lifecycle(pe_vector_game_t game)
{
    const pe_storage_ops_t *ops=pe_storage_ram_ops();
    const pe_persist_ops_t *persist=pe_persist_checkpoint_ops();
    full_solve_store base={ops,NULL},work={ops,NULL},fresh={ops,NULL},restored={ops,NULL},snapshot={ops,NULL};
    pe_traversal_ctx_t ctx={0},fresh_ctx={0},restored_ctx={0},river_ctx={0};
    pe_update_batch_t batch={0};
    pe_solver_config_t config=pe_solver_config_default();
    char path[1024]={0};
    uint64_t iteration=0;
    int result=1;
    const char *stage="create";
    game.terminal_values=cancellable_values;
    config.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    if (checkpoint_path(path,sizeof(path)) || ops->create(&base.storage,128) ||
        ops->create(&work.storage,128) || ops->create(&fresh.storage,128) ||
        ops->create(&restored.storage,128) || ops->create(&snapshot.storage,128)) goto done;
    pe_persist_target_t target={path,789u,921u,NULL,0u,1u};
    pe_persist_source_t source={path,789u,921u,NULL,0u,NULL,1u};
    stage="baseline";
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,ops,base.storage)) goto done;
    if (advance_full(&ctx,&base,1,&batch) ||
        persist->save(NULL,&target,&config,ops,base.storage,1) ||
        persist->load(NULL,&source,&config,ops,work.storage,&iteration) || iteration!=1 ||
        !same_history(&base,&work) ||
        persist->load(NULL,&source,&config,ops,snapshot.storage,&iteration) || iteration!=1 ||
        !same_history(&base,&snapshot)) goto done;
    stage="clone";
    pe_traversal_ctx_destroy(&ctx);
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,ops,work.storage)) goto done;
    pe_infoset_id_t root_id=ops->find(work.storage,key(game.root,NULL));
    const double *root_avg=root_id==PE_INFOSET_ID_INVALID?NULL:
        ops->values_const(work.storage,root_id,PE_VALUES_AVERAGE,NULL);
    double saved[8];
    if (!root_avg) goto done;
    memcpy(saved,root_avg,sizeof(saved));
    {
        pe_vector_game_t river=game;
        for (int k=0;k<used;++k) if (tree[k].target) {
            int r=target_turn==0?1:0;
            river.root=get(&tree[k],target_turn,r);
            break;
        }
        if (river.root==game.root || pe_traversal_ctx_init(&river_ctx,&river) ||
            pe_traversal_ctx_set_storage(&river_ctx,ops,work.storage) ||
            advance_full(&river_ctx,&work,2,&batch)) goto done;
        root_avg=ops->values_const(work.storage,root_id,PE_VALUES_AVERAGE,NULL);
        if (!root_avg || memcmp(saved,root_avg,sizeof(saved))) goto done;
        pe_traversal_ctx_destroy(&river_ctx);
    }
    stage="reset";
    /* Every lock change invalidates all ancestor history. */
    for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<49;++r) if (r!=target_turn) {
            uint64_t kkey=key(get(&tree[k],target_turn,r),NULL);
            if (ops->find(work.storage,kkey)==PE_INFOSET_ID_INVALID &&
                ops->resolve(work.storage,kkey,2,4,PE_STREET_UNKNOWN)==PE_INFOSET_ID_INVALID) goto done;
            double policy[8];
            target_policy(get(&tree[k],target_turn,r),policy);
            if (pe_traversal_set_lock_and_reset_checked(&ctx,kkey,policy,8,
                                                        keyed_action_legal,NULL)) goto done;
        }
    root_avg=ops->values_const(work.storage,root_id,PE_VALUES_AVERAGE,NULL);
    if (!root_avg) goto done;
    const double zero[8]={0};
    if (memcmp(root_avg,zero,sizeof(zero))) goto done;
    stage="clean rerun";
    if (install_target(&fresh) || pe_traversal_ctx_init(&fresh_ctx,&game) ||
        pe_traversal_ctx_set_storage(&fresh_ctx,ops,fresh.storage) ||
        advance_full(&ctx,&work,1,&batch) || advance_full(&fresh_ctx,&fresh,1,&batch) ||
        !same_history(&work,&fresh)) goto done;
    root_avg=ops->values_const(work.storage,root_id,PE_VALUES_AVERAGE,NULL);
    if (!root_avg || !memcmp(root_avg,zero,sizeof(zero))) goto done;
    /* Check emitted deltas as well as stored regrets. CFR+ clipping could
       otherwise hide an erroneous negative update at a locked infoset. */
    {
        size_t locked_groups=0;
        int root_updated=0;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            uint8_t flags=0;
            if (ops->get_flags(fresh.storage,group.infoset,&flags) ||
                group.actions!=2 || group.combos!=4) goto done;
            if (flags & PE_INFOSET_LOCKED) {
                ++locked_groups;
                for (int i=0;i<8;++i)
                    if (batch.soa.deltas[group.offset+i]!=0.) goto done;
            } else if (group.infoset==ops->find(fresh.storage,key(game.root,NULL))) {
                for (int i=0;i<8;++i)
                    if (fabs(batch.soa.deltas[group.offset+i])>1e-12) root_updated=1;
            }
        }
        if (!locked_groups || !root_updated) goto done;
    }
    for (int k=0;k<used;++k) if (tree[k].target)
        for (int r=0;r<49;++r) if (r!=target_turn) {
            pe_infoset_id_t id=ops->find(work.storage,key(get(&tree[k],target_turn,r),NULL));
            const double *reg=ops->values_const(work.storage,id,PE_VALUES_REGRET,NULL);
            if (id==PE_INFOSET_ID_INVALID || !reg) goto done;
            if (memcmp(reg,zero,sizeof(zero))) goto done;
        }
    stage="checkpoint";
    if (persist->save(NULL,&target,&config,ops,work.storage,1) ||
        persist->load(NULL,&source,&config,ops,restored.storage,&iteration) ||
        iteration!=1 || !same_history(&work,&restored) ||
        pe_traversal_ctx_init(&restored_ctx,&game) ||
        pe_traversal_ctx_set_storage(&restored_ctx,ops,restored.storage)) goto done;
    stage="cancellation";
    {
        cancel_evaluation=1;
        int failed=advance_full(&restored_ctx,&restored,2,&batch);
        cancel_evaluation=0;
        if (!failed || !same_history(&work,&restored)) goto done;
    }
    stage="resume";
    if (advance_full(&ctx,&work,2,&batch) ||
        advance_full(&restored_ctx,&restored,2,&batch) || !same_history(&work,&restored)) goto done;
    if (!same_history(&base,&snapshot)) goto done;
    result=0;
done:
    cancel_evaluation=0;
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);pe_traversal_ctx_destroy(&fresh_ctx);
    pe_traversal_ctx_destroy(&restored_ctx);pe_traversal_ctx_destroy(&river_ctx);
    if (base.storage) ops->destroy(base.storage);
    if (work.storage) ops->destroy(work.storage);
    if (fresh.storage) ops->destroy(fresh.storage);
    if (restored.storage) ops->destroy(restored.storage);
    if (snapshot.storage) ops->destroy(snapshot.storage);
    if (*path) remove(path);
    printf("weighted full native lifecycle: %s (%s)\n",result?"failed":"passed",stage);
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
    if (argc==2 && !strcmp(argv[1],"--river-raise-smoke")) raise_scope=1;
    if (argc==2 && !strcmp(argv[1],"--all-street-raise-smoke")) raise_scope=2;
    if (argc>1 && !strcmp(argv[1],"--solve-raises")) raise_scope=2;
    init_cards();
    for (int h=0;h<4;++h)
        CHECK(fabs(expected_delta[0][h]-expected_delta[1][h])>1e-8);
    tree_node *root=decision(0,0,0,0,10,0,0,"");
    CHECK(root!=NULL);
    if (!root || used>=TREE_CAP || failures) return 1;
    pe_vector_game_t game={0};
    game.root=get(root,-1,-1);game.player_count=2;game.combo_count=4;
    game.is_terminal=terminal;game.is_chance=chance;game.acting_player=actor;
    game.action_count=actions;game.infoset_key=key;game.apply_action=step;
    game.chance_outcome_count=outcomes;game.chance_outcome_weight=weight;
    game.apply_chance=deal;game.terminal_values=values;game.combo_compatible=compatible;
    game.combo_available=available;game.chance_weight_denominator=denominator;
    game.combo_prior=prior;
    game.locked_action_legal=live_action_legal;
    if (argc==2 && raise_scope) return raise_smoke(game);
    if (argc==2 && !strcmp(argv[1],"--lifecycle")) return lifecycle(game);
    if (argc==2 && !strcmp(argv[1],"--response-check")) return response_check(game);
    if (argc==2 && !strcmp(argv[1],"--combo-legality")) return combo_legality(game);
    if (argc>1) {
        if (argc!=5 || (strcmp(argv[1],"--solve") && strcmp(argv[1],"--solve-raises")) ||
            (strcmp(argv[2],"A") && strcmp(argv[2],"B"))) {
            fprintf(stderr,"usage: %s --solve|--solve-raises A|B max_iterations measure_interval\n",argv[0]);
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
