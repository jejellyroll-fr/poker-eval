/* Bounded #789 native vector traversal with one legal river pot raise.
 * The independent evaluator aggregates hidden hands before choosing actions.
 * PLO4 high, zero rake, 10 BB pot with 5 BB sunk per seat and 100 BB
 * remaining stacks. Checks, pot bets, calls, folds and one river pot raise
 * are offered when legal. The blocked fixture also tests one pot raise on
 * each street. The two turn and two river cards are restricted
 * ordered runouts, uniform conditional on the fixed private ranges. A second
 * fixture excludes one overlapping private pair and renormalizes the prior
 * over the three legal pairs.
 * Values are net BB from the initial contribution baseline.
 *
 * This test creates fresh storage for each flop solve. Persistent checkpoint
 * formats, cancellation and river-only native re-solving are outside this
 * fixture's certification scope.
 */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_betting_state.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/games/eval_omaha.h>
#include <math.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;
static int blocked_fixture;
static int all_street_raises;
static int include_half;
static int swapped_fixture;
static pe_solver_t *stop_solver;
static pe_solver_status_t stop_status;
#define CHECK(c, msg) do { if (!(c)) { fprintf(stderr, "FAIL %s: %s\n", #c, msg); ++failures; } } while (0)
static const char *hands[2][2][4] = {
    {{"Ah","Qc","Jd","Tc"},{"3c","4h","7s","8h"}},
    {{"Kc","Kh","9c","9h"},{"Kd","Ad","Qd","Jc"}}
};
static const char *board[] = {"Ks","9d","6d","2d","2s","3d","3s"};
typedef struct node {
    int kind, actor, street, t, r, winner, count, target;
    double pot, spent[2];
    struct node *child[3];
} node;
#define MAX_NODES 50000
static node nodes[MAX_NODES];
static int used;
static double shares[2][2][2][2], profile[MAX_NODES][2][3], frozen[MAX_NODES][2][3];

static int card(const char *s)
{
    const char *ranks="23456789TJQKA", *suits="hdcs";
    const char *r=strchr(ranks,s[0]), *u=strchr(suits,s[1]);
    return r && u ? StdDeck_MAKE_CARD((int)(r-ranks),(int)(u-suits)) : -1;
}
static StdDeck_CardMask mask(const char **cards,int n)
{
    StdDeck_CardMask m;
    StdDeck_CardMask_RESET(m);
    for (int i=0;i<n;++i) StdDeck_CardMask_SET(m,card(cards[i]));
    return m;
}
static node *alloc_node(void)
{
    if (used >= (int)(sizeof(nodes)/sizeof(nodes[0]))) exit(2);
    return &nodes[used++];
}
static node *build(int,int,int,double,double,double,double,int,int,int,int);

/* Replay the public tree through the generic betting kernel. Keep this
 * independent of build's owed/pot arithmetic so a wrong edge or price is
 * visible even when the solver converges on the wrong game. */
static pe_action_t semantic(pe_action_kind_t kind,pe_amount_kind_t unit,double amount)
{
    pe_action_t a=pe_action_invalid();
    a.kind=kind; a.amount_kind=unit; a.amount=amount;
    return a;
}

static void audit_betting(const node *n,const pe_betting_state_t *s,
                          const pe_betting_rules_t *rules,int raised)
{
    if (n->kind==2 || n->kind==1) {
        CHECK(s->round_complete,"tree closes an unfinished betting round");
        CHECK(fabs(n->pot-s->pot)<1e-9,"closed pot differs from betting kernel");
        for (int p=0;p<2;++p)
            CHECK(fabs(n->spent[p]-(100-s->stack[p]))<1e-9,"closed investment differs");
        if (n->kind==2) {
            CHECK((n->winner>=0)==!!s->terminal,"terminal type differs");
            if (s->terminal) CHECK(n->winner==s->winner,"fold winner differs");
        } else {
            double stacks[2]={s->stack[0],s->stack[1]};
            pe_betting_state_t next;
            CHECK(!s->terminal && n->count==2,"invalid chance boundary");
            if (pe_betting_state_init(&next,rules,stacks,2,0,s->pot,0)!=PE_BETTING_OK) {
                CHECK(0,"next street initialization"); return;
            }
            for (int i=0;i<n->count;++i) audit_betting(n->child[i],&next,rules,0);
        }
        return;
    }
    CHECK(!s->round_complete && !s->terminal && s->to_act==n->actor,"actor differs");
    if (s->round_complete || s->terminal || s->to_act!=n->actor) return;
    int p=s->to_act, edges=0;
    double owed=fmax(0,s->to_call-s->round_contrib[p]);
    pe_action_t actions[3];
    int next_raised[3]={raised,raised,raised};
    if (owed>1e-9) {
        actions[edges++]=semantic(PE_ACTION_FOLD,PE_AMOUNT_NONE,0);
        actions[edges++]=semantic(PE_ACTION_CALL,PE_AMOUNT_NONE,0);
        /* A maximum raise adds the pot after calling to the call itself. */
        pe_action_t pot_raise=semantic(PE_ACTION_RAISE,PE_AMOUNT_CHIPS,s->pot+owed);
        if ((n->street==2 || all_street_raises) && !raised &&
            pe_betting_action_is_legal(s,rules,&pot_raise)==PE_BETTING_OK) {
            actions[edges]=pot_raise; next_raised[edges++]=1;
        }
    } else {
        actions[edges++]=semantic(PE_ACTION_CHECK,PE_AMOUNT_NONE,0);
        pe_action_t half=semantic(PE_ACTION_BET,PE_AMOUNT_CHIPS,s->pot/2);
        pe_action_t pot=semantic(PE_ACTION_BET,PE_AMOUNT_CHIPS,s->pot);
        if (include_half && pe_betting_action_is_legal(s,rules,&half)==PE_BETTING_OK)
            actions[edges++]=half;
        if (pe_betting_action_is_legal(s,rules,&pot)==PE_BETTING_OK) actions[edges++]=pot;
    }
    CHECK(n->count==edges,"action count differs from legal abstraction");
    if (n->count!=edges) return;
    for (int i=0;i<edges;++i) {
        pe_betting_state_t next;
        if (pe_betting_apply_action(s,rules,&actions[i],&next)!=PE_BETTING_OK) {
            CHECK(0,"tree advertises an illegal action"); continue;
        }
        audit_betting(n->child[i],&next,rules,next_raised[i]);
    }
}

