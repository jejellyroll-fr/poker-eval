#include <poker_eval/solver/pe_multiboard_joint.h>
#include <string.h>

typedef struct {
    uint8_t board[PE_MB_JOINT_BOARDS * PE_MB_JOINT_BOARD_SIZE];
    uint8_t slot[PE_MB_JOINT_BOARDS * PE_MB_JOINT_BOARD_SIZE];
    unsigned slots, remaining_count;
    uint8_t remaining[PE_MB_JOINT_CARDS];
    pe_mb_joint_boards_t boards;
    pe_mb_joint_visit_fn visit;
    void *user;
} draw_ctx_t;

static int add_card(uint64_t *mask, unsigned card)
{
    if (card >= PE_MB_JOINT_CARDS || (*mask & (UINT64_C(1) << card))) return -1;
    *mask |= UINT64_C(1) << card;
    return 0;
}
static int draw(draw_ctx_t *ctx, unsigned depth, uint64_t used)
{
    if (depth == ctx->slots) return ctx->visit(&ctx->boards, ctx->user) ? PE_MB_JOINT_CANCELLED : 0;
    unsigned b = ctx->board[depth], s = ctx->slot[depth];
    for (unsigned i = 0; i < ctx->remaining_count; ++i) {
        uint8_t card = ctx->remaining[i];
        uint64_t bit = UINT64_C(1) << card;
        if (used & bit) continue;
        ctx->boards.cards[b][s] = card;
        int status = draw(ctx, depth + 1, used | bit);
        if (status) return status;
    }
    return 0;
}

static uint64_t random_word(uint64_t *state)
{
    uint64_t z=(*state+=UINT64_C(0x9e3779b97f4a7c15));
    z=(z^(z>>30))*UINT64_C(0xbf58476d1ce4e5b9);
    z=(z^(z>>27))*UINT64_C(0x94d049bb133111eb);
    return z^(z>>31);
}

static unsigned random_below(uint64_t *state, unsigned n)
{
    uint64_t bound=n, threshold=(UINT64_C(0)-bound)%bound, word;
    do { word=random_word(state); } while (word<threshold);
    return (unsigned)(word%bound);
}

static int sample(draw_ctx_t *ctx, uint64_t count, uint64_t seed)
{
    for (uint64_t i=0;i<count;++i) {
        uint8_t remaining[PE_MB_JOINT_CARDS];
        for (unsigned j=0;j<ctx->remaining_count;++j) remaining[j]=ctx->remaining[j];
        for (unsigned d=0;d<ctx->slots;++d) {
            unsigned pick=d+random_below(&seed,ctx->remaining_count-d);
            uint8_t card=remaining[pick];
            remaining[pick]=remaining[d];
            remaining[d]=card;
            ctx->boards.cards[ctx->board[d]][ctx->slot[d]]=card;
        }
        if (ctx->visit(&ctx->boards,ctx->user)) return PE_MB_JOINT_CANCELLED;
    }
    return PE_MB_JOINT_OK;
}

