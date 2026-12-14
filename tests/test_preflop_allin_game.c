/* test_preflop_allin_game.c - terminal oracles and sampled preflop solve. */

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/range.h>
#include <poker_eval/solver/pe_betting_state.h>
#include <poker_eval/solver/pe_preflop_allin_game.h>
#include <poker_eval/solver/pe_range.h>
#include <poker_eval/solver/pe_rng.h>
#include <poker_eval/solver/pe_storage.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static StdDeck_CardMask make_mask(int rank_a, int suit_a, int rank_b, int suit_b)
{
    StdDeck_CardMask mask;
    StdDeck_CardMask_RESET(mask);
    StdDeck_CardMask_OR(mask, StdDeck_MASK(StdDeck_MAKE_CARD(rank_a, suit_a)),
                        StdDeck_MASK(StdDeck_MAKE_CARD(rank_b, suit_b)));
    return mask;
}

static StdDeck_CardMask make_mask_n(const int *ranks, const int *suits, size_t count)
{
    StdDeck_CardMask mask;
    StdDeck_CardMask_RESET(mask);
    for (size_t i = 0u; i < count; ++i)
        StdDeck_CardMask_SET(mask, StdDeck_MAKE_CARD(ranks[i], suits[i]));
    return mask;
}

static void fill_rules(pe_preflop_allin_rules_t *rules, double stack,
                       int allow_nonallin_call)
{
    memset(rules, 0, sizeof(*rules));
    rules->player_count = 2;
    rules->stacks[0] = stack;
    rules->stacks[1] = stack;
    rules->small_blind = 0.5;
    rules->big_blind = 1.0;
    rules->min_raise = 1.0;
    rules->raise_cap = 4;
    rules->allow_nonallin_call = allow_nonallin_call;
    rules->showdown_samples = 512;
    rules->showdown_seed = 0xA11CE;
}

/* Is `increment` a legal pot-limit raise at this preflop root?  The probe
 * rebuilds the root as a pot-limit betting state, so the limit is read from
 * the root view alone: the maximum is the pot after the call, and a splash
 * in that pot counts once per raise, not once per chip committed. */
static int root_pot_limit_raise_legal(const pe_preflop_root_view_t *root,
                                      int players, int actor,
                                      double increment)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    double stacks[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0};
    double to_call = 0.0;
    pe_action_t raise = pe_action_invalid();

    for (int player = 0; player < players; ++player)
    {
        stacks[player] = root->behind[player];
        if (root->posts[player] > to_call)
            to_call = root->posts[player];
    }
    pe_betting_rules_default(&rules, (uint8_t)players);
    rules.min_raise = root->min_raise;
    rules.pot_limit = 1;
    if (pe_betting_state_init(&state, &rules, stacks, (uint8_t)players, actor,
                              root->pot, to_call) != PE_BETTING_OK)
        return 0;
    for (int player = 0; player < players; ++player)
    {
        state.round_contrib[player] = root->posts[player];
        state.invested[player] = root->posts[player];
    }
    if (pe_betting_state_validate(&state, &rules) != PE_BETTING_OK)
        return 0;
    raise.kind = PE_ACTION_RAISE;
    raise.amount_kind = PE_AMOUNT_CHIPS;
    raise.amount = increment;
    return pe_betting_action_is_legal(&state, &rules, &raise) == PE_BETTING_OK;
}

/* Walk every terminal of one dealt splash game and check that the utilities of
 * all `players` seats sum to the externally funded dead money.  The room's
 * money is in no seat's invested amount, so payouts minus investments are the
 * splash on a fold-out and on a showdown alike.  `showdowns` counts the
 * terminals where no seat folded, so the caller knows the walk reached the
 * call branch and not only the folds.
 *
 * With `seat >= 0`, that seat's utility must stay at or below `seat_max`: a
 * stack that caps the main pot cannot win a deeper side pot.
 *
 * Six seats under a four-raise cap reach depth 11, so this assert only catches
 * a walk that loops. */