static void check_betting_tree(void)
{
    const double stacks[2]={100,100};
    pe_betting_rules_t rules;
    pe_betting_state_t root_state;
    pe_betting_rules_default(&rules,2);
    rules.pot_limit=1;
    if (pe_betting_state_init(&root_state,&rules,stacks,2,0,10,0)!=PE_BETTING_OK) {
        CHECK(0,"root betting state"); return;
    }
    for (int fixture=0;fixture<3;++fixture) {
        all_street_raises=fixture>=1;
        include_half=fixture==2;
        used=0; memset(nodes,0,sizeof(nodes));
        node *root=build(0,0,0,0,10,0,0,0,0,0,0);
        audit_betting(root,&root_state,&rules,0);
        printf("betting audit fixture %d: %d nodes\n",fixture,used);
    }
}
static node *close_street(int street,double pot,double a,double b,int t,int r)
{
    node *n=alloc_node();
    n->street=street; n->t=t; n->r=r;
    n->pot=pot; n->spent[0]=a; n->spent[1]=b;
    if (street==2) {
        n->kind=2; n->winner=-1; n->pot=pot; n->spent[0]=a; n->spent[1]=b;
    } else {
        n->kind=1; n->count=2;
        for (int k=0;k<2;++k)
            n->child[k]=build(street+1,0,0,0,pot,a,b,street==0?k:t,street==1?k:r,0,0);
    }
    return n;
}
static node *build(int street,int actor,int checks,double owed,double pot,double a,double b,
                   int t,int r,int raised,int target_line)
{
    node *n=alloc_node();
    n->kind=0; n->actor=actor; n->street=street; n->t=t; n->r=r;
    n->target=street==2 && t==0 && actor==0 && target_line && owed>0;
    if (owed>0) {
        node *fold=alloc_node();
        fold->kind=2; fold->winner=1-actor; fold->pot=pot;
        fold->spent[0]=a; fold->spent[1]=b; fold->t=t; fold->r=r;
        n->child[0]=fold;
        n->child[1]=close_street(street,pot+owed,a+(actor==0?owed:0),
                                  b+(actor==1?owed:0),t,r);
        n->count=2;
        /* Pot raise costs call + pot after call. A pot bet is always a
         * full raise in this abstraction. Both stacks start at 100 BB. */
        double amount=pot+2*owed, left=100-(actor==0?a:b);
        if ((street==2 || all_street_raises) && !raised &&
            amount<=left && amount-owed>=owed) {
            n->child[2]=build(street,1-actor,0,amount-owed,pot+amount,
                              a+(actor==0?amount:0),b+(actor==1?amount:0),
                              t,r,1,0);
            n->count=3;
        }
    } else {
        n->child[0]=checks?close_street(street,pot,a,b,t,r):
            build(street,1-actor,1,0,pot,a,b,t,r,0,0);
        n->count=1;
        double left=fmin(100-a,100-b);
        if (include_half && pot/2>=1 && pot/2<=left) {
            double amount=pot/2;
            n->child[n->count++]=build(street,1-actor,0,amount,pot+amount,
                              a+(actor==0?amount:0),b+(actor==1?amount:0),
                              t,r,0,0);
        }
        if (pot<=left) {
            /* The target is reached only after five checks then a bet. */
            int target=street==2 && checks==1 && fabs(pot-10)<1e-12;
            n->child[n->count++]=build(street,1-actor,0,pot,2*pot,
                              a+(actor==0?pot:0),b+(actor==1?pot:0),
                              t,r,0,target);
        }
    }
    return n;
}
static int isterm(const void *s,void *u) { (void)u;return ((const node*)s)->kind==2; }
static int ischance(const void *s,void *u) { (void)u;return ((const node*)s)->kind==1; }
static uint16_t count(const void *s,void *u) { (void)u;return (uint16_t)((const node*)s)->count; }
static double weight(const void *s,uint16_t a,void *u) { (void)s;(void)a;(void)u;return 1; }
static const void *step(const void *s,uint16_t a,void *u)
{ (void)u;return a<((const node*)s)->count?((const node*)s)->child[a]:NULL; }
static const void *chance_step(const void *s,int a,void *u)
{ return a>=0?step(s,(uint16_t)a,u):NULL; }
static int actor(const void *s,void *u) { (void)u;return ((const node*)s)->actor; }
static uint64_t key(const void *s,void *u) { (void)u;return (uint64_t)(((const node*)s)-nodes)+1; }
static int compatible(const void *s,uint8_t p,pe_combo_id_t i,uint8_t q,pe_combo_id_t j,void *u)
{
    (void)s;(void)u;
    if (p==q) return i==j;
    if (i>=2 || j>=2) return -1;
    for (int a=0;a<4;++a) for (int b=0;b<4;++b)
        if (!strcmp(hands[p][i][a],hands[q][j][b])) return 0;
    return 1;
}
static int terminal(const void *s,const pe_reach_vec_t *reach,pe_value_vec_t *v,
                    uint8_t players,void *u)
{
    const node *n=s; (void)u;
    if (stop_solver) {
        pe_solver_t *solver=stop_solver;
        stop_solver=NULL;
        stop_status=pe_solver_stop(solver);
    }
    if (players!=2) return -1;
    for (int p=0;p<2;++p) for (int i=0;i<2;++i) {
        double mass=0,val=0;
        for (int j=0;j<2;++j) {
            if (!compatible(s,p,i,1-p,j,NULL)) continue;
            double w=reach[1-p].v[j];
            double sh=n->winner>=0?(n->winner==0?1:0):
                shares[n->t][n->r][p==0?i:j][p==0?j:i];
            double x=sh*n->pot-n->spent[0]-5;
            mass+=w; val+=w*(p==0?x:-x);
        }
        v[p].v[i]=mass>0?val/mass:0;
    }
    return 0;
}
static int fixed(const node *n,int mode)
{ return n->kind==0 && ((mode==1 && n->target) || (mode==2 && n->actor==1)); }

