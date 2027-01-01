/*
 * pe_monker.h - Compatible .tree header reader (MKR-01)
 */

#ifndef POKER_EVAL_PE_MONKER_H
#define POKER_EVAL_PE_MONKER_H

#include <stdint.h>
#include <stddef.h>
#include <poker_eval/range.h>

struct mpf_tree_def_t;

#ifdef __cplusplus
extern "C" {
#endif

#define PE_MONKER_MAX_PLAYERS 8u

typedef enum
{
    PE_MONKER_OK = 0,
    PE_MONKER_ERR_NULL_ARGUMENT,
    PE_MONKER_ERR_OPEN,
    PE_MONKER_ERR_IO,
    PE_MONKER_ERR_TRUNCATED,
    PE_MONKER_ERR_BAD_SIGNATURE,
    PE_MONKER_ERR_INVALID_HEADER,
    PE_MONKER_ERR_INVALID_ACTION,
    PE_MONKER_ERR_INVALID_TOPOLOGY,
    PE_MONKER_ERR_DEPTH_LIMIT,
    PE_MONKER_ERR_TOO_LARGE
} pe_monker_status_t;

typedef struct
{
    int64_t signature;
    int32_t internal_format;
    uint32_t player_count;
    int32_t first_to_act;
    int32_t street;

    /* Committed is present in the wire header only at street zero. The
       reader clears it for later streets so callers never consume stale data. */
    double committed[PE_MONKER_MAX_PLAYERS];
    double dead_money;
    double stacks[PE_MONKER_MAX_PLAYERS];
} pe_monker_tree_header_t;

typedef struct
{
    uint32_t player_count;
    uint32_t combo_count;
    pe_range_t **players;
} pe_monker_range_set_t;

typedef struct
{
    enum_game_t game;
    uint8_t hole_cards;
    uint32_t combo_count;
} pe_monker_combo_layout_t;

/* Resolve the complete-deck combination count used by a Monker range block. */
pe_monker_status_t pe_monker_combo_layout_from_count(
    uint32_t combo_count, pe_monker_combo_layout_t *out);

typedef enum
{
    PE_MONKER_MKR_OK = 0,
    PE_MONKER_MKR_ERR_NULL_ARGUMENT,
    PE_MONKER_MKR_ERR_OPEN,
    PE_MONKER_MKR_ERR_IO,
    PE_MONKER_MKR_ERR_BAD_ARCHIVE,
    PE_MONKER_MKR_ERR_TRUNCATED,
    PE_MONKER_MKR_ERR_BAD_ENCODING,
    PE_MONKER_MKR_ERR_UTF16LE_BOM,
    PE_MONKER_MKR_ERR_UNSUPPORTED,
    PE_MONKER_MKR_ERR_NO_MEMORY,
    PE_MONKER_MKR_ERR_TOO_LARGE
} pe_monker_mkr_status_t;

typedef struct
{
    char *name;
    uint16_t flags;
    uint16_t method;
    uint32_t compressed_size;
    uint32_t uncompressed_size;
    uint32_t local_header_offset;
} pe_monker_mkr_entry_t;

typedef struct
{
    pe_monker_mkr_entry_t *entries;
    size_t count;
    void *private_data;
} pe_monker_mkr_t;

typedef struct
{
    /* Written as a java.lang.Integer, not a name. Observed value 1 on a PLO4
       run; what the numbering means is not established, so it is carried
       through rather than interpreted. */
    int32_t game;
    int64_t iterations;
    uint32_t flop_buckets;
    double rakepercent;
    double rakecap;
    int32_t rakeflags;
    /* Producer build, as a packed integer: 20109 represents version 2.1.9. */
    int64_t version;
    /* Infosets the run covered. It is the product of the tree's decision
       nodes and the hand classes a strategy is indexed by, which makes it an
       independent check on the strategy layout — see
       pe_monker_mkr_strategy_class_count(). */
    int64_t iscount;
    int32_t iso_level;
} pe_monker_mkr_metadata_t;

/*
 * One slot of a stored strategy.
 *
 * A byte slot is a strategy: one signed byte per (hand class, solver action).
 * The byte is a half-point frequency q = round(200 f) - 100, so steps = q + 100
 * run 0..200 and -100 (stored 156) is never. A row whose steps are all zero is
 * an absent row. Each action is rounded independently, so a row's steps sum to
 * 200 within action_count // 2. The stored actions are in the solver's order,
 * the reverse of the tree's child order. The count is class_count *
 * action_count, not a class count: slicing it needs the node's action count,
 * which is why the raw array is handed over.
 *
 * An int slot runs parallel to a byte slot, same length, and carries each
 * action's EV rounded to the chip in the tree's money, also in the solver's
 * action order (reversed from child order when read). INT32_MIN and INT32_MAX
 * are the writer's "no EV" sentinels; a null slot means the run kept no EV for
 * that node. Neither is a calculation store (reg/iavg) and neither may be
 * decoded as a strategy.
 */
typedef enum
{
    PE_MONKER_SLOT_ABSENT = 0,
    PE_MONKER_SLOT_BYTES,
    PE_MONKER_SLOT_INTS
} pe_monker_mkr_slot_kind_t;

typedef struct
{
    pe_monker_mkr_slot_kind_t kind;
    uint32_t count;         /* elements, not bytes */
    unsigned char *bytes;   /* PE_MONKER_SLOT_BYTES */
    int32_t *ints;          /* PE_MONKER_SLOT_INTS  */
} pe_monker_mkr_slot_t;

/*
 * A storedstrategyN entry: the bucket count the run was configured with,
 * followed by its slots in stream order.
 *
 * bucket_count used to be an argument to the reader, which meant the caller
 * had to know the producer's abstraction before it could read anything. It is
 * in the file; it is read from there.
 */
/* Metadata version read end to end for PLO4 stored strategies. */
#define PE_MONKER_MKR_SUPPORTED_VERSION 20109

/* Tree signatures whose fixed header this reader decodes. Signatures from
   33489 on add seat names and a bit mask/game field that this reader does not
   consume; they are refused rather than misread. */
#define PE_MONKER_TREE_SIGNATURE_MIN 33487
#define PE_MONKER_TREE_SIGNATURE_MAX 33488

typedef struct
{
    /* Leading block-data integer of a storedstrategyN entry: the tree's node
       count plus one (the solver numbers nodes from one). */
    int32_t bucket_count;
    pe_monker_mkr_slot_t *slots;
    uint32_t slot_count;
} pe_monker_mkr_strategy_t;

/** Read the fixed header at the beginning of a compatible .tree file. */
pe_monker_status_t pe_monker_tree_read_header(
    const char *path, pe_monker_tree_header_t *out);

const char *pe_monker_status_string(pe_monker_status_t status);

/**
 * Forced bets, starting stacks, dead money and ante of a preflop (street 0)
 * header, per seat, in the caller's chip unit.
 *
 * The header keeps Monker's own seat numbering -- heads-up seat 0 posts the
 * small blind and seat 1 the big blind; past two players seat 1 posts the
 * small blind, seat 2 the big blind, and first_to_act is the last seat --
 * and money in the file's own scale.  Seats are returned as they are; money
 * is rescaled so that the big blind seat's post, less the ante, equals
 * big_blind.
 *
 * The ante is read from a seat outside the blinds: the smallest post below
 * the big blind among those that did not take the seat's whole stack, so
 * neither a straddle nor a short stack all in for less than the ante moves
 * the scale.  When no such seat exists (heads-up, or every other seat is
 * capped or straddles) the posts alone cannot tell an ante from the blinds,
 * and the declared blinds anchor it: the two blind posts differ by
 * big_blind - small_blind, and what remains is the ante.  A stack the header
 * leaves at zero stays zero, for the caller to fill in.
 *
 * Returns PE_MONKER_ERR_INVALID_HEADER for a postflop header, one whose big
 * blind seat is all in from its post, or one with no seat showing the ante
 * whose blind posts do not fit the declared blinds (a capped small blind,
 * no gap, or a negative ante): there is no scale to anchor.
 */
pe_monker_status_t pe_monker_tree_preflop_posts(
    const pe_monker_tree_header_t *header, double small_blind,
    double big_blind, double *out_posts, double *out_stacks,
    double *out_dead_money, double *out_ante);

/**
 * Read the recursive node stream following the fixed header.
 *
 * The returned definition is owned by the caller and is released with
 * mpf_tree_free(). The stream is deliberately limited to the compact node
 * framing used by the reader: one action byte and one child-count byte per
 * node, in preorder.
 */
pe_monker_status_t pe_monker_tree_load(const char *path,
                                       struct mpf_tree_def_t **out_tree);

/** Read the optional fixed-point range block following a .tree node stream. */
pe_monker_status_t pe_monker_tree_read_ranges(const char *path,
                                              pe_monker_range_set_t *out);

void pe_monker_range_set_free(pe_monker_range_set_t *ranges);

/** Read the central directory of a compatible .mkr ZIP container. */
pe_monker_mkr_status_t pe_monker_mkr_read(const char *path,
                                          pe_monker_mkr_t *out);

void pe_monker_mkr_free(pe_monker_mkr_t *archive);

/** Extract one entry after validating and inflating its ZIP payload. */
pe_monker_mkr_status_t pe_monker_mkr_entry_read(
    const pe_monker_mkr_t *archive, size_t index,
    unsigned char **out_data, size_t *out_size);

/** Read the scalar Java-serialized entries in a saved run. */
pe_monker_mkr_status_t pe_monker_mkr_read_metadata(
    const pe_monker_mkr_t *archive, pe_monker_mkr_metadata_t *out);

void pe_monker_mkr_metadata_free(pe_monker_mkr_metadata_t *metadata);

/** Read a storedstrategyN entry. Absent slots come back with no array. */
pe_monker_mkr_status_t pe_monker_mkr_read_strategy(
    const pe_monker_mkr_t *archive, const char *entry_name,
    pe_monker_mkr_strategy_t *out);

/*
 * Say which tree node each slot belongs to.
 *
 * An entry holds two slots per node: the strategy in the first half, the
 * parallel int array in the second. Within a half, slot i is the i-th node of
 * a preorder walk that visits children last to first.
 *
 * The binding validates the serialized slot pattern against the tree: every
 * slot holding an array must land on a decision node and every absent slot on
 * a terminal. A mismatch is rejected rather than silently assigning a
 * strategy from another node.
 *
 * out_node_of_slot receives one node index per slot. Returns
 * PE_MONKER_MKR_ERR_BAD_ARCHIVE when the shape does not line up.
 */
pe_monker_mkr_status_t pe_monker_mkr_bind_strategy(
    const struct mpf_tree_def_t *tree,
    const pe_monker_mkr_strategy_t *strategy,
    int32_t *out_node_of_slot,
    size_t capacity);

/*
 * How many hand classes a strategy is indexed by.
 *
 * A slot's length is class_count * action_count, so the class count is
 * recoverable from any one slot once its node is known — and every other slot
 * must agree, which is what this checks. Disagreement means the slots are not
 * bound to the nodes they are being read against, and it is refused.
 *
 * The value can be checked once more from outside: multiplied by the tree's
 * decision-node count it must equal the archive's own iscount. On the run at
 * hand that is 16432 * 14 = 230048, and 16432 is exactly the number of
 * four-card hands up to suit isomorphism.
 */
pe_monker_mkr_status_t pe_monker_mkr_strategy_class_count(
    const struct mpf_tree_def_t *tree,
    const pe_monker_mkr_strategy_t *strategy,
    uint32_t *out_class_count);

void pe_monker_mkr_strategy_free(pe_monker_mkr_strategy_t *strategy);

const char *pe_monker_mkr_status_string(pe_monker_mkr_status_t status);

typedef enum
{
    PE_MONKER_FILTER_OP_NONE = 0,
    PE_MONKER_FILTER_OP_GT,
    PE_MONKER_FILTER_OP_LT,
    PE_MONKER_FILTER_OP_EQ,
    PE_MONKER_FILTER_OP_GE,
    PE_MONKER_FILTER_OP_LE
} pe_monker_filter_operator_t;

typedef enum
{
    PE_MONKER_FILTER_OK = 0,
    PE_MONKER_FILTER_ERR_NULL_ARGUMENT,
    PE_MONKER_FILTER_ERR_EMPTY,
    PE_MONKER_FILTER_ERR_SYNTAX,
    PE_MONKER_FILTER_ERR_UNKNOWN_KEYWORD,
    PE_MONKER_FILTER_ERR_BAD_VALUE,
    PE_MONKER_FILTER_ERR_NO_MEMORY,
    PE_MONKER_FILTER_ERR_TOO_DEEP
} pe_monker_filter_status_t;

typedef struct
{
    char *keyword;
    char *value;
    pe_monker_filter_operator_t operator;
    unsigned negated;
    unsigned previous;
} pe_monker_filter_atom_t;

typedef struct
{
    pe_monker_filter_atom_t *atoms;
    size_t atom_count;
    size_t max_depth;
} pe_monker_filter_t;

pe_monker_filter_status_t pe_monker_filter_parse(
    const char *expression, pe_monker_filter_t *out);

void pe_monker_filter_free(pe_monker_filter_t *filter);

const char *pe_monker_filter_status_string(pe_monker_filter_status_t status);

typedef enum
{
    PE_MONKER_PPT_OK = 0,
    PE_MONKER_PPT_ERR_NULL_ARGUMENT,
    PE_MONKER_PPT_ERR_EMPTY,
    PE_MONKER_PPT_ERR_SYNTAX,
    PE_MONKER_PPT_ERR_TOO_MANY_CARDS,
    PE_MONKER_PPT_ERR_NO_MEMORY
} pe_monker_ppt_status_t;

/** Count the four-card Omaha combinations matching a PPT expression. */
pe_monker_ppt_status_t pe_monker_ppt_count(const char *expression,
                                           uint64_t *out_count);

const char *pe_monker_ppt_status_string(pe_monker_ppt_status_t status);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_MONKER_H */
