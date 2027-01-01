/* Offline empirical multi-board flop game from a versioned smoke fixture. */
#include <poker_eval/solver/pe_multiboard_cards.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include "jsmn.h"
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char *text; jsmntok_t *tokens; int count; } document_t;

static int after(const document_t *d,int i)
{
    int j=i+1;
    while (j<d->count && d->tokens[j].start<d->tokens[i].end) ++j;
    return j;
}

static int equals(const document_t *d,int i,const char *s)
{
    if (i<0 || i>=d->count || d->tokens[i].type!=JSMN_STRING) return 0;
    int n=d->tokens[i].end-d->tokens[i].start;
    return n==(int)strlen(s) && !memcmp(d->text+d->tokens[i].start,s,(size_t)n);
}

/* Require exactly the declared keys, rejecting duplicates and extra fields. */
static int fields(const document_t *d,int obj,const char **names,int n,int *out)
{
    if (obj<0 || d->tokens[obj].type!=JSMN_OBJECT) return 0;
    for (int k=0;k<n;++k) out[k]=-1;
    for (int i=obj+1;i<after(d,obj);) {
        int k=0;
        while (k<n && !equals(d,i,names[k])) ++k;
        if (k==n || out[k]!=-1 || i+1>=after(d,obj)) return 0;
        out[k]=i+1; i=after(d,i+1);
    }
    for (int k=0;k<n;++k) if (out[k]<0) return 0;
    return 1;
}

static int number_text(const char *s,uint64_t *out)
{
    if (!s || !*s) return 0;
    for (const char *p=s;*p;++p) if (*p<'0' || *p>'9') return 0;
    errno=0;
    char *end=NULL;
    unsigned long long v=strtoull(s,&end,10);
    if (errno || *end) return 0;
    *out=(uint64_t)v;
    return 1;
}

static int number(const document_t *d,int i,uint64_t *out)
{
    if (i<0 || d->tokens[i].type!=JSMN_PRIMITIVE) return 0;
    int n=d->tokens[i].end-d->tokens[i].start;
    char text[32];
    if (n<1 || n>=(int)sizeof(text)) return 0;
    memcpy(text,d->text+d->tokens[i].start,(size_t)n); text[n]=0;
    return number_text(text,out);
}

static int card(const document_t *d,int i,uint8_t *out)
{
    const char *ranks="23456789TJQKA", *suits="hdcs";
    if (i<0 || d->tokens[i].type!=JSMN_STRING ||
        d->tokens[i].end-d->tokens[i].start!=2) return 0;
    const char *s=d->text+d->tokens[i].start;
    const char *r=strchr(ranks,s[0]), *u=strchr(suits,s[1]);
    if (!r || !u || !s[0] || !s[1]) return 0;
    *out=(uint8_t)((u-suits)*13+(r-ranks));
    return 1;
}

static int cards(const document_t *d,int i,uint8_t *out,int n)
{
    if (i<0 || d->tokens[i].type!=JSMN_ARRAY || d->tokens[i].size!=n) return 0;
    for (int k=0;k<n;++k) if (!card(d,i+1+k,&out[k])) return 0;
    return 1;
}

static int load(const char *path,document_t *d)
{
    FILE *f=fopen(path,"rb");
    if (!f) return 0;
    int ok=0;
    if (fseek(f,0,SEEK_END)) goto done;
    long n=ftell(f);
    if (n<1 || n>65536 || fseek(f,0,SEEK_SET)) goto done;
    d->text=malloc((size_t)n+1);
    d->tokens=calloc((size_t)n+1,sizeof(*d->tokens));
    if (!d->text || !d->tokens || fread(d->text,1,(size_t)n,f)!=(size_t)n) goto done;
    d->text[n]=0;
    jsmn_parser parser; jsmn_init(&parser);
    d->count=jsmn_parse(&parser,d->text,(size_t)n,d->tokens,(unsigned)n+1);
    ok=d->count>0 && after(d,0)==d->count;
done:
    fclose(f);
    return ok;
}