/* Return the hero value for one own hand, with opponent reach in w.
 * Maximization occurs after summing the two hidden opponent hands. */
static double value(const node *n,int hero,int hand,const double w[2],int response,int mode)
{
    if (n->kind==2) {
        double v=0;
        for (int j=0;j<2;++j) {
            double sh=n->winner>=0?(n->winner==0?1:0):
                shares[n->t][n->r][hero==0?hand:j][hero==0?j:hand];
            double x=sh*n->pot-n->spent[0]-5;
            v+=w[j]*(hero==0?x:-x);
        }
        return v;
    }
    if (n->kind==1)
        return .5*(value(n->child[0],hero,hand,w,response,mode)+
                   value(n->child[1],hero,hand,w,response,mode));
    size_t index=(size_t)(n-nodes);
    double v=0, best=-INFINITY;
    for (int a=0;a<n->count;++a) {
        if (n->actor==hero) {
            double q=value(n->child[a],hero,hand,w,response,mode);
            if (response && !(mode==1 && n->target && hero==0)) best=fmax(best,q);
            else v+=profile[index][hand][a]*q;
        } else {
            double next[2];
            for (int j=0;j<2;++j) next[j]=w[j]*profile[index][j][a];
            v+=value(n->child[a],hero,hand,next,response,mode);
        }
    }
    return isfinite(best)?best:v;
}
static double measure(const node *root,int hero,int response,int mode)
{
    double v=0, total=0;
    for (int i=0;i<2;++i) for (int j=0;j<2;++j)
        total+=compatible(root,hero,i,1-hero,j,NULL)>0;
    for (int i=0;i<2;++i) {
        double w[2];
        for (int j=0;j<2;++j)
            w[j]=compatible(root,hero,i,1-hero,j,NULL)>0 ? 1./total : 0.;
        v+=value(root,hero,i,w,response,mode);
    }
    return v;
}
static uint64_t fixture_digest(void)
{
    /* FNV-1a over the canonical fixture description and the showdown table. */
    const char *description="PLO4;pot=10;stack=100;sunk=5;rake=0;"
        "check,pot,fold,call,river-pot-raise;fold=0.8,0.2";
    uint64_t hash=UINT64_C(14695981039346656037);
    for (const char *p=description;*p;++p)
        hash=(hash^(unsigned char)*p)*UINT64_C(1099511628211);
    if (all_street_raises) {
        const char *extra=";one-pot-raise-per-street";
        for (const char *p=extra;*p;++p)
            hash=(hash^(unsigned char)*p)*UINT64_C(1099511628211);
    }
    if (include_half) {
        const char *extra=";half-pot-and-pot-bets";
        for (const char *p=extra;*p;++p)
            hash=(hash^(unsigned char)*p)*UINT64_C(1099511628211);
    }
    for (int p=0;p<2;++p) for (int h=0;h<2;++h) for (int c=0;c<4;++c)
        for (const char *s=hands[p][h][c];*s;++s)
            hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int c=0;c<7;++c) for (const char *s=board[c];*s;++s)
        hash=(hash^(unsigned char)*s)*UINT64_C(1099511628211);
    for (int t=0;t<2;++t) for (int r=0;r<2;++r)
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            hash=(hash^(unsigned char)(2*shares[t][r][i][j]))*UINT64_C(1099511628211);
    return hash;
}
static double target_mass(const node *n,const double reach[2][2])
{
    if (n->kind==2) return 0;
    if (n->target) return reach[0][0]+reach[0][1]+reach[1][0]+reach[1][1];
    if (n->kind==1)
        return .5*(target_mass(n->child[0],reach)+target_mass(n->child[1],reach));
    double mass=0;
    for (int a=0;a<n->count;++a) {
        double next[2][2];
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            next[i][j]=reach[i][j]*profile[n-nodes][n->actor==0?i:j][a];
        mass+=target_mass(n->child[a],next);
    }
    return mass;
}
static void snapshot(const pe_storage_ops_t *store,void *storage,int mode)
{
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        const node *n=&nodes[i];
        pe_infoset_id_t id=store->find(storage,(uint64_t)i+1);
        const double *avg=id!=PE_INFOSET_ID_INVALID?
            store->values_const(storage,id,PE_VALUES_AVERAGE,NULL):NULL;
        const double *locked=id!=PE_INFOSET_ID_INVALID && fixed(n,mode)?
            store->values_const(storage,id,PE_VALUES_LOCKED,NULL):NULL;
        if (fixed(n,mode)) CHECK(locked!=NULL,"fixed policy stored");
        for (int h=0;h<2;++h) {
            double sum=0;
            for (int a=0;a<n->count;++a) sum+=avg?avg[2*a+h]:0;
            for (int a=0;a<3;++a) {
                double p=a<n->count?(sum>0?avg[2*a+h]/sum:1./n->count):0;
                if (fixed(n,mode)) p=a<n->count && locked?locked[2*a+h]:0;
                profile[i][h][a]=p;
            }
        }
    }
}
static double last_ev;
static int solve(pe_vector_game_t game,node *root,int mode)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    void *storage=NULL;
    int ok=0, root_updated=0;
    double ev=0,g0=0,g1=0;
    if (store->create(&storage,128) || !storage) return 1;
    for (int i=0;i<used;++i) if (fixed(&nodes[i],mode)) {
        int actions=nodes[i].count;
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,(uint16_t)actions,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        if (!v) goto done;
        for (int h=0;h<2;++h) for (int a=0;a<actions;++a)
            v[2*a+h]=mode==1?(a==0?(h==0?.8:.2):a==1?(h==0?.2:.8):0):frozen[i][h][a];
        if (store->set_flags(storage,id,PE_INFOSET_LOCKED,0)) goto done;
    }
    if (pe_traversal_ctx_init(&ctx,&game) || pe_traversal_ctx_set_storage(&ctx,store,storage))
        goto done;
    for (int iter=1;iter<=30000;++iter) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(&ctx,iter) || ops->run_iteration(&ctx,&batch) ||
            ops->end_iteration(&ctx,iter)) goto done;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            double *reg=store->values(storage,group.infoset,PE_VALUES_REGRET,NULL);
            double *avg=store->values(storage,group.infoset,PE_VALUES_AVERAGE,NULL);
            uint64_t k=0;
            if (!reg || !avg || group.combos!=2 || group.actions>3 ||
                store->key_at(storage,group.infoset,&k)) goto done;
            if (k && k<=(uint64_t)used && fixed(&nodes[k-1],mode)) {
                const double *locked=store->values_const(storage,group.infoset,PE_VALUES_LOCKED,NULL);
                if (!locked) goto done;
                for (int h=0;h<2;++h) {
                    double total=0;
                    for (int a=0;a<group.actions;++a)
                        total+=batch.soa.average_deltas[group.offset+2*a+h];
                    for (int a=0;a<group.actions;++a) {
                        double observed=batch.soa.average_deltas[group.offset+2*a+h];
                        /* Verify the traversal's emitted average, before any
                         * policy is read back for independent evaluation. */
                        if (total>1e-12 && fabs(observed-total*locked[2*a+h])>1e-9)
                            goto done;
                    }
                }
            }
            for (int j=0;j<group.actions*2;++j) {
                double delta=batch.soa.deltas[group.offset+j];
                if (k==key(root,NULL) && fabs(delta)>1e-10) root_updated=1;
                if (k && k<=(uint64_t)used && fixed(&nodes[k-1],mode) && fabs(delta)>1e-10)
                    goto done;
                reg[j]=fmax(0,reg[j]+delta);
                avg[j]+=batch.soa.average_deltas[group.offset+j];
            }
        }
        if (iter%25==0) {
            snapshot(store,storage,mode);
            ev=measure(root,0,0,mode);
            g0=measure(root,0,1,mode)-ev;
            g1=measure(root,1,1,0)+ev;
            if (g0<=.02 && (mode==2 || g1<=.02)) { ok=1; break; }
        }
    }
    CHECK(root_updated,"unlocked ancestor updated");
    const double expected[3]={-5,-7.5,-5};
    /* The blocked A/B values are independently computed by
       research.node_lock_wave1.plo4_native_blockers_reference. */
    if (blocked_fixture && mode<2)
        CHECK(fabs(ev-(swapped_fixture?5.:(mode==0?-5.:(include_half?-7.:-8.))))<=.021,
              "blocked root versus sequence-form reference");
    else if (!blocked_fixture)
        CHECK(fabs(ev-expected[mode])<=.021,"root value versus sequence-form reference");
    last_ev=ev;
    if (mode<2 && !blocked_fixture) {
        const node *turn_chance=root->child[0]->child[0];
        CHECK(turn_chance->kind==1,"turn chance after flop checks");
        for (int t=0;t<2;++t) {
            double turn_ev=measure(turn_chance->child[t],0,0,mode);
            double expected_turn=mode==1 && t==0?-10:-5;
            double best0=measure(turn_chance->child[t],0,1,mode);
            double best1=-measure(turn_chance->child[t],1,1,mode);
            CHECK(fabs(turn_ev-expected_turn)<=.06,"conditional turn value");
            CHECK(best0-turn_ev<=.06 && turn_ev-best1<=.06,
                  "conditional turn admissible responses");
            printf("mode %c turn %s after checks EV %.9f BB\n",'A'+mode,board[3+t],turn_ev);
        }
    }
    double prior[2][2], total=0;
    for (int i=0;i<2;++i) for (int j=0;j<2;++j)
        total+=compatible(root,0,i,1,j,NULL)>0;
    for (int i=0;i<2;++i) for (int j=0;j<2;++j)
        prior[i][j]=compatible(root,0,i,1,j,NULL)>0 ? 1./total : 0.;
    double mass=target_mass(root,prior);
    printf("river raise mode %c target mass %.9f\n",'A'+mode,mass);
    if (mode==1 && !swapped_fixture) CHECK(mass>(include_half?.1:.4),"locked path reached");
    if (mode==1 && swapped_fixture) {
        CHECK(mass>0 && mass<.001,"opponent avoids but can reach locked path");
        CHECK(fabs(mass-.000101060)<.000001,"swapped lock reach regression");
    }
    printf("river raise mode %c EV %.9f gains %.9f %.9f\n",'A'+mode,ev,g0,g1);
    if (mode==1) memcpy(frozen,profile,sizeof(frozen));
    if (mode==2) for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].actor==1)
        for (int h=0;h<2;++h) for (int a=0;a<nodes[i].count;++a)
            CHECK(fabs(profile[i][h][a]-frozen[i][h][a])<1e-12,"frozen opponent");
done:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    store->destroy(storage);
    return !ok;
}
static int init_shares(void)
{
    memset(shares,0,sizeof(shares));
    for (int t=0;t<2;++t) for (int r=0;r<2;++r) {
        const char *b[]={board[0],board[1],board[2],board[3+t],board[5+r]};
        StdDeck_CardMask bm=mask(b,5);
        for (int i=0;i<2;++i) for (int j=0;j<2;++j) {
            HandVal x,y;
            if (!compatible(NULL,0,i,1,j,NULL)) continue;
            if (StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&x) ||
                StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&y)) return 1;
            shares[t][r][i][j]=x>y?1:x<y?0:.5;
        }
    }
    return 0;
}

static void check_pot_raise_prices(const node *root)
{
    const node *street=root;
    for (int s=0;s<3;++s) {
        /* Starting from a 10 BB pot, bet 10, raise by adding 40,
           then call the remaining 30. The resulting pot is 90. */
        CHECK(street && street->kind==0 && street->street==s,"street start");
        if (!street || street->kind!=0) return;
        const node *response=street->child[include_half?2:1];
        CHECK(response && response->count==3,"pot raise available");
        if (!response || response->count!=3) return;
        const node *call=response->child[2];
        CHECK(call && call->count==2,"call facing raise");
        if (!call || call->count!=2) return;
        const node *closed=call->child[1];
        CHECK(closed && fabs(closed->pot-90.)<1e-12 &&
              fabs(closed->spent[0]-40.)<1e-12 &&
              fabs(closed->spent[1]-40.)<1e-12,"pot raise price");
        if (include_half) {
            const node *half=street->child[1];
            CHECK(half && half->count==3,"half-pot raise available");
            if (!half || half->count!=3) return;
            const node *half_call=half->child[2];
            CHECK(half_call && half_call->count==2,"call facing half-pot raise");
            if (!half_call || half_call->count!=2) return;
            const node *half_closed=half_call->child[1];
            CHECK(half_closed && fabs(half_closed->pot-60.)<1e-12 &&
                  fabs(half_closed->spent[0]-25.)<1e-12 &&
                  fabs(half_closed->spent[1]-25.)<1e-12,"half-pot raise price");
        }
        if (s<2) {
            const node *second=street->child[0];
            const node *chance=second->child[0];
            CHECK(chance && chance->kind==1,"check-through chance");
            if (!chance || chance->kind!=1) return;
            street=chance->child[0];
        }
    }
}

