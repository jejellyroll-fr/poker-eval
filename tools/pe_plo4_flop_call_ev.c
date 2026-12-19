/*
 * pe_plo4_flop_call_ev.c - CLI for the issue #659 closing flop call EV
 * reference. Emits a versioned JSON report. The local result is deliberately
 * separate from strategy certification, exploitability and solve time.
 */

#include <poker_eval/solver/pe_plo4_flop_call_ev.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CLI_MAX_ARGS 64

typedef struct
{
    pe_plo4_flop_call_ev_combo_t combos[PE_PLO4_FLOP_CALL_EV_MAX_RANGE_COMBOS];
    size_t count;
} cli_range_t;

typedef struct
{
    pe_plo4_flop_call_ev_joint_deal_t deals[PE_PLO4_FLOP_CALL_EV_MAX_JOINT_DEALS];
    size_t count;
} cli_deals_t;

typedef struct
{
    const char *name;
    const char *value;
} option_t;

static int card_from_text(const char *rank_text, const char *suit_text)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    const char *rank = strchr(ranks, *rank_text);
    const char *suit = strchr(suits, *suit_text);
    if (rank == NULL || suit == NULL)
        return -1;
    return (int)(rank - ranks) + 13 * (int)(suit - suits);
}

static int parse_cards(const char *text, mask_t *out_mask)
{
    size_t length = strlen(text);
    size_t i = 0u;
    mask_t mask = MASK_EMPTY;
    int count = 0;

    while (i < length)
    {
        while (i < length &&
               (text[i] == ' ' || text[i] == '\t' || text[i] == ','))
            ++i;
        if (i == length)
            break;
        if (i + 1u >= length)
            return -1;
        {
            int card = card_from_text(text + i, text + i + 1u);
            if (card < 0 || mask_is_set(mask, card))
                return -1;
            mask = mask_set(mask, card);
            ++count;
        }
        i += 2u;
    }
    *out_mask = mask;
    return count;
}

static int parse_double_strict(const char *text, double *out_value)
{
    char *end = NULL;
    double value;
    if (text == NULL || *text == '\0')
        return -1;
    value = strtod(text, &end);
    if (end == text || *end != '\0')
        return -1;
    *out_value = value;
    return 0;
}

static int parse_int_strict(const char *text, int *out_value)
{
    char *end = NULL;
    long value;
    if (text == NULL || *text == '\0')
        return -1;
    value = strtol(text, &end, 10);
    if (end == text || *end != '\0' || value < -1000 || value > 1000)
        return -1;
    *out_value = (int)value;
    return 0;
}

static int parse_range(const char *text, cli_range_t *out_range)
{
    char *copy = strdup(text);
    char *entry;
    size_t count = 0u;
    int ok = 0;

    if (copy == NULL)
        return -1;
    out_range->count = 0u;
    entry = strtok(copy, ",");
    while (entry != NULL)
    {
        char *colon = strchr(entry, ':');
        mask_t cards;
        double weight = 1.0;
        char cards_text[64];
        size_t cards_length;
        int parsed;

        if (count >= PE_PLO4_FLOP_CALL_EV_MAX_RANGE_COMBOS)
            goto done;
        if (colon != NULL)
        {
            if (parse_double_strict(colon + 1, &weight) != 0)
                goto done;
            cards_length = (size_t)(colon - entry);
        }
        else
        {
            cards_length = strlen(entry);
        }
        if (cards_length == 0u || cards_length >= sizeof(cards_text))
            goto done;
        memcpy(cards_text, entry, cards_length);
        cards_text[cards_length] = '\0';
        parsed = parse_cards(cards_text, &cards);
        if (parsed != 4)
            goto done;
        out_range->combos[count].cards = cards;
        out_range->combos[count].weight = weight;
        ++count;
        entry = strtok(NULL, ",");
    }
    out_range->count = count;
    ok = 1;
done:
    free(copy);
    return ok ? 0 : -1;
}

