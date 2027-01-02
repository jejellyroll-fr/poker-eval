#include <poker_eval/economics/fgs_future.h>
#include <poker_eval/economics/icm.h>
#include "../solver/domain/finite_double.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    double stack[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
    double prize_paid[PE_FUTURE_MAX_PLAYERS], cash[PE_FUTURE_MAX_PLAYERS];
    double reward_sd[PE_FUTURE_MAX_PLAYERS];
    size_t pool_draws, pool_seat_draws[PE_FUTURE_MAX_PLAYERS];
    int button;
} future_state;

typedef struct {
    const pe_bounty_conditional_distribution_t *rows;
    size_t count;
    int track_variance;
    const pe_future_joint_mystery_distribution_t *joint_rows;
    size_t joint_count;
    int joint;
    int pool;
    size_t pool_size;
    double pool_mean, pool_variance;
} mystery_table;

typedef struct {
    pe_future_policy_fn evaluate;
    void *user;
    pe_future_decision_fn decisions;
} future_policy;

/* Keep path probabilities in binary scientific notation. A path can have
   representable weighted payoffs even when its probability underflows. */
typedef struct { double fraction; int exponent; } scaled_mass;

static scaled_mass mass_normalize(double fraction, int exponent)
{
    int shift=0;
    fraction=frexp(fraction,&shift);
    return (scaled_mass){fraction,exponent+shift};
}

static scaled_mass mass_product(scaled_mass a, scaled_mass b)
{
    return mass_normalize(a.fraction*b.fraction,a.exponent+b.exponent);
}

static scaled_mass mass_sum(scaled_mass a, scaled_mass b)
{
    if (a.fraction <= 0.) return b;
    if (b.fraction <= 0.) return a;
    if (a.exponent<b.exponent) { scaled_mass tmp=a; a=b; b=tmp; }
    return mass_normalize(a.fraction+scalbn(b.fraction,b.exponent-a.exponent),a.exponent);
}

/* Signed sums are needed for covariance, including cancellation between paths. */
static scaled_mass mass_signed_sum(scaled_mass a, scaled_mass b)
{
    if (a.fraction <= 0. && a.fraction >= 0.) return b;
    if (b.fraction <= 0. && b.fraction >= 0.) return a;
    if (a.exponent < b.exponent) { scaled_mass tmp=a; a=b; b=tmp; }
    return mass_normalize(a.fraction+scalbn(b.fraction,b.exponent-a.exponent),a.exponent);
}

static scaled_mass mass_ratio(scaled_mass a, scaled_mass b)
{
    return mass_normalize(a.fraction/b.fraction,a.exponent-b.exponent);
}

static scaled_mass mass_root(scaled_mass a)
{
    if (a.exponent % 2) { a.fraction*=2; --a.exponent; }
    return mass_normalize(sqrt(a.fraction),a.exponent/2);
}

static double mass_times(scaled_mass a, double value)
{
    int exponent=0;
    double fraction=frexp(value,&exponent);
    return scalbn(a.fraction*fraction,a.exponent+exponent);
}

typedef struct {
    scaled_mass path[PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS];
    scaled_mass reward[PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS];
} scaled_covariance;

typedef struct {
    /* Payoffs are stored at half scale so prize + bounty need not fit in
       double. Deviations are stored as square roots of population variances. */
    double weight, mean[PE_FUTURE_MAX_PLAYERS], sd[PE_FUTURE_MAX_PLAYERS];
    double reward_sd[PE_FUTURE_MAX_PLAYERS];
    scaled_mass exact_weight;
    scaled_covariance *covariance;
    double pool_variance;
    size_t pool_size;
} moment_accumulator;

/* Update covariance using the same weighted merge as the marginal moments.
   Path means use half units, matching add_moments. */
