#include <poker_eval/economics/fgs_future.h>
#include <math.h>
#include <float.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"failed %d: %s\n",__LINE__,#x); return 1; } } while (0)
#define NEAR(a,b) (fabs((a)-(b))<1e-8)

static int stack_policy(const pe_future_policy_view_t *view, double *weights, void *user);

static int pool_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=(p==2);
    return 0;
}

static int split_pool_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=(p==(view->hand==0 ? 2 : 3));
    return 0;
}

static int rare_pool_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=p==0 ? 1. : p==2 ? .001 : 0.;
    return 0;
}

static int check_scaled_pool_covariance(void)
{
    pe_future_config_t c={0};
    pe_future_pool_covariance_t covariance={0};
    pe_future_mystery_moments_t marginal={0};
    const double tickets[]={0,0,0,2.2e154,2.2e154,2.2e154};
    c.players=4; c.payouts=4; c.hands=1; c.big_blind[0]=10;
    c.stacks[0]=10; c.stacks[1]=10; c.stacks[2]=30; c.stacks[3]=70;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    CHECK(!pe_future_evaluate_mystery_pool_moments_policy(
        &c,rare_pool_policy,NULL,tickets,6,0,0,5,&marginal));
    CHECK(!pe_future_evaluate_mystery_pool_covariance_policy(
        &c,rare_pool_policy,NULL,tickets,6,0,0,5,&covariance));
    for (int p=0;p<c.players;++p) {
        double expected=marginal.total_variance[p];
        CHECK(isfinite(covariance.total_covariance[p][p]));
        CHECK(fabs(covariance.total_covariance[p][p]-expected)<=fabs(expected)*1e-12);
    }
    return 0;
}

static int check_scaled_path_covariance(void)
{
    pe_future_config_t c={0};
    pe_future_pool_covariance_t covariance={0};
    pe_future_mystery_moments_t marginal={0};
    const double tickets[]={0,0};
    c.players=3; c.payouts=3; c.hands=1; c.big_blind[0]=10;
    c.prize[0]=1e155;
    for (int p=0;p<3;++p) {
        c.stacks[p]=10;
        c.winner_weight[p]=p==2 ? 1. : .0001;
    }
    CHECK(!pe_future_evaluate_mystery_pool_moments(&c,tickets,2,0,0,4,&marginal));
    CHECK(!pe_future_evaluate_mystery_pool_covariance(&c,tickets,2,0,0,4,&covariance));
    for (int p=0;p<3;++p) {
        double expected=marginal.total_variance[p];
        CHECK(isfinite(covariance.total_covariance[p][p]));
        CHECK(fabs(covariance.total_covariance[p][p]-expected)<=fabs(expected)*1e-12);
    }
    return 0;
}

static int check_pool_covariance(void)
{
    pe_future_config_t c={0};
    pe_future_pool_covariance_t out={0}, mc={0}, saved;
    pe_future_mystery_moments_t marginal={0};
    const double tickets[]={0,20,40};
    c.players=3; c.payouts=3; c.hands=1; c.big_blind[0]=10;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    for (int p=0;p<3;++p) { c.stacks[p]=10; c.winner_weight[p]=1; }
    CHECK(!pe_future_evaluate_mystery_pool_covariance(&c,tickets,3,0,0,4,&out));
    CHECK(!pe_future_evaluate_mystery_pool_moments(&c,tickets,3,0,0,4,&marginal));
    /* Each winner is equally likely. The winner's conditional total is 100,
       the other seats receive 20. Two distinct tickets go to the winner. */
    for (int p=0;p<3;++p) for (int q=0;q<3;++q) {
        CHECK(NEAR(out.path_covariance[p][q],p==q ? 12800./9 : -6400./9));
        CHECK(NEAR(out.reward_covariance[p][q],p==q ? 800./9 : 0));
        CHECK(NEAR(out.total_covariance[p][q],out.path_covariance[p][q]+out.reward_covariance[p][q]));
        if (p==q) CHECK(NEAR(out.total_covariance[p][q],marginal.total_variance[p]));
    }
    CHECK(!pe_future_evaluate_mystery_pool_covariance(&c,tickets,3,50000,123,100000,&mc));
    for (int p=0;p<3;++p) for (int q=0;q<3;++q) {
        CHECK(fabs(mc.path_covariance[p][q]-out.path_covariance[p][q])<30);
        CHECK(fabs(mc.reward_covariance[p][q]-out.reward_covariance[p][q])<2);
    }
    saved=out;
    CHECK(pe_future_evaluate_mystery_pool_covariance(&c,tickets,1,0,0,4,&out)!=0);
    CHECK(!memcmp(&saved,&out,sizeof(out)));
    CHECK(pe_future_evaluate_mystery_pool_covariance_policy(&c,NULL,NULL,tickets,3,0,0,4,&out)!=0);
    CHECK(!memcmp(&saved,&out,sizeof(out)));

    /* Independently enumerate assignments to two recipients on a fixed path. */
    c.players=4; c.payouts=4; c.hands=2;
    c.stacks[0]=10; c.stacks[1]=10; c.stacks[2]=30; c.stacks[3]=70;
    c.big_blind[1]=60; c.winner_weight[3]=1;
    const double varied[]={0,3,11,26};
    CHECK(!pe_future_evaluate_mystery_pool_covariance_policy(
        &c,split_pool_policy,NULL,varied,4,0,0,3,&out));
    double sum=0; int assignments=0;
    for (int a=0;a<4;++a) for (int b=0;b<4;++b) if (b!=a)
        for (int d=0;d<4;++d) if (d!=a && d!=b) {
            sum+=(varied[a]+varied[b]-20)*(varied[d]-10);
            ++assignments;
        }
    CHECK(NEAR(out.reward_covariance[2][3],sum/assignments));
    CHECK(NEAR(out.reward_covariance[3][2],sum/assignments));
    return 0;
}

