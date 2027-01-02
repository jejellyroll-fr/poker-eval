/*
 * Compare identity and lossless suit abstraction on one deterministic PLO4
 * river range fixture.  Quality is measured by the independent original-game
 * best-response certificate; memory includes both the trained model and the
 * dense bucket-policy table.  This is diagnostic tooling, not a solver path.
 */

#include <poker_eval/core/eval_context.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/core/time_compat.h>
#include <poker_eval/engine/solvers/cfr/abstraction_plo4_cert_adapter.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/board_texture.h>
#include <poker_eval/solver/pe_abstraction.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/solver/pe_vector.h>

#include <stdint.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <process.h>
#include <direct.h>
#define sweep_getpid _getpid
#define sweep_mkdir(path) _mkdir(path)
#define sweep_rmdir _rmdir
#define sweep_temp_root "."
#else
#include <sys/stat.h>
#include <unistd.h>
#define sweep_getpid getpid
#define sweep_mkdir(path) mkdir(path, 0700)
#define sweep_rmdir rmdir
#define sweep_temp_root "/tmp"
#endif

#define RANGE_COMBOS 32u
#define STRATEGY_ACTIONS PE_PLO4_CERT_ACTION_COUNT

static int sweep_clock(uint64_t *value)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0 || now.tv_nsec < 0)
        return -1;
    *value = (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
    return 0;
}

/* Create a private directory before asking the model port to save to it. */
static int reserve_sweep_path(char *directory, size_t directory_capacity,
                              char *path, size_t capacity)
{
    for (unsigned int attempt = 0; attempt < 100; ++attempt)
    {
        int n = snprintf(directory, directory_capacity, "%s/pe-abstraction-%ld-%u",
                         sweep_temp_root, (long)sweep_getpid(), attempt);
        if (n < 0 || (size_t)n >= directory_capacity)
            return -1;
        if (sweep_mkdir(directory) == 0)
        {
            n = snprintf(path, capacity, "%s/model", directory);
            if (n < 0 || (size_t)n >= capacity)
            {
                sweep_rmdir(directory);
                return -1;
            }
            return 0;
        }
    }
    return -1;
}

static int checked_size_multiply(size_t left, size_t right, size_t *product)
{
    if (product == NULL || (left != 0u && right > SIZE_MAX / left))
        return -1;
    *product = left * right;
    return 0;
}

static uint32_t next_random(uint32_t *state)
{
    uint32_t value = *state;
    value ^= value << 13;
    value ^= value >> 17;
    value ^= value << 5;
    *state = value;
    return value;
}

static mask_t card(int rank, int suit)
{
    return mask_set(MASK_EMPTY, MODERN_MAKE_CARD(rank, suit));
}

static int contains_combo(const pe_omaha_combo_t *combos, size_t count,
                          mask_t cards)
{
    size_t index;
    for (index = 0u; index < count; ++index)
        if (combos[index].cards == cards)
            return 1;
    return 0;
}

static mask_t swap_diamond_heart(mask_t cards)
{
    mask_t result = MASK_EMPTY;
    unsigned int index;
    for (index = 0u; index < MODERN_DECK_SIZE; ++index)
    {
        unsigned int suit = index / 13u;
        unsigned int rank = index % 13u;
        unsigned int mapped_suit = suit == 1u ? 2u : (suit == 2u ? 1u : suit);
        if ((cards & ((mask_t)1u << index)) != 0u)
            result |= (mask_t)1u << (mapped_suit * 13u + rank);
    }
    return result;
}

static int fill_range(pe_omaha_combo_t *combos, uint32_t seed, unsigned int hole_cards,
                      mask_t excluded, int all_suits)
{
    size_t count = 0u;
    uint32_t state = seed;
    while (count < RANGE_COMBOS)
    {
        mask_t hand = MASK_EMPTY;
        unsigned int cards = 0u;
        mask_t suit_equivalent;
        while (cards < hole_cards)
        {
            unsigned int rank = next_random(&state) % 13u;
            unsigned int suit = all_suits ? next_random(&state) % 4u :
                                            1u + next_random(&state) % 2u;
            mask_t candidate = (mask_t)1u << (suit * 13u + rank);
            if ((hand & candidate) == 0u && (excluded & candidate) == 0u)
            {
                hand |= candidate;
                ++cards;
            }
        }
        suit_equivalent = swap_diamond_heart(hand);
        if (suit_equivalent != hand &&
            !contains_combo(combos, count, hand) &&
            !contains_combo(combos, count, suit_equivalent))
        {
            combos[count].cards = hand;
            combos[count].weight = 0.5 + (double)(count % 7u) / 8.0;
            combos[count + 1u].cards = suit_equivalent;
            combos[count + 1u].weight = 0.5 +
                (double)((count + 1u) % 7u) / 8.0;
            count += 2u;
        }
    }
    return 0;
}

