/* Native A/B/C solve on the swapped-range restricted #789 fixture.
 * The independent evaluator in the included control sums hidden hands before
 * choosing a response. Reference values come from the sequence-form LP.
 */
#define PE_WAVE1_EMBEDDED_SOLVE
#include "test_plo4_multistreet_solve.c"
#include <poker_eval/solver/pe_persist.h>

static double frozen[50000][2][2];
static int cancel_terminal;

static int cancellable_terminal(const void *s,const pe_reach_vec_t *reach,
                                pe_value_vec_t *v,uint8_t players,void *user)
{
    return cancel_terminal?-1:terminal(s,reach,v,players,user);
}

static int fixed_abc(const node *n,int mode)
{
    return n->kind==0 && ((mode==1 && n->target) || (mode==2 && n->actor==1));
}

static int snapshot_abc(const pe_storage_ops_t *store,void *storage,int mode)
{
    for (int i=0;i<used;++i) {
        if (nodes[i].kind!=0) continue;
        if (fixed_abc(&nodes[i],mode)) {
            for (int h=0;h<2;++h) {
                double p=mode==1?(h==0?.8:.2):frozen[i][h][0];
                profile[i][h][0]=p; profile[i][h][1]=1-p;
            }
        } else {
            pe_infoset_id_t id=store->find(storage,(uint64_t)i+1);
            const double *avg=id!=PE_INFOSET_ID_INVALID?
                store->values_const(storage,id,PE_VALUES_AVERAGE,NULL):NULL;
            for (int h=0;h<2;++h) {
                double sum=avg?avg[h]+avg[2+h]:0;
                profile[i][h][0]=sum>0?avg[h]/sum:.5;
                profile[i][h][1]=1-profile[i][h][0];
            }
        }
    }
    return 0;
}

static int solve_abc(pe_vector_game_t game,node *root,int mode,double *root_ev)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx={0};
    pe_update_batch_t batch={0};
    void *storage=NULL;
    int ok=0, root_updated=0, iteration=0;
    double gaps[2]={0};
    game.strategy=NULL;
    if (store->create(&storage,128) || !storage) return 1;
    for (int i=0;i<used;++i) {
        if (!fixed_abc(&nodes[i],mode)) continue;
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,2,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        if (!v) goto done;
        for (int h=0;h<2;++h) {
            double p=mode==1?(h==0?.8:.2):frozen[i][h][0];
            v[h]=p; v[2+h]=1-p;
        }
        if (store->set_flags(storage,id,PE_INFOSET_LOCKED,0)) goto done;
    }
    if (pe_traversal_ctx_init(&ctx,&game) ||
        pe_traversal_ctx_set_storage(&ctx,store,storage)) goto done;
    for (int iter=1;iter<=30000;++iter) {
        iteration=iter;
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(&ctx,(uint64_t)iter) ||
            ops->run_iteration(&ctx,&batch) || ops->end_iteration(&ctx,(uint64_t)iter)) goto done;
        for (size_t g=0;g<batch.soa.group_count;++g) {
            pe_update_group_t group=batch.soa.groups[g];
            double *reg=store->values(storage,group.infoset,PE_VALUES_REGRET,NULL);
            double *avg=store->values(storage,group.infoset,PE_VALUES_AVERAGE,NULL);
            uint64_t k=0;
            if (!reg || !avg || group.actions!=2 || group.combos!=2 ||
                store->key_at(storage,group.infoset,&k)) goto done;
            for (int h=0;h<4;++h) {
                double delta=batch.soa.deltas[group.offset+h];
                if (k==key(root,NULL) && fabs(delta)>1e-10) root_updated=1;
                if (k && k<=(uint64_t)used && fixed_abc(&nodes[k-1],mode) && fabs(delta)>1e-10)
                    goto done;
                reg[h]=fmax(0,reg[h]+delta);
                avg[h]+=batch.soa.average_deltas[group.offset+h];
            }
        }
        if (iter%25==0) {
            snapshot_abc(store,storage,mode);
            double ev=measure(root,0,0,0,0);
            gaps[0]=measure(root,0,1,mode==1,1)-ev;
            gaps[1]=measure(root,1,1,0,0)+ev;
            if (gaps[0]<=.05 && (mode==2 || gaps[1]<=.05)) { ok=1; break; }
        }
    }
    snapshot_abc(store,storage,mode);
    /* Export complete behavioral policies, including zero-reach rows. */
    export_profile(mode);
    *root_ev=measure(root,0,0,0,0);
    printf("ABC %c iterations %d root %.9f gaps %.9f %.9f %s\n",'A'+mode,iteration,*root_ev,gaps[0],gaps[1],
           ok?"within tolerance":"NOT certified");
    {
        const double w[2][2]={{.25,.25},{.25,.25}};
        double reach=target_mass(root,w);
        printf("ABC %c target reach %.9f\n",'A'+mode,reach);
        CHECK(root_updated,"unlocked ancestor updated");
        if (mode==1) CHECK(reach>.4,"B reaches locked decision");
    }
    if (mode==1) memcpy(frozen,profile,sizeof(frozen));
    if (mode==2) {
        for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].actor==1)
            for (int h=0;h<2;++h)
                CHECK(fabs(profile[i][h][0]-frozen[i][h][0])<1e-12,"C freezes B opponent");
    }
