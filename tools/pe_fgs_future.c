/* Offline bounded future-game example. */
#include <poker_eval/economics/fgs_future.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int numbers(const char *text,double *out,int cap)
{
    int n=0;
    const char *p=text;
    while (*p) {
        char *end;
        if (n==cap) return -1;
        errno=0; out[n]=strtod(p,&end);
        if (errno || end==p || (*end && *end!=',')) return -1;
        ++n;
        if (!*end) break;
        p=end+1;
        if (!*p) return -1;
    }
    return n?n:-1;
}

static int integer(const char *text,uint64_t *out)
{
    char *end;
    if (!text || !*text) return -1;
    for (const char *p=text; *p; ++p)
        if (*p<'0' || *p>'9') return -1;
    errno=0; *out=strtoull(text,&end,10);
    return errno || *end ? -1:0;
}

static int stack_policy(const pe_future_policy_view_t *view,double *weights,void *user)
{
    (void)user;
    for (int p=0;p<view->players;++p) weights[p]=view->stacks[p];
    return 0;
}

typedef struct {
    const pe_future_config_t *config;
    double fold[PE_FUTURE_MAX_PLAYERS];
} fold_policy_data;

/* Independent seat decisions, conditioned on at least one participant.
   Winner weights are relative to the button, as in the matched policy. */
static int fold_policy(const pe_future_policy_view_t *v,
    double weights[1u << PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS],void *user)
{
    const fold_policy_data *data=(const fold_policy_data *)user;
    int count=0,small,big,p;
    double stake=v->big_blind+v->ante, fold[PE_FUTURE_MAX_PLAYERS]={0};
    for (p=0;p<v->players;++p) if (v->active_mask & (1u<<p)) {
        ++count;
        if (v->stacks[p]<stake) stake=v->stacks[p];
    }
    if (count<2) return -1;
    small=v->button;
    if (count>2) do { small=(small+1)%v->players; } while (!(v->active_mask & (1u<<small)));
    big=small;
    do { big=(big+1)%v->players; } while (!(v->active_mask & (1u<<big)));
    for (p=0;p<v->players;++p) if (v->active_mask & (1u<<p)) {
        double forced=v->ante+(p==small ? v->small_blind : p==big ? v->big_blind : 0.);
        if (forced>stake) forced=stake;
        fold[p]=forced>=v->stacks[p] ? 0. : data->fold[p];
    }
    for (uint32_t mask=1;mask<(1u<<v->players);++mask) {
        double mass=1., winner_total=0., largest=0., winner[PE_FUTURE_MAX_PLAYERS]={0};
        if (mask & ~v->active_mask) continue;
        for (p=0;p<v->players;++p) if (v->active_mask & (1u<<p)) {
            double factor=(mask & (1u<<p)) ? 1.-fold[p] : fold[p];
            if (factor>0. && mass>0. && !(mass*factor>0.)) return -1;
            mass*=factor;
        }
        if (mass<=0.) continue;
        p=v->button;
        for (int k=0;k<count;++k) {
            winner[p]=data->config->winner_weight[k];
            if ((mask & (1u<<p)) && winner[p]>largest) largest=winner[p];
            do { p=(p+1)%v->players; } while (!(v->active_mask & (1u<<p)));
        }
        if (!(largest>0.)) return -1;
        for (p=0;p<v->players;++p) if (mask & (1u<<p)) {
            winner[p]/=largest;
            if (!(winner[p]>0.)) return -1;
            winner_total+=winner[p];
        }
        for (p=0;p<v->players;++p) if (mask & (1u<<p)) {
            weights[mask][p]=mass*(winner[p]/winner_total);
            if (!(weights[mask][p]>0.)) return -1;
        }
    }
    return 0;
}