static mask_t multiboard_excluded(void)
{
    /* A common private range is legal on all three boards. Diamonds and
     * hearts remain interchangeable at the board level. */
    return card(MODERN_RANK_2, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_7, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_7, MODERN_SUIT_SPADES) |
           card(MODERN_RANK_5, MODERN_SUIT_SPADES) |
           card(MODERN_RANK_8, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_K, MODERN_SUIT_SPADES) |
           card(MODERN_RANK_T, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_J, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_J, MODERN_SUIT_SPADES) |
           card(MODERN_RANK_Q, MODERN_SUIT_CLUBS) |
           card(MODERN_RANK_A, MODERN_SUIT_CLUBS);
}

static double reference_action_probability(mask_t hand, size_t infoset)
{
    uint64_t value = (uint64_t)hand ^ (0x9e3779b97f4a7c15ULL *
                                      (uint64_t)(infoset + 1u));
    value ^= value >> 30;
    value *= 0xbf58476d1ce4e5b9ULL;
    value ^= value >> 27;
    value *= 0x94d049bb133111ebULL;
    value ^= value >> 31;
    return (value & 1u) == 0u ? 0.15 : 0.85;
}

/* A board-only projection with exact private-card identities. The native
 * texture ID is shared across boards; per-board trained bucket numbers are
 * deliberately never treated as comparable. Boards have equal prior mass. */
#define TEXTURE_BOARDS 4u
typedef struct
{
    double probability[PE_PLO4_CERT_INFOSET_COUNT][RANGE_COMBOS];
} texture_policy_t;

static int texture_strategy(void *user, uint16_t infoset, uint16_t action,
                            pe_value_vec_t *out)
{
    const texture_policy_t *policy = (const texture_policy_t *)user;
    if (!policy || !out || !out->v || out->n != RANGE_COMBOS ||
        infoset >= PE_PLO4_CERT_INFOSET_COUNT || action >= STRATEGY_ACTIONS)
        return -1;
    for (size_t i = 0; i < out->n; ++i)
    {
        double p = policy->probability[infoset][i];
        out->v[i] = action ? p : 1.0 - p;
    }
    return 0;
}

