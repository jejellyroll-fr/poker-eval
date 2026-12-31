/* Bounded fixed-bet river bridge for explicit Studio range locks. */
#include <poker_eval/solver/pe_plo4_certification.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_COMBOS 64
typedef struct {
    double values[4][2][MAX_COMBOS];
    unsigned seen;
    size_t width[4];
} export_t;

static int capture(const pe_plo4_cert_average_strategy_row_t *row, void *user)
{
    export_t *out = user;
    if (!row || row->infoset_key >= 4 || row->action_count != 2 ||
        row->combo_count > MAX_COMBOS || (out->seen & (1u << row->infoset_key)))
        return -1;
    unsigned k = (unsigned)row->infoset_key;
    out->seen |= 1u << k;
    out->width[k] = row->combo_count;
    for (size_t c = 0; c < row->combo_count; ++c) {
        /* A zero-reach hand still has a valid exported fallback policy. */
        double p = row->action_probabilities[c];
        double q = row->action_probabilities[row->combo_count + c];
        if (!isfinite(p) || !isfinite(q) || p < 0. || q < 0. ||
            p > 1. || q > 1. || fabs(p + q - 1.) > 1e-9) return -1;
        for (size_t a = 0; a < 2; ++a)
            out->values[k][a][c] = row->action_probabilities[a * row->combo_count + c];
    }
    return 0;
}

static int exported_strategy(void *user, uint16_t key, uint16_t action, pe_value_vec_t *out)
{
    const export_t *rows = user;
    if (!rows || !out || key >= 4 || action >= 2) return -1;
    for (size_t c = 0; c < out->n; ++c)
        out->v[c] = c < rows->width[key] ? rows->values[key][action][c] : 0.5;
    return 0;
}

static int integer(const char *text, unsigned long long *out)
{
    char *end;
    if (!text || !*text || *text == '-') return -1;
    errno = 0;
    *out = strtoull(text, &end, 10);
    return errno || *end ? -1 : 0;
}

static int real(const char *text, double *out)
{
    char *end;
    if (!text || !*text) return -1;
    errno = 0;
    *out = strtod(text, &end);
    return errno || *end || !isfinite(*out) ? -1 : 0;
}

static int range(char *text, pe_omaha_combo_t *out, size_t *count)
{
    char *entry;
    *count = 0;
    for (entry = strtok(text, ","); entry; entry = strtok(NULL, ",")) {
        char *sep = strchr(entry, ':');
        unsigned long long mask;
        double weight;
        if (!sep || *count >= MAX_COMBOS) return -1;
        *sep++ = 0;
        if (integer(entry, &mask) || real(sep, &weight) || weight <= 0) {
            return -1;
        }
        out[*count].cards = (mask_t)mask;
        out[(*count)++].weight = weight;
    }
    return *count ? 0 : -1;
}

int main(int argc, char **argv)
{
    pe_omaha_combo_t combos[2][MAX_COMBOS];
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_spec_t spec = {0};
    pe_plo4_cert_solve_result_t result;
    pe_plo4_cert_result_t measured;
    pe_solver_status_t status;
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_range_lock_t locks[4];
    export_t output = {0};
    unsigned long long board, iterations, key;
    double probabilities[4][2 * MAX_COMBOS], stack;
    char *entry;
    pe_solver_status_t status;
    size_t lock_count = 0;
    unsigned seen = 0;
    if (argc < 11 || argc > 17 || (argc - 9) % 2 || integer(argv[1], &board) ||
        range(argv[2], combos[0], &ranges[0].count) ||
        range(argv[3], combos[1], &ranges[1].count) ||
        real(argv[4], &spec.pot) || real(argv[5], &stack) ||
        real(argv[6], &spec.bet_size) || real(argv[7], &spec.big_blind) ||
        integer(argv[8], &iterations) || !iterations || iterations > 10000 ||
        integer(argv[9], &key) || key > 4) goto invalid;
    ranges[0].combos = combos[0]; ranges[1].combos = combos[1];
    spec.board = (mask_t)board; spec.ranges = ranges;
    spec.invested[0] = spec.invested[1] = spec.pot / 2;
    spec.stacks[0] = spec.stacks[1] = stack;
    if (key == 4) {
        if (argc != 11 || strcmp(argv[10], "-") != 0) goto invalid;
    } else {
        for (int arg = 9; arg < argc; arg += 2) {
            size_t n = 0, width;
            if (integer(argv[arg], &key) || key >= 4 || (seen & (1u << key)))
                goto invalid;
            seen |= 1u << key;
            width = ranges[key >> 1].count;
            for (entry = strtok(argv[arg + 1], ","); entry; entry = strtok(NULL, ",")) {
                double p;
                if (n >= width) goto invalid;
                if (strcmp(entry, "-") == 0) p = -1.;
                else if (real(entry, &p) || p < 0 || p > 1) goto invalid;
                probabilities[lock_count][n] = p;
                probabilities[lock_count][width + n] = p < 0. ? -1. : 1 - p;
                ++n;
            }
            if (n != width) goto invalid;
            locks[lock_count].infoset_key = key;
            locks[lock_count].probabilities = probabilities[lock_count];
            locks[lock_count++].probability_count = 2 * width;
        }
    }
    config.execution.precision = PE_PREC_F64;
    config.max_iterations = iterations;
    config.exploitability_interval = iterations;
    config.execution.big_blind = spec.big_blind;
    config.br_mode = PE_BR_EXACT;
    status = !lock_count
        ? pe_plo4_cert_solve_export(&spec, &config, capture, &output, &result)
        : pe_plo4_cert_solve_locked_combos(&spec, &config, locks, lock_count, capture, &output, &result);
    if (status != PE_SOLVER_OK || output.seen != 15u) {
        fprintf(stderr, "native locked solve failed\n"); return 1;
    }
    spec.strategy = exported_strategy; spec.strategy_user = &output;
    if (pe_plo4_cert_evaluate(&spec, NULL, &measured) != PE_SOLVER_OK ||
        measured.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED ||
        fabs(measured.nashconv - result.nash_conv) > 1e-7) {
        fprintf(stderr, "exported policy verification failed\n"); return 1;
    }
    printf("{\"schema\":\"pe-plo4-native-lock/v1\",\"iterations\":%llu,"
           "\"nashconv_chips\":%.17g,\"unrestricted_exploitability_chips\":%.17g,"
           "\"policy_value_chips\":[%.17g,%.17g],\"unrestricted_br_gap_chips\":[%.17g,%.17g],\"rows\":[",
           (unsigned long long)result.iterations, measured.nashconv, measured.exploitability,
           measured.policy_value[0], measured.policy_value[1], measured.br_gap[0], measured.br_gap[1]);
    for (unsigned k = 0; k < 4; ++k) {
        printf("%s{\"key\":%u,\"action0\":[", k ? "," : "", k);
        for (size_t c = 0; c < output.width[k]; ++c)
            printf("%s%.17g", c ? "," : "", output.values[k][0][c]);
        printf("]}");
    }
    puts("]}");
    return 0;
invalid:
    fprintf(stderr, "usage: pe-plo4-lock-solve board-mask range0 range1 pot stack bet blind iterations key action0-probabilities [key action0-probabilities ...]\n");
    return 2;
}