static int check_mystery_pool(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t exact={0}, mc={0}, saved;
    const double tickets[]={0,0,20,20};
    c.players=4; c.payouts=4; c.hands=2;
    c.stacks[0]=10; c.stacks[1]=10; c.stacks[2]=30; c.stacks[3]=50;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    c.big_blind[0]=10; c.big_blind[1]=40;
    for (int p=0;p<4;++p) c.winner_weight[p]=1;
    CHECK(!pe_future_evaluate_mystery_pool_moments_policy(&c,pool_policy,NULL,tickets,4,0,0,3,&exact));
    /* Seat 2 wins two tickets on hand 0 and one on hand 1. Sampling
       three of four tickets gives mean 30 and variance 100. */
    CHECK(NEAR(exact.result.bounty_ev[2],30));
    CHECK(NEAR(exact.path_variance[2],0) && NEAR(exact.reward_variance[2],100));
    CHECK(!pe_future_evaluate_mystery_pool_moments_policy(&c,pool_policy,NULL,tickets,4,100,123,300,&mc));
    CHECK(NEAR(mc.reward_variance[2],100) && NEAR(mc.total_standard_error[2],1));
    saved=exact;
    CHECK(pe_future_evaluate_mystery_pool_moments_policy(&c,pool_policy,NULL,tickets,2,0,0,3,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_mystery_pool_moments_policy(&c,pool_policy,NULL,tickets,2,2,123,6,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_mystery_pool_moments(&c,NULL,0,0,0,3,&exact)!=0);
    CHECK(pe_future_evaluate_mystery_pool_moments_policy(&c,NULL,NULL,tickets,4,0,0,3,&exact)!=0);
    CHECK(!pe_future_evaluate_mystery_pool_moments_policy(&c,pool_policy,NULL,tickets,3,0,0,3,&mc));
    CHECK(NEAR(mc.result.bounty_ev[2],20) && NEAR(mc.reward_variance[2],0));
    {
        /* Enumerate physical ticket assignments independently. Seat 2 wins
           two tickets on the first hand; seat 3 wins one on the second. */
        const double varied[]={0,3,11,26};
        double sum[4]={0}, squared[4]={0};
        int assignments=0;
        c.stacks[3]=70; c.big_blind[1]=60;
        CHECK(!pe_future_evaluate_mystery_pool_moments_policy(
            &c,split_pool_policy,NULL,varied,4,0,0,3,&mc));
        for (int a=0;a<4;++a) for (int b=0;b<4;++b) if (b!=a)
            for (int d=0;d<4;++d) if (d!=a && d!=b) {
                double rewards[]={0,0,varied[a]+varied[b],varied[d]};
                ++assignments;
                for (int p=0;p<4;++p) {
                    sum[p]+=rewards[p]; squared[p]+=rewards[p]*rewards[p];
                }
            }
        for (int p=0;p<4;++p) {
            double mean=sum[p]/assignments;
            CHECK(NEAR(mc.result.bounty_ev[p],mean));
            CHECK(NEAR(mc.reward_variance[p],squared[p]/assignments-mean*mean));
        }
        c.stacks[3]=50; c.big_blind[1]=40;
    }
    {
        const double invalid[]={0,NAN};
        CHECK(pe_future_evaluate_mystery_pool_moments(&c,invalid,2,0,0,100,&exact)!=0);
        CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    }
    CHECK(!pe_future_evaluate_mystery_pool_moments(&c,tickets,4,0,0,100,&exact));
    CHECK(!pe_future_evaluate_mystery_pool_moments(&c,tickets,4,50000,123,150000,&mc));
    for (int p=0;p<4;++p) {
        CHECK(fabs(mc.result.total_ev[p]-exact.result.total_ev[p])<5*mc.total_standard_error[p]+1e-8);
        CHECK(fabs(mc.reward_variance[p]-exact.reward_variance[p])<2);
    }
    return 0;
}

static int joint_path_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=view->hand==0 ? (p==0) : 1.;
    return 0;
}

static int check_joint_mystery(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t exact={0}, mc={0}, saved;
    const pe_bounty_outcome_t correlated[]={{0,.5},{40,.5}}, constant[]={{20,1}};
    pe_future_joint_mystery_distribution_t rows[3];
    c.players=3; c.payouts=3; c.hands=1; c.big_blind[0]=10;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    for (int p=0;p<3;++p) {
        c.stacks[p]=10; c.winner_weight[p]=1;
        rows[p]=(pe_future_joint_mystery_distribution_t){0,p,7u,7u^(1u<<p),correlated,2};
    }
    CHECK(!pe_future_evaluate_joint_mystery_moments(&c,rows,3,0,0,4,&exact));
    CHECK(!pe_future_evaluate_joint_mystery_moments_policy(&c,stack_policy,NULL,rows,3,0,0,4,&mc));
    for (int p=0;p<3;++p) {
        CHECK(NEAR(exact.result.prize_ev[p],100./3));
        CHECK(NEAR(exact.result.bounty_ev[p],20./3));
        CHECK(NEAR(exact.result.total_ev[p],40));
        CHECK(NEAR(exact.path_variance[p],800));
        CHECK(NEAR(exact.reward_variance[p],400./3));
        CHECK(NEAR(exact.total_variance[p],800+400./3));
        CHECK(NEAR(mc.total_variance[p],exact.total_variance[p]));
    }
    CHECK(!pe_future_evaluate_joint_mystery_moments(&c,rows,3,50000,123,100000,&mc));
    for (int p=0;p<3;++p) {
        CHECK(fabs(mc.result.total_ev[p]-exact.result.total_ev[p])<5*mc.total_standard_error[p]);
        CHECK(fabs(mc.reward_variance[p]-exact.reward_variance[p])<5);
    }
    for (int p=0;p<3;++p) { rows[p].outcomes=constant; rows[p].count=1; }
    CHECK(!pe_future_evaluate_joint_mystery_moments(&c,rows,3,0,0,4,&exact));
    for (int p=0;p<3;++p) {
        CHECK(NEAR(exact.reward_variance[p],0));
        CHECK(NEAR(exact.result.bounty_ev[p],20./3));
    }
    saved=exact;
    CHECK(pe_future_evaluate_joint_mystery_moments(&c,rows,2,0,0,4,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_joint_mystery_moments(&c,rows,2,2,7,20,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    rows[2]=rows[0];
    CHECK(pe_future_evaluate_joint_mystery_moments(&c,rows,3,0,0,4,&exact)!=0);
    rows[2]=(pe_future_joint_mystery_distribution_t){0,2,7,7,constant,1};
    CHECK(pe_future_evaluate_joint_mystery_moments(&c,rows,3,0,0,4,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_joint_mystery_moments_policy(&c,NULL,NULL,rows,3,0,0,4,&exact)!=0);
    {
        const pe_bounty_outcome_t awards[]={{30,1},{60,1},{90,1}};
        c.hands=2; c.big_blind[1]=20;
        for (int p=0;p<3;++p) {
            c.stacks[p]=30;
            rows[p]=(pe_future_joint_mystery_distribution_t){1,p,7,
                p==0 ? 6u : p==1 ? 4u : 2u, &awards[p],1};
        }
        CHECK(!pe_future_evaluate_joint_mystery_moments_policy(&c,joint_path_policy,NULL,rows,3,0,0,5,&exact));
        for (int p=0;p<3;++p) CHECK(NEAR(exact.result.bounty_ev[p],10.*(p+1)));
    }
    return 0;
}

static int check_mystery_moments(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t exact={0}, mc={0}, repeat={0}, saved;
    pe_future_result_t legacy={0};
    const pe_bounty_outcome_t outcomes[]={{0,.5},{20,.5}};
    pe_bounty_conditional_distribution_t rows[]={
        {pe_future_mystery_event(0,3,0,1),1,0,outcomes,2},
        {pe_future_mystery_event(0,3,1,0),2,1,outcomes,2}
    };
    c.players=2; c.payouts=2; c.hands=1; c.button=0;
    c.stacks[0]=c.stacks[1]=10; c.big_blind[0]=10;
    c.winner_weight[0]=3; c.winner_weight[1]=1; c.prize[0]=100;
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,0,0,3,&exact));
    CHECK(!pe_future_evaluate_mystery(&c,rows,2,0,0,3,&legacy));
    CHECK(!memcmp(&legacy,&exact.result,sizeof(legacy)));
    CHECK(NEAR(exact.result.total_ev[0],82.5) && NEAR(exact.result.total_ev[1],27.5));
    CHECK(NEAR(exact.path_variance[0],2268.75) && NEAR(exact.path_variance[1],2268.75));
    CHECK(NEAR(exact.reward_variance[0],75) && NEAR(exact.reward_variance[1],25));
    CHECK(NEAR(exact.total_variance[0],2343.75) && NEAR(exact.total_variance[1],2293.75));
    CHECK(exact.total_standard_error[0]==0);
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,50000,123,100000,&mc));
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,50000,123,100000,&repeat));
    CHECK(!memcmp(&mc,&repeat,sizeof(mc)));
    CHECK(!pe_future_evaluate_mystery(&c,rows,2,50000,123,100000,&legacy));
    CHECK(!memcmp(&legacy,&mc.result,sizeof(legacy)));
    for (int p=0;p<2;++p) {
        CHECK(fabs(mc.total_variance[p]-exact.total_variance[p])<30);
        CHECK(mc.total_standard_error[p]>mc.result.standard_error[p]);
        CHECK(NEAR(mc.total_standard_error[p],sqrt(mc.total_variance[p]/50000)));
    }
    saved=exact;
    CHECK(pe_future_evaluate_mystery_moments(&c,rows,1,0,0,3,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    rows[1]=rows[0];
    CHECK(pe_future_evaluate_mystery_moments(&c,rows,2,0,0,3,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    c.hands=0;
    CHECK(!pe_future_evaluate_mystery_moments(&c,NULL,0,0,0,1,&exact));
    CHECK(NEAR(exact.path_variance[0],0) && NEAR(exact.reward_variance[0],0));
    return 0;
}

static int rare_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)view; (void)user;
    weights[0]=1e-200; weights[1]=1;
    return 0;
}

static int check_rare_path(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t m={0};
    const pe_bounty_outcome_t zero[]={{0,1}}, rare[]={{1e300,1}};
    pe_bounty_conditional_distribution_t rows[]={
        {pe_future_mystery_event(1,3,0,1),1,0,rare,1},
        {pe_future_mystery_event(1,3,1,0),2,1,zero,1}
    };
    c.players=2; c.payouts=1; c.hands=2; c.stacks[0]=c.stacks[1]=100;
    c.big_blind[0]=10; c.big_blind[1]=90;
    CHECK(!pe_future_evaluate_mystery_moments_policy(&c,rare_policy,NULL,rows,2,0,0,7,&m));
    CHECK(fabs(m.result.bounty_ev[0]/1e-100-1)<1e-12);
    CHECK(fabs(m.path_variance[0]/1e200-1)<1e-12);
    return 0;
}

static int check_extreme_moments(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t m={0};
    pe_bounty_outcome_t zero[]={{0,1}}, draw[]={{0,.5},{2e153,.5}}, fixed[]={{1e308,1}};
    pe_bounty_conditional_distribution_t rows[6];
    c.players=2; c.payouts=2; c.hands=1; c.big_blind[0]=10;
    c.stacks[0]=c.stacks[1]=10;
    c.winner_weight[0]=1e-17; c.winner_weight[1]=1; c.prize[0]=1e9;
    rows[0]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(0,3,0,1),1,0,zero,1};
    rows[1]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(0,3,1,0),2,1,zero,1};
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,0,0,3,&m));
    CHECK(fabs(m.path_variance[0]-10)<1e-6 && fabs(m.path_variance[1]-10)<1e-6);
    c.winner_weight[0]=c.winner_weight[1]=1; c.prize[0]=0;
    rows[0].outcomes=rows[1].outcomes=draw; rows[0].count=rows[1].count=2;
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,400,123,800,&m));
    CHECK(isfinite(m.total_variance[0]) && m.total_variance[0]>1e305);
    draw[1].reward=2e-160;
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,50000,123,100000,&m));
    CHECK(m.total_variance[0]>0 && m.total_standard_error[0]>0);
    c.players=3; c.payouts=3;
    draw[1].reward=2e154;
    for (int p=0;p<3;++p) { c.stacks[p]=10; c.winner_weight[p]=1; }
    int i=0;
    for (int w=0;w<3;++w) for (int v=0;v<3;++v) if (w!=v)
        rows[i++]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(0,7,w,v),1u<<w,w,draw,2};
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,6,0,0,4,&m));
    for (int p=0;p<3;++p) CHECK(fabs(m.total_variance[p]/1.555555555555556e308-1)<1e-12);
    memset(&c,0,sizeof(c));
    c.players=2; c.payouts=2; c.hands=1; c.big_blind[0]=10;
    c.stacks[0]=c.stacks[1]=10; c.winner_weight[0]=1e-310; c.winner_weight[1]=1;
    c.prize[0]=1e308;
    rows[0]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(0,3,0,1),1,0,fixed,1};
    rows[1]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(0,3,1,0),2,1,zero,1};
    CHECK(!pe_future_evaluate_mystery_moments(&c,rows,2,0,0,3,&m));
    CHECK(fabs(m.path_variance[0]/4e306-1)<1e-12);
    return 0;
}