static int parse_joint_deal(const char *text, int live_count, int has_folded,
                            pe_plo4_flop_call_ev_joint_deal_t *out_deal)
{
    char *copy = strdup(text);
    char *last_colon;
    char *segment;
    int segment_index = 0;
    int expected = live_count + has_folded;
    double weight;
    int ok = 0;

    if (copy == NULL)
        return -1;
    last_colon = strrchr(copy, ':');
    if (last_colon == NULL ||
        parse_double_strict(last_colon + 1, &weight) != 0)
    {
        free(copy);
        return -1;
    }
    *last_colon = '\0';
    memset(out_deal, 0, sizeof(*out_deal));
    out_deal->weight = weight;
    segment = strtok(copy, "|");
    while (segment != NULL)
    {
        mask_t cards;
        if (segment_index >= expected || parse_cards(segment, &cards) != 4)
            goto done;
        if (segment_index < live_count)
            out_deal->live_cards[segment_index] = cards;
        else
            out_deal->folded_cards = cards;
        ++segment_index;
        segment = strtok(NULL, "|");
    }
    if (segment_index != expected)
        goto done;
    ok = 1;
done:
    free(copy);
    return ok ? 0 : -1;
}

static const char *find_option(const option_t *options, int option_count,
                               const char *name)
{
    int i;
    for (i = option_count - 1; i >= 0; --i)
        if (strcmp(options[i].name, name) == 0)
            return options[i].value;
    return NULL;
}

static void print_json_string(FILE *out, const char *text)
{
    fputc('"', out);
    for (; *text != '\0'; ++text)
    {
        if (*text == '"' || *text == '\\')
            fputc('\\', out);
        fputc(*text, out);
    }
    fputc('"', out);
}

static void print_mask(FILE *out, mask_t mask)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    int card;
    int first = 1;
    fputc('[', out);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
    {
        if (!mask_is_set(mask, card))
            continue;
        if (!first)
            fputc(',', out);
        first = 0;
        fprintf(out, "\"%c%c\"", ranks[MODERN_GET_RANK(card)],
                suits[MODERN_GET_SUIT(card)]);
    }
    fputc(']', out);
}

static void print_error(FILE *out, const char *reason)
{
    fprintf(out, "{\n  \"schema\": \"pe-plo4-flop-call-ev/v1\",\n");
    fprintf(out, "  \"evidence_kind\": \"local_flop_call_ev_reference\",\n");
    fprintf(out, "  \"status\": ");
    print_json_string(out, reason);
    fprintf(out, ",\n  \"abstention_reason\": ");
    print_json_string(out, reason);
    fprintf(out, ",\n  \"local_result\": null,\n");
    fprintf(out, "  \"strategy_certification\": null,\n");
    fprintf(out, "  \"exploitability\": null,\n");
    fprintf(out, "  \"solve_time\": null\n}\n");
}

