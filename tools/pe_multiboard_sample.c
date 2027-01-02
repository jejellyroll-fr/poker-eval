/* Offline empirical multi-board game from a versioned smoke fixture. */
#include <poker_eval/solver/pe_multiboard_cards.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include "jsmn.h"
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char *text; jsmntok_t *tokens; int count; } document_t;

/* Validate JSON grammar before jsmn tokenization. Bound nesting because
   jsmn searches backwards for each closing container. */
static int hex_digit(unsigned char c)
{
    if (c>='0' && c<='9') return c-'0';
    if (c>='a' && c<='f') return c-'a'+10;
    if (c>='A' && c<='F') return c-'A'+10;
    return -1;
}

static int json_char(const char **p, unsigned *out)
{
    const unsigned char *s=(const unsigned char *)*p;
    unsigned c=*s++;
    if (!c || c<0x20 || c=='"') return 0;
    if (c=='\\') {
        c=*s++;
        if (c=='u') {
            c=0;
            for (int i=0;i<4;++i) {
                int digit=hex_digit(*s);
                if (digit<0) return 0;
                c=c*16u+(unsigned)digit; ++s;
            }
        } else {
            switch (c) {
            case '"': case '\\': case '/': break;
            case 'b': c='\b'; break;
            case 'f': c='\f'; break;
            case 'n': c='\n'; break;
            case 'r': c='\r'; break;
            case 't': c='\t'; break;
            default: return 0;
            }
        }
    }
    *p=(const char *)s; *out=c;
    return 1;
}

static void json_space(const char **p)
{
    while (**p==' ' || **p=='\t' || **p=='\r' || **p=='\n') ++*p;
}

static int json_string(const char **p)
{
    unsigned c;
    if (**p!='"') return 0;
    ++*p;
    while (**p && **p!='"') if (!json_char(p,&c)) return 0;
    if (**p!='"') return 0;
    ++*p; return 1;
}

static int json_value(const char **p, unsigned depth)
{
    char open,close;
    json_space(p);
    if (**p=='"') return json_string(p);
    if (**p=='{' || **p=='[') {
        if (depth>=16) return 0;
        open=*(*p)++; close=open=='{' ? '}' : ']';
        json_space(p);
        if (**p==close) { ++*p; return 1; }
        for (;;) {
            if (open=='{') {
                if (!json_string(p)) return 0;
                json_space(p);
                if (**p!=':') return 0;
                ++*p;
            }
            if (!json_value(p,depth+1)) return 0;
            json_space(p);
            if (**p==close) { ++*p; return 1; }
            if (**p!=',') return 0;
            ++*p; json_space(p);
        }
    }
    /* Fixture numbers are unsigned integers. Reject other JSON primitives. */
    if (**p<'0' || **p>'9') return 0;
    if (**p=='0') { ++*p; return 1; }
    while (**p>='0' && **p<='9') ++*p;
    return 1;
}

static int decoded_ascii(const document_t *d,int i,char *out,size_t capacity)
{
    if (i<0 || i>=d->count || d->tokens[i].type!=JSMN_STRING || !capacity) return 0;
    const char *p=d->text+d->tokens[i].start, *end=d->text+d->tokens[i].end;
    size_t n=0;
    while (p<end) {
        unsigned c;
        if (!json_char(&p,&c) || p>end || !c || c>127 || n+1>=capacity) return 0;
        out[n++]=(char)c;
    }
    out[n]=0;
    return 1;
}

static int after(const document_t *d,int i)
{
    int j=i+1;
    while (j<d->count && d->tokens[j].start<d->tokens[i].end) ++j;
    return j;
}