static void add_pool_covariance(moment_accumulator *a, int n, scaled_mass old,
    scaled_mass next, const double *prize, const double *bounty, const future_state *s)
{
    if (!a->covariance) return;
    scaled_mass cross=mass_root(mass_product(old,next));
    scaled_mass delta[PE_FUTURE_MAX_PLAYERS];
    for (int p=0;p<n;++p)
        delta[p]=mass_product(cross,mass_normalize(prize[p]*0.5+bounty[p]*0.5-a->mean[p],0));
    for (int p=0;p<n;++p) for (int q=0;q<n;++q) {
        double kp=(double)s->pool_seat_draws[p], kq=(double)s->pool_seat_draws[q];
        double size=(double)a->pool_size;
        double factor=size>1 ? (p==q ? kp*(size-kp) : -kp*kq)/(size-1) : 0;
        scaled_mass *path=&a->covariance->path[p][q];
        scaled_mass *reward=&a->covariance->reward[p][q];
        *path=mass_signed_sum(mass_product(old,*path),mass_product(delta[p],delta[q]));
        scaled_mass weighted_factor=mass_product(next,mass_normalize(factor,0));
        *reward=mass_signed_sum(mass_product(old,*reward),
            mass_product(weighted_factor,mass_normalize(a->pool_variance,0)));
    }
}

static void add_moments(moment_accumulator *a, int n, double weight,
                        const double *prize, const double *bounty, const future_state *s)
{
    if (!a || weight <= 0) return;
    double total=a->weight+weight;
    double old_fraction=a->weight/total, new_fraction=weight/total;
    double old_root=sqrt(old_fraction), new_root=sqrt(new_fraction);
    add_pool_covariance(a,n,mass_normalize(old_fraction,0),mass_normalize(new_fraction,0),prize,bounty,s);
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

static void add_exact_moments(moment_accumulator *a, int n, scaled_mass weight,
                              const double *prize, const double *bounty, const future_state *s)
{
    if (!a || weight.fraction <= 0.) return;
    scaled_mass total=mass_sum(a->exact_weight,weight);
    scaled_mass old=mass_ratio(a->exact_weight,total), next=mass_ratio(weight,total);
    scaled_mass old_root=mass_root(old), new_root=mass_root(next);
    scaled_mass cross=mass_root(mass_product(old,next));
    add_pool_covariance(a,n,old,next,prize,bounty,s);
    for (int p=0;p<n;++p) {
        double x=prize[p]*0.5+bounty[p]*0.5, delta=x-a->mean[p];
        a->sd[p]=hypot(mass_times(old_root,a->sd[p]),mass_times(cross,fabs(delta)));
        a->reward_sd[p]=hypot(mass_times(old_root,a->reward_sd[p]),
                              mass_times(new_root,s->reward_sd[p]));
        a->mean[p]=next.exponent>=0 ? x-mass_times(old,delta) :
                                     a->mean[p]+mass_times(next,delta);
    }
    a->exact_weight=total;
    a->weight=mass_times(total,1.);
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
    if (table->pool) return !c->bounty_mode && table->pool_size > 0 && table->pool_size <= 4096;
    if (table->joint) {
        uint32_t valid_mask=(1u<<c->players)-1u;
        if (c->bounty_mode || table->joint_count>PE_FUTURE_MAX_JOINT_DISTRIBUTIONS ||
            (table->joint_count && !table->joint_rows)) return 0;
        for (size_t i=0;i<table->joint_count;++i) {
            const pe_future_joint_mystery_distribution_t *row=&table->joint_rows[i];
            double mean, variance;
            if (row->hand<0 || row->hand>=c->hands || row->winner<0 || row->winner>=c->players ||
                (row->active_mask & ~valid_mask) || !(row->active_mask & (1u<<row->winner)) ||
                !row->victims_mask || (row->victims_mask & ~row->active_mask) ||
                (row->victims_mask & (1u<<row->winner)) ||
                pe_bounty_mystery_moments(row->outcomes,row->count,&mean,&variance)) return 0;
            for (size_t j=0;j<i;++j) {
                const pe_future_joint_mystery_distribution_t *prior=&table->joint_rows[j];
                if (prior->hand==row->hand && prior->winner==row->winner &&
                    prior->active_mask==row->active_mask && prior->victims_mask==row->victims_mask) return 0;
            }
        }
        return 1;
    }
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
    double total=0;
    for (int p=0;p<c->players;++p) {
        if (!pe_finite_double(c->stacks[p]) || c->stacks[p]<=0 ||
            !pe_finite_double(c->bounty[p]) || c->bounty[p]<0 ||
            (!c->bounty_mode && c->bounty[p]>0) ||
            (!policy && (!pe_finite_double(c->winner_weight[p]) || c->winner_weight[p]<=0))) return 0;
        total+=c->stacks[p];
    }
    if (!pe_finite_double(total)) return 0;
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
    double total=0, largest=0;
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
        if (prob[p]>largest) largest=prob[p];
    }
    if (largest<=0) return -1;
    /* Weights are relative. Scale first so their sum cannot overflow. */
    for (p=0;p<c->players;++p) {
        double weight=prob[p];
        prob[p]/=largest;
        if (weight>0 && prob[p]<=0) return -1;
        total+=prob[p];
    }
    for (p=0;p<c->players;++p) {
        double weight=prob[p];
        prob[p]/=total;
        if (weight>0 && prob[p]<=0) return -1;
    }
    return 0;
}