done:
    pe_update_batch_destroy(&batch); pe_traversal_ctx_destroy(&ctx); store->destroy(storage);
    return ok?0:1;
}

static int lock_target(const pe_storage_ops_t *store,void *storage)
{
    for (int i=0;i<used;++i) {
        if (nodes[i].kind!=0 || !nodes[i].target) continue;
        pe_infoset_id_t id=store->resolve(storage,(uint64_t)i+1,2,2,PE_STREET_UNKNOWN);
        double *v=store->values(storage,id,PE_VALUES_LOCKED,NULL);
        if (!v) return -1;
        v[0]=.8; v[1]=.2; v[2]=.2; v[3]=.8;
        if (store->set_flags(storage,id,PE_INFOSET_LOCKED,0)) return -1;
    }
    return 0;
}

static int advance(const pe_storage_ops_t *store,void *storage,
                   pe_traversal_ctx_t *ctx,uint64_t first,unsigned count)
{
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    pe_update_batch_t batch={0};
    int rc=-1;
    for (unsigned iter=0;iter<count;++iter) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(ctx,first+iter) || ops->run_iteration(ctx,&batch) ||
            ops->end_iteration(ctx,first+iter)) goto done;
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
    }
    rc=0;
done:
    pe_update_batch_destroy(&batch);
    return rc;
}

static void compare_stores(const pe_storage_ops_t *store,void *a,void *b)
{
    for (int i=0;i<used;++i) {
        if (nodes[i].kind!=0) continue;
        pe_infoset_id_t x=store->find(a,(uint64_t)i+1), y=store->find(b,(uint64_t)i+1);
        CHECK((x==PE_INFOSET_ID_INVALID)==(y==PE_INFOSET_ID_INVALID),"same infoset coverage");
        if (x==PE_INFOSET_ID_INVALID || y==PE_INFOSET_ID_INVALID) continue;
        for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
            const double *u=store->values_const(a,x,(pe_value_array_t)kind,NULL);
            const double *v=store->values_const(b,y,(pe_value_array_t)kind,NULL);
            CHECK(u && v,"history arrays present");
            if (u && v) for (int h=0;h<4;++h)
                CHECK(fabs(u[h]-v[h])<1e-8,"identical history after restart");
        }
    }
}

