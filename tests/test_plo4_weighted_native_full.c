/* Full public-card, weighted blocked PLO4 fixed-profile traversal for #789. */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdio.h>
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
int main(void)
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
    check_run(game,0);check_run(game,1);
    printf("weighted full public chance: 19680 legal deals, %d betting nodes, failures=%d\n",
           used,failures);
    return failures?1:0;
}

#endif