/* Advance a real vector traversal, committing its complete batch only after
   traversal succeeds. The game may start at a river node for the control. */
static int advance_game(pe_vector_game_t game,const pe_storage_ops_t *store,
                        void *storage,unsigned iteration)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    int rc=-1;
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store,storage) ||
        ops->begin_iteration(&ctx,iteration) || ops->run_iteration(&ctx,&batch) ||
        ops->end_iteration(&ctx,iteration)) goto done;
    for (size_t j=0;j<batch.soa.group_count;++j) {
        pe_update_group_t g=batch.soa.groups[j];
        size_t count=(size_t)g.actions*g.combos;
        double *reg=store->values(storage,g.infoset,PE_VALUES_REGRET,NULL);
        double *avg=store->values(storage,g.infoset,PE_VALUES_AVERAGE,NULL);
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

static void check_lock_lifecycle(pe_vector_game_t game)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_persist_ops_t *persist=pe_persist_checkpoint_ops();
    const char *path="test_plo4_multi_size_lock_lifecycle.bin";
    pe_persist_target_t target={path,789u,3u,NULL,0u};
    pe_persist_source_t source={path,789u,3u,NULL,0u,NULL};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_traversal_ctx_t ctx={0};
    void *scenario=NULL,*fresh=NULL,*restored=NULL;
    uint64_t target_key=0,iteration=0,root_key=key(game.root,NULL);
    double before[6]={0},after[6]={0};
    for (int i=0;i<used && !target_key;++i)
        if (nodes[i].kind==0 && nodes[i].target) target_key=(uint64_t)i+1;
    CHECK(target_key!=0,"lifecycle target");
    if (!target_key || store->create(&scenario,128) || store->create(&fresh,128) ||
        store->create(&restored,128)) { CHECK(0,"lifecycle stores"); goto done; }
    CHECK(advance_game(game,store,scenario,1)==0 &&
          advance_game(game,store,scenario,2)==0,"baseline history");
    pe_infoset_id_t root_id=store->find(scenario,root_key);
    CHECK(root_id!=PE_INFOSET_ID_INVALID,"root exists");
    if (root_id==PE_INFOSET_ID_INVALID) goto done;
    const double *v=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(v!=NULL,"root average");
    if (!v) goto done;
    size_t root_count=(size_t)((const node *)game.root)->count*2;
    memcpy(before,v,root_count*sizeof(double));
    pe_vector_game_t river=game;
    river.root=&nodes[target_key-1];
    CHECK(advance_game(river,store,scenario,3)==0,"river-only traversal");
    v=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(v && !memcmp(before,v,root_count*sizeof(double)),"river-only changed root");
    CHECK(pe_traversal_ctx_init(&ctx,&game)==0 &&
          pe_traversal_ctx_set_storage(&ctx,store,scenario)==0,"reset context");
    /* Target faces a bet and offers fold, call and a pot raise. */
    int actions=nodes[target_key-1].count;
    double policy[6]={.8,.2,.2,.8,0,0};
    CHECK(actions==3,"target action count");
    if (actions!=3) goto done;
    CHECK(pe_traversal_set_lock_and_reset(&ctx,target_key,policy,6)==0,
          "checked lock resets history");
    v=store->values_const(scenario,root_id,PE_VALUES_AVERAGE,NULL);
    CHECK(v!=NULL,"root average after reset");
    if (v) memcpy(after,v,root_count*sizeof(double));
    const double zero[6]={0};
    CHECK(!memcmp(after,zero,root_count*sizeof(double)),"root history cleared");
    pe_traversal_ctx_destroy(&ctx);
    pe_infoset_id_t id=store->resolve(fresh,target_key,3,2,PE_STREET_UNKNOWN);
    double *locked=store->values(fresh,id,PE_VALUES_LOCKED,NULL);
    CHECK(locked!=NULL,"fresh lock storage");
    if (!locked) goto done;
    memcpy(locked,policy,sizeof(policy));
    CHECK(store->set_flags(fresh,id,PE_INFOSET_LOCKED,0)==0,"fresh lock flag");
    CHECK(advance_game(game,store,scenario,1)==0 && advance_game(game,store,fresh,1)==0,
          "clean root restarts");
    CHECK(persist->save(NULL,&target,&cfg,store,scenario,1)==0,"save locked scenario");
    CHECK(persist->load(NULL,&source,&cfg,store,restored,&iteration)==0 && iteration==1,
          "load locked scenario");
    CHECK(advance_game(game,store,scenario,2)==0 &&
          advance_game(game,store,restored,2)==0 &&
          advance_game(game,store,fresh,2)==0,"continue locked scenarios");
    pe_infoset_id_t locked_id=store->find(scenario,target_key);
    CHECK(locked_id!=PE_INFOSET_ID_INVALID,"locked infoset exists");
    if (locked_id!=PE_INFOSET_ID_INVALID) {
        const double *reg=store->values_const(scenario,locked_id,PE_VALUES_REGRET,NULL);
        const double *lock=store->values_const(scenario,locked_id,PE_VALUES_LOCKED,NULL);
        CHECK(reg && !memcmp(reg,zero,sizeof(policy)),"locked regrets remain zero");
        CHECK(lock && !memcmp(lock,policy,sizeof(policy)),"locked policy preserved");
    }
    const double *root_reg=store->values_const(scenario,root_id,PE_VALUES_REGRET,NULL);
    double root_magnitude=0;
    if (root_reg) for (size_t k=0;k<root_count;++k) root_magnitude+=fabs(root_reg[k]);
    CHECK(root_reg && root_magnitude>1e-10,"unlocked ancestor receives regret updates");
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        uint64_t k=(uint64_t)i+1;
        pe_infoset_id_t a=store->find(scenario,k),b=store->find(restored,k),c=store->find(fresh,k);
        CHECK(a!=PE_INFOSET_ID_INVALID && b!=PE_INFOSET_ID_INVALID && c!=PE_INFOSET_ID_INVALID,
              "matching infosets");
        if (a==PE_INFOSET_ID_INVALID || b==PE_INFOSET_ID_INVALID || c==PE_INFOSET_ID_INVALID) continue;
        for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
            size_t na=0,nb=0,nc=0;
            const double *x=store->values_const(scenario,a,(pe_value_array_t)kind,&na);
            const double *y=store->values_const(restored,b,(pe_value_array_t)kind,&nb);
            const double *z=store->values_const(fresh,c,(pe_value_array_t)kind,&nc);
            CHECK(x && y && z && na==nb && na==nc &&
                  !memcmp(x,y,na*sizeof(double)) && !memcmp(x,z,na*sizeof(double)),
                  "resumed or clean history differs");
        }
    }
