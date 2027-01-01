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

int main(int argc,char **argv)
{
    pe_future_config_t c={0};
    pe_future_result_t r;
    uint64_t samples=0,seed=1,limit=1000000,value;
    int stacks=2,weights=2,bounties=0,small=-1,big=-1,antes=-1;
    int use_stack_policy=0,weights_given=0;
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
        else if (!strcmp(key,"--payouts")) c.payouts=numbers(arg,c.prize,PE_FUTURE_MAX_PLAYERS);
        else if (!strcmp(key,"--weights")) { weights=numbers(arg,c.winner_weight,PE_FUTURE_MAX_PLAYERS); weights_given=1; }
        else if (!strcmp(key,"--policy")) {
            if (!strcmp(arg,"relative")) use_stack_policy=0;
            else if (!strcmp(arg,"stack")) use_stack_policy=1;
            else goto usage;
        }
        else if (!strcmp(key,"--bounties")) bounties=numbers(arg,c.bounty,PE_FUTURE_MAX_PLAYERS);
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
        (bounties && bounties!=stacks) ||
        (small!=-1 && small!=c.hands) || (big!=-1 && big!=c.hands) ||
        (antes!=-1 && antes!=c.hands)) goto usage;
    if (use_stack_policy ? pe_future_evaluate_policy(&c,stack_policy,NULL,samples,seed,limit,&r) :
                           pe_future_evaluate(&c,samples,seed,limit,&r)) {
        fprintf(stderr,"Invalid configuration or node budget exhausted.\n");
        return 2;
    }
    printf("{\"schema\":\"pe-future-game/v1\",\"policy\":\"matched-big-blind/%s\","
           "\"hands\":%d,\"samples\":%llu,\"seed\":%llu,\"nodes\":%llu,\"players\":[",
           use_stack_policy?"stack-weight":"relative-winner-weight", c.hands,(unsigned long long)r.samples,(unsigned long long)r.seed,
           (unsigned long long)r.nodes);
    for (int p=0;p<c.players;++p)
        printf("%s{\"prize_ev\":%.17g,\"bounty_ev\":%.17g,\"total_ev\":%.17g,\"standard_error\":%.17g}",
               p?",":"",r.prize_ev[p],r.bounty_ev[p],r.total_ev[p],r.standard_error[p]);
    puts("]}");
    return 0;
usage:
    fprintf(stderr,"pe-fgs-future [--stacks CSV] [--payouts CSV] [--policy relative|stack] [--weights CSV] "
            "[--hands N] [--button N]\n"
            "  [--small-blinds CSV] [--big-blinds CSV] [--antes CSV]\n"
            "  [--mode none|fixed|progressive] [--bounties CSV] [--cash-fraction F]\n"
            "  [--samples N] [--seed N] [--max-nodes N]\n");
    return 2;
}