static int cross_board_texture(void)
{
    const mask_t c7 = card(MODERN_RANK_7, MODERN_SUIT_CLUBS);
    const mask_t ct = card(MODERN_RANK_T, MODERN_SUIT_CLUBS);
    const mask_t cj = card(MODERN_RANK_J, MODERN_SUIT_CLUBS);
    const mask_t cq = card(MODERN_RANK_Q, MODERN_SUIT_CLUBS);
    const mask_t boards[TEXTURE_BOARDS] = {
        card(MODERN_RANK_2, MODERN_SUIT_CLUBS) | c7 | ct | cj | cq,
        card(MODERN_RANK_3, MODERN_SUIT_CLUBS) | c7 | ct | cj | cq,
        card(MODERN_RANK_2, MODERN_SUIT_CLUBS) | card(MODERN_RANK_5, MODERN_SUIT_SPADES) |
            card(MODERN_RANK_8, MODERN_SUIT_CLUBS) | card(MODERN_RANK_K, MODERN_SUIT_SPADES) |
            card(MODERN_RANK_A, MODERN_SUIT_CLUBS),
        c7 | card(MODERN_RANK_7, MODERN_SUIT_SPADES) | card(MODERN_RANK_8, MODERN_SUIT_CLUBS) |
            card(MODERN_RANK_J, MODERN_SUIT_SPADES) | card(MODERN_RANK_A, MODERN_SUIT_CLUBS)
    };
    pe_omaha_combo_t combos[2][RANGE_COMBOS];
    pe_omaha_range_t ranges[2];
    texture_policy_t reference[TEXTURE_BOARDS], projected[TEXTURE_BOARDS];
    uint64_t ids[TEXTURE_BOARDS];
    mask_t excluded = multiboard_excluded() | card(MODERN_RANK_3, MODERN_SUIT_CLUBS);
    size_t groups = 0u;
    for (size_t b = 0; b < TEXTURE_BOARDS; ++b)
    {
        ids[b] = pe_board_texture_id(boards[b], PE_TEXTURE_FILTER_MEDIUM);
        if ((boards[b] & ~excluded) != 0u) return 1;
        size_t prior = 0u;
        while (prior < b && ids[prior] != ids[b]) ++prior;
        if (prior == b) ++groups;
    }
    if (groups == TEXTURE_BOARDS || groups < 2u) return 1;
    fill_range(combos[0], 0x349a2026u, 4u, excluded, 1);
    fill_range(combos[1], 0x349b2026u, 4u, excluded, 1);
    for (size_t p = 0; p < 2u; ++p)
    {
        ranges[p].combos = combos[p];
        ranges[p].count = RANGE_COMBOS;
    }
    for (size_t b = 0; b < TEXTURE_BOARDS; ++b)
        for (size_t n = 0; n < PE_PLO4_CERT_INFOSET_COUNT; ++n)
            for (size_t i = 0; i < RANGE_COMBOS; ++i)
                reference[b].probability[n][i] = reference_action_probability(
                    combos[n / 2u][i].cards, n + b);
    for (size_t b = 0; b < TEXTURE_BOARDS; ++b)
        for (size_t n = 0; n < PE_PLO4_CERT_INFOSET_COUNT; ++n)
            for (size_t i = 0; i < RANGE_COMBOS; ++i)
            {
                double sum = 0.;
                size_t count = 0u;
                for (size_t other = 0; other < TEXTURE_BOARDS; ++other)
                    if (ids[other] == ids[b])
                    {
                        sum += reference[other].probability[n][i];
                        ++count;
                    }
                projected[b].probability[n][i] = sum / (double)count;
            }
    printf("{\"schema\":\"pe-cross-board-texture/v1\",\"texture_groups\":%zu,"
           "\"exact_board_groups\":%u,\"combos_per_seat\":%u,"
           "\"exact_probability_rows\":%zu,\"texture_probability_rows\":%zu,\"boards\":[", groups,
           TEXTURE_BOARDS, RANGE_COMBOS,
           (size_t)TEXTURE_BOARDS * PE_PLO4_CERT_INFOSET_COUNT * RANGE_COMBOS,
           groups * PE_PLO4_CERT_INFOSET_COUNT * RANGE_COMBOS);
    for (size_t b = 0; b < TEXTURE_BOARDS; ++b)
    {
        pe_plo4_cert_spec_t spec = {0};
        pe_plo4_cert_result_t exact, merged;
        double max_error = 0.;
        spec.board = boards[b]; spec.ranges = ranges; spec.pot = 100.;
        spec.invested[0] = spec.invested[1] = 50.;
        spec.stacks[0] = spec.stacks[1] = 100.;
        spec.bet_size = 50.; spec.big_blind = 2.; spec.strategy = texture_strategy;
        spec.strategy_user = &reference[b];
        if (pe_plo4_cert_evaluate(&spec, NULL, &exact) != PE_SOLVER_OK ||
            exact.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED) return 1;
        spec.strategy_user = &projected[b];
        if (pe_plo4_cert_evaluate(&spec, NULL, &merged) != PE_SOLVER_OK ||
            merged.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED) return 1;
        for (size_t n = 0; n < PE_PLO4_CERT_INFOSET_COUNT; ++n)
            for (size_t i = 0; i < RANGE_COMBOS; ++i)
            {
                double error = fabs(reference[b].probability[n][i] - projected[b].probability[n][i]);
                if (error > max_error) max_error = error;
            }
        printf("%s{\"board_mask\":\"%016llx\",\"texture_id\":%llu,"
               "\"projection_max_error\":%.17g,\"reference_exploitability\":%.17g,"
               "\"projected_exploitability\":%.17g,\"joint_mass\":%.17g}",
               b ? "," : "", (unsigned long long)boards[b], (unsigned long long)ids[b],
               max_error, exact.exploitability, merged.exploitability, exact.joint_mass);
    }
    puts("]}");
    return 0;
}