done:
    pe_traversal_ctx_destroy(&ctx);
    if (scenario) store->destroy(scenario);
    if (fresh) store->destroy(fresh);
    if (restored) store->destroy(restored);
    remove(path);
}

static void check_graceful_stop(pe_vector_game_t game)
{
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    pe_solver_t *stopped=NULL,*single=NULL;
    uint64_t target_key=0;
    double policy[6]={.8,.2,.2,.8,0,0};
    for (int i=0;i<used && !target_key;++i)
        if (nodes[i].kind==0 && nodes[i].target) target_key=(uint64_t)i+1;
    CHECK(target_key!=0,"stop target");
    game.strategy=NULL;
    deps.vector_game=&game;
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=(unsigned)used;
    cfg.problem.expected_actions=3u;
    cfg.problem.expected_combos=2u;
    cfg.max_iterations=3u;
    stopped=pe_solver_create(&cfg,&deps);
    cfg.max_iterations=1u;
    single=pe_solver_create(&cfg,&deps);
    CHECK(stopped && single,"create stop controls");
    if (!stopped || !single || !target_key) goto done;
    pe_solver_t *solvers[2]={stopped,single};
    for (int i=0;i<2;++i) {
        const pe_storage_ops_t *store=pe_solver_get_storage(solvers[i]);
        void *storage=pe_solver_get_storage_instance(solvers[i]);
        pe_infoset_id_t id=store->resolve(storage,target_key,3,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        CHECK(v!=NULL,"stop lock storage");
        if (!v) goto done;
        memcpy(v,policy,sizeof(policy));
        CHECK(store->set_flags(storage,id,PE_INFOSET_LOCKED,0)==0,"stop lock flag");
    }
    stop_status=PE_SOLVER_ERR_INVALID_STATE;
    stop_solver=stopped;
    CHECK(pe_solver_run(stopped)==PE_SOLVER_OK,"graceful stop run");
    CHECK(!stop_solver && stop_status==PE_SOLVER_OK,"stop requested in traversal");
    stop_solver=NULL;
    pe_progress_t progress={0};
    CHECK(pe_solver_progress(stopped,&progress)==PE_SOLVER_OK &&
          progress.iteration==1 && progress.stop_cause==PE_STOP_REQUESTED,
          "stop at completed iteration");
    CHECK(pe_solver_run(single)==PE_SOLVER_OK,"one-iteration control");
    const pe_storage_ops_t *a=pe_solver_get_storage(stopped);
    const pe_storage_ops_t *b=pe_solver_get_storage(single);
    void *sa=pe_solver_get_storage_instance(stopped),*sb=pe_solver_get_storage_instance(single);
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        pe_infoset_id_t ia=a->find(sa,(uint64_t)i+1),ib=b->find(sb,(uint64_t)i+1);
        CHECK(ia!=PE_INFOSET_ID_INVALID && ib!=PE_INFOSET_ID_INVALID,"stop infosets");
        if (ia==PE_INFOSET_ID_INVALID || ib==PE_INFOSET_ID_INVALID) continue;
        for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
            size_t na=0,nb=0;
            const double *x=a->values_const(sa,ia,(pe_value_array_t)kind,&na);
            const double *y=b->values_const(sb,ib,(pe_value_array_t)kind,&nb);
            CHECK(x && y && na==nb && !memcmp(x,y,na*sizeof(double)),
                  "stop differs from completed-iteration control");
        }
    }