/* Common matched stake and positional forced payments for the decision model. */
static double decision_stakes(const pe_future_config_t *c,const future_state *s,
                              int hand,double *forced)
{
    double stake=c->big_blind[hand]+c->ante[hand];
    int count=active_count(s,c->players), small, big;
    for (int p=0;p<c->players;++p)
        if (s->stack[p]>0 && s->stack[p]<stake) stake=s->stack[p];
    small=count==2 ? s->button : next_active(s,c->players,s->button);
    big=next_active(s,c->players,small);
    for (int p=0;p<c->players;++p) {
        double amount=c->ante[hand]+(p==small ? c->small_blind[hand] :
                                    p==big ? c->big_blind[hand] : 0.);
        forced[p]=amount<stake ? amount : stake;
    }
    return stake;
}

typedef struct { uint32_t mask; int winner; double probability; } decision_event;
#define MAX_DECISION_EVENTS ((1u << PE_FUTURE_MAX_PLAYERS) * PE_FUTURE_MAX_PLAYERS)

static int decision_events(const pe_future_config_t *c,const future_state *s,int hand,
    const future_policy *policy,decision_event *events,int *count)
{
    pe_future_policy_view_t view={0};
    double weights[1u << PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS]={{0}};
    double forced[PE_FUTURE_MAX_PLAYERS], largest=0., total=0.;
    double stake=decision_stakes(c,s,hand,forced);
    view.hand=hand; view.players=c->players; view.button=s->button;
    view.small_blind=c->small_blind[hand]; view.big_blind=c->big_blind[hand];
    view.ante=c->ante[hand];
    for (int p=0;p<c->players;++p) {
        view.stacks[p]=s->stack[p]; view.bounty[p]=s->bounty[p];
        if (s->stack[p]>0) view.active_mask|=1u<<p;
    }
    if (policy->decisions(&view,weights,policy->user)) return -1;
    for (uint32_t mask=0;mask<(1u<<PE_FUTURE_MAX_PLAYERS);++mask)
        for (int p=0;p<PE_FUTURE_MAX_PLAYERS;++p) {
            double w=weights[mask][p];
            if (!pe_finite_double(w) || w<0) return -1;
            if (!(w>0.)) continue;
            if (!mask || (mask & ~view.active_mask) || p>=c->players || !(mask & (1u<<p)))
                return -1;
            for (int q=0;q<c->players;++q)
                if ((view.active_mask & (1u<<q)) && !(mask & (1u<<q)) &&
                    forced[q]>=s->stack[q] && stake>0) return -1;
            if (w>largest) largest=w;
        }
    if (!(largest>0.)) return -1;
    *count=0;
    for (uint32_t mask=1;mask<(1u<<PE_FUTURE_MAX_PLAYERS);++mask)
        for (int p=0;p<c->players;++p) if (weights[mask][p]>0) {
            double w=weights[mask][p]/largest;
            if (!(w>0)) return -1;
            events[*count]=(decision_event){mask,p,w};
            ++*count; total+=w;
        }
    for (int i=0;i<*count;++i) {
        events[i].probability/=total;
        if (!(events[i].probability>0)) return -1;
    }
    return 0;
}