static void print_result(FILE *out, const pe_plo4_flop_call_ev_result_t *result)
{
    static const char *conditioning_names[] = {
        "unknown", "at_node_posterior", "explicit_uniform_control",
        "fixed_known"};
    static const char *input_names[] = {"unknown", "factorised", "joint_deals"};
    uint32_t seat_count =
        result->live_seat_count + (result->has_folded_seat ? 1u : 0u);
    uint32_t mask;
    uint32_t seat;
    size_t deal;

    fprintf(out, "{\n  \"schema\": \"pe-plo4-flop-call-ev/v1\",\n");
    fprintf(out, "  \"evidence_kind\": \"local_flop_call_ev_reference\",\n");
    fprintf(out, "  \"status\": ");
    print_json_string(out, pe_plo4_flop_call_ev_status_reason(
                               (pe_plo4_flop_call_ev_status_t)result->status));
    fprintf(out, ",\n  \"abstention_reason\": null,\n  \"strategy_certification\": null,\n");
    fprintf(out, "  \"exploitability\": null,\n");
    fprintf(out, "  \"solve_time\": null,\n");
    fprintf(out, "  \"local_result\": {\n");
    fprintf(out, "    \"units\": \"BB\",\n");
    fprintf(out, "    \"input_mode\": \"%s\",\n", input_names[result->input_mode]);
    fprintf(out, "    \"conditioning\": \"%s\",\n",
            conditioning_names[result->conditioning]);
    fprintf(out, "    \"payoff\": \"high_only\",\n");
    fprintf(out, "    \"ev_kind\": \"conditional_action\",\n");
    fprintf(out, "    \"street\": \"flop\",\n");
    fprintf(out, "    \"live_seat_count\": %u,\n",
            (unsigned)result->live_seat_count);
    fprintf(out, "    \"actor\": %u,\n", (unsigned)result->actor);
    fprintf(out, "    \"has_folded_seat\": %s,\n",
            result->has_folded_seat ? "true" : "false");
    fprintf(out, "    \"folded_seat_index\": %u,\n",
            result->folded_seat_index == 0xFFu ? 255u
                                               : (unsigned)result->folded_seat_index);
    fprintf(out, "    \"board\": ");
    print_mask(out, result->board);
    fprintf(out, ",\n    \"dead\": ");
    print_mask(out, result->dead);
    fprintf(out, ",\n    \"legal_actions\": [");
    for (mask = 0u; mask < result->actions.count; ++mask)
    {
        if (mask != 0u)
            fputs(", ", out);
        print_json_string(out, result->actions.descriptors[mask]);
    }
    fprintf(out, "],\n    \"big_blind\": %.17g,\n", result->big_blind);
    fprintf(out, "    \"pot\": %.17g,\n", result->pot);
    fprintf(out, "    \"contributions\": [");
    for (seat = 0u; seat < seat_count; ++seat)
    {
        if (seat != 0u)
            fputs(", ", out);
        fprintf(out, "%.17g", result->contributions[seat]);
    }
    fprintf(out, "],\n    \"call_price\": %.17g,\n", result->call_price);
    fprintf(out, "    \"gross_pot_after_call\": %.17g,\n",
            result->gross_pot_after_call);
    fprintf(out, "    \"rake_fraction\": %.17g,\n", result->rake_fraction);
    fprintf(out, "    \"rake_cap\": %.17g,\n", result->rake_cap);
    fprintf(out, "    \"rake_applied\": %.17g,\n", result->rake_applied);
    fprintf(out, "    \"net_pot_after_call\": %.17g,\n",
            result->net_pot_after_call);
    fprintf(out, "    \"compatible_mass\": %.17g,\n", result->compatible_mass);
    fprintf(out, "    \"legal_joint_deals\": %llu,\n",
            (unsigned long long)result->legal_joint_deals);
    fprintf(out, "    \"boards_per_deal\": %llu,\n",
            (unsigned long long)result->boards_per_deal);
    fprintf(out, "    \"boards_enumerated\": %llu,\n",
            (unsigned long long)result->boards_enumerated);
    fprintf(out, "    \"coverage\": {\"complete\": %s, \"boards_per_deal\": %llu, \"boards_enumerated\": %llu},\n",
            result->coverage_complete ? "true" : "false",
            (unsigned long long)result->boards_per_deal,
            (unsigned long long)result->boards_enumerated);
    fprintf(out, "    \"actor_equity\": %.17g,\n", result->actor_equity);
    fprintf(out, "    \"break_even_equity\": %.17g,\n",
            result->break_even_equity);
    fprintf(out, "    \"call_ev_chips\": %.17g,\n", result->call_ev_chips);
    fprintf(out, "    \"call_ev_bb\": %.17g,\n", result->call_ev_bb);
    fprintf(out, "    \"seat_equity\": [");
    for (seat = 0u; seat < result->live_seat_count; ++seat)
    {
        if (seat != 0u)
            fputs(", ", out);
        fprintf(out, "%.17g", result->seat_equity[seat]);
    }
    fprintf(out, "],\n    \"outcome_shares\": [");
    for (mask = 0u; mask < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS; ++mask)
    {
        if (mask != 0u)
            fputs(", ", out);
        fprintf(out, "%.17g", result->outcome_share[mask]);
    }
    fprintf(out, "],\n    \"outcome_board_counts\": [");
    for (mask = 0u; mask < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS; ++mask)
    {
        if (mask != 0u)
            fputs(", ", out);
        fprintf(out, "%.17g", result->board_share_counts[mask]);
    }
    fprintf(out, "],\n    \"conditional_action_ev_chips\": {");
    for (mask = 0u; mask < result->actions.count; ++mask)
    {
        if (mask != 0u)
            fputs(", ", out);
        print_json_string(out, result->actions.descriptors[mask]);
        fprintf(out, ": %.17g", result->conditional_action_ev_chips[mask]);
    }
    fprintf(out, "},\n    \"conditional_action_ev_bb\": {");
    for (mask = 0u; mask < result->actions.count; ++mask)
    {
        if (mask != 0u)
            fputs(", ", out);
        print_json_string(out, result->actions.descriptors[mask]);
        fprintf(out, ": %.17g", result->conditional_action_ev_bb[mask]);
    }
    fprintf(out, "},\n    \"per_deal\": [\n");
    for (deal = 0u; deal < result->deal_result_count; ++deal)
    {
        const pe_plo4_flop_call_ev_deal_result_t *item =
            &result->deal_results[deal];
        fprintf(out, "      {\"live_cards\": [");
        for (seat = 0u; seat < result->live_seat_count; ++seat)
        {
            if (seat != 0u)
                fputs(", ", out);
            print_mask(out, item->live_cards[seat]);
        }
        fprintf(out, "], \"folded_cards\": ");
        print_mask(out, item->folded_cards);
        fprintf(out, ", \"weight\": %.17g, \"boards\": %u, \"outcome_counts\": [",
                item->weight, (unsigned)item->boards);
        for (mask = 0u; mask < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS; ++mask)
        {
            if (mask != 0u)
                fputs(", ", out);
            fprintf(out, "%u", (unsigned)item->outcome_counts[mask]);
        }
        fprintf(out, "]}%s\n", deal + 1u < result->deal_result_count ? ","
                                                                     : "");
    }
    fprintf(out, "    ]\n  }\n}\n");
}

