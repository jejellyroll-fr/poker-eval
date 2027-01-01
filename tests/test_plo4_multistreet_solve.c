/* AI-assisted restricted PLO4 solve and independent legal deviation audit.
 * Reuses the fixed-control public tree, card masks and showdown primitive.
 */
#define PE_WAVE1_EMBEDDED
#include "test_plo4_multistreet_vector.c"

static double profile[50000][2][2], baseline[50000][2][2];

/* Value in hero units. Opponent hand weights are unnormalised reach.
 * Maximise after summing hidden opponent hands at each public decision.
 */
static double value(const node *n,int hero,int hand,const double w[2],
                    int response,int constrained,int mode)
{
    size_t index=(size_t)(n-nodes);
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
        return .5*(value(n->child[0],hero,hand,w,response,constrained,mode)+
                   value(n->child[1],hero,hand,w,response,constrained,mode));
    if (n->actor==hero) {
        double a=value(n->child[0],hero,hand,w,response,constrained,mode);
        double b=value(n->child[1],hero,hand,w,response,constrained,mode);
        int fixed=constrained && hero==0 && ((mode==1 && n->target) || mode==2);
        if (response && !fixed) return fmax(a,b);
        return profile[index][hand][0]*a+profile[index][hand][1]*b;
    }
    double v=0;
    for (int a=0;a<2;++a) {
        double next_w[2];
        for (int j=0;j<2;++j) next_w[j]=w[j]*profile[index][j][a];
        v+=value(n->child[a],hero,hand,next_w,response,constrained,mode);
    }
    return v;
}
static double measure(const node *root,int hero,int response,int constrained,int mode)
{
    const double w[2]={.5,.5};
    return .5*(value(root,hero,0,w,response,constrained,mode)+
               value(root,hero,1,w,response,constrained,mode));
}
static int fixed_node(const node *n,int mode)
{ return n->kind==0 && n->actor==0 && ((mode==1 && n->target) || mode==2); }
static void snapshot_solve_profile(const pe_storage_ops_t *store,void *storage,int mode)
{
    for (int i=0;i<used;++i) {
        if (nodes[i].kind!=0) continue;
        pe_infoset_id_t id=store->find(storage,(uint64_t)i+1);
        const double *avg=id!=PE_INFOSET_ID_INVALID?
            store->values_const(storage,id,PE_VALUES_AVERAGE,NULL):NULL;
        for (int h=0;h<2;++h) {
            double sum=avg?avg[h]+avg[2+h]:0;
            profile[i][h][0]=sum>0?avg[h]/sum:.5;
            profile[i][h][1]=1-profile[i][h][0];
        }
        if (fixed_node(&nodes[i],mode)) {
            for (int h=0;h<2;++h) {
                double p=nodes[i].target?.8:baseline[i][h][0];
                profile[i][h][0]=p;profile[i][h][1]=1-p;
            }
        }
    }
}
static double target_mass(const node *n,const double w[2][2])
{
    if (n->kind==2) return 0;
    if (n->target) return w[0][0]+w[0][1]+w[1][0]+w[1][1];
    if (n->kind==1)
        return .5*(target_mass(n->child[0],w)+target_mass(n->child[1],w));
    double v=0;
    for (int a=0;a<2;++a) {
        double next_w[2][2];
        for (int i=0;i<2;++i) for (int j=0;j<2;++j)
            next_w[i][j]=w[i][j]*profile[n-nodes][n->actor==0?i:j][a];
        v+=target_mass(n->child[a],next_w);
    }
    return v;
}
static void export_baseline(void)
{
    const char *path=getenv("PE_WAVE1_POLICY_OUT");
    if (!path) return;
    FILE *f=fopen(path,"w");
    if (!f) { fprintf(stderr,"cannot export policy\n"); exit(2); }
    fprintf(f,"street,turn,river,history,hand,p0\n");
    for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].actor==0)
        for (int h=0;h<2;++h)
            fprintf(f,"%d,%d,%d,%s,%d,%.17g\n",nodes[i].street,nodes[i].t,
                    nodes[i].r,nodes[i].history,h,profile[i][h][0]);
    if (fclose(f)) { fprintf(stderr,"cannot finish export\n"); exit(2); }
}
/* Export the complete selected behavioral profile for independent
 * street/reach analysis. Include zero-reach decisions explicitly. */