static int transition(const pe_future_config_t *c,const future_state *s,int hand,
                      int winner,future_state *next,const mystery_table *mystery,
                      uint32_t participants)
{
    /* The sampled path may update its state in place. */
    future_state previous=*s;
    s=&previous;
    int n=c->players, before=active_count(s,n);
    double stake=c->big_blind[hand]+c->ante[hand];
    for (int p=0;p<n;++p)
        if (s->stack[p]>0 && s->stack[p]<stake) stake=s->stack[p];
    *next=*s;
    if (!participants) {
        for (int p=0;p<n;++p) if (s->stack[p]>0) next->stack[p]-=stake;
        next->stack[winner]+=(double)before*stake;
    } else {
        double forced[PE_FUTURE_MAX_PLAYERS], pot=0.;
        stake=decision_stakes(c,s,hand,forced);
        for (int p=0;p<n;++p) if (s->stack[p]>0) {
            double paid=(participants & (1u<<p)) ? stake : forced[p];
            next->stack[p]-=paid; pot+=paid;
        }
        next->stack[winner]+=pot;
    }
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
        if (mystery->pool) {
            size_t victims=0;
            for (int p=0;p<n;++p) if (s->stack[p]>0 && next->stack[p]<=0) ++victims;
            if (victims > mystery->pool_size - s->pool_draws) return -1;
            next->pool_draws+=victims;
            next->pool_seat_draws[winner]+=victims;
            next->cash[winner]+=(double)victims*mystery->pool_mean;
            if (mystery->track_variance) {
                double k=(double)next->pool_seat_draws[winner], size=(double)mystery->pool_size;
                double factor=size > 1 ? k*(size-k)/(size-1) : 0;
                next->reward_sd[winner]=sqrt(mystery->pool_variance)*sqrt(factor);
            }
            if (!pe_finite_double(next->cash[winner]) || !pe_finite_double(next->reward_sd[winner])) return -1;
        } else if (mystery->joint) {
            uint32_t victims=0;
            const pe_future_joint_mystery_distribution_t *row=NULL;
            double mean, variance;
            for (int p=0;p<n;++p) if (s->stack[p]>0 && next->stack[p]<=0) victims|=1u<<p;
            for (size_t i=0;i<mystery->joint_count;++i) {
                const pe_future_joint_mystery_distribution_t *candidate=&mystery->joint_rows[i];
                if (candidate->hand==hand && candidate->winner==winner &&
                    candidate->active_mask==active && candidate->victims_mask==victims) {
                    row=candidate;
                    break;
                }
            }
            if (!row || pe_bounty_mystery_moments(row->outcomes,row->count,&mean,&variance)) return -1;
            next->cash[winner]+=mean;
            if (mystery->track_variance)
                next->reward_sd[winner]=hypot(next->reward_sd[winner],sqrt(variance));
            if (!pe_finite_double(next->cash[winner]) || !pe_finite_double(next->reward_sd[winner])) return -1;
        } else for (int p=0;p<n;++p) if (s->stack[p]>0 && next->stack[p]<=0) {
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
    /* When every remaining place pays the same, all survivors are guaranteed
       that award. Avoid ICM subtraction of highly unequal stacks. */
    if (count<=c->payouts) {
        int equal=1;
        for (int p=1;p<count;++p)
            if (c->prize[p]<c->prize[0] || c->prize[p]>c->prize[0]) equal=0;
        if (equal) {
            for (int p=0;p<count;++p) prize[map[p]]+=c->prize[0];
            return 0;
        }
    }
    in.num_players=count; in.num_payouts=c->payouts<count?c->payouts:count;
    for (int p=0;p<in.num_payouts;++p) in.payouts[p]=c->prize[p];
    if (pe_icm_calculate(&in,&out)) return -1;
    for (int p=0;p<count;++p) prize[map[p]]+=out.icm_ev[p];
    return 0;
}

static int exact(const pe_future_config_t *c,const future_state *s,int hand,scaled_mass mass,
                 uint64_t limit,pe_future_result_t *r,const mystery_table *mystery,
                 moment_accumulator *moments,
                 const future_policy *policy,int stop_players)
{
    double prize[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
    if (r->nodes>=limit) return -1;
    ++r->nodes;
    if (hand==c->hands || active_count(s,c->players)<=stop_players) {
        if (terminal(c,s,prize,bounty)) return -1;
        add_exact_moments(moments,c->players,mass,prize,bounty,s);
        for (int p=0;p<c->players;++p) {
            r->prize_ev[p]+=mass_times(mass,prize[p]); r->bounty_ev[p]+=mass_times(mass,bounty[p]);
        }
        return 0;
    }
    if (policy && policy->decisions) {
        decision_event events[MAX_DECISION_EVENTS];
        int count=0;
        if (decision_events(c,s,hand,policy,events,&count)) return -1;
        for (int i=0;i<count;++i) {
            future_state next;
            if (transition(c,s,hand,events[i].winner,&next,mystery,events[i].mask) ||
                exact(c,&next,hand+1,mass_product(mass,mass_normalize(events[i].probability,0)),
                      limit,r,mystery,moments,policy,stop_players)) return -1;
        }
        return 0;
    }
    double prob[PE_FUTURE_MAX_PLAYERS]={0};
    if (probabilities(c,s,hand,prob,policy)) return -1;
    for (int p=0;p<c->players;++p) if (prob[p]>0) {
        future_state next;
        if (transition(c,s,hand,p,&next,mystery,0) ||
            exact(c,&next,hand+1,mass_product(mass,mass_normalize(prob[p],0)),limit,r,mystery,moments,policy,stop_players)) return -1;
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

/* Sampling alone cannot establish that every reachable reward row exists.
   Walk all positive-probability branches before drawing any samples. */
static int validate_mystery_paths(const pe_future_config_t *c,const future_state *s,
    int hand,const mystery_table *mystery,const future_policy *policy,
    uint64_t *nodes,uint64_t limit)
{
    double prob[PE_FUTURE_MAX_PLAYERS]={0};
    if (*nodes>=limit) return -1;
    ++*nodes;
    if (hand==c->hands || active_count(s,c->players)==1) return 0;
    if (probabilities(c,s,hand,prob,policy)) return -1;
    for (int p=0;p<c->players;++p) if (prob[p]>0) {
        future_state next;
        if (transition(c,s,hand,p,&next,mystery,0) ||
            validate_mystery_paths(c,&next,hand+1,mystery,policy,nodes,limit)) return -1;
    }
    return 0;
}

static int evaluate(const pe_future_config_t *c,uint64_t samples,uint64_t seed,
                    uint64_t max_nodes,pe_future_result_t *result,const mystery_table *mystery,
                    moment_accumulator *moments,
                    const future_policy *policy,int stop_players)
{
    pe_future_result_t r={0};
    future_state initial={0};
    if (!result || !valid(c,policy) || !max_nodes || samples==1 ||
        (mystery && !valid_mystery(c,mystery))) return -1;
    /* Each sampled path visits the initial state and, for a positive
       horizon, at least one successor. Reject impossible budgets before
       traversing the separate mystery validation tree. */
    if (samples && samples > max_nodes /
        (c->hands > 0 && c->players > stop_players ? 2u : 1u)) return -1;
    initial.button=c->button;
    for (int p=0;p<c->players;++p) {
        initial.stack[p]=c->stacks[p]; initial.bounty[p]=c->bounty[p];
    }
    if (samples && mystery) {
        uint64_t validation_nodes=0;
        if (validate_mystery_paths(c,&initial,0,mystery,policy,&validation_nodes,max_nodes)) return -1;
    }
    if (!samples) {
        if (exact(c,&initial,0,mass_normalize(1.,0),max_nodes,&r,mystery,moments,policy,stop_players)) return -1;
    } else {
        uint64_t rng=seed;
        moment_accumulator path_moments={0};
        if (moments) {
            path_moments.covariance=moments->covariance;
            path_moments.pool_variance=moments->pool_variance;
            path_moments.pool_size=moments->pool_size;
        }
        r.seed=seed; r.samples=samples;
        for (uint64_t sample=0;sample<samples;++sample) {
            future_state s=initial;
            double prize[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
            for (int hand=0;;++hand) {
                if (r.nodes>=max_nodes) return -1;
                ++r.nodes;
                if (hand==c->hands || active_count(&s,c->players)<=stop_players) break;
                double u=uniform(&rng);
                int winner=-1;
                uint32_t participants=0;
                if (policy && policy->decisions) {
                    decision_event events[MAX_DECISION_EVENTS];
                    int count=0;
                    if (decision_events(c,&s,hand,policy,events,&count)) return -1;
                    for (int i=0;i<count;++i) {
                        winner=events[i].winner; participants=events[i].mask;
                        u-=events[i].probability; if (u<0) break;
                    }
                } else {
                    double prob[PE_FUTURE_MAX_PLAYERS]={0};
                    if (probabilities(c,&s,hand,prob,policy)) return -1;
                    for (int p=0;p<c->players;++p) if (prob[p]>0) {
                        winner=p; u-=prob[p]; if (u<0) break;
                    }
                }
                if (winner<0 || transition(c,&s,hand,winner,&s,mystery,participants)) return -1;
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
    return evaluate(c,samples,seed,max_nodes,result,NULL,NULL,NULL,1);
}

int pe_future_evaluate_policy(const pe_future_config_t *c,pe_future_policy_fn callback,
    void *user,uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    if (!callback) return -1;
    return evaluate(c,samples,seed,max_nodes,result,NULL,NULL,&policy,1);
}

int pe_future_evaluate_decisions(const pe_future_config_t *c,pe_future_decision_fn callback,
    void *user,uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    future_policy policy={.user=user,.decisions=callback};
    if (!callback) return -1;
    return evaluate(c,samples,seed,max_nodes,result,NULL,NULL,&policy,1);
}

static int evaluate_qualification(const pe_future_config_t *c,int seats,
    const future_policy *policy,uint64_t samples,uint64_t seed,uint64_t max_nodes,
    pe_future_result_t *result)
{
    pe_future_config_t satellite;
    if (!c || seats < 1 || seats > c->players || c->players > PE_FUTURE_MAX_PLAYERS ||
        c->bounty_mode || !(c->cash_fraction >= 0. && c->cash_fraction <= 0.)) return -1;
    for (int p=0;p<c->players;++p) if (!(c->bounty[p] >= 0. && c->bounty[p] <= 0.)) return -1;
    satellite=*c;
    satellite.payouts=seats;
    for (int p=0;p<PE_FUTURE_MAX_PLAYERS;++p) satellite.prize[p]=p<seats ? 1. : 0.;
    return evaluate(&satellite,samples,seed,max_nodes,result,NULL,NULL,policy,seats);
}

int pe_future_evaluate_qualification(const pe_future_config_t *c,int seats,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    return evaluate_qualification(c,seats,NULL,samples,seed,max_nodes,result);
}

int pe_future_evaluate_qualification_policy(const pe_future_config_t *c,int seats,
    pe_future_policy_fn callback,void *user,uint64_t samples,uint64_t seed,
    uint64_t max_nodes,pe_future_result_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    if (!callback) return -1;
    return evaluate_qualification(c,seats,&policy,samples,seed,max_nodes,result);
}

int pe_future_evaluate_mystery(const pe_future_config_t *c,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_result_t *result)
{
    mystery_table table={.rows=distributions,.count=count};
    return evaluate(c,samples,seed,max_nodes,result,&table,NULL,NULL,1);
}

static int mystery_moments_cov(const pe_future_config_t *c, const mystery_table *table,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result,
    const future_policy *policy, pe_future_pool_covariance_t *covariance)
{
    moment_accumulator moments={0};
    pe_future_mystery_moments_t out={0};
    scaled_covariance scaled={0};
    moments.covariance=covariance ? &scaled : NULL;
    moments.pool_size=table->pool_size;
    moments.pool_variance=table->pool_variance;
    if (!result || evaluate(c,samples,seed,max_nodes,&out.result,table,&moments,policy,1) ||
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
    if (covariance) for (int p=0;p<c->players;++p) for (int q=0;q<c->players;++q) {
        covariance->path_covariance[p][q]=mass_times(scaled.path[p][q],1.);
        covariance->reward_covariance[p][q]=mass_times(scaled.reward[p][q],1.);
    }
    *result=out;
    return 0;
}

static int mystery_moments(const pe_future_config_t *c, const mystery_table *table,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result,
    const future_policy *policy)
{
    return mystery_moments_cov(c,table,samples,seed,max_nodes,result,policy,NULL);
}

int pe_future_evaluate_mystery_moments(const pe_future_config_t *c,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    mystery_table table={.rows=distributions,.count=count,.track_variance=1};
    return mystery_moments(c,&table,samples,seed,max_nodes,result,NULL);
}

int pe_future_evaluate_mystery_moments_policy(const pe_future_config_t *c,
    pe_future_policy_fn callback,void *user,
    const pe_bounty_conditional_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    mystery_table table={.rows=distributions,.count=count,.track_variance=1};
    if (!callback) return -1;
    return mystery_moments(c,&table,samples,seed,max_nodes,result,&policy);
}

int pe_future_evaluate_joint_mystery_moments(const pe_future_config_t *c,
    const pe_future_joint_mystery_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    mystery_table table={.track_variance=1,.joint_rows=distributions,.joint_count=count,.joint=1};
    return mystery_moments(c,&table,samples,seed,max_nodes,result,NULL);
}

int pe_future_evaluate_joint_mystery_moments_policy(const pe_future_config_t *c,
    pe_future_policy_fn callback,void *user,
    const pe_future_joint_mystery_distribution_t *distributions,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    mystery_table table={.track_variance=1,.joint_rows=distributions,.joint_count=count,.joint=1};
    if (!callback) return -1;
    return mystery_moments(c,&table,samples,seed,max_nodes,result,&policy);
}

static int pool_moments(const pe_future_config_t *c, const double *tickets, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_mystery_moments_t *result,
    const future_policy *policy, pe_future_pool_covariance_t *covariance)
{
    mystery_table table={.track_variance=1,.pool=1,.pool_size=count};
    if (!tickets || !count || count>4096) return -1;
    pe_bounty_outcome_t *outcomes=malloc(count*sizeof(*outcomes));
    if (!outcomes) return -1;
    for (size_t i=0;i<count;++i) {
        outcomes[i].reward=tickets[i]; outcomes[i].probability=1./(double)count;
    }
    int status=pe_bounty_mystery_moments(outcomes,count,&table.pool_mean,&table.pool_variance);
    free(outcomes);
    if (status) return -1;
    return mystery_moments_cov(c,&table,samples,seed,max_nodes,result,policy,covariance);
}

int pe_future_evaluate_mystery_pool_moments(const pe_future_config_t *c,
    const double *tickets,size_t count,uint64_t samples,uint64_t seed,uint64_t max_nodes,
    pe_future_mystery_moments_t *result)
{
    return pool_moments(c,tickets,count,samples,seed,max_nodes,result,NULL,NULL);
}

int pe_future_evaluate_mystery_pool_moments_policy(const pe_future_config_t *c,
    pe_future_policy_fn callback,void *user,const double *tickets,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_mystery_moments_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    if (!callback) return -1;
    return pool_moments(c,tickets,count,samples,seed,max_nodes,result,&policy,NULL);
}

static int pool_covariance(const pe_future_config_t *c, const double *tickets, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_pool_covariance_t *result,
    const future_policy *policy)
{
    pe_future_pool_covariance_t out={0};
    if (!result || pool_moments(c,tickets,count,samples,seed,max_nodes,&out.moments,policy,&out))
        return -1;
    for (int p=0;p<c->players;++p) for (int q=0;q<c->players;++q) {
        double path=out.path_covariance[p][q]*4;
        if (samples) path*=(double)samples/(double)(samples-1);
        double reward=out.reward_covariance[p][q], total=path+reward;
        if (!pe_finite_double(path) || !pe_finite_double(reward) || !pe_finite_double(total)) return -1;
        out.path_covariance[p][q]=path;
        out.total_covariance[p][q]=total;
    }
    *result=out;
    return 0;
}

int pe_future_evaluate_mystery_pool_covariance(const pe_future_config_t *c,
    const double *tickets,size_t count,uint64_t samples,uint64_t seed,uint64_t max_nodes,
    pe_future_pool_covariance_t *result)
{
    return pool_covariance(c,tickets,count,samples,seed,max_nodes,result,NULL);
}

int pe_future_evaluate_mystery_pool_covariance_policy(const pe_future_config_t *c,
    pe_future_policy_fn callback,void *user,const double *tickets,size_t count,
    uint64_t samples,uint64_t seed,uint64_t max_nodes,pe_future_pool_covariance_t *result)
{
    future_policy policy={.evaluate=callback,.user=user};
    if (!callback) return -1;
    return pool_covariance(c,tickets,count,samples,seed,max_nodes,result,&policy);
}