static int evaluate_policy(const EvalContext *ctx,
                           const pe_abstraction_ops_t *ops,
                           pe_abstraction_policy_id_t policy_id,
                           const char *policy_name,
                           mask_t board,
                           pe_omaha_range_t ranges[2],
                           const mask_t *training_hands,
                           size_t training_hand_count,
                           const pe_abstraction_config_t *config,
                           int extended, int weighted)
{
    pe_abstraction_model_t *model = NULL;
    pe_abstraction_model_info_t info;
    pe_plo4_cert_spec_t spec;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t result;
    double *strategy = NULL;
    double *probability_sums = NULL;
    double *row_weights = NULL;
    uint32_t *row_samples = NULL;
    size_t row_count;
    size_t strategy_count;
    size_t strategy_bytes;
    size_t auxiliary_bytes;
    size_t sample_bytes;
    size_t row;
    size_t unused_rows = 0u;
    uint64_t started = 0u, ended = 0u, solve_ns = 0u, load_ns = 0u;
    double projection_error = 0.;
    char temp_path[1024] = {0};
    char temp_directory[1024] = {0};
    int reserved = 0;
    pe_abstraction_model_t *loaded = NULL;
    int status = 1;

    if (pe_abstraction_train_with_policy(
            &model, ctx, board, training_hands, training_hand_count, config,
            policy_id) != 0 || model == NULL ||
        pe_abstraction_model_info(model, &info) != 0 ||
        info.bucket_count == 0u ||
        checked_size_multiply((size_t)info.bucket_count,
                              PE_PLO4_CERT_INFOSET_COUNT, &row_count) != 0)
        goto cleanup;
    if (checked_size_multiply(row_count, STRATEGY_ACTIONS,
                              &strategy_count) != 0 ||
        checked_size_multiply(strategy_count, sizeof(*strategy),
                              &strategy_bytes) != 0 ||
        checked_size_multiply(row_count, sizeof(*probability_sums),
                              &auxiliary_bytes) != 0 ||
        checked_size_multiply(row_count, sizeof(*row_samples),
                              &sample_bytes) != 0)
        goto cleanup;
    strategy = (double *)malloc(strategy_bytes);
    probability_sums = (double *)malloc(auxiliary_bytes);
    row_samples = (uint32_t *)malloc(sample_bytes);
    row_weights = (double *)calloc(row_count, sizeof(*row_weights));
    if (strategy == NULL || probability_sums == NULL || row_samples == NULL ||
        row_weights == NULL)
        goto cleanup;
    memset(probability_sums, 0, auxiliary_bytes);
    memset(row_samples, 0, sample_bytes);

    /* Begin with the same deterministic per-hand reference policy for both
       models. If a policy merges hands, average their reference probabilities
       into the shared bucket row, making the quality comparison attributable
       to that mapping rather than bucket-number ordering. */
    for (row = 0u; row < training_hand_count; ++row)
    {
        size_t infoset;
        int bucket = ops->bucket_of(model, ctx, training_hands[row], board,
                                    CFR_STREET_RIVER);
        if (bucket < 0 || (uint32_t)bucket >= info.bucket_count)
            goto cleanup;
        for (infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
        {
            if (weighted && infoset / 2u != row / RANGE_COMBOS)
                continue;
            double weight = weighted
                ? ranges[row / RANGE_COMBOS].combos[row % RANGE_COMBOS].weight
                : 1.0;
            size_t strategy_row = infoset * info.bucket_count +
                                  (uint32_t)bucket;
            probability_sums[strategy_row] +=
                weight * reference_action_probability(training_hands[row], infoset);
            row_weights[strategy_row] += weight;
            ++row_samples[strategy_row];
        }
    }
    for (row = 0u; row < row_count; ++row)
    {
        double action_one;
        if (weighted && row_samples[row] == 0u)
        {
            /* This bucket has no combo in the seat's declared range.
             * The certificate adapter never requests this row. */
            strategy[row * STRATEGY_ACTIONS] = 0.5;
            strategy[row * STRATEGY_ACTIONS + 1u] = 0.5;
            ++unused_rows;
            continue;
        }
        if (row_samples[row] == 0u || row_weights[row] <= 0.0)
            goto cleanup;
        action_one = probability_sums[row] / row_weights[row];
        strategy[row * STRATEGY_ACTIONS] = 1.0 - action_one;
        strategy[row * STRATEGY_ACTIONS + 1u] = action_one;
    }

    if (weighted)
    {
        for (row = 0u; row < training_hand_count; ++row)
        {
            int bucket = ops->bucket_of(model, ctx, training_hands[row], board,
                                        CFR_STREET_RIVER);
            if (bucket < 0 || (uint32_t)bucket >= info.bucket_count)
                goto cleanup;
            for (size_t infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
            {
                if (infoset / 2u != row / RANGE_COMBOS)
                    continue;
                size_t index = (infoset * info.bucket_count + (uint32_t)bucket) *
                               STRATEGY_ACTIONS + 1u;
                double error = fabs(strategy[index] -
                    reference_action_probability(training_hands[row], infoset));
                if (error > projection_error)
                    projection_error = error;
            }
        }
        if (reserve_sweep_path(temp_directory, sizeof(temp_directory),
                               temp_path, sizeof(temp_path)) != 0)
            goto cleanup;
        reserved = 1;
        if (ops->save(model, temp_path) != 0 || sweep_clock(&started) != 0 ||
            ops->load(&loaded, temp_path) != 0 || sweep_clock(&ended) != 0 ||
            ended < started)
            goto cleanup;
        load_ns = ended - started;
        for (row = 0u; row < training_hand_count; ++row)
            if (ops->bucket_of(loaded, ctx, training_hands[row], board, CFR_STREET_RIVER) !=
                ops->bucket_of(model, ctx, training_hands[row], board, CFR_STREET_RIVER))
                goto cleanup;
    }

    memset(&spec, 0, sizeof(spec));
    spec.board = board;
    spec.ranges = ranges;
    spec.pot = 100.0;
    spec.invested[0] = 50.0;
    spec.invested[1] = 50.0;
    spec.stacks[0] = 100.0;
    spec.stacks[1] = 100.0;
    spec.bet_size = 50.0;
    spec.big_blind = 2.0;

    if (weighted && sweep_clock(&started) != 0)
        goto cleanup;
    if (pe_abstraction_plo4_river_certify(
            ctx, model, &spec, strategy, NULL, &br_config, &result) !=
            PE_SOLVER_OK || result.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED)
        goto cleanup;
    if (weighted)
    {
        if (sweep_clock(&ended) != 0 || ended < started)
            goto cleanup;
        solve_ns = ended - started;
    }

    printf("{\"policy\":\"%s\",\"range_combos_per_player\":%u,"
           "\"bucket_count\":%u,\"model_resident_bytes\":%llu,"
           "\"model_serialized_bytes\":%llu,\"policy_table_bytes\":%llu,"
           "\"total_abstraction_bytes\":%llu,"
           "\"preprocessing_nanoseconds\":%llu,"
           "\"original_exploitability_chips_per_hand\":%.17g,"
           "\"original_exploitability_pct_pot\":%.17g,"
           "\"abstract_exploitability_chips_per_hand\":%.17g,"
           "\"joint_mass\":%.17g",
           policy_name, (unsigned int)RANGE_COMBOS, info.bucket_count,
           (unsigned long long)info.resident_model_bytes,
           (unsigned long long)info.serialized_model_bytes,
           (unsigned long long)strategy_bytes,
           (unsigned long long)(info.resident_model_bytes +
                                strategy_bytes),
           (unsigned long long)info.preprocessing_nanoseconds,
           result.exploitability, result.exploitability_pct_of_pot,
           result.abstract_exploitability, result.joint_mass);
    if (extended)
    {
        uint32_t distribution[PE_SBK_MAX_BUCKETS];
        size_t required = 0u;
        size_t index;
        if (info.bucket_count > PE_SBK_MAX_BUCKETS ||
            pe_abstraction_bucket_distribution(model, distribution,
                                                PE_SBK_MAX_BUCKETS, &required) != 0)
            goto cleanup;
        printf(",\"projection_weighting\":\"%s\",\"unused_seat_bucket_rows\":%llu",
               weighted ? "seat_combo_prior" : "uniform_rows",
               (unsigned long long)unused_rows);
        if (weighted)
            printf(",\"solve_nanoseconds\":%llu,\"load_nanoseconds\":%llu,"
                   "\"projection_max_error\":%.17g,\"projection_lossless\":%s",
                   (unsigned long long)solve_ns, (unsigned long long)load_ns,
                   projection_error, projection_error <= 1e-12 ? "true" : "false");
        printf(",\"policy_id\":%u,\"lossy\":%s,\"fingerprint_fnv1a64\":\"%016llx\","
               "\"deck\":%u,\"rules\":%u,\"board_mask\":\"%016llx\","
               "\"street_mask\":%u,\"texture_filter\":%u,\"seed\":%u,"
               "\"cache_bytes\":%llu,\"cache_entries\":%llu,"
               "\"strength_options\":{\"buckets\":%d,\"hole_cards\":%d,"
               "\"max_samples\":%u,\"opp_samples\":%u,\"max_iterations\":%d},"
               "\"bucket_distribution\":[",
               (unsigned int)info.policy_id, info.lossy ? "true" : "false",
               (unsigned long long)info.fingerprint_fnv1a64,
               (unsigned int)info.deck_type, (unsigned int)info.rules,
               (unsigned long long)info.training_board, (unsigned int)info.street_mask,
               (unsigned int)info.texture_filter, (unsigned int)info.seed,
               (unsigned long long)info.cache_bytes, (unsigned long long)info.cache_entries,
               info.strength_options.n_buckets, info.strength_options.hole_cards,
               (unsigned int)info.strength_options.max_samples,
               (unsigned int)info.strength_options.opp_samples,
               info.strength_options.max_iterations);
        for (index = 0u; index < required; ++index)
            printf("%s%u", index == 0u ? "" : ",", (unsigned int)distribution[index]);
        printf("]");
    }
    puts("}");
    status = 0;

cleanup:
    if (loaded != NULL)
        ops->destroy(loaded);
    if (reserved)
    {
        remove(temp_path);
        sweep_rmdir(temp_directory);
    }
    free(strategy);
    free(probability_sums);
    free(row_samples);
    free(row_weights);
    if (model != NULL)
        ops->destroy(model);
    return status;
}

/* Mapping-only measurement for widths without an original-game BR lane.
 * The synthetic reference policy is projected using each seat's hand prior.
 * This measures representation error, not equilibrium quality. */
static int project_mapping(const pe_abstraction_ops_t *ops,
                           const pe_abstraction_model_t *model, EvalContext *ctx,
                           mask_t board, pe_omaha_combo_t combos[2][RANGE_COMBOS],
                           uint32_t bucket_count, double *sums, double *weights)
{
    for (size_t p = 0u; p < 2u; ++p)
        for (size_t i = 0u; i < RANGE_COMBOS; ++i)
        {
            int b = ops->bucket_of(model, ctx, combos[p][i].cards, board, CFR_STREET_RIVER);
            double w = combos[p][i].weight;
            if (b < 0 || (uint32_t)b >= bucket_count) return -1;
            sums[b] += w * reference_action_probability(combos[p][i].cards, 0u);
            weights[b] += w;
        }
    return 0;
}

static int wide_mapping(EvalContext *ctx, mask_t board, unsigned int width)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    pe_omaha_combo_t combos[2][RANGE_COMBOS];
    mask_t hands[2u * RANGE_COMBOS];
    const pe_abstraction_policy_id_t policies[] = {
        PE_ABSTRACTION_POLICY_NONE, PE_ABSTRACTION_POLICY_LOSSLESS_SUIT
    };
    const char *names[] = {"none_identity", "lossless_suit"};
    size_t i, p, k;
    fill_range(combos[0], 0x349a2026u, width, MASK_EMPTY, 0);
    fill_range(combos[1], 0x349b2026u, width, MASK_EMPTY, 0);
    for (p = 0u; p < 2u; ++p)
        for (i = 0u; i < RANGE_COMBOS; ++i)
            hands[p * RANGE_COMBOS + i] = combos[p][i].cards;
    for (k = 0u; k < 2u; ++k)
    {
        pe_abstraction_model_t *model = NULL, *loaded = NULL;
        pe_abstraction_model_info_t info;
        double sums[2u * RANGE_COMBOS] = {0}, weights[2u * RANGE_COMBOS] = {0};
        double error = 0., mass = 0., max_error = 0.;
        uint64_t start = 0u, end = 0u, cold = 0u, warm = 0u, load = 0u;
        char directory[1024] = {0}, path[1024] = {0};
        int reserved = 0, status = 1;
        if (!ops || pe_abstraction_train_with_policy(&model, ctx, board, hands,
                2u * RANGE_COMBOS, NULL, policies[k]) ||
            pe_abstraction_model_info(model, &info) ||
            info.bucket_count > 2u * RANGE_COMBOS)
            goto cleanup_mapping;
        if (sweep_clock(&start)) goto cleanup_mapping;
        if (project_mapping(ops, model, ctx, board, combos, info.bucket_count, sums, weights))
            goto cleanup_mapping;
        if (sweep_clock(&end)) goto cleanup_mapping;
        cold = end - start;
        memset(sums, 0, sizeof(sums));
        memset(weights, 0, sizeof(weights));
        if (sweep_clock(&start)) goto cleanup_mapping;
        if (project_mapping(ops, model, ctx, board, combos, info.bucket_count, sums, weights))
            goto cleanup_mapping;
        if (sweep_clock(&end)) goto cleanup_mapping;
        warm = end - start;
        for (p = 0u; p < 2u; ++p)
            for (i = 0u; i < RANGE_COMBOS; ++i)
            {
                int b = ops->bucket_of(model, ctx, combos[p][i].cards, board, CFR_STREET_RIVER);
                double diff;
                if (b < 0 || (uint32_t)b >= info.bucket_count || weights[b] <= 0.) goto cleanup_mapping;
                diff = fabs(sums[b] / weights[b] - reference_action_probability(combos[p][i].cards, 0u));
                error += combos[p][i].weight * diff;
                mass += combos[p][i].weight;
                if (diff > max_error) max_error = diff;
            }
        if (reserve_sweep_path(directory, sizeof(directory), path, sizeof(path))) goto cleanup_mapping;
        reserved = 1;
        if (ops->save(model, path) || sweep_clock(&start) ||
            ops->load(&loaded, path) || sweep_clock(&end)) goto cleanup_mapping;
        load = end - start;
        for (i = 0u; i < 2u * RANGE_COMBOS; ++i)
            if (ops->bucket_of(model, ctx, hands[i], board, CFR_STREET_RIVER) !=
                ops->bucket_of(loaded, ctx, hands[i], board, CFR_STREET_RIVER))
                goto cleanup_mapping;
        if (pe_abstraction_model_info(model, &info)) goto cleanup_mapping;
        printf("{\"hole_cards\":%u,\"policy\":\"%s\",\"training_hands\":%u,"
               "\"buckets\":%u,\"fingerprint\":\"%016llx\","
               "\"model_bytes\":%llu,\"serialized_bytes\":%llu,"
               "\"preprocessing_ns\":%llu,\"cold_projection_ns\":%llu,"
               "\"warm_projection_ns\":%llu,\"load_ns\":%llu,"
               "\"weighted_projection_error\":%.17g,\"max_projection_error\":%.17g,"
               "\"original_game_br\":\"unavailable\"}\n",
               width, names[k], 2u * RANGE_COMBOS, info.bucket_count,
               (unsigned long long)info.fingerprint_fnv1a64,
               (unsigned long long)info.resident_model_bytes,
               (unsigned long long)info.serialized_model_bytes,
               (unsigned long long)info.preprocessing_nanoseconds,
               (unsigned long long)cold, (unsigned long long)warm, (unsigned long long)load,
               error / mass, max_error);
        status = 0;
cleanup_mapping:
        if (loaded) ops->destroy(loaded);
        if (reserved) { remove(path); sweep_rmdir(directory); }
        if (model) ops->destroy(model);
        if (status) return status;
    }
    return 0;
}

int main(int argc, char **argv)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig eval_config = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&eval_config);
    pe_omaha_combo_t combos[2][RANGE_COMBOS];
    pe_omaha_range_t ranges[2];
    mask_t training_hands[2u * RANGE_COMBOS];
    mask_t board = MASK_EMPTY;
    size_t index;
    int result = 1;
    const char *board_id = NULL;
    int sweep = argc == 2 && strcmp(argv[1], "--sweep") == 0;
    if (argc == 4 && strcmp(argv[1], "--sweep") == 0 &&
        strcmp(argv[2], "--board") == 0)
    {
        board_id = argv[3];
        sweep = 1;
    }
    int extended = sweep || (argc == 2 && strcmp(argv[1], "--lossy") == 0);
    pe_abstraction_config_t config = {0};

    if (ops == NULL || ctx == NULL)
        goto cleanup;
    if (argc == 2 && strcmp(argv[1], "--cross-board-texture") == 0)
    {
        result = cross_board_texture();
        goto cleanup;
    }
    board = card(MODERN_RANK_2, MODERN_SUIT_CLUBS) |
            card(MODERN_RANK_7, MODERN_SUIT_CLUBS) |
            card(MODERN_RANK_T, MODERN_SUIT_CLUBS) |
            card(MODERN_RANK_J, MODERN_SUIT_CLUBS) |
            card(MODERN_RANK_Q, MODERN_SUIT_CLUBS);
    if (board_id != NULL)
    {
        /* These boards leave diamonds and hearts available for the paired
         * suit-swap fixture. Each sweep evaluates one exact board. */
        if (strcmp(board_id, "mixed") == 0)
            board = card(MODERN_RANK_2, MODERN_SUIT_CLUBS) |
                    card(MODERN_RANK_5, MODERN_SUIT_SPADES) |
                    card(MODERN_RANK_8, MODERN_SUIT_CLUBS) |
                    card(MODERN_RANK_K, MODERN_SUIT_SPADES) |
                    card(MODERN_RANK_A, MODERN_SUIT_CLUBS);
        else if (strcmp(board_id, "paired") == 0)
            board = card(MODERN_RANK_7, MODERN_SUIT_CLUBS) |
                    card(MODERN_RANK_7, MODERN_SUIT_SPADES) |
                    card(MODERN_RANK_8, MODERN_SUIT_CLUBS) |
                    card(MODERN_RANK_J, MODERN_SUIT_SPADES) |
                    card(MODERN_RANK_A, MODERN_SUIT_CLUBS);
        else if (strcmp(board_id, "monotone") != 0)
            goto cleanup;
    }
    if (argc == 2 && strcmp(argv[1], "--wide-mapping") == 0)
    {
        puts("{\"schema\":\"pe-abstraction-wide-mapping/v1\",\"scope\":\"mapping only\"}");
        result = wide_mapping(ctx, board, 5u) || wide_mapping(ctx, board, 6u);
        goto cleanup;
    }
    if (argc != 1 && !extended) goto cleanup;
    fill_range(combos[0], 0x349a2026u, 4u,
               board_id ? multiboard_excluded() : MASK_EMPTY, board_id != NULL);
    fill_range(combos[1], 0x349b2026u, 4u,
               board_id ? multiboard_excluded() : MASK_EMPTY, board_id != NULL);
    ranges[0].combos = combos[0];
    ranges[0].count = RANGE_COMBOS;
    ranges[1].combos = combos[1];
    ranges[1].count = RANGE_COMBOS;
    for (index = 0u; index < RANGE_COMBOS; ++index)
    {
        training_hands[index] = combos[0][index].cards;
        training_hands[RANGE_COMBOS + index] = combos[1][index].cards;
    }

    if (sweep && board_id)
        printf("{\"schema\":\"pe-abstraction-policy-tradeoff/v4\",\"board_id\":\"%s\","
               "\"board_mask\":\"%016llx\",\"game\":\"PLO4 river, heads-up, high-only, no rake\","
               "\"fixture\":\"fixed-seed 32-combo weighted ranges per player\","
               "\"quality\":\"exact original-game best-response exploitability\","
               "\"projection\":\"seat-specific combo-prior average of synthetic hand policies\","
               "\"texture_scope\":\"separate exact-board models\"}\n",
               board_id, (unsigned long long)board);
    else if (sweep)
        puts("{\"schema\":\"pe-abstraction-policy-tradeoff/v3\","
             "\"game\":\"PLO4 river, heads-up, high-only, no rake\","
             "\"fixture\":\"fixed-seed 32-combo weighted ranges per player\","
             "\"quality\":\"exact original-game best-response exploitability\","
             "\"projection\":\"seat-specific combo-prior average of synthetic hand policies\","
             "\"texture_scope\":\"one fixed board\"}");
    else puts(extended ? "{\"schema\":\"pe-abstraction-policy-tradeoff/v2\","
         "\"game\":\"PLO4 river, heads-up, high-only, no rake\","
         "\"fixture\":\"fixed-seed 32-combo weighted ranges per player\","
         "\"quality\":\"exact original-game best-response exploitability\","
         "\"texture_scope\":\"one fixed board; texture merging across boards is unmeasured\"}"
         : "{\"schema\":\"pe-abstraction-policy-tradeoff/v1\","
         "\"game\":\"PLO4 river, heads-up, high-only, no rake\","
         "\"fixture\":\"fixed-seed 32-combo weighted ranges per player\","
         "\"quality\":\"exact original-game best-response exploitability\"}");
    if (evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_NONE,
                        "none_identity", board, ranges, training_hands,
                        2u * RANGE_COMBOS, NULL, extended, sweep) != 0 ||
        evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_LOSSLESS_SUIT,
                        "lossless_suit", board, ranges, training_hands,
                        2u * RANGE_COMBOS, NULL, extended, sweep) != 0)
        goto cleanup;
    if (sweep)
    {
        const int buckets[] = {2, 4, 8, 16};
        const uint32_t seeds[] = {0x3492026u, 0x3492027u, 0x3492028u};
        size_t b, s;
        config.strength.hole_cards = 4;
        config.strength.max_samples = 64;
        config.strength.opp_samples = 16;
        config.strength.max_iterations = 20;
        for (b = 0u; b < sizeof(buckets) / sizeof(buckets[0]); ++b)
            for (s = 0u; s < sizeof(seeds) / sizeof(seeds[0]); ++s)
            {
                config.strength.n_buckets = buckets[b];
                config.strength.seed = seeds[s];
                config.texture_filter = 0;
                if (evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                    "strength_ehs_ehs2", board, ranges, training_hands,
                                    2u * RANGE_COMBOS, &config, 1, 1) != 0)
                    goto cleanup;
                config.texture_filter = PE_TEXTURE_FILTER_MEDIUM;
                if (evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE,
                                    "strength_texture_medium", board, ranges, training_hands,
                                    2u * RANGE_COMBOS, &config, 1, 1) != 0)
                    goto cleanup;
            }
    }
    else if (extended)
    {
        config.strength.n_buckets = 8;
        config.strength.hole_cards = 4;
        config.strength.max_samples = 64;
        config.strength.opp_samples = 16;
        config.strength.max_iterations = 20;
        config.strength.seed = 0x3492026u;
        if (evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                            "strength_ehs_ehs2", board, ranges, training_hands,
                            2u * RANGE_COMBOS, &config, extended, 0) != 0)
            goto cleanup;
        config.texture_filter = PE_TEXTURE_FILTER_MEDIUM;
        if (evaluate_policy(ctx, ops, PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE,
                            "strength_texture_medium", board, ranges, training_hands,
                            2u * RANGE_COMBOS, &config, extended, 0) != 0)
            goto cleanup;
    }
    result = 0;

cleanup:
    eval_context_destroy(ctx);
    return result;
}