int main(int argc, char **argv)
{
    option_t options[CLI_MAX_ARGS];
    int option_count = 0;
    int i;
    const char *text;
    pe_plo4_flop_call_ev_request_t request;
    pe_plo4_flop_call_ev_result_t result;
    pe_plo4_flop_call_ev_status_t status;
    cli_range_t ranges[PE_PLO4_FLOP_CALL_EV_MAX_SEATS];
    size_t range_count = 0u;
    cli_deals_t deals;
    pe_plo4_flop_call_ev_range_t range_views[PE_PLO4_FLOP_CALL_EV_MAX_SEATS];
    const char *action_texts[8];
    char actions_buffer[512];
    size_t action_count = 0u;
    const char *conditioning_text;
    const char *payoff_text;
    const char *mode_text;
    double value;
    int int_value;
    int live_count;

    if (argc < 2)
    {
        fprintf(stderr,
                "usage: pe-plo4-flop-call-ev --board <cards> --live <2|3> "
                "--actor <i> --folded <0|1> --pot <x> --contributions "
                "<c0,c1,...> --legal-actions <a,b> --conditioning <mode> "
                "--payoff <mode> --further-action <0|1> "
                "[--range <cards:weight>]... [--joint-deal <h0|h1[|hf]:weight>]... "
                "[--dead <cards>] [--big-blind <x>] [--rake-fraction <x>] "
                "[--rake-cap <x>]\n");
        return 2;
    }
    for (i = 1; i < argc; ++i)
    {
        if (strncmp(argv[i], "--", 2) != 0)
        {
            print_error(stdout, "invalid_argument");
            return 2;
        }
        if (i + 1 >= argc)
        {
            print_error(stdout, "invalid_argument");
            return 2;
        }
        if (option_count >= CLI_MAX_ARGS)
        {
            print_error(stdout, "invalid_argument");
            return 2;
        }
        options[option_count].name = argv[i] + 2;
        options[option_count].value = argv[++i];
        ++option_count;
    }

    memset(&request, 0, sizeof(request));
    request.version = PE_PLO4_FLOP_CALL_EV_VERSION_1;
    request.big_blind = 1.0;
    request.rake_fraction = 0.0;
    request.rake_cap = 0.0;
    request.has_folded_seat = 0u;
    request.further_action = 0u;
    request.payoff = PE_PLO4_FLOP_CALL_EV_PAYOFF_UNKNOWN;

    text = find_option(options, option_count, "board");
    if (text == NULL || parse_cards(text, &request.board) != 3)
    {
        print_error(stdout, "invalid_board");
        return 2;
    }
    text = find_option(options, option_count, "dead");
    if (text != NULL)
    {
        if (parse_cards(text, &request.dead) < 0)
        {
            print_error(stdout, "known_card_conflict");
            return 2;
        }
    }
    text = find_option(options, option_count, "live");
    if (text == NULL || parse_int_strict(text, &int_value) != 0 ||
        (int_value != 2 && int_value != 3))
    {
        print_error(stdout, "invalid_argument");
        return 2;
    }
    live_count = int_value;
    request.live_seat_count = (uint8_t)live_count;
    text = find_option(options, option_count, "actor");
    if (text == NULL || parse_int_strict(text, &int_value) != 0 ||
        int_value < 0 || int_value >= live_count)
    {
        print_error(stdout, "invalid_argument");
        return 2;
    }
    request.actor = (uint8_t)int_value;
    text = find_option(options, option_count, "folded");
    if (text == NULL || parse_int_strict(text, &int_value) != 0 ||
        (int_value != 0 && int_value != 1))
    {
        print_error(stdout, "invalid_argument");
        return 2;
    }
    request.has_folded_seat = (uint8_t)int_value;
    text = find_option(options, option_count, "pot");
    if (text == NULL || parse_double_strict(text, &request.pot) != 0)
    {
        print_error(stdout, "inconsistent_state");
        return 2;
    }
    text = find_option(options, option_count, "big-blind");
    if (text != NULL && parse_double_strict(text, &request.big_blind) != 0)
    {
        print_error(stdout, "inconsistent_state");
        return 2;
    }
    text = find_option(options, option_count, "rake-fraction");
    if (text != NULL && parse_double_strict(text, &request.rake_fraction) != 0)
    {
        print_error(stdout, "inconsistent_state");
        return 2;
    }
    text = find_option(options, option_count, "rake-cap");
    if (text != NULL && parse_double_strict(text, &request.rake_cap) != 0)
    {
        print_error(stdout, "inconsistent_state");
        return 2;
    }
    text = find_option(options, option_count, "contributions");
    if (text == NULL)
    {
        print_error(stdout, "inconsistent_state");
        return 2;
    }
    {
        char *copy = strdup(text);
        char *token;
        uint32_t index = 0u;
        if (copy == NULL)
        {
            print_error(stdout, "invalid_argument");
            return 2;
        }
        token = strtok(copy, ",");
        while (token != NULL)
        {
            if (index >= PE_PLO4_FLOP_CALL_EV_MAX_SEATS ||
                parse_double_strict(token, &value) != 0)
            {
                free(copy);
                print_error(stdout, "inconsistent_state");
                return 2;
            }
            request.contributions[index++] = value;
            token = strtok(NULL, ",");
        }
        free(copy);
        if (index !=
            (uint32_t)(live_count + (request.has_folded_seat ? 1 : 0)))
        {
            print_error(stdout, "inconsistent_state");
            return 2;
        }
    }

    text = find_option(options, option_count, "legal-actions");
    if (text == NULL)
    {
        print_error(stdout, "invalid_argument");
        return 2;
    }
    {
        char *token;
        size_t text_length = strlen(text);
        if (text_length >= sizeof(actions_buffer))
        {
            print_error(stdout, "invalid_argument");
            return 2;
        }
        memcpy(actions_buffer, text, text_length + 1u);
        token = strtok(actions_buffer, ",");
        while (token != NULL)
        {
            if (action_count >= 8u)
            {
                print_error(stdout, "invalid_argument");
                return 2;
            }
            action_texts[action_count++] = token;
            token = strtok(NULL, ",");
        }
        request.legal_actions = action_texts;
        request.legal_action_count = action_count;
    }
    conditioning_text = find_option(options, option_count, "conditioning");
    if (conditioning_text == NULL)
        request.conditioning = PE_PLO4_FLOP_CALL_EV_CONDITIONING_UNKNOWN;
    else if (strcmp(conditioning_text, "at_node_posterior") == 0)
        request.conditioning =
            PE_PLO4_FLOP_CALL_EV_CONDITIONING_AT_NODE_POSTERIOR;
    else if (strcmp(conditioning_text, "explicit_uniform_control") == 0)
        request.conditioning =
            PE_PLO4_FLOP_CALL_EV_CONDITIONING_EXPLICIT_UNIFORM_CONTROL;
    else if (strcmp(conditioning_text, "fixed_known") == 0)
        request.conditioning =
            PE_PLO4_FLOP_CALL_EV_CONDITIONING_FIXED_KNOWN;
    else
        request.conditioning = PE_PLO4_FLOP_CALL_EV_CONDITIONING_UNKNOWN;
    payoff_text = find_option(options, option_count, "payoff");
    if (payoff_text != NULL && strcmp(payoff_text, "high_only") == 0)
        request.payoff = PE_PLO4_FLOP_CALL_EV_PAYOFF_HIGH_ONLY;
    text = find_option(options, option_count, "further-action");
    if (text != NULL)
    {
        if (parse_int_strict(text, &int_value) != 0 ||
            (int_value != 0 && int_value != 1))
        {
            print_error(stdout, "further_action");
            return 2;
        }
        request.further_action = (uint8_t)int_value;
    }
    memset(range_views, 0, sizeof(range_views));

    memset(&deals, 0, sizeof(deals));
    for (i = 0; i < option_count; ++i)
    {
        if (strcmp(options[i].name, "range") == 0)
        {
            if (range_count >= PE_PLO4_FLOP_CALL_EV_MAX_SEATS ||
                parse_range(options[i].value, &ranges[range_count]) != 0)
            {
                print_error(stdout, "range_card_conflict");
                return 2;
            }
            ++range_count;
        }
        else if (strcmp(options[i].name, "joint-deal") == 0)
        {
            if (deals.count >= PE_PLO4_FLOP_CALL_EV_MAX_JOINT_DEALS ||
                parse_joint_deal(options[i].value, live_count,
                                 request.has_folded_seat,
                                 &deals.deals[deals.count]) != 0)
            {
                print_error(stdout, "range_card_conflict");
                return 2;
            }
            ++deals.count;
        }
    }
    mode_text = find_option(options, option_count, "input-mode");
    if (mode_text != NULL && strcmp(mode_text, "joint_deals") == 0)
        request.input_mode = PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS;
    else if (deals.count > 0u)
        request.input_mode = PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS;
    else
        request.input_mode = PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED;

    if (request.input_mode == PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS)
    {
        request.joint_deals = deals.deals;
        request.joint_deal_count = deals.count;
    }
    else
    {
        size_t expected_ranges =
            (size_t)live_count + (request.has_folded_seat ? 1u : 0u);
        size_t r;
        if (range_count != expected_ranges)
        {
            print_error(stdout, "range_card_conflict");
            return 2;
        }
        for (r = 0u; r < range_count; ++r)
        {
            range_views[r].combos = ranges[r].combos;
            range_views[r].count = ranges[r].count;
        }
        request.ranges = range_views;
    }

    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
    {
        print_error(stdout,
                    pe_plo4_flop_call_ev_status_reason(status));
        return 2;
    }
    print_result(stdout, &result);
    return 0;
}