static void lifecycle(pe_vector_game_t game,node *root)
{
    const pe_storage_ops_t *store=pe_storage_ram_ops();
    const pe_persist_ops_t *persist=pe_persist_checkpoint_ops();
    const pe_traversal_ops_t *ops=pe_traversal_full_vector_ops();
    const char *path="test_plo4_multistreet_abc_checkpoint.bin";
    pe_persist_target_t target={path,789u,2u,NULL,0u};
    pe_persist_source_t source={path,789u,2u,NULL,0u,NULL};
    pe_solver_config_t config=pe_solver_config_default();
    pe_traversal_ctx_t base_ctx={0}, work_ctx={0}, fresh_ctx={0}, restored_ctx={0};
    void *base=NULL,*work=NULL,*fresh=NULL,*restored=NULL;
    uint64_t iteration=0;
    game.strategy=NULL; game.terminal_values=cancellable_terminal;
    CHECK(!store->create(&base,128) && !store->create(&work,128) &&
          !store->create(&fresh,128) && !store->create(&restored,128),"create lifecycle stores");
    if (!base || !work || !fresh || !restored) goto done;
    CHECK(!pe_traversal_ctx_init(&base_ctx,&game) &&
          !pe_traversal_ctx_set_storage(&base_ctx,store,base),"baseline context");
    if (!base_ctx.initialized) goto done;
    CHECK(!advance(store,base,&base_ctx,1,100),"baseline run");
    CHECK(!persist->save(NULL,&target,&config,store,base,100) &&
          !persist->load(NULL,&source,&config,store,work,&iteration) && iteration==100,
          "clone baseline");
    compare_stores(store,base,work);
    CHECK(!lock_target(store,work),"lock cloned river");
    CHECK(!pe_traversal_ctx_init(&work_ctx,&game) &&
          !pe_traversal_ctx_set_storage(&work_ctx,store,work),"work context");
    if (!work_ctx.initialized) goto done;
    pe_infoset_id_t rid=store->find(work,key(root,NULL));
    const double *before=store->values_const(work,rid,PE_VALUES_AVERAGE,NULL);
    double saved[4]={0};
    CHECK(before!=NULL,"root history");
    if (before) memcpy(saved,before,sizeof(saved));
    {
        pe_vector_game_t river=game;
        pe_traversal_ctx_t river_ctx={0};
        for (int i=0;i<used;++i) if (nodes[i].kind==0 && nodes[i].target) {
            river.root=&nodes[i]; break;
        }
        CHECK(river.root!=root,"river selected");
        CHECK(!pe_traversal_ctx_init(&river_ctx,&river) &&
              !pe_traversal_ctx_set_storage(&river_ctx,store,work),"river context");
        if (river_ctx.initialized)
            CHECK(!advance(store,work,&river_ctx,101,5),"river-only solve");
        pe_traversal_ctx_destroy(&river_ctx);
    }
    before=store->values_const(work,rid,PE_VALUES_AVERAGE,NULL);
    CHECK(before && !memcmp(saved,before,sizeof(saved)),"river cannot change ancestor");
    /* Reset both accumulated arrays while preserving the explicit lock. */
    for (int i=0;i<used;++i) if (nodes[i].kind==0) {
        pe_infoset_id_t id=store->find(work,(uint64_t)i+1);
        if (id==PE_INFOSET_ID_INVALID) continue;
        for (int kind=PE_VALUES_REGRET;kind<=PE_VALUES_AVERAGE;++kind) {
            double *v=store->values(work,id,(pe_value_array_t)kind,NULL);
            CHECK(v!=NULL,"reset history");
            if (v) memset(v,0,4*sizeof(*v));
        }
    }
    CHECK(!lock_target(store,fresh),"fresh lock");
    CHECK(!pe_traversal_ctx_init(&fresh_ctx,&game) &&
          !pe_traversal_ctx_set_storage(&fresh_ctx,store,fresh),"fresh context");
    if (!fresh_ctx.initialized) goto done;
    CHECK(!advance(store,work,&work_ctx,1,100) &&
          !advance(store,fresh,&fresh_ctx,1,100),"clean re-solves");
    compare_stores(store,work,fresh);
    CHECK(!persist->save(NULL,&target,&config,store,work,100) &&
          !persist->load(NULL,&source,&config,store,restored,&iteration) && iteration==100,
          "save and reload");
    CHECK(!pe_traversal_ctx_init(&restored_ctx,&game) &&
          !pe_traversal_ctx_set_storage(&restored_ctx,store,restored),"restored context");
    if (!restored_ctx.initialized) goto done;
    CHECK(!advance(store,work,&work_ctx,101,1) &&
          !advance(store,restored,&restored_ctx,101,1),"resume");
    compare_stores(store,work,restored);
    /* Failed traversal produces no committed update. */
    cancel_terminal=1;
    {
        pe_update_batch_t batch={0};
        CHECK(!ops->begin_iteration(&restored_ctx,102),"cancel begin");
        CHECK(ops->run_iteration(&restored_ctx,&batch)!=0,"cancel propagated");
        pe_update_batch_destroy(&batch);
    }
    cancel_terminal=0;
    compare_stores(store,work,restored);
    {
        const double *v=store->values_const(base,store->find(base,key(root,NULL)),PE_VALUES_AVERAGE,NULL);
        CHECK(v && !memcmp(saved,v,sizeof(saved)),"baseline unchanged");
    }
done:
    cancel_terminal=0;
    pe_traversal_ctx_destroy(&base_ctx); pe_traversal_ctx_destroy(&work_ctx);
    pe_traversal_ctx_destroy(&fresh_ctx); pe_traversal_ctx_destroy(&restored_ctx);
    if (base) store->destroy(base);
    if (work) store->destroy(work);
    if (fresh) store->destroy(fresh);
    if (restored) store->destroy(restored);
    remove(path);
}

int main(void)
{
    pe_vector_game_t game={0};
    double ev[3]={0};
    /* Swap seats relative to the original control. */
    for (int h=0;h<2;++h) for (int c=0;c<4;++c) {
        const char *tmp=hands[0][h][c]; hands[0][h][c]=hands[1][h][c]; hands[1][h][c]=tmp;
    }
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
    game.root=root; game.player_count=2; game.combo_count=2;
    game.is_chance=ischance; game.chance_outcome_count=count;
    game.chance_outcome_weight=weight; game.apply_chance=chance_step;
    game.is_terminal=isterm; game.acting_player=actor; game.action_count=count;
    game.infoset_key=key; game.apply_action=step; game.terminal_values=terminal;
    game.combo_compatible=compatible;
    for (int mode=0;mode<3;++mode) CHECK(solve_abc(game,root,mode,&ev[mode])==0,"native solve");
    CHECK(fabs(ev[0]+5)<.051,"A vs LP");
    CHECK(fabs(ev[1]+7.5)<.051,"B vs LP");
    CHECK(fabs(ev[2]+5)<.051,"C vs LP");
    CHECK(ev[1]-ev[0]<-2.4,"lock propagates to root");
    lifecycle(game,root);
    return failures?1:0;
}