static int fixture(const document_t *d,pe_mb_cards_t *c,pe_mb_multi_rules_t *rules)
{
    const char *keys[]={"schema","variant","button","ante","stacks","deals"};
    const char *deal_keys[]={"private","boards","weight"};
    int f[6],g[3];
    uint64_t value;
    if (!fields(d,0,keys,6,f) || !equals(d,f[0],"pe-multiboard-multiway-smoke/v1")) return 0;
    if (equals(d,f[1],"nlhe")) c->variant=PE_MB_CARDS_NLHE;
    else if (equals(d,f[1],"plo4")) c->variant=PE_MB_CARDS_PLO4;
    else return 0;
    if (!number(d,f[2],&value) || value>=6) return 0;
    rules->button=(int)value;
    if (!number(d,f[3],&value) || !value || value>UINT64_C(1000000000000)) return 0;
    rules->ante=(int64_t)value;
    if (d->tokens[f[4]].type!=JSMN_ARRAY || d->tokens[f[4]].size<3 || d->tokens[f[4]].size>6)
        return 0;
    rules->players=c->players=d->tokens[f[4]].size;
    if (rules->button>=rules->players) return 0;
    for (int p=0;p<rules->players;++p) {
        if (!number(d,f[4]+1+p,&value) || !value || value>UINT64_C(1000000000000)) return 0;
        rules->stacks[p]=(int64_t)value;
    }
    rules->limit=c->variant==PE_MB_CARDS_PLO4 ? PE_MB_MULTI_PL : PE_MB_MULTI_NL;
    int deals=f[5];
    if (d->tokens[deals].type!=JSMN_ARRAY || d->tokens[deals].size!=1 ||
        !fields(d,deals+1,deal_keys,3,g) || !number(d,g[2],&value) || value!=1) return 0;
    int holes=c->variant==PE_MB_CARDS_NLHE ? 2 : 4;
    if (d->tokens[g[0]].type!=JSMN_ARRAY || d->tokens[g[0]].size!=c->players) return 0;
    int at=g[0]+1;
    for (int p=0;p<c->players;++p) {
        if (!cards(d,at,c->private_cards[p],holes)) return 0;
        at=after(d,at);
    }
    if (d->tokens[g[1]].type!=JSMN_ARRAY || d->tokens[g[1]].size<2 ||
        d->tokens[g[1]].size>PE_MB_SETTLE_BOARDS) return 0;
    c->boards=d->tokens[g[1]].size;
    at=g[1]+1;
    for (int b=0;b<c->boards;++b) {
        if (!cards(d,at,c->board_cards[b],5)) return 0;
        at=after(d,at);
    }
    /* Validate the original full boards before resampling their suffixes. */
    pe_mb_multi_ranks_t ranks;
    return pe_mb_multi_rank_cards(c,&ranks)==0;
}

static void print_card(uint8_t card)
{
    putchar("23456789TJQKA"[card%13]); putchar("hdcs"[card/13]);
}

