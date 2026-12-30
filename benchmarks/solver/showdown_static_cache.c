/* Benchmark-only static subset/rank layout for issue #354.
 * The layout is immutable. Each update rebuilds prefix sums of the new reach.
 * This file deliberately has no dependency on the production sweep helpers.
 */
#include <stdint.h>
#include <stdlib.h>
#include <stddef.h>
#include <math.h>

typedef struct { uint64_t subset; int64_t rank; size_t opponent; } record;
typedef struct { size_t begin, lower, upper, end; int sign; } query;
typedef struct {
    size_t heroes, opponents, subsets, records, bytes;
    record *rows;
    query *queries;
    long double *prefix;
} cache;

static unsigned bits(uint64_t x)
{
    unsigned n=0;
    while (x) { x &= x-1; ++n; }
    return n;
}
static int compare(const void *a,const void *b)
{
    const record *x=a,*y=b;
    if (x->subset!=y->subset) return x->subset<y->subset?-1:1;
    if (x->rank!=y->rank) return x->rank<y->rank?-1:1;
    return x->opponent<y->opponent?-1:x->opponent>y->opponent;
}
/* First row after the requested key when upper is set. rank_mode selects
 * either a subset boundary or a (subset, rank) boundary. */
static size_t boundary(const cache *c,uint64_t subset,int64_t rank,int rank_mode,int upper)
{
    size_t lo=0,hi=c->records;
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2;
        const record *r=&c->rows[mid];
        int less=r->subset<subset;
        if (r->subset==subset) {
            if (rank_mode) less=r->rank<rank || (upper && r->rank==rank);
            else less=upper;
        }
        if (less) lo=mid+1; else hi=mid;
    }
    return lo;
}
void static_cache_destroy(void *ptr)
{
    cache *c=ptr;
    if (c) { free(c->rows); free(c->queries); free(c->prefix); free(c); }
}
void *static_cache_create(const uint64_t *hero,const int64_t *hr,size_t hn,
                          const uint64_t *opp,const int64_t *orr,size_t on,
                          uint64_t dead,unsigned width)
{
    cache *c=NULL;
    size_t subsets, rows, queries, k=0;
    if (!hero || !hr || !opp || !orr || !hn || !on || width<4 || width>6 ||
        (dead>>52)) return NULL;
    subsets=(size_t)1<<width;
    if (on>SIZE_MAX/subsets || hn>SIZE_MAX/subsets) return NULL;
    rows=on*subsets; queries=hn*subsets;
    if (rows>SIZE_MAX/sizeof(record) || queries>SIZE_MAX/sizeof(query) ||
        rows>=SIZE_MAX/sizeof(long double)) return NULL;
    c=calloc(1,sizeof(*c));
    if (!c) return NULL;
    c->heroes=hn; c->opponents=on; c->subsets=subsets;
    c->rows=malloc(rows*sizeof(*c->rows));
    c->queries=calloc(queries,sizeof(*c->queries));
    c->prefix=malloc((rows+1)*sizeof(*c->prefix));
    if (!c->rows || !c->queries || !c->prefix) goto fail;
    for (size_t i=0;i<on;++i) {
        if ((opp[i]>>52) || bits(opp[i])!=width) goto fail;
        if (opp[i]&dead) continue;
        uint64_t sub=opp[i];
        for (;;) {
            c->rows[k++]=(record){sub,orr[i],i};
            if (!sub) break;
            sub=(sub-1)&opp[i];
        }
    }
    c->records=k;
    qsort(c->rows,k,sizeof(*c->rows),compare);
    for (size_t i=0;i<hn;++i) {
        if ((hero[i]>>52) || bits(hero[i])!=width) goto fail;
        if (hero[i]&dead) continue;
        uint64_t sub=hero[i]; size_t j=0;
        for (;;) {
            query *q=&c->queries[i*subsets+j++];
            q->sign=(bits(sub)&1)?-1:1;
            q->begin=boundary(c,sub,0,0,0);
            q->end=boundary(c,sub,0,0,1);
            q->lower=boundary(c,sub,hr[i],1,0);
            q->upper=boundary(c,sub,hr[i],1,1);
            if (!sub) break;
            sub=(sub-1)&hero[i];
        }
    }
    c->bytes=sizeof(*c)+rows*sizeof(record)+queries*sizeof(query)+(rows+1)*sizeof(long double);
    return c;
fail:
    static_cache_destroy(c);
    return NULL;
}
size_t static_cache_bytes(const void *ptr) { return ptr?((const cache *)ptr)->bytes:0; }
int static_cache_update(void *ptr,const double *reach,double pot,double *share,double *mass)
{
    cache *c=ptr;
    if (!c || !reach || !share || !mass || !isfinite(pot) || pot<=0) return -1;
    for (size_t i=0;i<c->opponents;++i)
        if (!isfinite(reach[i]) || reach[i]<0) return -1;
    c->prefix[0]=0;
    for (size_t i=0;i<c->records;++i)
        c->prefix[i+1]=c->prefix[i]+(long double)reach[c->rows[i].opponent];
    for (size_t i=0;i<c->heroes;++i) {
        long double s=0,m=0;
        for (size_t j=0;j<c->subsets;++j) {
            const query *q=&c->queries[i*c->subsets+j];
            if (!q->sign) continue;
            long double below=c->prefix[q->lower]-c->prefix[q->begin];
            long double tie=c->prefix[q->upper]-c->prefix[q->lower];
            s+=q->sign*(below+0.5L*tie);
            m+=q->sign*(c->prefix[q->end]-c->prefix[q->begin]);
        }
        share[i]=(double)(s*pot); mass[i]=(double)m;
    }
    return 0;
}