static void export_profile(int mode)
{
    const char *prefix=getenv("PE_WAVE1_PROFILE_PREFIX");
    if (!prefix) return;
    char path[4096];
    int n=snprintf(path,sizeof(path),"%s%c.csv",prefix,'A'+mode);
    if (n<0 || (size_t)n>=sizeof(path)) { fprintf(stderr,"profile path too long\n"); exit(2); }
    FILE *f=fopen(path,"w");
    if (!f) { fprintf(stderr,"cannot export profile\n"); exit(2); }
    fprintf(f,"player,street,turn,river,history,hand,p0\n");
    for (int i=0;i<used;++i) if (nodes[i].kind==0)
        for (int h=0;h<2;++h)
            fprintf(f,"%d,%d,%d,%d,%s,%d,%.17g\n",nodes[i].actor,nodes[i].street,
                    nodes[i].t,nodes[i].r,nodes[i].history,h,profile[i][h][0]);
    if (fclose(f)) { fprintf(stderr,"cannot finish profile\n"); exit(2); }
}
static int solve(pe_vector_game_t game,node *root,int mode)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    void *storage=NULL;
    int ok=0, iter=0;
    double gap[2]={0};
    game.strategy=NULL;
    if (store->create(&storage,128) || !storage) return 1;
    for (int i=0;i<used;++i) if (fixed_node(&nodes[i],mode)) {
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,2,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        if (!v) goto done;
        for (int h=0;h<2;++h) {
            double p=nodes[i].target?.8:baseline[i][h][0];
            v[h]=p;v[2+h]=1-p;
        }
        if (store->set_flags(storage,id,PE_INFOSET_LOCKED,0)) goto done;
    }
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store,storage)) goto done;
    for (iter=1;iter<=2000;++iter) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(&ctx,(uint64_t)iter) ||
            ops->run_iteration(&ctx,&batch) ||
            ops->end_iteration(&ctx,(uint64_t)iter)) goto done;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            double *reg=store->values(storage,group.infoset,PE_VALUES_REGRET,NULL);
            double *avg=store->values(storage,group.infoset,PE_VALUES_AVERAGE,NULL);
            if (!reg || !avg || group.actions!=2 || group.combos!=2) goto done;
            for (int k=0;k<4;++k) {
                reg[k]=fmax(0,reg[k]+batch.soa.deltas[group.offset+k]);
                avg[k]+=batch.soa.average_deltas[group.offset+k];
            }
        }
        if (iter%25==0) {
            snapshot_solve_profile(store,storage,mode);
            for (int p=0;p<2;++p)
                gap[p]=measure(root,p,1,1,mode)-measure(root,p,0,1,mode);
            if (gap[0]<=.05 && gap[1]<=.05) { ok=1; break; }
        }
    }
    snapshot_solve_profile(store,storage,mode);
    export_profile(mode);
    printf("mode %c iterations %d root %.9f constrained gaps %.9f %.9f unrestricted gaps %.9f %.9f %s\n",
        'A'+mode,iter,measure(root,0,0,0,mode),gap[0],gap[1],
        measure(root,0,1,0,mode)-measure(root,0,0,0,mode),
        measure(root,1,1,0,mode)-measure(root,1,0,0,mode),
        ok?"within tolerance":"NOT certified");
    {
        const double w[2][2]={{.25,.25},{.25,.25}};
        printf("mode %c target reach %.9f root action1 by OOP hand %.9f %.9f\n",
               'A'+mode,target_mass(root,w),profile[root-nodes][0][1],
               profile[root-nodes][1][1]);
    }
    if (mode==0) { memcpy(baseline,profile,sizeof(baseline)); export_baseline(); }
done:
    pe_update_batch_destroy(&batch);pe_traversal_ctx_destroy(&ctx);store->destroy(storage);
    return ok?0:1;
}
#ifndef PE_WAVE1_EMBEDDED_SOLVE
int main(void)
{
    pe_vector_game_t game={0};
    for (int t=0;t<2;++t) for (int r=0;r<2;++r) {
        const char *b[]={board[0],board[1],board[2],board[3+t],board[5+r]};
        StdDeck_CardMask bm=mask(b,5);
        for (int i=0;i<2;++i) for (int j=0;j<2;++j) {
            HandVal x,y;
            if (StdDeck_OmahaHi_EVAL(mask(hands[0][i],4),bm,&x) ||
                StdDeck_OmahaHi_EVAL(mask(hands[1][j],4),bm,&y)) return 1;
            shares[t][r][i][j]=x>y?1:x<y?0:.5;
        }
    }
    node *root=build(0,0,0,0,10,0,0,0,0,"");
    game.root=root;game.player_count=2;game.combo_count=2;
    game.is_chance=ischance;game.chance_outcome_count=count;
    game.chance_outcome_weight=weight;game.apply_chance=chance_step;
    game.is_terminal=isterm;game.acting_player=actor;game.action_count=count;
    game.infoset_key=key;game.apply_action=step;game.terminal_values=terminal;
    game.combo_compatible=compatible;
    int a=solve(game,root,0),b=solve(game,root,1),c=solve(game,root,2);
    return a||b||c;
}
#endif