int main(int argc,char **argv)
{
    const char *path=NULL;
    uint64_t samples=64,seed=123,capacity=256,budget=10000000;
    for (int i=1;i<argc;i+=2) {
        if (i+1>=argc) goto usage;
        if (!strcmp(argv[i],"--fixture")) path=argv[i+1];
        else if (!strcmp(argv[i],"--samples")) { if (!number_text(argv[i+1],&samples)) goto usage; }
        else if (!strcmp(argv[i],"--seed")) { if (!number_text(argv[i+1],&seed)) goto usage; }
        else if (!strcmp(argv[i],"--capacity")) { if (!number_text(argv[i+1],&capacity)) goto usage; }
        else if (!strcmp(argv[i],"--max-br-nodes")) { if (!number_text(argv[i+1],&budget)) goto usage; }
        else goto usage;
    }
    if (!path || !samples || samples>PE_MB_MULTI_MAX_WEIGHT || !capacity ||
        capacity>PE_MB_MULTI_EXT_MAX_DEALS || !budget) goto usage;
    document_t doc={0}; pe_mb_cards_t c={0}; pe_mb_multi_rules_t rules={0};
    pe_mb_scheduled_deal_t *deals=NULL;
    pe_mb_multi_context_t *ctx=NULL;
    pe_external_br_result_t results[PE_MB_MULTI_MAX_PLAYERS];
    size_t count=0; int status=1;
    if (!load(path,&doc) || !fixture(&doc,&c,&rules)) {
        fprintf(stderr,"Invalid single-deal multiway smoke fixture\n"); goto done;
    }
    uint8_t deck[52],schedule[2*PE_MB_SETTLE_BOARDS];
    for (int i=0;i<52;++i) deck[i]=(uint8_t)i;
    for (int round=0;round<2;++round) for (int b=0;b<c.boards;++b)
        schedule[round*c.boards+b]=(uint8_t)b;
    deals=calloc((size_t)capacity,sizeof(*deals));
    if (!deals) goto done;
    ctx=pe_mb_multi_create_sampled_extended(&rules,&c,deck,52,schedule,(size_t)(2*c.boards),
        samples,seed,(size_t)capacity,deals,NULL,&count,NULL,NULL);
    if (!ctx) { fprintf(stderr,"Cannot construct sampled game within capacity\n"); goto done; }
    const pe_external_game_t *game=pe_mb_multi_game(ctx);
    pe_external_br_config_t config=pe_external_br_config_default();
    config.max_br_nodes=budget; config.max_br_time_ms=0;
    for (int p=0;p<c.players;++p)
        if (pe_external_best_response_exact(game,(uint8_t)p,&config,&results[p])!=PE_BR_OK) {
            fprintf(stderr,"Exact empirical best response exceeded budget or failed\n"); goto done;
        }
    printf("{\"schema\":\"pe-multiboard-sampled-report/v1\",\"scope\":\"empirical flop check/jam game\","
           "\"seed\":%" PRIu64 ",\"samples\":%" PRIu64 ",\"distinct_deals\":%zu,\"footprint_bytes\":%zu,",
           seed,samples,count,game->footprint_bytes(game->user));
    printf("\"max_br_nodes\":%" PRIu64 ",\"variant\":\"%s\",\"policy\":\"uniform legal actions\","
           "\"chance_model\":\"seeded shared-deck samples\",\"limit\":\"%s\","
           "\"button\":%d,\"ante\":%" PRId64 ",\"stacks\":[",
           budget,c.variant==PE_MB_CARDS_NLHE?"nlhe":"plo4",
           rules.limit==PE_MB_MULTI_PL?"pl":"nl",rules.button,rules.ante);
    for (int p=0;p<c.players;++p) {
        if (p) putchar(',');
        printf("%" PRId64,rules.stacks[p]);
    }
    printf("],\"private\":[");
    int holes=c.variant==PE_MB_CARDS_NLHE?2:4;
    for (int p=0;p<c.players;++p) {
        if (p) putchar(',');
        putchar('"');
        for (int h=0;h<holes;++h) print_card(c.private_cards[p][h]);
        putchar('"');
    }
    printf("],\"schedule\":[");
    for (int i=0;i<2*c.boards;++i) {
        if (i) putchar(',');
        printf("%u",schedule[i]);
    }
    printf("],\"players\":[");
    for (int p=0;p<c.players;++p) {
        if (p) putchar(',');
        printf("{\"seat\":%d,\"policy_ev\":%.17g,\"br_ev\":%.17g,\"br_gap\":%.17g,"
               "\"nodes\":%zu}",p,results[p].policy_value,results[p].br_value,
               results[p].br_gap,results[p].nodes_visited);
    }
    printf("],\"deals\":[");
    for (size_t d=0;d<count;++d) {
        if (d) putchar(',');
        printf("{\"weight\":%u,\"boards\":[",deals[d].weight);
        for (int b=0;b<c.boards;++b) {
            if (b) putchar(',');
            putchar('"');
            for (int k=0;k<5;++k) print_card(deals[d].cards.board_cards[b][k]);
            putchar('"');
        }
        printf("]}");
    }
    puts("]}");
    status=0;
done:
    pe_mb_multi_destroy(ctx); free(deals); free(doc.tokens); free(doc.text);
    return status;
usage:
    fprintf(stderr,"Usage: pe-multiboard-sample --fixture FILE [--samples 1..4096] [--seed N] "
                   "[--capacity 1..256] [--max-br-nodes N]\n");
    return 2;
}