static int enumerate(const pe_mb_joint_config_t *c, const uint8_t *schedule,
                     size_t schedule_count, int scheduled, uint64_t max_deals,
                     pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count,
                     uint64_t samples, uint64_t seed)
{
    uint64_t deck = 0, used = 0, count = 1;
    draw_ctx_t ctx = {0};
    if (!c || !out_count || !c->deck_count || c->deck_count > PE_MB_JOINT_CARDS ||
        c->private_count > PE_MB_JOINT_CARDS || c->dead_count > PE_MB_JOINT_CARDS ||
        c->board_count < 2 || c->board_count > PE_MB_JOINT_BOARDS ||
        !max_deals || max_deals > PE_MB_JOINT_MAX_DEALS) return PE_MB_JOINT_INVALID;
    for (unsigned i = 0; i < c->deck_count; ++i)
        if (add_card(&deck, c->deck[i])) return PE_MB_JOINT_INVALID;
    for (unsigned i = 0; i < c->private_count; ++i)
        if (add_card(&used, c->private_cards[i])) return PE_MB_JOINT_INVALID;
    for (unsigned i = 0; i < c->dead_count; ++i)
        if (add_card(&used, c->dead[i])) return PE_MB_JOINT_INVALID;
    ctx.boards.board_count = c->board_count;
    for (unsigned b = 0; b < c->board_count; ++b) {
        unsigned prefix = c->prefix_count[b], draws = c->draw_count[b];
        if (prefix > PE_MB_JOINT_BOARD_SIZE || draws > PE_MB_JOINT_BOARD_SIZE - prefix)
            return PE_MB_JOINT_INVALID;
        ctx.boards.count[b] = (uint8_t)(prefix + draws);
        for (unsigned s = 0; s < prefix; ++s) {
            uint8_t card = c->prefix[b][s];
            if (add_card(&used, card)) return PE_MB_JOINT_INVALID;
            ctx.boards.cards[b][s] = card;
        }
        for (unsigned s = 0; s < draws; ++s) {
            ctx.board[ctx.slots] = (uint8_t)b;
            ctx.slot[ctx.slots++] = (uint8_t)(prefix + s);
        }
    }
    if (scheduled) {
        uint8_t next[PE_MB_JOINT_BOARDS];
        if (schedule_count != ctx.slots || (schedule_count && !schedule))
            return PE_MB_JOINT_INVALID;
        for (size_t i = 0; i < sizeof(next); ++i) next[i] = c->prefix_count[i];
        for (size_t i = 0; i < schedule_count; ++i) {
            unsigned board = schedule[i];
            if (board >= c->board_count || next[board] >= ctx.boards.count[board])
                return PE_MB_JOINT_INVALID;
            ctx.board[i] = (uint8_t)board;
            ctx.slot[i] = next[board]++;
        }
    }
    if (used & ~deck) return PE_MB_JOINT_INVALID;
    for (unsigned i = 0; i < c->deck_count; ++i)
        if (!(used & (UINT64_C(1) << c->deck[i]))) ctx.remaining[ctx.remaining_count++] = c->deck[i];
    if (ctx.slots > ctx.remaining_count) return PE_MB_JOINT_INVALID;
    ctx.visit = visit; ctx.user = user;
    if (samples) {
        if (visit) {
            int status=sample(&ctx,samples,seed);
            if (status) return status;
        }
        *out_count=samples;
        return PE_MB_JOINT_OK;
    }
    for (unsigned i = 0; i < ctx.slots; ++i) {
        unsigned choices = ctx.remaining_count - i;
        if (count > max_deals / choices) return PE_MB_JOINT_BUDGET;
        count *= choices;
    }
    if (visit) {
        int status = draw(&ctx, 0, 0);
        if (status) return status;
    }
    *out_count = count;
    return PE_MB_JOINT_OK;
}

int pe_mb_joint_enumerate(const pe_mb_joint_config_t *config, uint64_t max_deals,
                          pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count)
{
    return enumerate(config, NULL, 0, 0, max_deals, visit, user, out_count, 0, 0);
}

int pe_mb_joint_enumerate_scheduled(const pe_mb_joint_config_t *config,
    const uint8_t *schedule, size_t schedule_count, uint64_t max_deals,
    pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count)
{
    return enumerate(config, schedule, schedule_count, 1, max_deals, visit, user, out_count, 0, 0);
}

int pe_mb_joint_sample_scheduled(const pe_mb_joint_config_t *config,
    const uint8_t *schedule, size_t schedule_count, uint64_t sample_count, uint64_t seed,
    pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count)
{
    if (!sample_count || sample_count>PE_MB_JOINT_MAX_DEALS) return PE_MB_JOINT_INVALID;
    return enumerate(config,schedule,schedule_count,1,1,visit,user,out_count,sample_count,seed);
}