static int short_stack_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    int *calls=user, best=-1;
    ++*calls;
    for (int p=0;p<view->players;++p) {
        weights[p]=0;
        if ((view->active_mask & (1u<<p)) && (best<0 || view->stacks[p]<view->stacks[best])) best=p;
    }
    if (best<0) return -1;
    weights[best]=1;
    return 0;
}

static int invalid_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)view; (void)user;
    weights[0]=NAN;
    return 0;
}

static int stack_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=view->stacks[p];
    return 0;
}

static int inactive_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=1;
    return 0;
}

static int check_mystery_policy(void)
{
    pe_future_config_t c={0};
    pe_future_mystery_moments_t exact={0}, mc={0}, repeat={0}, saved;
    const pe_bounty_outcome_t outcomes[]={{0,.5},{20,.5}};
    pe_bounty_conditional_distribution_t rows[]={
        {pe_future_mystery_event(0,3,0,1),1,0,outcomes,2},
        {pe_future_mystery_event(0,3,1,0),2,1,outcomes,2}
    };
    c.players=2; c.payouts=2; c.hands=1; c.big_blind[0]=10;
    c.stacks[0]=30; c.stacks[1]=10; c.prize[0]=100;
    /* Stack policy chooses the winner with probability 3/4. The short
       stack is eliminated when seat 0 wins, and only then pays mystery. */
    CHECK(!pe_future_evaluate_mystery_moments_policy(&c,stack_policy,NULL,rows,2,0,0,3,&exact));
    CHECK(NEAR(exact.result.bounty_ev[0],7.5) && NEAR(exact.result.bounty_ev[1],0));
    CHECK(NEAR(exact.reward_variance[0],75) && NEAR(exact.reward_variance[1],0));
    CHECK(NEAR(exact.path_variance[0],675) && NEAR(exact.total_variance[0],750));
    CHECK(!pe_future_evaluate_mystery_moments_policy(&c,stack_policy,NULL,rows,2,50000,123,100000,&mc));
    CHECK(!pe_future_evaluate_mystery_moments_policy(&c,stack_policy,NULL,rows,2,50000,123,100000,&repeat));
    CHECK(!memcmp(&mc,&repeat,sizeof(mc)));
    CHECK(fabs(mc.result.total_ev[0]-exact.result.total_ev[0])<5*mc.total_standard_error[0]);
    CHECK(fabs(mc.path_variance[0]-exact.path_variance[0])<40);
    CHECK(fabs(mc.reward_variance[0]-exact.reward_variance[0])<2);
    CHECK(fabs(mc.total_variance[0]-exact.total_variance[0])<40);
    CHECK(NEAR(mc.total_variance[0],mc.path_variance[0]+mc.reward_variance[0]));
    CHECK(NEAR(mc.total_standard_error[0],sqrt(mc.total_variance[0]/50000)));
    saved=exact;
    CHECK(pe_future_evaluate_mystery_moments_policy(&c,invalid_policy,NULL,rows,2,0,0,3,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_mystery_moments_policy(&c,NULL,NULL,rows,2,0,0,3,&exact)!=0);
    CHECK(!memcmp(&saved,&exact,sizeof(saved)));
    return 0;
}

static int large_weight_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p)
        weights[p]=(view->active_mask & (1u<<p)) ? DBL_MAX : 0.;
    return 0;
}