int main(int argc,char **argv)
{
    pe_future_config_t c={0};
    pe_future_result_t r;
    pe_future_mystery_moments_t moments={0};
    pe_future_pool_covariance_t covariance={0};
    double pool_tickets[4096];
    pe_bounty_outcome_t joint_outcomes[64];
    double joint_rewards[64], joint_probabilities[64];
    uint64_t samples=0,seed=1,limit=1000000,value;
    int stacks=2,weights=2,bounties=0,small=-1,big=-1,antes=-1;
    int use_stack_policy=0,use_fold_policy=0,fold_count=0,weights_given=0,qualification_seats=0,payouts_given=0;
    fold_policy_data fold_data={.config=&c};
    int joint_rewards_count=0,joint_probabilities_count=0,pool_count=0;
    c.players=2; c.payouts=2; c.hands=2; c.button=0;
    c.stacks[0]=c.stacks[1]=100; c.prize[0]=100;
    c.winner_weight[0]=3; c.winner_weight[1]=1;
    for (int h=0;h<PE_FUTURE_MAX_HANDS;++h) {
        c.small_blind[h]=1; c.big_blind[h]=2;
    }
    for (int i=1;i<argc;++i) {
        const char *key=argv[i],*arg;
        if (++i>=argc) goto usage;
        arg=argv[i];
        if (!strcmp(key,"--stacks")) stacks=numbers(arg,c.stacks,PE_FUTURE_MAX_PLAYERS);
        else if (!strcmp(key,"--payouts")) { c.payouts=numbers(arg,c.prize,PE_FUTURE_MAX_PLAYERS); payouts_given=1; }
        else if (!strcmp(key,"--weights")) { weights=numbers(arg,c.winner_weight,PE_FUTURE_MAX_PLAYERS); weights_given=1; }
        else if (!strcmp(key,"--policy")) {
            if (!strcmp(arg,"relative")) { use_stack_policy=0; use_fold_policy=0; }
            else if (!strcmp(arg,"stack")) { use_stack_policy=1; use_fold_policy=0; }
            else if (!strcmp(arg,"fold")) { use_stack_policy=0; use_fold_policy=1; }
            else goto usage;
        }
        else if (!strcmp(key,"--fold-probabilities")) {
            fold_count=numbers(arg,fold_data.fold,PE_FUTURE_MAX_PLAYERS);
            if (fold_count<1) goto usage;
        }
        else if (!strcmp(key,"--bounties")) bounties=numbers(arg,c.bounty,PE_FUTURE_MAX_PLAYERS);
        else if (!strcmp(key,"--pool-tickets")) {
            pool_count=numbers(arg,pool_tickets,4096); if (pool_count<1) goto usage;
        }
        else if (!strcmp(key,"--joint-rewards")) {
            joint_rewards_count=numbers(arg,joint_rewards,64); if (joint_rewards_count<1) goto usage;
        } else if (!strcmp(key,"--joint-probabilities")) {
            joint_probabilities_count=numbers(arg,joint_probabilities,64); if (joint_probabilities_count<1) goto usage;
        }
        else if (!strcmp(key,"--small-blinds")) {
            small=numbers(arg,c.small_blind,PE_FUTURE_MAX_HANDS); if (small<1) goto usage;
        } else if (!strcmp(key,"--big-blinds")) {
            big=numbers(arg,c.big_blind,PE_FUTURE_MAX_HANDS); if (big<1) goto usage;
        } else if (!strcmp(key,"--antes")) {
            antes=numbers(arg,c.ante,PE_FUTURE_MAX_HANDS); if (antes<1) goto usage;
        }
        else if (!strcmp(key,"--mode")) {
            if (!strcmp(arg,"none")) c.bounty_mode=0;
            else if (!strcmp(arg,"fixed")) { c.bounty_mode=PE_BOUNTY_FIXED; c.cash_fraction=1; }
            else if (!strcmp(arg,"progressive")) c.bounty_mode=PE_BOUNTY_PROGRESSIVE;
            else goto usage;
        } else if (!strcmp(key,"--cash-fraction")) {
            if (numbers(arg,&c.cash_fraction,1)!=1) goto usage;
        } else {
            if (integer(arg,&value)) goto usage;
            if (!strcmp(key,"--hands") && value<=PE_FUTURE_MAX_HANDS) c.hands=(int)value;
            else if (!strcmp(key,"--qualification-seats") && value>=1 && value<=PE_FUTURE_MAX_PLAYERS)
                qualification_seats=(int)value;
            else if (!strcmp(key,"--button") && value<PE_FUTURE_MAX_PLAYERS) c.button=(int)value;
            else if (!strcmp(key,"--samples")) samples=value;
            else if (!strcmp(key,"--seed")) seed=value;
            else if (!strcmp(key,"--max-nodes")) limit=value;
            else goto usage;
        }
        if (stacks<0 || weights<0 || bounties<0 || c.payouts<1 ||
            small==0 || big==0 || antes==0) goto usage;
    }
    c.players=stacks;
    if ((use_stack_policy && weights_given) || (!use_stack_policy && weights!=stacks) ||
        (use_fold_policy && (use_stack_policy || fold_count!=stacks || qualification_seats ||
                             pool_count || joint_rewards_count)) ||
        (!use_fold_policy && fold_count) ||
        (bounties && bounties!=stacks) ||
        (small!=-1 && small!=c.hands) || (big!=-1 && big!=c.hands) ||
        (antes!=-1 && antes!=c.hands)) goto usage;
    if (use_fold_policy) for (int p=0;p<stacks;++p)
        if (!(fold_data.fold[p]>=0. && fold_data.fold[p]<=1.) ||
            !(c.winner_weight[p]>0. && c.winner_weight[p]<=1e100)) goto usage;
    if (joint_rewards_count != joint_probabilities_count || (pool_count && joint_rewards_count)) goto usage;
    if (qualification_seats && (payouts_given || bounties || c.bounty_mode ||
                                !(c.cash_fraction >= 0. && c.cash_fraction <= 0.) ||
                                pool_count || joint_rewards_count)) goto usage;
    if (pool_count) {
        int status=use_stack_policy ? pe_future_evaluate_mystery_pool_covariance_policy(
            &c,stack_policy,NULL,pool_tickets,(size_t)pool_count,samples,seed,limit,&covariance) :
            pe_future_evaluate_mystery_pool_covariance(
            &c,pool_tickets,(size_t)pool_count,samples,seed,limit,&covariance);
        if (status) { fprintf(stderr,"Invalid configuration or node budget exhausted.\n"); return 2; }
        moments=covariance.moments;
        r=moments.result;
    } else if (joint_rewards_count) {
        pe_future_joint_mystery_distribution_t *rows;
        size_t count=0;
        double mean,variance;
        int status;
        if (c.players<2 || c.players>PE_FUTURE_MAX_PLAYERS || c.bounty_mode) goto usage;
        for (int i=0;i<joint_rewards_count;++i)
            joint_outcomes[i]=(pe_bounty_outcome_t){joint_rewards[i],joint_probabilities[i]};
        if (pe_bounty_mystery_moments(joint_outcomes,joint_rewards_count,&mean,&variance)) goto usage;
        rows=calloc(PE_FUTURE_MAX_JOINT_DISTRIBUTIONS,sizeof(*rows));
        if (!rows) return 2;
        /* This CLI example uses the same declared total-reward distribution
           for every event. The C API accepts event-specific distributions. */
        for (int h=0;h<c.hands;++h) for (uint32_t active=1;active<(1u<<c.players);++active)
            for (int winner=0;winner<c.players;++winner) if (active & (1u<<winner)) {
                uint32_t others=active & ~(1u<<winner);
                for (uint32_t victims=others;victims;victims=(victims-1u)&others) {
                    if (count>=PE_FUTURE_MAX_JOINT_DISTRIBUTIONS) { free(rows); return 2; }
                    rows[count++]=(pe_future_joint_mystery_distribution_t){h,winner,active,victims,
                        joint_outcomes,(size_t)joint_rewards_count};
                }
            }
        status=use_stack_policy ? pe_future_evaluate_joint_mystery_moments_policy(&c,stack_policy,NULL,
                      rows,count,samples,seed,limit,&moments) :
                  pe_future_evaluate_joint_mystery_moments(&c,rows,count,samples,seed,limit,&moments);
        free(rows);
        if (status) { fprintf(stderr,"Invalid configuration or node budget exhausted.\n"); return 2; }
        r=moments.result;
    } else if (use_fold_policy ? pe_future_evaluate_decisions(&c,fold_policy,&fold_data,samples,seed,limit,&r) :
               qualification_seats ? (use_stack_policy ?
                   pe_future_evaluate_qualification_policy(&c,qualification_seats,stack_policy,NULL,samples,seed,limit,&r) :
                   pe_future_evaluate_qualification(&c,qualification_seats,samples,seed,limit,&r)) :
               use_stack_policy ? pe_future_evaluate_policy(&c,stack_policy,NULL,samples,seed,limit,&r) :
                                  pe_future_evaluate(&c,samples,seed,limit,&r)) {
        fprintf(stderr,"Invalid configuration or node budget exhausted.\n");
        return 2;
    }
    printf("{\"schema\":\"pe-future-game/v1\",\"policy\":\"%s\","
           "\"hands\":%d,\"samples\":%llu,\"seed\":%llu,\"nodes\":%llu,",
           use_fold_policy?"fold-or-match/relative-winner-weight":
           use_stack_policy?"matched-big-blind/stack-weight":"matched-big-blind/relative-winner-weight", c.hands,(unsigned long long)r.samples,(unsigned long long)r.seed,
           (unsigned long long)r.nodes);
    if (joint_rewards_count) printf("\"reward_model\":\"joint-event-total\",");
    if (pool_count) printf("\"reward_model\":\"finite-pool\",");
    if (qualification_seats) printf("\"utility\":\"qualification-probability\",\"qualification_seats\":%d,",qualification_seats);
    printf("\"players\":[");
    for (int p=0;p<c.players;++p) {
        printf("%s{\"prize_ev\":%.17g,\"bounty_ev\":%.17g,\"total_ev\":%.17g,\"standard_error\":%.17g",
               p?",":"",r.prize_ev[p],r.bounty_ev[p],r.total_ev[p],r.standard_error[p]);
        if (joint_rewards_count || pool_count)
            printf(",\"path_variance\":%.17g,\"reward_variance\":%.17g,\"total_variance\":%.17g,"
                   "\"total_standard_error\":%.17g",moments.path_variance[p],moments.reward_variance[p],
                   moments.total_variance[p],moments.total_standard_error[p]);
        printf("}");
    }
    printf("]");
    if (pool_count) {
        const char *names[]={"path_covariance","reward_covariance","total_covariance"};
        for (int k=0;k<3;++k) {
            printf(",\"%s\":[",names[k]);
            for (int p=0;p<c.players;++p) {
                printf("%s[",p?",":"");
                for (int q=0;q<c.players;++q) {
                    double x=k==0 ? covariance.path_covariance[p][q] :
                             k==1 ? covariance.reward_covariance[p][q] : covariance.total_covariance[p][q];
                    printf("%s%.17g",q?",":"",x);
                }
                printf("]");
            }
            printf("]");
        }
    }
    puts("}");
    return 0;
usage:
    fprintf(stderr,"pe-fgs-future [--stacks CSV] [--payouts CSV] [--policy relative|stack|fold] [--weights CSV] "
            "[--hands N] [--button N] [--qualification-seats N]\n"
            "  [--fold-probabilities CSV (absolute seats, fold policy only)]\n"
            "  [--small-blinds CSV] [--big-blinds CSV] [--antes CSV]\n"
            "  [--mode none|fixed|progressive] [--bounties CSV] [--cash-fraction F]\n"
            "  [--joint-rewards CSV --joint-probabilities CSV]\n"
            "  [--pool-tickets CSV]\n"
            "  [--samples N] [--seed N] [--max-nodes N]\n");
    return 2;
}