static int equals(const document_t *d,int i,const char *s)
{
    char decoded[64];
    return decoded_ascii(d,i,decoded,sizeof(decoded)) && !strcmp(decoded,s);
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

/* Rows follow settled pots from the lowest contribution level upward.
   The caller validates the row count against the reachable terminal pots. */
static int parse_board_weights(const char *text, int boards, int players,
                               pe_mb_board_weights_t *rows, size_t *count)
{
    char buffer[512], *p, *start;
    size_t r=0;
    size_t length=0;
    if (!text) return 0;
    while (length<sizeof(buffer) && text[length]) ++length;
    if (length==sizeof(buffer)) return 0;
    memcpy(buffer,text,length+1);
    p=buffer;
    while (*p) {
        int b=0;
        if (r>=(size_t)(players-1)) return 0;
        for (;;) {
            char separator;
            start=p;
            while (*p && *p!=',' && *p!=';') ++p;
            separator=*p; *p=0;
            if (b>=boards || !number_text(start,&rows[r].board[b])) return 0;
            ++b;
            if (separator==',') { ++p; continue; }
            if (b!=boards) return 0;
            ++r;
            if (!separator) break;
            ++p;
            if (!*p) return 0;
            break;
        }
    }
    if (!r || !pe_mb_board_weights_valid(rows,r,(size_t)players-1u,boards)) return 0;
    *count=r;
    return 1;
}

static int number(const document_t *d,int i,uint64_t *out)
{
    if (i<0 || d->tokens[i].type!=JSMN_PRIMITIVE) return 0;
    int n=d->tokens[i].end-d->tokens[i].start;
    char text[32];
    if (n<1 || n>=(int)sizeof(text)) return 0;
    for (int j=0;j<n;++j) text[j]=d->text[d->tokens[i].start+j];
    text[n]=0;
    return number_text(text,out);
}

static int card(const document_t *d,int i,uint8_t *out)
{
    const char *ranks="23456789TJQKA", *suits="hdcs";
    char s[3];
    if (!decoded_ascii(d,i,s,sizeof(s)) || !s[0] || !s[1] || s[2]!=0) return 0;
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
    /* Declared before the first goto: -Wjump-misses-init is an error in CI. */
    FILE *f=fopen(path,"rb");
    int ok=0;
    long n;
    const char *cursor;
    jsmn_parser parser;
    if (!f) return 0;
    if (fseek(f,0,SEEK_END)) goto done;
    n=ftell(f);
    if (n<1 || n>65536 || fseek(f,0,SEEK_SET)) goto done;
    d->text=malloc((size_t)n+1);
    d->tokens=calloc((size_t)n+1,sizeof(*d->tokens));
    if (!d->text || !d->tokens || fread(d->text,1,(size_t)n,f)!=(size_t)n) goto done;
    d->text[n]=0;
    /* Embedded NUL must not truncate validation of the file. */
    if (memchr(d->text,0,(size_t)n)) goto done;
    cursor=d->text;
    if (!json_value(&cursor,0)) goto done;
    json_space(&cursor);
    if (*cursor) goto done;
    jsmn_init(&parser);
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
    /* Declared before the first goto: -Wjump-misses-init is an error in CI. */
    const char *path=NULL;
    const char *board_spec=NULL;
    pe_mb_board_weights_t board_weights[PE_MB_MULTI_MAX_PLAYERS-1]={0};
    size_t pot_rows=0;
    uint64_t samples=64,seed=123,capacity=256,budget=10000000;
    uint64_t streets=1, fold_or_allin=0;
    document_t doc={0}; pe_mb_cards_t c={0}; pe_mb_multi_rules_t rules={0};
    pe_mb_scheduled_deal_t *deals=NULL;
    pe_mb_multi_context_t *ctx=NULL;
    pe_external_br_result_t results[PE_MB_MULTI_MAX_PLAYERS];
    size_t count=0; int status=1;
    uint8_t deck[52],schedule[2*PE_MB_SETTLE_BOARDS];
    const pe_external_game_t *game=NULL;
    pe_external_br_config_t config;
    int holes;
    for (int i=1;i<argc;i+=2) {
        if (i+1>=argc) goto usage;
        if (!strcmp(argv[i],"--fixture")) path=argv[i+1];
        else if (!strcmp(argv[i],"--samples")) { if (!number_text(argv[i+1],&samples)) goto usage; }
        else if (!strcmp(argv[i],"--seed")) { if (!number_text(argv[i+1],&seed)) goto usage; }
        else if (!strcmp(argv[i],"--capacity")) { if (!number_text(argv[i+1],&capacity)) goto usage; }
        else if (!strcmp(argv[i],"--max-br-nodes")) { if (!number_text(argv[i+1],&budget)) goto usage; }
        else if (!strcmp(argv[i],"--streets")) { if (!number_text(argv[i+1],&streets)) goto usage; }
        else if (!strcmp(argv[i],"--fold-or-allin")) { if (!number_text(argv[i+1],&fold_or_allin)) goto usage; }
        else if (!strcmp(argv[i],"--board-weights")) board_spec=argv[i+1];
        else goto usage;
    }
    if (!path || !samples || samples>PE_MB_MULTI_MAX_WEIGHT || !capacity ||
        capacity>PE_MB_MULTI_EXT_MAX_DEALS || !budget || (streets!=1 && streets!=3) || fold_or_allin>1) goto usage;
    if (!load(path,&doc) || !fixture(&doc,&c,&rules)) {
        fprintf(stderr,"Invalid single-deal multiway smoke fixture\n"); goto done;
    }
    if (board_spec && !parse_board_weights(board_spec,c.boards,c.players,board_weights,&pot_rows))
        goto usage;
    for (int i=0;i<52;++i) deck[i]=(uint8_t)i;
    for (int round=0;round<2;++round) for (int b=0;b<c.boards;++b)
        schedule[round*c.boards+b]=(uint8_t)b;
    deals=calloc((size_t)capacity,sizeof(*deals));
    if (!deals) goto done;
    if (board_spec) {
        pe_mb_joint_game_options_t options={0};
        options.sampled=1; options.streets=streets==3; options.budget=samples;
        options.seed=seed; options.capacity=(size_t)capacity;
        options.restrictions=fold_or_allin ? PE_MB_RESTRICT_FOLD_OR_ALLIN : 0u;
        options.board_weights=board_weights; options.pot_rows=pot_rows;
        if (streets==3)
            ctx=pe_mb_multi_create_joint_street_boards(&rules,&c,deck,52,schedule,
                (size_t)(2*c.boards),&options,deals,NULL,&count,NULL,NULL,NULL);
        else
            ctx=pe_mb_multi_create_joint_weighted(&rules,&c,deck,52,schedule,
                (size_t)(2*c.boards),&options,deals,NULL,&count,NULL,NULL,NULL,NULL);
    } else if (fold_or_allin) {
        pe_mb_joint_game_options_t options={0};
        pe_mb_board_weights_t equal[PE_MB_MULTI_MAX_PLAYERS-1]={0};
        options.sampled=1; options.streets=streets==3; options.budget=samples;
        options.seed=seed; options.capacity=(size_t)capacity;
        options.restrictions=PE_MB_RESTRICT_FOLD_OR_ALLIN;
        if (streets==3)
            ctx=pe_mb_multi_create_joint_street_boards(&rules,&c,deck,52,schedule,
                (size_t)(2*c.boards),&options,deals,NULL,&count,NULL,NULL,NULL);
        else {
            /* Equal board shares, including the usual board-order odd-chip rule. */
            for (int p=0;p<rules.players-1;++p)
                for (int b=0;b<c.boards;++b) equal[p].board[b]=1;
            options.board_weights=equal; options.pot_rows=(size_t)(rules.players-1);
            ctx=pe_mb_multi_create_joint_weighted(&rules,&c,deck,52,schedule,
                (size_t)(2*c.boards),&options,deals,NULL,&count,NULL,NULL,NULL,NULL);
        }
    } else if (streets==3) {
        if (c.boards!=2) { fprintf(stderr,"Three streets require two boards\n"); goto done; }
        ctx=pe_mb_multi_create_sampled_streets(&rules,&c,deck,52,schedule,(size_t)(2*c.boards),
            samples,seed,(size_t)capacity,deals,NULL,&count,NULL,NULL);
    } else
        ctx=pe_mb_multi_create_sampled_extended(&rules,&c,deck,52,schedule,(size_t)(2*c.boards),
            samples,seed,(size_t)capacity,deals,NULL,&count,NULL,NULL);
    if (!ctx) { fprintf(stderr,"Cannot construct sampled game within limits\n"); goto done; }
    game=pe_mb_multi_game(ctx);
    config=pe_external_br_config_default();
    config.max_br_nodes=budget; config.max_br_time_ms=0;
    for (int p=0;p<c.players;++p)
        if (pe_external_best_response_exact(game,(uint8_t)p,&config,&results[p])!=PE_BR_OK) {
            fprintf(stderr,"Exact empirical best response exceeded budget or failed\n"); goto done;
        }
    printf("{\"schema\":\"pe-multiboard-sampled-report/v1\",\"scope\":\"%s\","
           "\"seed\":%" PRIu64 ",\"samples\":%" PRIu64 ",\"distinct_deals\":%zu,\"footprint_bytes\":%zu,",
           streets==3?"empirical three-street check/jam game":"empirical flop check/jam game",
           seed,samples,count,game->footprint_bytes(game->user));
    if (fold_or_allin) printf("\"fold_or_allin\":true,");
    if (board_spec) {
        printf("\"pot_board_weights\":[");
        for (size_t r=0;r<pot_rows;++r) {
            printf("%s[",r ? "," : "");
            for (int b=0;b<c.boards;++b) {
                if (b) putchar(',');
                // nosemgrep: constant format with an integer argument
                printf("%" PRIu64,board_weights[r].board[b]);
            }
            printf("]");
        }
        printf("],");
    }
    printf("\"max_br_nodes\":%" PRIu64 ",\"streets\":%" PRIu64 ",\"variant\":\"%s\",\"policy\":\"uniform legal actions\","
           "\"chance_model\":\"seeded shared-deck samples\",\"limit\":\"%s\","
           "\"button\":%d,\"ante\":%" PRId64 ",\"stacks\":[",
           budget,streets,c.variant==PE_MB_CARDS_NLHE?"nlhe":"plo4",
           rules.limit==PE_MB_MULTI_PL?"pl":"nl",rules.button,rules.ante);
    for (int p=0;p<c.players;++p) {
        if (p) putchar(',');
        printf("%lld",(long long)rules.stacks[p]);
    }
    printf("],\"private\":[");
    holes=c.variant==PE_MB_CARDS_NLHE?2:4;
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
                   "[--capacity 1..256] [--max-br-nodes N] [--streets 1|3] [--fold-or-allin 0|1] "
                   "[--board-weights '3,1;1,3;...']\n");
    return 2;
}