static int check_weight_scaling(void)
{
    pe_future_config_t c={0};
    pe_future_result_t reference={0}, scaled={0}, saved;
    c.players=2; c.payouts=1; c.hands=1;
    c.stacks[0]=10; c.stacks[1]=20; c.prize[0]=100;
    c.big_blind[0]=10;
    c.winner_weight[0]=c.winner_weight[1]=1;
    CHECK(!pe_future_evaluate(&c,0,0,3,&reference));
    /* A direct sum of these finite weights overflows. */
    c.winner_weight[0]=c.winner_weight[1]=DBL_MAX;
    CHECK(!pe_future_evaluate(&c,0,0,3,&scaled));
    for (int p=0;p<2;++p) CHECK(NEAR(scaled.total_ev[p],reference.total_ev[p]));
    CHECK(!pe_future_evaluate_policy(&c,large_weight_policy,NULL,0,0,3,&scaled));
    for (int p=0;p<2;++p) CHECK(NEAR(scaled.total_ev[p],reference.total_ev[p]));
    saved=scaled;
    c.winner_weight[0]=DBL_MIN;
    CHECK(pe_future_evaluate(&c,0,0,3,&scaled)!=0 && !memcmp(&saved,&scaled,sizeof(saved)));
    return 0;
}

static int check_state_policy(void)
{
    pe_future_config_t c={0};
    pe_future_result_t exact={0}, mc={0}, saved;
    int calls=0;
    c.players=2; c.payouts=1; c.hands=2; c.button=0;
    c.stacks[0]=c.stacks[1]=15; c.prize[0]=100;
    c.big_blind[0]=10; c.big_blind[1]=20;
    /* Default weights are deliberately absent. First seat 0 wins, then the
       shorter seat 1 wins the capped five-chip stake. Final stacks 20:10. */
    CHECK(!pe_future_evaluate_policy(&c,short_stack_policy,&calls,0,0,3,&exact));
    CHECK(calls==2 && exact.nodes==3);
    CHECK(NEAR(exact.prize_ev[0],200.0/3) && NEAR(exact.prize_ev[1],100.0/3));
    CHECK(!pe_future_evaluate_policy(&c,short_stack_policy,&calls,100,123,300,&mc));
    CHECK(NEAR(mc.prize_ev[0],exact.prize_ev[0]) && NEAR(mc.standard_error[0],0));
    saved=exact;
    CHECK(pe_future_evaluate_policy(&c,invalid_policy,NULL,0,0,10,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_policy(&c,NULL,NULL,0,0,10,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    CHECK(pe_future_evaluate_policy(&c,short_stack_policy,&calls,0,0,2,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    CHECK(!pe_future_evaluate_policy(&c,stack_policy,NULL,0,0,7,&exact));
    CHECK(!pe_future_evaluate_policy(&c,stack_policy,NULL,50000,123,150000,&mc));
    CHECK(!pe_future_evaluate_policy(&c,stack_policy,NULL,50000,123,150000,&saved));
    CHECK(!memcmp(&mc,&saved,sizeof(mc)));
    for (int p=0;p<2;++p) CHECK(fabs(mc.total_ev[p]-exact.total_ev[p])<5*mc.standard_error[p]);
    saved=exact;
    /* A policy may not assign probability to a seat eliminated earlier. */
    c.players=3; c.stacks[0]=c.stacks[1]=5; c.stacks[2]=10;
    c.big_blind[0]=c.big_blind[1]=5;
    CHECK(pe_future_evaluate_policy(&c,inactive_policy,NULL,0,0,20,&exact)!=0 && !memcmp(&saved,&exact,sizeof(exact)));
    c.players=2;
    c.hands=0; calls=0;
    CHECK(!pe_future_evaluate_policy(&c,short_stack_policy,&calls,0,0,1,&exact) && calls==0);
    return 0;
}

static int check_mystery(void)
{
    pe_future_config_t c={0};
    pe_future_result_t exact={0}, mc={0}, saved;
    const pe_bounty_outcome_t first[]={{10,.5},{30,.5}}, second[]={{8,1}};
    pe_bounty_conditional_distribution_t rows[6];
    c.players=3; c.payouts=3; c.hands=1; c.button=0;
    c.big_blind[0]=10; c.small_blind[0]=5;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    for (int p=0;p<3;++p) { c.stacks[p]=10; c.winner_weight[p]=1; }
    c.winner_weight[0]=2;
    size_t i=0;
    for (int winner=0;winner<3;++winner) for (int victim=0;victim<3;++victim) if (winner!=victim) {
        rows[i].event_state=pe_future_mystery_event(0,7,winner,victim);
        rows[i].eligible_mask=1u<<winner; rows[i].recipient=winner;
        rows[i].outcomes=victim==0?second:first;
        rows[i].count=victim==0?1:2;
        ++i;
    }
    CHECK(pe_future_mystery_event(0,7,0,0)==UINT64_MAX);
    CHECK(!pe_future_evaluate_mystery(&c,rows,6,0,0,4,&exact));
    /* Each victim has mean 20, except seat zero with mean 8. */
    CHECK(NEAR(exact.bounty_ev[0],20) && NEAR(exact.bounty_ev[1],7) && NEAR(exact.bounty_ev[2],7));
    CHECK(NEAR(exact.prize_ev[0],40) && NEAR(exact.prize_ev[1],30) && NEAR(exact.prize_ev[2],30));
    CHECK(!pe_future_evaluate_mystery(&c,rows,6,50000,123,100000,&mc));
    for (int p=0;p<3;++p) CHECK(fabs(mc.total_ev[p]-exact.total_ev[p])<5*mc.standard_error[p]);
    saved=exact;
    CHECK(pe_future_evaluate_mystery(&c,rows,5,0,0,4,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    rows[5]=rows[0];
    CHECK(pe_future_evaluate_mystery(&c,rows,6,0,0,4,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    c.bounty_mode=PE_BOUNTY_FIXED; c.cash_fraction=1;
    CHECK(pe_future_evaluate_mystery(&c,rows,0,0,0,4,&exact)!=0);
    /* No elimination in hand zero. The rotated button changes hand one odds. */
    memset(&c,0,sizeof(c));
    c.players=2; c.payouts=2; c.hands=2; c.button=0;
    c.stacks[0]=c.stacks[1]=15; c.prize[0]=100;
    c.winner_weight[0]=3; c.winner_weight[1]=1;
    c.big_blind[0]=c.big_blind[1]=10;
    rows[0]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(1,3,0,1),1,0,first,2};
    rows[1]=(pe_bounty_conditional_distribution_t){pe_future_mystery_event(1,3,1,0),2,1,second,1};
    CHECK(!pe_future_evaluate_mystery(&c,rows,2,0,0,7,&exact));
    CHECK(NEAR(exact.bounty_ev[0],3.75) && NEAR(exact.bounty_ev[1],1.5));
    return 0;
}

static int rare_winner_policy(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)view; (void)user;
    weights[0]=1; weights[1]=1e-100;
    return 0;
}

static int check_sampled_mystery_coverage(void)
{
    pe_future_config_t c={0};
    pe_future_result_t result={0}, saved;
    pe_future_mystery_moments_t moments={0}, saved_moments;
    const pe_bounty_outcome_t reward[]={{10,1}};
    pe_bounty_conditional_distribution_t rows[]={
        {pe_future_mystery_event(0,3,0,1),1,0,reward,1},
        {pe_future_mystery_event(0,3,1,0),2,1,reward,1}
    };
    c.players=2; c.payouts=1; c.hands=1; c.big_blind[0]=10;
    c.stacks[0]=c.stacks[1]=10; c.prize[0]=100;
    c.winner_weight[0]=1; c.winner_weight[1]=1e-100;
    CHECK(!pe_future_evaluate_mystery(&c,rows,2,2,123,4,&result));
    saved=result;
    /* The rare winner is almost certainly absent from both samples, but its
       positive-probability event must still have a supplied distribution. */
    CHECK(pe_future_evaluate_mystery(&c,rows,1,2,123,4,&result)!=0);
    CHECK(!memcmp(&saved,&result,sizeof(saved)));
    CHECK(!pe_future_evaluate_mystery_moments_policy(&c,rare_winner_policy,NULL,
          rows,2,2,123,4,&moments));
    saved_moments=moments;
    CHECK(pe_future_evaluate_mystery_moments_policy(&c,rare_winner_policy,NULL,
          rows,1,2,123,4,&moments)!=0);
    CHECK(!memcmp(&saved_moments,&moments,sizeof(moments)));
    /* Validation has its own bounded traversal, even for complete tables. */
    CHECK(pe_future_evaluate_mystery(&c,rows,2,2,123,2,&result)!=0);
    CHECK(!memcmp(&saved,&result,sizeof(saved)));
    return 0;
}

static int satellite_first_hand(const pe_future_policy_view_t *view, double *weights, void *user)
{
    (void)user;
    if (view->hand != 0) return -1;
    weights[1]=1;
    return 0;
}

static int check_qualification(void)
{
    pe_future_config_t c={0};
    pe_future_result_t exact={0}, mc={0}, saved;
    c.players=3; c.button=0; c.hands=2;
    for (int p=0;p<3;++p) { c.stacks[p]=10; c.winner_weight[p]=1; }
    c.winner_weight[0]=2;
    c.small_blind[0]=c.small_blind[1]=5;
    c.big_blind[0]=c.big_blind[1]=10;
    /* One winner takes all chips. The other two split the last seat. */
    CHECK(!pe_future_evaluate_qualification(&c,2,0,0,4,&exact));
    CHECK(exact.nodes==4 && NEAR(exact.prize_ev[0],.75) &&
          NEAR(exact.prize_ev[1],.625) && NEAR(exact.prize_ev[2],.625));
    CHECK(NEAR(exact.total_ev[0],exact.prize_ev[0]) && exact.bounty_ev[0]==0);
    CHECK(!pe_future_evaluate_qualification(&c,2,50000,123,100000,&mc));
    for (int p=0;p<3;++p)
        CHECK(fabs(mc.total_ev[p]-exact.total_ev[p])<5*mc.standard_error[p]);
    c.stacks[1]=20; c.stacks[2]=30;
    /* Seat zero busts, and both survivors qualify before the next hand. */
    CHECK(!pe_future_evaluate_qualification_policy(&c,2,satellite_first_hand,NULL,0,0,2,&exact));
    CHECK(exact.nodes==2 && NEAR(exact.total_ev[0],0) &&
          NEAR(exact.total_ev[1],1) && NEAR(exact.total_ev[2],1));
    c.stacks[1]=c.stacks[2]=10;
    /* All seats are already awarded, so no future hand is played. */
    CHECK(!pe_future_evaluate_qualification(&c,3,0,0,1,&exact) && exact.nodes==1);
    for (int p=0;p<3;++p) CHECK(NEAR(exact.total_ev[p],1));
    CHECK(!pe_future_evaluate_qualification(&c,3,2,7,2,&mc) && mc.nodes==2);
    c.stacks[0]=1e16; c.stacks[1]=c.stacks[2]=1;
    CHECK(!pe_future_evaluate_qualification(&c,3,0,0,1,&exact) && exact.nodes==1);
    for (int p=0;p<3;++p) CHECK(NEAR(exact.total_ev[p],1));
    CHECK(!pe_future_evaluate_qualification(&c,3,2,7,2,&mc) && mc.nodes==2);
    for (int p=0;p<3;++p) CHECK(NEAR(mc.total_ev[p],1));
    c.stacks[1]=c.stacks[2]=10;
    c.hands=0; c.stacks[0]=20;
    CHECK(!pe_future_evaluate_qualification(&c,1,0,0,1,&exact));
    CHECK(NEAR(exact.total_ev[0],.5) && NEAR(exact.total_ev[1],.25));
    saved=exact;
    CHECK(pe_future_evaluate_qualification(&c,0,0,0,1,&exact) && !memcmp(&saved,&exact,sizeof(saved)));
    c.bounty[0]=1;
    CHECK(pe_future_evaluate_qualification(&c,1,0,0,1,&exact) && !memcmp(&saved,&exact,sizeof(saved)));
    return 0;
}

static int decision_fixture(const pe_future_policy_view_t *view,
    double weights[1u << PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS],void *user)
{
    int mode=*(int *)user;
    (void)view;
    if (mode==1) { weights[2][1]=1; weights[3][0]=3; }
    if (mode==2) weights[1][0]=1; /* Big blind cannot fold after committing its stack. */
    if (mode==3) weights[3][1]=NAN;
    if (mode==4) weights[3][2]=1;
    return 0;
}

static int check_decisions(void)
{
    pe_future_config_t c={0};
    pe_future_result_t exact={0},mc={0},saved;
    int mode=1;
    c.players=2; c.payouts=1; c.hands=1; c.button=0;
    c.stacks[0]=c.stacks[1]=10; c.prize[0]=100;
    c.small_blind[0]=5; c.big_blind[0]=10;
    c.bounty_mode=PE_BOUNTY_FIXED; c.cash_fraction=1;
    c.bounty[0]=c.bounty[1]=20;
    CHECK(!pe_future_evaluate_decisions(&c,decision_fixture,&mode,0,0,3,&exact));
    /* Fold: stacks 5,15, prize 25,75. Call and win: 20,0, prize 100,0. */
    CHECK(NEAR(exact.prize_ev[0],81.25) && NEAR(exact.prize_ev[1],18.75));
    CHECK(NEAR(exact.bounty_ev[0],15) && NEAR(exact.bounty_ev[1],0));
    CHECK(!pe_future_evaluate_decisions(&c,decision_fixture,&mode,50000,42,100000,&mc));
    CHECK(fabs(mc.total_ev[0]-exact.total_ev[0])<5*mc.standard_error[0]);
    saved=mc;
    for (mode=2;mode<=4;++mode) {
        CHECK(pe_future_evaluate_decisions(&c,decision_fixture,&mode,0,0,10,&mc)!=0);
        CHECK(!memcmp(&saved,&mc,sizeof(mc)));
    }
    mode=1;
    CHECK(pe_future_evaluate_decisions(&c,decision_fixture,&mode,0,0,2,&mc)!=0);
    CHECK(!memcmp(&saved,&mc,sizeof(mc)));
    CHECK(pe_future_evaluate_decisions(&c,NULL,NULL,0,0,10,&mc)!=0);
    return 0;
}

int main(void)
{
    CHECK(!check_decisions());
    CHECK(!check_scaled_pool_covariance());
    CHECK(!check_scaled_path_covariance());
    CHECK(!check_pool_covariance());
    CHECK(!check_mystery_pool());
    CHECK(!check_sampled_mystery_coverage());
    CHECK(!check_joint_mystery());
    CHECK(!check_weight_scaling());
    CHECK(!check_qualification());
    CHECK(!check_state_policy());
    CHECK(!check_mystery_policy());
    CHECK(!check_mystery());
    CHECK(!check_mystery_moments());
    CHECK(!check_extreme_moments());
    CHECK(!check_rare_path());
    pe_future_config_t c={0};
    pe_future_result_t exact={0}, mc={0}, repeat={0}, saved;
    c.players=2; c.payouts=2; c.button=0;
    c.stacks[0]=60; c.stacks[1]=40; c.prize[0]=100;
    c.winner_weight[0]=3; c.winner_weight[1]=1;
    CHECK(!pe_future_evaluate(&c,0,0,1,&exact));
    CHECK(NEAR(exact.prize_ev[0],60) && NEAR(exact.prize_ev[1],40));
    CHECK(NEAR(exact.bounty_ev[0],0) && exact.nodes==1);
    c.hands=2; c.small_blind[0]=5; c.big_blind[0]=10;
    c.small_blind[1]=10; c.big_blind[1]=20;
    c.stacks[0]=c.stacks[1]=100;
    CHECK(!pe_future_evaluate(&c,0,0,7,&exact));
    /* Independent four-path enumeration with the button rotating. */
    CHECK(NEAR(exact.prize_ev[0],.1875*65+.5625*45+.0625*55+.1875*35));
    CHECK(NEAR(exact.prize_ev[1],100-exact.prize_ev[0]) && exact.nodes==7);
    saved=exact;
    CHECK(pe_future_evaluate(&c,0,0,6,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    c.hands=1; c.big_blind[0]=10; c.stacks[0]=c.stacks[1]=10;
    c.bounty_mode=PE_BOUNTY_FIXED; c.cash_fraction=1;
    c.bounty[0]=20; c.bounty[1]=30;
    CHECK(!pe_future_evaluate(&c,0,0,3,&exact));
    CHECK(NEAR(exact.prize_ev[0],75) && NEAR(exact.bounty_ev[0],22.5));
    CHECK(NEAR(exact.prize_ev[1],25) && NEAR(exact.bounty_ev[1],5));
    c.bounty_mode=PE_BOUNTY_PROGRESSIVE; c.cash_fraction=.5;
    CHECK(!pe_future_evaluate(&c,0,0,3,&exact));
    CHECK(NEAR(exact.bounty_ev[0],11.25) && NEAR(exact.bounty_ev[1],2.5));
    CHECK(!pe_future_evaluate(&c,50000,123,100000,&mc));
    CHECK(!pe_future_evaluate(&c,50000,123,100000,&repeat));
    CHECK(!memcmp(&mc,&repeat,sizeof(mc)));
    for (int p=0;p<2;++p)
        CHECK(fabs(mc.total_ev[p]-exact.total_ev[p])<5*mc.standard_error[p]);
    saved=exact;
    c.prize[1]=101;
    CHECK(pe_future_evaluate(&c,0,0,100,&exact)!=0 && !memcmp(&saved,&exact,sizeof(saved)));
    c.prize[1]=0; c.bounty[0]=-1;
    CHECK(pe_future_evaluate(&c,0,0,100,&exact)!=0);
    c.bounty[0]=20;
    CHECK(pe_future_evaluate(&c,1,0,100,&exact)!=0);
    CHECK(pe_future_evaluate(&c,100,0,10,&exact)!=0);
    /* Two simultaneous eliminations split the remaining places. */
    memset(&c,0,sizeof(c));
    c.players=3; c.payouts=3; c.hands=1; c.button=0;
    c.big_blind[0]=10; c.small_blind[0]=5;
    c.prize[0]=60; c.prize[1]=30; c.prize[2]=10;
    c.bounty_mode=PE_BOUNTY_FIXED; c.cash_fraction=1;
    for (int p=0;p<3;++p) { c.stacks[p]=10; c.bounty[p]=10*(p+1); c.winner_weight[p]=1; }
    c.winner_weight[0]=2;
    CHECK(!pe_future_evaluate(&c,0,0,4,&exact));
    CHECK(NEAR(exact.prize_ev[0],40) && NEAR(exact.prize_ev[1],30) && NEAR(exact.prize_ev[2],30));
    CHECK(NEAR(exact.bounty_ev[0],25) && NEAR(exact.bounty_ev[1],10) && NEAR(exact.bounty_ev[2],7.5));
    c.hands=0; c.bounty_mode=0; c.cash_fraction=0;
    for (int p=0;p<3;++p) c.bounty[p]=0;
    c.prize[0]=50; c.prize[1]=50; c.prize[2]=0;
    CHECK(!pe_future_evaluate(&c,0,0,1,&exact));
    for (int p=0;p<3;++p) CHECK(NEAR(exact.prize_ev[p],100.0/3));
    c.stacks[0]=NAN;
    CHECK(pe_future_evaluate(&c,0,0,1,&exact)!=0);
    return 0;
}