done:
    stop_solver=NULL;
    pe_solver_destroy(stopped);
    pe_solver_destroy(single);
}
int main(int argc,char **argv)
{
    pe_vector_game_t game={0};
    if (argc==2 && !strcmp(argv[1],"--betting-legality")) {
        check_betting_tree();
        return failures?1:0;
    }
    if (init_shares()) return 1;
    node *root=build(0,0,0,0,10,0,0,0,0,0,0);
    int targets=0, raises=0;
    for (int i=0;i<used;++i) {
        targets+=nodes[i].target;
        raises+=nodes[i].kind==0 && nodes[i].count==3;
    }
    CHECK(targets>0 && raises>0,"target and legal raises present");
    CHECK(fixture_digest()==UINT64_C(0xa0b1487115285546),"fixture digest");
    printf("{\"fixture_fnv1a64\":\"%016" PRIx64 "\",\"ordered_deals\":16,"
           "\"value_unit\":\"BB\",\"tolerance_bb\":0.021,"
           "\"scope\":\"restricted ordered runouts; native flop solves\"}\n",fixture_digest());
    game.root=root; game.player_count=2; game.combo_count=2;
    game.is_chance=ischance; game.chance_outcome_count=count;
    game.chance_outcome_weight=weight; game.apply_chance=chance_step;
    game.is_terminal=isterm; game.acting_player=actor; game.action_count=count;
    game.infoset_key=key; game.apply_action=step; game.terminal_values=terminal;
    game.combo_compatible=compatible;
    for (int mode=0;mode<3;++mode) CHECK(!solve(game,root,mode),"native convergence");
    CHECK(!solve(game,root,0),"fresh baseline rerun");
    CHECK(fabs(last_ev+5)<=.021,"baseline remains unchanged after locked solves");
    /* A second fixture excludes the Ah collision in one of four pairs.
       Both seats retain two private hands, with uniform mass per legal pair. */
    blocked_fixture=1;
    hands[1][1][0]="Ah"; hands[1][1][1]="As";
    hands[1][1][2]="8d"; hands[1][1][3]="4c";
    CHECK(!compatible(NULL,0,0,1,1,NULL) && compatible(NULL,0,1,1,1,NULL),
          "blocked fixture collision");
    if (init_shares()) return 1;
    CHECK(fixture_digest()==UINT64_C(0x08ab395e54d2ec6e),"blocked fixture digest");
    printf("{\"blocked_fixture_fnv1a64\":\"%016" PRIx64 "\","
           "\"compatible_pairs\":3,\"ordered_deals\":12}\n",fixture_digest());
    for (int mode=0;mode<3;++mode) CHECK(!solve(game,root,mode),"blocked native convergence");
    /* Expand the blocked fixture to one legal pot raise on every street.
       The independent sequence-form and state-tree reference uses the same
       declared action set, with the original restricted chance support. */
    all_street_raises=1;
    used=0;
    memset(nodes,0,sizeof(nodes));
    root=build(0,0,0,0,10,0,0,0,0,0,0);
    game.root=root;
    int street_raises[3]={0,0,0};
    for (int i=0;i<used;++i)
        if (nodes[i].kind==0 && nodes[i].count==3)
            ++street_raises[nodes[i].street];
    CHECK(street_raises[0]>0 && street_raises[1]>0 && street_raises[2]>0,
          "missing legal raise on a street");
    check_pot_raise_prices(root);
    CHECK(fixture_digest()==UINT64_C(0x34a6cab12d375cde),"all-street fixture digest");
    printf("{\"all_street_fixture_fnv1a64\":\"%016" PRIx64 "\","
           "\"raise_nodes\":[%d,%d,%d],\"ordered_deals\":12}\n",
           fixture_digest(),street_raises[0],street_raises[1],street_raises[2]);
    for (int mode=0;mode<3;++mode) CHECK(!solve(game,root,mode),"all-street convergence");
    include_half=1;
    used=0;
    memset(nodes,0,sizeof(nodes));
    root=build(0,0,0,0,10,0,0,0,0,0,0);
    game.root=root;
    int three_way_bets=0;
    for (int i=0;i<used;++i)
        if (nodes[i].kind==0 && nodes[i].count==3 && nodes[i].child[0]->kind!=2)
            ++three_way_bets;
    CHECK(three_way_bets>0,"missing half-pot and pot choices");
    check_pot_raise_prices(root);
    CHECK(fixture_digest()==UINT64_C(0xe026e947e2f17b29),"multi-size fixture digest");
    printf("{\"multi_size_fixture_fnv1a64\":\"%016" PRIx64 "\","
           "\"three_way_bet_nodes\":%d}\n",fixture_digest(),three_way_bets);
    for (int mode=0;mode<3;++mode) CHECK(!solve(game,root,mode),"multi-size convergence");
    /* Reverse the private ranges while preserving positions and the lock.
       The same public tree now has a different information-set game. */
    swapped_fixture=1;
    for (int h=0;h<2;++h) for (int c=0;c<4;++c) {
        const char *tmp=hands[0][h][c];
        hands[0][h][c]=hands[1][h][c];
        hands[1][h][c]=tmp;
    }
    /* Rebuild the public tree and discard all policy snapshots. Each solve
       separately creates and destroys its own traversal and storage. */
    int original_nodes=used;
    used=0;
    memset(nodes,0,sizeof(nodes));
    memset(profile,0,sizeof(profile));
    memset(frozen,0,sizeof(frozen));
    root=build(0,0,0,0,10,0,0,0,0,0,0);
    game.root=root;
    CHECK(used==original_nodes,"swapped public tree size");
    check_pot_raise_prices(root);
    if (init_shares()) return 1;
    CHECK(!compatible(NULL,0,1,1,0,NULL),"swapped private collision");
    CHECK(fixture_digest()==UINT64_C(0x92098952bf8c6441),"swapped fixture digest");
    printf("{\"swapped_fixture_fnv1a64\":\"%016" PRIx64 "\"}\n",fixture_digest());
    for (int mode=0;mode<3;++mode) CHECK(!solve(game,root,mode),"swapped convergence");
    check_lock_lifecycle(game);
    check_graceful_stop(game);
    return failures?1:0;
}
