#include <poker_eval/economics/fgs_future.h>
#include <poker_eval/economics/icm.h>
#include "../solver/domain/finite_double.h"
#include <math.h>
#include <string.h>

typedef struct {
    double stack[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
    double prize_paid[PE_FUTURE_MAX_PLAYERS], cash[PE_FUTURE_MAX_PLAYERS];
    double reward_sd[PE_FUTURE_MAX_PLAYERS];
    int button;
} future_state;

typedef struct {
    const pe_bounty_conditional_distribution_t *rows;
    size_t count;
    int track_variance;
} mystery_table;

typedef struct {
    pe_future_policy_fn evaluate;
    void *user;
} future_policy;

typedef struct {
    /* Payoffs are stored at half scale so prize + bounty need not fit in
       double. Deviations are stored as square roots of population variances. */
    double weight, mean[PE_FUTURE_MAX_PLAYERS], sd[PE_FUTURE_MAX_PLAYERS];
    double reward_sd[PE_FUTURE_MAX_PLAYERS];
} moment_accumulator;

static void add_moments(moment_accumulator *a, int n, double weight,
                        const double *prize, const double *bounty, const future_state *s)
{
    if (!a || weight <= 0) return;
    double total=a->weight+weight;
    double old_fraction=a->weight/total, new_fraction=weight/total;
    double old_root=sqrt(old_fraction), new_root=sqrt(new_fraction);
    for (int p=0;p<n;++p) {
        double x=prize[p]*0.5+bounty[p]*0.5, delta=x-a->mean[p];
        /* Use the pre-update delta even when the new mean rounds to x. */
        a->sd[p]=hypot(a->sd[p]*old_root, fabs(delta)*old_root*new_root);
        a->reward_sd[p]=hypot(a->reward_sd[p]*old_root, s->reward_sd[p]*new_root);
        a->mean[p]=new_fraction>0.5 ? x-delta*old_fraction :
                                      a->mean[p]+delta*new_fraction;
    }
    a->weight=total;
}

uint64_t pe_future_mystery_event(int hand, uint32_t active, int winner, int victim)
{
    if (hand < 0 || hand >= PE_FUTURE_MAX_HANDS || active >= (1u << PE_FUTURE_MAX_PLAYERS) ||
        winner < 0 || winner >= PE_FUTURE_MAX_PLAYERS || victim < 0 ||
        victim >= PE_FUTURE_MAX_PLAYERS || winner == victim ||
        !(active & (1u << winner)) || !(active & (1u << victim))) return UINT64_MAX;
    return ((uint64_t)hand << 24) | ((uint64_t)active << 16) |
           ((uint64_t)winner << 8) | (uint64_t)victim;
}

static int valid_mystery(const pe_future_config_t *c, const mystery_table *table)
{
    if (c->bounty_mode || table->count > 4096 || (table->count && !table->rows)) return 0;
    for (size_t i = 0; i < table->count; ++i) {
        const pe_bounty_conditional_distribution_t *row = &table->rows[i];
        uint64_t key = row->event_state;
        int hand = (int)((key >> 24) & 255), winner = (int)((key >> 8) & 255);
        int victim = (int)(key & 255);
        uint32_t active = (uint32_t)((key >> 16) & 255);
        double mean, variance;
        if (hand >= c->hands || active >= (1u << c->players) || winner >= c->players ||
            victim >= c->players || key != pe_future_mystery_event(hand, active, winner, victim) ||
            row->recipient != winner || row->eligible_mask != (1u << winner) ||
            pe_bounty_mystery_moments(row->outcomes, row->count, &mean, &variance)) return 0;
        for (size_t j = 0; j < i; ++j)
            if (table->rows[j].event_state == key) return 0;
    }
    return 1;
}

static int active_count(const future_state *s,int n)
{
    int count=0;
    for (int p=0;p<n;++p) if (s->stack[p]>0) ++count;
    return count;
}

static int next_active(const future_state *s,int n,int from)
{
    for (int k=1;k<=n;++k) if (s->stack[(from+k)%n]>0) return (from+k)%n;
    return -1;
}

static int valid(const pe_future_config_t *c, const future_policy *policy)
{
    if (!c || c->players<2 || c->players>PE_FUTURE_MAX_PLAYERS ||
        c->payouts<1 || c->payouts>c->players || c->hands<0 ||
        c->hands>PE_FUTURE_MAX_HANDS || c->button<0 || c->button>=c->players)
        return 0;
    if (c->bounty_mode!=0 && c->bounty_mode!=PE_BOUNTY_FIXED &&
        c->bounty_mode!=PE_BOUNTY_PROGRESSIVE) return 0;
    if (!pe_finite_double(c->cash_fraction) || c->cash_fraction<0 || c->cash_fraction>1 ||
        (c->bounty_mode==PE_BOUNTY_FIXED && c->cash_fraction<1) ||
        (c->bounty_mode==0 && c->cash_fraction>0)) return 0;
    double total=0, weights=0;
    for (int p=0;p<c->players;++p) {
        if (!pe_finite_double(c->stacks[p]) || c->stacks[p]<=0 ||
            !pe_finite_double(c->bounty[p]) || c->bounty[p]<0 ||
            (!c->bounty_mode && c->bounty[p]>0) ||
            (!policy && (!pe_finite_double(c->winner_weight[p]) || c->winner_weight[p]<=0))) return 0;
        total+=c->stacks[p];
        if (!policy) weights+=c->winner_weight[p];
    }
    if (!pe_finite_double(total) || !pe_finite_double(weights)) return 0;
    for (int p=0;p<c->payouts;++p)
        if (!pe_finite_double(c->prize[p]) || c->prize[p]<0 ||
            (p && c->prize[p]>c->prize[p-1])) return 0;
    for (int h=0;h<c->hands;++h)
        if (!pe_finite_double(c->small_blind[h]) || !pe_finite_double(c->big_blind[h]) ||
            !pe_finite_double(c->ante[h]) || c->small_blind[h]<0 ||
            c->big_blind[h]<=0 || c->small_blind[h]>c->big_blind[h] ||
            c->ante[h]<0 || !pe_finite_double(c->big_blind[h]+c->ante[h])) return 0;
    return 1;
}

/* Relative positions skip empty seats, starting with the button. */
static int probabilities(const pe_future_config_t *c,const future_state *s,int hand,
                         double *prob,const future_policy *policy)
{
    int p=s->button, count=active_count(s,c->players);
    double total=0;
    if (policy) {
        pe_future_policy_view_t view={0};
        view.hand=hand; view.players=c->players; view.button=s->button;
        view.small_blind=c->small_blind[hand]; view.big_blind=c->big_blind[hand];
        view.ante=c->ante[hand];
        for (p=0;p<c->players;++p) {
            view.stacks[p]=s->stack[p]; view.bounty[p]=s->bounty[p];
            if (s->stack[p]>0) view.active_mask|=1u<<p;
        }
        if (policy->evaluate(&view,prob,policy->user)) return -1;
    } else {
        for (int k=0;k<count;++k) {
            prob[p]=c->winner_weight[k];
            p=next_active(s,c->players,p);
        }
    }
    for (p=0;p<c->players;++p) {
        if (!pe_finite_double(prob[p]) || prob[p]<0 || (s->stack[p]<=0 && prob[p]>0)) return -1;
        total+=prob[p];
    }
    if (!pe_finite_double(total) || total<=0) return -1;
    for (p=0;p<c->players;++p) {
        double weight=prob[p];
        prob[p]/=total;
        if (weight>0 && prob[p]<=0) return -1;
    }
    return 0;
}

static int transition(const pe_future_config_t *c,const future_state *s,int hand,
                      int winner,future_state *next,const mystery_table *mystery)
{
    /* The sampled path may update its state in place. */
    future_state previous=*s;
    s=&previous;
    int n=c->players, before=active_count(s,n);
    double stake=c->big_blind[hand]+c->ante[hand];
    for (int p=0;p<n;++p)
        if (s->stack[p]>0 && s->stack[p]<stake) stake=s->stack[p];
    *next=*s;
    for (int p=0;p<n;++p) if (s->stack[p]>0) next->stack[p]-=stake;
    next->stack[winner]+=(double)before*stake;
    if (!pe_finite_double(next->stack[winner])) return -1;
    int after=active_count(next,n);
    /* Players eliminated together split the places occupied by this group. */
    double award=0;
    for (int rank=after;rank<before && rank<c->payouts;++rank) award+=c->prize[rank];
    for (int p=0;p<n;++p)
        if (s->stack[p]>0 && next->stack[p]<=0) next->prize_paid[p]+=award/(before-after);
    if (c->bounty_mode && after<before) {
        pe_bounty_input_t in={0};
        pe_bounty_result_t out;
        in.num_players=n; in.mode=(pe_bounty_mode_t)c->bounty_mode;
        in.cash_fraction=c->cash_fraction;
        for (int p=0;p<n;++p) {
            in.stacks_before[p]=s->stack[p]; in.stacks_after[p]=next->stack[p];
            in.bounty_before[p]=s->bounty[p];
            if (s->stack[p]>0 && next->stack[p]<=0) in.knockout_share[p][winner]=1;
        }
        if (pe_bounty_apply(&in,&out)) return -1;
        for (int p=0;p<n;++p) {
            next->bounty[p]=out.bounty_after[p]; next->cash[p]+=out.cash_reward[p];
        }
    }
    if (mystery && after<before) {
        uint32_t active=0, eligible=1u<<winner;
        for (int p=0;p<n;++p) if (s->stack[p]>0) active|=1u<<p;
        for (int p=0;p<n;++p) if (s->stack[p]>0 && next->stack[p]<=0) {
            double mean, variance;
            uint64_t event=pe_future_mystery_event(hand,active,winner,p);
            if (pe_bounty_mystery_conditional(mystery->rows,mystery->count,event,
                    eligible,n,winner,&mean,&variance)) return -1;
            next->cash[winner]+=mean;
            if (!pe_finite_double(next->cash[winner])) return -1;
            if (mystery->track_variance) {
                next->reward_sd[winner]=hypot(next->reward_sd[winner],sqrt(variance));
                if (!pe_finite_double(next->reward_sd[winner])) return -1;
            }
        }
    }
    next->button=next_active(next,n,s->button);
    return next->button<0?-1:0;
}

static int terminal(const pe_future_config_t *c,const future_state *s,
                    double *prize,double *bounty)
{
    icm_input_t in={0};
    icm_result_t out;
    int map[PE_FUTURE_MAX_PLAYERS], count=0;
    for (int p=0;p<c->players;++p) {
        prize[p]=s->prize_paid[p]; bounty[p]=s->cash[p];
        if (s->stack[p]>0) { map[count]=p; in.stacks[count++]=s->stack[p]; }
    }
    if (count==1) { prize[map[0]]+=c->prize[0]; return 0; }
    if (!count) return -1;
    in.num_players=count; in.num_payouts=c->payouts<count?c->payouts:count;
    for (int p=0;p<in.num_payouts;++p) in.payouts[p]=c->prize[p];
    if (pe_icm_calculate(&in,&out)) return -1;
    for (int p=0;p<count;++p) prize[map[p]]+=out.icm_ev[p];
    return 0;
}

static int exact(const pe_future_config_t *c,const future_state *s,int hand,double mass,
                 uint64_t limit,pe_future_result_t *r,const mystery_table *mystery,
                 moment_accumulator *moments,
                 const future_policy *policy)
{
    double prize[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
    if (r->nodes>=limit) return -1;
    ++r->nodes;
    if (hand==c->hands || active_count(s,c->players)==1) {
        if (terminal(c,s,prize,bounty)) return -1;
        add_moments(moments,c->players,mass,prize,bounty,s);
        for (int p=0;p<c->players;++p) {
            r->prize_ev[p]+=mass*prize[p]; r->bounty_ev[p]+=mass*bounty[p];
        }
        return 0;
    }
    double prob[PE_FUTURE_MAX_PLAYERS]={0};
    if (probabilities(c,s,hand,prob,policy)) return -1;
    for (int p=0;p<c->players;++p) if (prob[p]>0) {
        future_state next;
        if (transition(c,s,hand,p,&next,mystery) ||
            exact(c,&next,hand+1,mass*prob[p],limit,r,mystery,moments,policy)) return -1;
    }
    return 0;
}

static double uniform(uint64_t *state)
{
    uint64_t z=(*state+=UINT64_C(0x9e3779b97f4a7c15));
    z=(z^(z>>30))*UINT64_C(0xbf58476d1ce4e5b9);
    z=(z^(z>>27))*UINT64_C(0x94d049bb133111eb);
    return (double)((z^(z>>31))>>11)*0x1.0p-53;
}

static int evaluate(const pe_future_config_t *c,uint64_t samples,uint64_t seed,
                    uint64_t max_nodes,pe_future_result_t *result,const mystery_table *mystery,
                    moment_accumulator *moments,
                    const future_policy *policy)
{
    pe_future_result_t r={0};
    future_state initial={0};
    if (!result || !valid(c,policy) || !max_nodes || samples==1 ||
        (mystery && !valid_mystery(c,mystery))) return -1;
    initial.button=c->button;
    for (int p=0;p<c->players;++p) {
        initial.stack[p]=c->stacks[p]; initial.bounty[p]=c->bounty[p];
    }
    if (!samples) {
        if (exact(c,&initial,0,1,max_nodes,&r,mystery,moments,policy)) return -1;
    } else {
        uint64_t rng=seed;
        moment_accumulator path_moments={0};
        r.seed=seed; r.samples=samples;
        for (uint64_t sample=0;sample<samples;++sample) {
            future_state s=initial;
            double prize[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
            for (int hand=0;;++hand) {
                if (r.nodes>=max_nodes) return -1;
                ++r.nodes;
                if (hand==c->hands || active_count(&s,c->players)==1) break;
                double prob[PE_FUTURE_MAX_PLAYERS]={0}, u=uniform(&rng);
                if (probabilities(c,&s,hand,prob,policy)) return -1;
                int winner=-1;
                for (int p=0;p<c->players;++p) if (prob[p]>0) {
                    winner=p; u-=prob[p]; if (u<0) break;
                }
                if (winner<0 || transition(c,&s,hand,winner,&s,mystery)) return -1;
            }
            if (terminal(c,&s,prize,bounty)) return -1;
            add_moments(&path_moments,c->players,1,prize,bounty,&s);
            for (int p=0;p<c->players;++p) {
                r.prize_ev[p]+=(prize[p]-r.prize_ev[p])/(double)(sample+1);
                r.bounty_ev[p]+=(bounty[p]-r.bounty_ev[p])/(double)(sample+1);
            }
        }
        for (int p=0;p<c->players;++p) {
            r.standard_error[p]=(path_moments.sd[p]/sqrt((double)(samples-1)))*2;
            if (moments) {
                moments->mean[p]=path_moments.mean[p];
                moments->sd[p]=path_moments.sd[p];
                moments->reward_sd[p]=path_moments.reward_sd[p];
            }
        }
        if (moments) moments->weight=path_moments.weight;
    }
    for (int p=0;p<c->players;++p) {
        r.total_ev[p]=r.prize_ev[p]+r.bounty_ev[p];
        if (!pe_finite_double(r.total_ev[p]) || !pe_finite_double(r.standard_error[p])) return -1;
    }
    *result=r;
    return 0;
}

int pe_future_evaluate(const pe_future_config_t *c,uint64_t samples,uint64_t seed,
                       uint64_t max_nodes,pe_future_result_t *result)
{
    return evaluate(c,samples,seed,max_nodes,result,NULL,NULL,NULL);
}

int pe_future_evaluate_policy(const pe_future_config_t *c,pe_future_policy_fn callback,
    void *user,uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    future_policy policy={callback,user};
    if (!callback) return -1;
    return evaluate(c,samples,seed,max_nodes,result,NULL,NULL,&policy);
}

int pe_future_evaluate_mystery(const pe_future_config_t *c,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    mystery_table table={distributions,count,0};
    return evaluate(c,samples,seed,max_nodes,result,&table,NULL,NULL);
}

static int mystery_moments(const pe_future_config_t *c,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result,
    const future_policy *policy)
{
    mystery_table table={distributions,count,1};
    moment_accumulator moments={0};
    pe_future_mystery_moments_t out={0};
    if (!result || evaluate(c,samples,seed,max_nodes,&out.result,&table,&moments,policy) ||
        !pe_finite_double(moments.weight) || moments.weight<=0) return -1;
    for (int p=0;p<c->players;++p) {
        double path_sd=moments.sd[p]*2;
        if (samples) path_sd*=sqrt((double)samples/(double)(samples-1));
        out.path_variance[p]=path_sd*path_sd;
        out.reward_variance[p]=moments.reward_sd[p]*moments.reward_sd[p];
        out.total_variance[p]=out.path_variance[p]+out.reward_variance[p];
        out.total_standard_error[p]=samples ? hypot(path_sd,moments.reward_sd[p])/sqrt((double)samples) : 0;
        if (!pe_finite_double(out.path_variance[p]) ||
            !pe_finite_double(out.reward_variance[p]) || !pe_finite_double(out.total_variance[p]) ||
            !pe_finite_double(out.total_standard_error[p])) return -1;
    }
    *result=out;
    return 0;
}

int pe_future_evaluate_mystery_moments(const pe_future_config_t *c,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    return mystery_moments(c,distributions,count,samples,seed,max_nodes,result,NULL);
}

int pe_future_evaluate_mystery_moments_policy(const pe_future_config_t *c,
    pe_future_policy_fn callback,void *user,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    future_policy policy={callback,user};
    if (!callback) return -1;
    return mystery_moments(c,distributions,count,samples,seed,max_nodes,result,&policy);
}