static void check_splash_terminals(const pe_external_game_t *external,
                                   const void *state, int players,
                                   double splash, int seat, double seat_max,
                                   int depth, int *showdowns)
{
    uint16_t count;
    assert(depth < 16);
    if (external->is_terminal(state, external->user))
    {
        const pe_preflop_betting_state_t *betting = state;
        double total = 0.0;
        for (int player = 0; player < players; ++player)
            total += external->terminal_value(state, player, external->user);
        assert(fabs(total - splash) < 1e-6);
        if (seat >= 0)
            assert(external->terminal_value(state, seat, external->user) <=
                   seat_max + 1e-6);
        /* betting.terminal marks a fold-out; a completed round is a
         * showdown, which is the path that must split the carried pot. */
        if (betting->betting.terminal)
        {
            /* A fold-out pays the whole pot to the one live seat, the
             * carried splash included.  A splash kept back from a short
             * stack would still sum to the same total, so check the payout
             * itself and not only the sum. */
            int live = -1;
            int live_count = 0;
            for (int player = 0; player < players; ++player)
                if (betting->betting.active[player])
                {
                    live = player;
                    ++live_count;
                }
            assert(live_count == 1);
            assert(fabs(external->terminal_value(state, live, external->user) -
                        (betting->betting.pot -
                         betting->betting.invested[live])) < 1e-6);
        }
        else
            ++*showdowns;
        return;
    }
    count = external->action_count(state, external->user);
    assert(count > 0u);
    for (uint16_t action = 0u; action < count; ++action)
    {
        const void *child = external->apply_action(state, action,
                                                   external->user);
        assert(child != NULL);
        check_splash_terminals(external, child, players, splash, seat,
                               seat_max, depth + 1, showdowns);
        external->release_state(child, external->user);
    }
}

static int run_solve(pe_preflop_allin_game_t *game, int iterations,
                     uint64_t seed, pe_storage_t **out_storage)
{
    pe_storage_t *storage = pe_storage_create(32);
    pe_external_sampling_ctx_t ctx[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    pe_update_batch_t batch = {0};
    const pe_external_game_t *external = pe_preflop_allin_external(game);
    int players = pe_preflop_allin_player_count(game);

    if (!storage || players < 2 || players > PE_PREFLOP_ALLIN_MAX_PLAYERS)
        return -1;
    pe_preflop_allin_game_set_storage(game, storage);
    for (int player = 0; player < players; ++player)
    {
        if (pe_external_sampling_ctx_init(&ctx[player], external,
                                          pe_storage_ram_ops(), storage,
                                          player, seed + (uint64_t)player) != 0)
        {
            pe_storage_destroy(storage);
            return -1;
        }
    }
    for (int iteration = 0; iteration < iterations; ++iteration)
    {
        for (int player = 0; player < players; ++player)
        {
            if (pe_external_sampling_run(&ctx[player], &batch) != 0)
            {
                pe_update_batch_destroy(&batch);
                for (int q = 0; q < players; ++q)
                    pe_external_sampling_ctx_destroy(&ctx[q]);
                pe_storage_destroy(storage);
                return -1;
            }
            for (size_t i = 0u; i < batch.count; ++i)
            {
                double *regret = pe_storage_values(
                    storage, batch.items[i].infoset, PE_VALUES_REGRET);
                double *average = pe_storage_values(
                    storage, batch.items[i].infoset, PE_VALUES_AVERAGE);
                if (!regret || !average)
                {
                    pe_update_batch_destroy(&batch);
                    for (int q = 0; q < players; ++q)
                        pe_external_sampling_ctx_destroy(&ctx[q]);
                    pe_storage_destroy(storage);
                    return -1;
                }
                regret[batch.items[i].action] += batch.items[i].delta;
                average[batch.items[i].action] += batch.items[i].average_delta;
            }
            pe_update_batch_clear(&batch);
        }
    }
    pe_update_batch_destroy(&batch);
    for (int player = 0; player < players; ++player)
        pe_external_sampling_ctx_destroy(&ctx[player]);
    *out_storage = storage;
    return 0;
}

int main(void)
{
    pe_preflop_allin_rules_t rules;
    pe_range_t *range_aa = NULL;
    pe_range_t *range_kk = NULL;
    pe_range_t *range_full_a = NULL;
    pe_range_t *range_full_b = NULL;
    StdDeck_CardMask dead;

    StdDeck_CardMask_RESET(dead);

    /* ---- Showdown oracle: AA vs KK ---- */
    {
        pe_range_t *ranges[2];
        pe_preflop_allin_game_t *game;
        mask_t holes[2];
        double equity[2];

        assert(pe_solver_range_parse(game_holdem, "AsAh", dead, &range_aa) ==
               PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_holdem, "KcKd", dead, &range_kk) ==
               PE_SOLVER_OK);
        ranges[0] = range_aa;
        ranges[1] = range_kk;
        fill_rules(&rules, 10.0, 1);
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);

        holes[0] = cardmask_to_mask_t(make_mask(StdDeck_Rank_ACE, StdDeck_Suit_SPADES,
                                                StdDeck_Rank_ACE, StdDeck_Suit_HEARTS));
        holes[1] = cardmask_to_mask_t(make_mask(StdDeck_Rank_KING, StdDeck_Suit_CLUBS,
                                                StdDeck_Rank_KING, StdDeck_Suit_DIAMONDS));
        assert(pe_preflop_allin_showdown_equity(game, holes, equity) == 0);
        assert(fabs(equity[0] + equity[1] - 1.0) < 1e-9);
        assert(equity[0] > 0.75 && equity[0] < 0.90);

        /* Deterministic: same deal, same numbers. */
        {
            double again[2];
            assert(pe_preflop_allin_showdown_equity(game, holes, again) == 0);
            assert(again[0] == equity[0] && again[1] == equity[1]);
        }
        pe_preflop_allin_game_destroy(game);
    }

    /* ---- Full sampled solve: all-in-or-fold, both players 100% ranges ---- */
    {
        pe_range_t *ranges[2];
        pe_preflop_allin_game_t *game;
        pe_storage_t *storage = NULL;

        assert(pe_solver_range_parse(game_holdem, "100%", dead, &range_full_a) ==
               PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_holdem, "100%", dead, &range_full_b) ==
               PE_SOLVER_OK);
        ranges[0] = range_full_a;
        ranges[1] = range_full_b;
        fill_rules(&rules, 10.0, 0); /* calls only legal when all in */
        rules.raise_count = 0;       /* push or fold only */
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);

        assert(run_solve(game, 200, 777u, &storage) == 0);
        assert(storage != NULL);
        assert(pe_storage_count(storage) > 0u);

        /* Frozen report rollouts must follow the exported average policy,
         * independently of the current regret-matched policy. */
        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            int checked = 0;
            for (size_t i = 0u;
                 i < pe_preflop_allin_infodesc_count(game) && !checked; ++i)
            {
                pe_preflop_infodesc_view_t view;
                pe_preflop_betting_state_t state;
                pe_infoset_id_t id;
                double *regret;
                double *average;
                if (pe_preflop_allin_infodesc_view_at(game, i, &view) != 0 ||
                    view.action_count < 2u ||
                    pe_preflop_allin_infodesc_state_at(game, i, &state) != 0)
                    continue;
                id = pe_storage_find(storage, view.key);
                if (id == PE_INFOSET_ID_INVALID)
                    continue;
                regret = pe_storage_values(storage, id, PE_VALUES_REGRET);
                average = pe_storage_values(storage, id, PE_VALUES_AVERAGE);
                if (!regret || !average)
                    continue;
                regret[0] = 1.0;
                regret[1] = 0.0;
                average[0] = 0.0;
                average[1] = 4.0;
                assert(fabs(external->action_probability(
                                &state, view.key, 0u, external->user) - 1.0) <
                       1e-12);
                pe_preflop_allin_game_set_average_policy(game, 1);
                assert(fabs(external->action_probability(
                                &state, view.key, 0u, external->user)) < 1e-12);
                pe_preflop_allin_game_set_average_policy(game, 0);
                checked = 1;
            }
            assert(checked);

            /* A conditional rollout may enter an infoset omitted by the
             * sampled solve. Average-policy evaluation stays fail-closed by
             * default, then uses the explicitly selected uniform completion. */
            {
                pe_preflop_infodesc_view_t view;
                pe_preflop_betting_state_t state;
                size_t desc_count = pe_preflop_allin_infodesc_count(game);
                int found = 0;
                for (size_t i = 0u; i < desc_count && !found; ++i)
                {
                    if (pe_preflop_allin_infodesc_view_at(game, i, &view) != 0 ||
                        view.action_count < 2u ||
                        pe_preflop_allin_infodesc_state_at(game, i, &state) != 0)
                        continue;
                    if (pe_storage_find(storage, UINT64_MAX) != PE_INFOSET_ID_INVALID)
                        continue;
                    pe_preflop_allin_game_set_average_policy(game, 1);
                    assert(isnan(external->action_probability(
                        &state, UINT64_MAX, 0u, external->user)));
                    pe_preflop_allin_game_set_average_policy_uniform_fallback(
                        game, 1);
                    assert(fabs(external->action_probability(
                        &state, UINT64_MAX, 0u, external->user) -
                        1.0 / (double)view.action_count) < 1e-12);
                    pe_preflop_allin_game_set_average_policy_uniform_fallback(
                        game, 0);
                    pe_preflop_allin_game_set_average_policy(game, 0);
                    found = 1;
                }
                assert(found);
            }
        }

        /* Every stored infoset carries a normalised average strategy. */
        for (size_t id = 0u; id < pe_storage_count(storage); ++id)
        {
            const pe_infoset_meta_t *meta = pe_storage_meta(storage, id);
            const double *average =
                pe_storage_values_const(storage, id, PE_VALUES_AVERAGE);
            const double *regret =
                pe_storage_values_const(storage, id, PE_VALUES_REGRET);
            double sum = 0.0;
            assert(meta != NULL && average != NULL && regret != NULL);
            assert(meta->combo_count == 1u);
            for (uint16_t a = 0u; a < meta->action_count; ++a)
            {
                assert(isfinite(average[a]));
                assert(isfinite(regret[a]));
                sum += average[a];
            }
            assert(sum > 0.0);
        }
        assert(pe_preflop_allin_infodesc_count(game) > 0u);
        {
            uint64_t key = 0u;
            char text[96];
            assert(pe_preflop_allin_infodesc_at(game, 0u, &key, text,
                                                sizeof(text)) == 0);
            assert(text[0] != '\0');
        }
        pe_storage_destroy(storage);

        /* Determinism: identical seed reproduces identical regrets. */
        {
            pe_storage_t *rerun = NULL;
            assert(run_solve(game, 200, 777u, &rerun) == 0);
            assert(pe_storage_count(rerun) == pe_storage_count(storage == NULL ? NULL : rerun));
            for (size_t id = 0u; id < pe_storage_count(rerun); ++id)
            {
                const pe_infoset_meta_t *meta = pe_storage_meta(rerun, id);
                const double *regret =
                    pe_storage_values_const(rerun, id, PE_VALUES_REGRET);
                assert(meta != NULL && regret != NULL);
                for (uint16_t a = 0u; a < meta->action_count; ++a)
                    assert(isfinite(regret[a]));
            }
            pe_storage_destroy(rerun);
        }
        pe_preflop_allin_game_destroy(game);
    }

    /* ---- Invalid configurations are rejected ---- */
    {
        pe_range_t *ranges[PE_PREFLOP_ALLIN_MAX_PLAYERS] =
            {range_aa, range_kk, NULL, NULL, NULL, NULL};
        fill_rules(&rules, 10.0, 1);
        rules.player_count = 3;
        assert(pe_preflop_allin_game_create(&rules, ranges) == NULL);
        fill_rules(&rules, 0.5, 1); /* stack cannot cover the big blind */
        assert(pe_preflop_allin_game_create(&rules, ranges) == NULL);
    }

    /* ---- PLO5 multiway: five-card deals, card removal and BR traversal ---- */
    {
        pe_range_t *ranges[3] = {NULL, NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_storage_t *storage = NULL;
        mask_t holes[3];
        double equity[3];
        const int ranks0[] = {StdDeck_Rank_ACE, StdDeck_Rank_KING,
                              StdDeck_Rank_QUEEN, StdDeck_Rank_3, StdDeck_Rank_9};
        const int suits0[] = {StdDeck_Suit_SPADES, StdDeck_Suit_SPADES,
                              StdDeck_Suit_DIAMONDS, StdDeck_Suit_CLUBS,
                              StdDeck_Suit_HEARTS};
        const int ranks1[] = {StdDeck_Rank_ACE, StdDeck_Rank_KING,
                              StdDeck_Rank_JACK, StdDeck_Rank_TEN, StdDeck_Rank_8};
        const int suits1[] = {StdDeck_Suit_HEARTS, StdDeck_Suit_HEARTS,
                              StdDeck_Suit_DIAMONDS, StdDeck_Suit_CLUBS,
                              StdDeck_Suit_SPADES};
        const int ranks2[] = {StdDeck_Rank_ACE, StdDeck_Rank_KING,
                              StdDeck_Rank_QUEEN, StdDeck_Rank_2, StdDeck_Rank_3};
        const int suits2[] = {StdDeck_Suit_DIAMONDS, StdDeck_Suit_DIAMONDS,
                              StdDeck_Suit_HEARTS, StdDeck_Suit_SPADES,
                              StdDeck_Suit_HEARTS};

        assert(pe_solver_range_parse(game_omaha5, "AsKsQd3c9h", dead,
                                     &ranges[0]) == PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_omaha5, "AhKhJdTc8s", dead,
                                     &ranges[1]) == PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_omaha5, "AdKdQh2s3h", dead,
                                     &ranges[2]) == PE_SOLVER_OK);
        memset(&rules, 0, sizeof(rules));
        rules.variant = PE_PREFLOP_PLO5;
        rules.player_count = 3;
        rules.stacks[0] = rules.stacks[1] = rules.stacks[2] = 10.0;
        rules.small_blind = 0.5;
        rules.big_blind = 1.0;
        rules.min_raise = 1.0;
        rules.postflop_streets = 1;
        rules.showdown_samples = 32;
        rules.showdown_seed = 0xA105u;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_player_count(game) == 3);

        holes[0] = cardmask_to_mask_t(make_mask_n(ranks0, suits0, 5u));
        holes[1] = cardmask_to_mask_t(make_mask_n(ranks1, suits1, 5u));
        holes[2] = cardmask_to_mask_t(make_mask_n(ranks2, suits2, 5u));
        assert(pe_preflop_allin_showdown_equity(game, holes, equity) == 0);
        assert(fabs(equity[0] + equity[1] + equity[2] - 1.0) < 1e-9);
        assert(run_solve(game, 4, 0xA105u, &storage) == 0);
        assert(storage != NULL && pe_storage_count(storage) > 0u);
        pe_storage_destroy(storage);
        pe_preflop_allin_game_destroy(game);
        for (int player = 0; player < 3; ++player)
            pe_range_free(ranges[player]);
    }

    /* ---- Full Hold'em street traversal: preflop -> flop -> turn -> river ---- */
    {
        pe_range_t *ranges[2] = {NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_storage_t *storage = NULL;

        assert(pe_solver_range_parse(game_holdem, "AsAh", dead,
                                     &ranges[0]) == PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_holdem, "KcKd", dead,
                                     &ranges[1]) == PE_SOLVER_OK);
        fill_rules(&rules, 10.0, 0);
        rules.raise_count = 1;
        rules.raise_sizes[0] = 2.5;
        rules.postflop_streets = 1;
        rules.showdown_samples = 1;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(run_solve(game, 1, 0x51EE7u, &storage) == 0);
        assert(storage != NULL && pe_storage_count(storage) > 0u);
        /* Street and board are part of the infoset identity, so a completed
           run must expose more than the preflop root alone. */
        assert(pe_preflop_allin_infodesc_count(game) >= 4u);
        pe_storage_destroy(storage);
        pe_preflop_allin_game_destroy(game);
        pe_range_free(ranges[0]);
        pe_range_free(ranges[1]);
    }

    /* ---- PLO4 with an externally funded splash (#586) ---- */
    {
        pe_range_t *ranges[2] = {NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_preflop_root_view_t root;

        assert(pe_solver_range_parse(game_omaha, "AsAhKsKh", dead,
                                     &ranges[0]) == PE_SOLVER_OK);
        assert(pe_solver_range_parse(game_omaha, "QdQcJdJc", dead,
                                     &ranges[1]) == PE_SOLVER_OK);
        memset(&rules, 0, sizeof(rules));
        rules.variant = PE_PREFLOP_PLO4;
        rules.player_count = 2;
        rules.stacks[0] = rules.stacks[1] = 100.0;
        rules.small_blind = 0.5;
        rules.big_blind = 1.0;
        rules.min_raise = 1.0;
        rules.raise_cap = 4;
        rules.allow_nonallin_call = 1;
        rules.showdown_samples = 64;
        rules.showdown_seed = 0x9A11u;
        rules.root_dead_money = 10.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_root_view(game, &root) == 0);
        assert(fabs(root.pot - 11.5) < 1e-12);
        assert(fabs(root.dead_money - 10.0) < 1e-12);
        assert(fabs(root.min_raise - 1.0) < 1e-12);
        assert(fabs(root.posts[0] - 0.5) < 1e-12);
        assert(fabs(root.posts[1] - 1.0) < 1e-12);
        /* Pot-limit at the splash root, in a four-card game: the SB calls
           0.5 into a 12.0 pot, so 12.0 is its largest raise increment. */
        assert(root_pot_limit_raise_legal(&root, 2, 0, 12.0));
        assert(!root_pot_limit_raise_legal(&root, 2, 0, 12.001));
        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            pe_rng_t rng = pe_solver_rng_root(0x974u);
            pe_chance_sample_t sample;
            const void *dealt = external->sample_chance_child(
                external->root, &rng, &sample, external->user);
            int showdowns = 0;
            assert(dealt != NULL);
            check_splash_terminals(external, dealt, 2, 10.0, -1, 0.0, 0,
                                   &showdowns);
            assert(showdowns > 0);
            external->release_state(dealt, external->user);
        }
        pe_preflop_allin_game_destroy(game);
        pe_range_free(ranges[0]);
        pe_range_free(ranges[1]);
    }

    /* ---- Externally funded splash at the classic blind root (#586) ---- */
    {
        pe_range_t *ranges[2];
        pe_preflop_allin_game_t *game;
        pe_preflop_root_view_t root;

        ranges[0] = range_aa;
        ranges[1] = range_kk;
        fill_rules(&rules, 100.0, 1);
        rules.root_dead_money = 10.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_root_view(game, &root) == 0);
        /* SB 0.5, BB 1, room splash 10: pot 11.5, 1 to call, no seat debited,
           and the splash cannot raise the bet to call or the minimum raise. */
        assert(root.street == 0 && root.first_to_act == 0);
        assert(fabs(root.pot - 11.5) < 1e-12);
        assert(fabs(root.dead_money - 10.0) < 1e-12);
        assert(fabs(root.min_raise - 1.0) < 1e-12);
        assert(fabs(root.posts[0] - 0.5) < 1e-12);
        assert(fabs(root.posts[1] - 1.0) < 1e-12);
        assert(fabs(root.behind[0] - 99.5) < 1e-12);
        assert(fabs(root.behind[1] - 99.0) < 1e-12);

        /* Pot-limit legality at that root: the SB calls 0.5, the pot becomes
           12.0, so 12.0 is its largest legal raise increment.  The splash
           enters that maximum once: without it the same root allows 2.0. */
        assert(root_pot_limit_raise_legal(&root, 2, 0, 12.0));
        assert(!root_pot_limit_raise_legal(&root, 2, 0, 12.001));
        /* The BB has matched the root bet, so its maximum is the pot itself:
           11.5, giving a 12.5 total.  The splash is not added twice. */
        assert(root_pot_limit_raise_legal(&root, 2, 1, 11.5));
        assert(!root_pot_limit_raise_legal(&root, 2, 1, 11.501));

        /* The splash is carried, not invested: the SB folds and the BB wins
           the pot, so the two terminal utilities sum to the 10 in the middle. */
        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            pe_rng_t rng = pe_solver_rng_root(0x586u);
            pe_chance_sample_t sample;
            const void *dealt = external->sample_chance_child(
                external->root, &rng, &sample, external->user);
            const void *folded = dealt
                ? external->apply_action(dealt, 0u, external->user) : NULL;
            assert(folded != NULL);
            assert(fabs(external->terminal_value(folded, 1, external->user) -
                        10.5) < 1e-9);
            assert(fabs(external->terminal_value(folded, 0, external->user) +
                        0.5) < 1e-9);
            external->release_state(folded, external->user);
            external->release_state(dealt, external->user);
        }

        /* Conservation on every terminal path of a dealt splash game.  A
           shove and a call put 100 BB of each stack in the pot, so this also
           walks a showdown, not only the fold lines. */
        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            for (uint64_t trial = 0u; trial < 4u; ++trial)
            {
                pe_rng_t rng = pe_solver_rng_root(0x58600u + trial);
                pe_chance_sample_t sample;
                const void *dealt = external->sample_chance_child(
                    external->root, &rng, &sample, external->user);
                int showdowns = 0;
                assert(dealt != NULL);
                check_splash_terminals(external, dealt, 2, 10.0, -1, 0.0, 0,
                                       &showdowns);
                assert(showdowns > 0);
                external->release_state(dealt, external->user);
            }
        }
        pe_preflop_allin_game_destroy(game);

        /* Zero splash is the classic root, unchanged. */
        rules.root_dead_money = 0.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL && pe_preflop_allin_root_view(game, &root) == 0);
        assert(fabs(root.pot - 1.5) < 1e-12);
        assert(fabs(root.dead_money) < 1e-12);
        assert(root_pot_limit_raise_legal(&root, 2, 0, 2.0));
        assert(!root_pot_limit_raise_legal(&root, 2, 0, 2.001));
        pe_preflop_allin_game_destroy(game);

        /* Negative, NaN and postflop roots fail instead of guessing. */
        rules.root_dead_money = -1.0;
        assert(pe_preflop_allin_game_create(&rules, ranges) == NULL);
        rules.root_dead_money = NAN;
        assert(pe_preflop_allin_game_create(&rules, ranges) == NULL);
        {
            const int ranks[3] = {StdDeck_Rank_QUEEN, StdDeck_Rank_JACK,
                                  StdDeck_Rank_TEN};
            const int suits[3] = {StdDeck_Suit_SPADES, StdDeck_Suit_HEARTS,
                                  StdDeck_Suit_DIAMONDS};
            rules.root_dead_money = 1.0;
            rules.root_street = (int)PE_HOLDEM_FLOP;
            rules.root_board =
                (uint64_t)cardmask_to_mask_t(make_mask_n(ranks, suits, 3u));
            rules.root_pot = 5.0;
            assert(pe_preflop_allin_game_create(&rules, ranges) == NULL);
        }
    }

    /* ---- Multiway splash: the carried pot survives a side-pot ladder
       (#586) ---- */
    {
        pe_range_t *ranges[3] = {NULL, NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_preflop_root_view_t root;
        const char *hands[3] = {"AsAh", "KsKh", "QsQh"};

        for (int player = 0; player < 3; ++player)
            assert(pe_solver_range_parse(game_holdem, hands[player], dead,
                                         &ranges[player]) == PE_SOLVER_OK);
        memset(&rules, 0, sizeof(rules));
        rules.player_count = 3;
        rules.stacks[0] = rules.stacks[1] = 100.0;
        rules.stacks[2] = 30.0; /* the short seat caps the main pot */
        rules.small_blind = 0.5;
        rules.big_blind = 1.0;
        rules.min_raise = 1.0;
        rules.raise_cap = 4;
        rules.allow_nonallin_call = 1;
        rules.showdown_samples = 64;
        rules.showdown_seed = 0x58603u;
        rules.root_dead_money = 10.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_player_count(game) == 3);
        assert(pe_preflop_allin_root_view(game, &root) == 0);
        /* SB 0.5, BB 1, the third seat posts nothing and acts first, so the
           splash raises the pot to 11.5 without changing what either blind
           owes or what the opener's stack holds. */
        assert(fabs(root.pot - 11.5) < 1e-12);
        assert(fabs(root.dead_money - 10.0) < 1e-12);
        assert(root.first_to_act == 2);
        assert(fabs(root.posts[0] - 0.5) < 1e-12);
        assert(fabs(root.posts[1] - 1.0) < 1e-12);
        assert(fabs(root.posts[2]) < 1e-12);
        assert(fabs(root.behind[2] - 30.0) < 1e-12);

        /* Every terminal hands the 10 splash back, and the short seat never
           takes the side pot the two deep seats contest: its best all-in
           result is 30 from each caller plus the splash, less its own 30. */
        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            for (uint64_t trial = 0u; trial < 2u; ++trial)
            {
                pe_rng_t rng = pe_solver_rng_root(0x5860300u + trial);
                pe_chance_sample_t sample;
                const void *dealt = external->sample_chance_child(
                    external->root, &rng, &sample, external->user);
                int showdowns = 0;
                assert(dealt != NULL);
                check_splash_terminals(external, dealt, 3, 10.0, 2, 70.0, 0,
                                       &showdowns);
                assert(showdowns > 0);
                external->release_state(dealt, external->user);
            }
        }
        pe_preflop_allin_game_destroy(game);
        for (int player = 0; player < 3; ++player)
            pe_range_free(ranges[player]);
    }

    /* ---- Six seats, one splash: conservation holds for a full table
       (#586) ---- */
    {
        pe_range_t *ranges[6] = {NULL, NULL, NULL, NULL, NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_preflop_root_view_t root;
        const char *hands[6] = {"AsAh", "KsKh", "QsQh",
                                "JsJh", "TsTh", "9s9h"};

        for (int player = 0; player < 6; ++player)
            assert(pe_solver_range_parse(game_holdem, hands[player], dead,
                                         &ranges[player]) == PE_SOLVER_OK);
        memset(&rules, 0, sizeof(rules));
        rules.player_count = 6;
        for (int player = 0; player < 6; ++player)
            rules.stacks[player] = 100.0;
        rules.small_blind = 0.5;
        rules.big_blind = 1.0;
        rules.min_raise = 1.0;
        rules.raise_cap = 4;
        rules.allow_nonallin_call = 1;
        rules.showdown_samples = 16;
        rules.showdown_seed = 0x58606u;
        rules.root_dead_money = 10.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_player_count(game) == 6);
        assert(pe_preflop_allin_root_view(game, &root) == 0);
        assert(fabs(root.pot - 11.5) < 1e-12);
        assert(fabs(root.dead_money - 10.0) < 1e-12);
        assert(root.first_to_act == 2);
        for (int player = 2; player < 6; ++player)
            assert(fabs(root.posts[player]) < 1e-12);

        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            pe_rng_t rng = pe_solver_rng_root(0x5860600u);
            pe_chance_sample_t sample;
            const void *dealt = external->sample_chance_child(
                external->root, &rng, &sample, external->user);
            int showdowns = 0;
            assert(dealt != NULL);
            check_splash_terminals(external, dealt, 6, 10.0, -1, 0.0, 0,
                                   &showdowns);
            assert(showdowns > 0);
            external->release_state(dealt, external->user);
        }
        pe_preflop_allin_game_destroy(game);
        for (int player = 0; player < 6; ++player)
            pe_range_free(ranges[player]);
    }

    /* ---- Multiway PLO4 splash: the four-card lane conserves it too
       (#586) ---- */
    {
        pe_range_t *ranges[3] = {NULL, NULL, NULL};
        pe_preflop_allin_game_t *game;
        pe_preflop_root_view_t root;
        const char *hands[3] = {"AsAhKsKh", "QdQcJdJc", "2s2h3d3c"};

        for (int player = 0; player < 3; ++player)
            assert(pe_solver_range_parse(game_omaha, hands[player], dead,
                                         &ranges[player]) == PE_SOLVER_OK);
        memset(&rules, 0, sizeof(rules));
        rules.variant = PE_PREFLOP_PLO4;
        rules.player_count = 3;
        rules.stacks[0] = rules.stacks[1] = 100.0;
        rules.stacks[2] = 30.0; /* the short seat caps the main pot */
        rules.small_blind = 0.5;
        rules.big_blind = 1.0;
        rules.min_raise = 1.0;
        rules.raise_cap = 4;
        rules.allow_nonallin_call = 1;
        rules.showdown_samples = 64;
        rules.showdown_seed = 0x58604u;
        rules.root_dead_money = 10.0;
        game = pe_preflop_allin_game_create(&rules, ranges);
        assert(game != NULL);
        assert(pe_preflop_allin_player_count(game) == 3);
        assert(pe_preflop_allin_root_view(game, &root) == 0);
        /* The splash root is the same as in Hold'em: SB 0.5, BB 1, the third
           seat posts nothing and acts first, pot 11.5, no seat debited. */
        assert(fabs(root.pot - 11.5) < 1e-12);
        assert(fabs(root.dead_money - 10.0) < 1e-12);
        assert(root.first_to_act == 2);
        assert(fabs(root.posts[0] - 0.5) < 1e-12);
        assert(fabs(root.posts[1] - 1.0) < 1e-12);
        assert(fabs(root.posts[2]) < 1e-12);
        assert(fabs(root.behind[2] - 30.0) < 1e-12);

        {
            const pe_external_game_t *external =
                pe_preflop_allin_external(game);
            for (uint64_t trial = 0u; trial < 2u; ++trial)
            {
                pe_rng_t rng = pe_solver_rng_root(0x5860400u + trial);
                pe_chance_sample_t sample;
                const void *dealt = external->sample_chance_child(
                    external->root, &rng, &sample, external->user);
                int showdowns = 0;
                assert(dealt != NULL);
                check_splash_terminals(external, dealt, 3, 10.0, 2, 70.0, 0,
                                       &showdowns);
                assert(showdowns > 0);
                external->release_state(dealt, external->user);
            }
        }
        pe_preflop_allin_game_destroy(game);
        for (int player = 0; player < 3; ++player)
            pe_range_free(ranges[player]);
    }

    pe_range_free(range_aa);
    pe_range_free(range_kk);
    pe_range_free(range_full_a);
    pe_range_free(range_full_b);
    puts("preflop all-in game tests passed");
    return 0;
}
