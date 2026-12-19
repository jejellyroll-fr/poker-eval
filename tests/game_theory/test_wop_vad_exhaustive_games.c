/*
 * Exhaustive game-tree checks for the experimental WOP-CFR and VAD-CFR
 * presets. The game descriptions and policy-value enumerator live in this
 * test adapter; production remains behind the existing vector-game port.
 */

#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

#define CHECK(condition, ...)                                              \
    do                                                                     \
    {                                                                      \
        if (!(condition))                                                  \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                                 \
            fputc('\n', stderr);                                           \
            failures++;                                                    \
        }                                                                  \
    } while (0)

typedef enum
{
    EXHAUSTIVE_KUHN = 0,
    EXHAUSTIVE_LEDUC = 1,
    EXHAUSTIVE_KUHN_MULTIWAY = 2,
    EXHAUSTIVE_LEDUC_MULTIWAY = 3
} exhaustive_game_kind_t;

typedef struct
{
    uint64_t key;
    uint32_t index;
} exhaustive_strategy_entry_t;

typedef struct
{
    exhaustive_game_kind_t kind;
    const pe_solver_t *solver;
    uint8_t players;
    exhaustive_strategy_entry_t *strategy;
    size_t strategy_count;
} exhaustive_game_user_t;

#define EXHAUSTIVE_ROOT_KEY UINT64_MAX

/* OpenSpiel-compatible N-player Kuhn, held in the test game adapter only. */
enum
{
    KUHN_MP_MAX_PLAYERS = 4,
    KUHN_MP_CARD_SHIFT = 3,
    KUHN_MP_HISTORY_SHIFT = 16,
    KUHN_MP_COUNT_SHIFT = 24,
    KUHN_MP_DEALT_SHIFT = 27,
    KUHN_MP_PLAYERS_SHIFT = 28
};

#define KUHN_MP_INFOSET_MARK (UINT64_C(1) << 60)

static int kuhn_mp_players(uint64_t key)
{
    return (int)((key >> KUHN_MP_PLAYERS_SHIFT) & 7u);
}

static int kuhn_mp_count(uint64_t key)
{
    return (int)((key >> KUHN_MP_COUNT_SHIFT) & 7u);
}

static int kuhn_mp_action(uint64_t key, int index)
{
    return (int)((key >> (KUHN_MP_HISTORY_SHIFT + index)) & 1u);
}

static int kuhn_mp_card(uint64_t key, int player)
{
    return (int)((key >> (KUHN_MP_CARD_SHIFT * player)) & 7u);
}

static int kuhn_mp_first_bettor(uint64_t key)
{
    const int count = kuhn_mp_count(key);
    for (int index = 0; index < count; ++index)
        if (kuhn_mp_action(key, index) != 0)
            return index;
    return -1;
}

static int kuhn_mp_terminal(uint64_t key)
{
    if (((key >> KUHN_MP_DEALT_SHIFT) & 1u) == 0u)
        return 0;
    const int players = kuhn_mp_players(key);
    const int count = kuhn_mp_count(key);
    const int bettor = kuhn_mp_first_bettor(key);
    return bettor < 0 ? count == players : count == players + bettor;
}

static uint64_t kuhn_mp_apply_action(uint64_t key, uint16_t action)
{
    const int count = kuhn_mp_count(key);
    if (action > 1u || kuhn_mp_terminal(key) || count >= 2 * KUHN_MP_MAX_PLAYERS - 1)
        return 0u;
    if (action != 0u)
        key |= UINT64_C(1) << (KUHN_MP_HISTORY_SHIFT + count);
    key &= ~(UINT64_C(7) << KUHN_MP_COUNT_SHIFT);
    key |= (uint64_t)(count + 1) << KUHN_MP_COUNT_SHIFT;
    return key;
}

static uint64_t kuhn_mp_apply_chance(int players, int outcome)
{
    int deck[KUHN_MP_MAX_PLAYERS + 1] = {0, 1, 2, 3, 4};
    int code = outcome;
    uint64_t dealt = (UINT64_C(1) << KUHN_MP_DEALT_SHIFT) |
                     ((uint64_t)players << KUHN_MP_PLAYERS_SHIFT);
    for (int player = 0; player < players; ++player)
    {
        const int remaining = players + 1 - player;
        const int selected = code % remaining;
        code /= remaining;
        dealt |= (uint64_t)deck[selected] << (KUHN_MP_CARD_SHIFT * player);
        for (int index = selected; index + 1 < remaining; ++index)
            deck[index] = deck[index + 1];
    }
    return dealt;
}

static double kuhn_mp_utility(uint64_t key, int player)
{
    const int players = kuhn_mp_players(key);
    const int bettor = kuhn_mp_first_bettor(key);
    int contribution[KUHN_MP_MAX_PLAYERS] = {1, 1, 1, 1};
    int active[KUHN_MP_MAX_PLAYERS] = {1, 1, 1, 1};
    int winner = -1;
    int winning_card = -1;
    int pot = 0;

    if (bettor >= 0)
    {
        memset(active, 0, sizeof(active));
        for (int index = bettor; index < kuhn_mp_count(key); ++index)
        {
            const int actor = index % players;
            active[actor] = kuhn_mp_action(key, index);
            if (active[actor])
                contribution[actor] = 2;
        }
    }
    for (int p = 0; p < players; ++p)
    {
        pot += contribution[p];
        if (active[p] && kuhn_mp_card(key, p) > winning_card)
        {
            winning_card = kuhn_mp_card(key, p);
            winner = p;
        }
    }
    return player == winner ? (double)(pot - contribution[player]) :
                              -(double)contribution[player];
}

static uint64_t kuhn_mp_infoset(uint64_t key)
{
    const int players = kuhn_mp_players(key);
    const int count = kuhn_mp_count(key);
    const int player = count % players;
    const uint64_t history =
        (key >> KUHN_MP_HISTORY_SHIFT) &
        ((UINT64_C(1) << (2 * players - 1)) - UINT64_C(1));
    return KUHN_MP_INFOSET_MARK | ((uint64_t)players << 56) |
           ((uint64_t)player << 52) |
           ((uint64_t)kuhn_mp_card(key, player) << 48) |
           ((uint64_t)count << 8) | history;
}

/* Kuhn: J=0 < Q=1 < K=2; phase bits match the independent legacy fixture. */
enum
{
    KUHN_ROOT = 0,
    KUHN_P2_CHECK = 1,
    KUHN_P1_RESPONSE = 2,
    KUHN_P2_RESPONSE = 3,
    KUHN_TERMINAL = 4
};

static uint64_t kuhn_state(int p0, int p1, int phase, int last)
{
    return (uint64_t)(p0 & 3) | ((uint64_t)(p1 & 3) << 2) |
           ((uint64_t)(phase & 7) << 4) | ((uint64_t)(last & 3) << 7);
}

static void kuhn_decode(uint64_t key, int *p0, int *p1, int *phase, int *last)
{
    *p0 = (int)(key & 3u);
    *p1 = (int)((key >> 2) & 3u);
    *phase = (int)((key >> 4) & 7u);
    *last = (int)((key >> 7) & 3u);
}

static double kuhn_utility_p0(uint64_t key)
{
    int p0, p1, phase, last;
    kuhn_decode(key, &p0, &p1, &phase, &last);
    if (phase == KUHN_TERMINAL + KUHN_P2_CHECK)
        return p0 > p1 ? 1.0 : -1.0;
    if (phase == KUHN_TERMINAL + KUHN_P1_RESPONSE)
        return last == 0 ? -1.0 : (p0 > p1 ? 2.0 : -2.0);
    if (phase == KUHN_TERMINAL + KUHN_P2_RESPONSE)
        return last == 0 ? 1.0 : (p0 > p1 ? 2.0 : -2.0);
    return 0.0;
}

static uint64_t kuhn_step(uint64_t key, uint16_t action)
{
    int p0, p1, phase, last;
    kuhn_decode(key, &p0, &p1, &phase, &last);
    switch (phase)
    {
    case KUHN_ROOT:
        return kuhn_state(p0, p1, action == 0u ? KUHN_P2_CHECK :
                          KUHN_P2_RESPONSE, action);
    case KUHN_P2_CHECK:
        return kuhn_state(p0, p1, action == 0u
                          ? KUHN_TERMINAL + KUHN_P2_CHECK
                          : KUHN_P1_RESPONSE, action);
    case KUHN_P1_RESPONSE:
        return kuhn_state(p0, p1, KUHN_TERMINAL + KUHN_P1_RESPONSE, action);
    case KUHN_P2_RESPONSE:
        return kuhn_state(p0, p1, KUHN_TERMINAL + KUHN_P2_RESPONSE, action);
    default:
        return key;
    }
}

/* OpenSpiel-compatible N-player Leduc (2 or 3 players), test adapter only.
 * Mirrors open_spiel/games/leduc_poker/leduc_poker.cc defaults: a deck of
 * (players + 1) ranks x 2 suits, ante 1, raise sizes 2 (round 1) and 4
 * (round 2), at most two raises per round, and fold/call/raise actions. The
 * game stays in this test adapter; production remains behind the vector port. */
typedef enum
{
    LEDUC_PHASE_R1 = 0,
    LEDUC_PHASE_PUBLIC = 1,
    LEDUC_PHASE_R2 = 2,
    LEDUC_PHASE_TERMINAL = 3
} leduc_phase_t;

enum
{
    LEDUC_MP_MAX_PLAYERS = 3,
    LEDUC_MP_MAX_BETS = 7
};

typedef struct
{
    int card[LEDUC_MP_MAX_PLAYERS];
    int public_card;
    int phase;
    int actor;
    int raises;
    int calls;
    int folded;
    int seq_len[2];
    int seq[2][LEDUC_MP_MAX_BETS];
} leduc_mp_state_t;

static int leduc_mp_players(const exhaustive_game_user_t *adapter)
{
    return adapter->kind == EXHAUSTIVE_LEDUC_MULTIWAY ? 3 : 2;
}

static int leduc_mp_deck_size(int players)
{
    return (players + 1) * 2;
}

static int leduc_mp_private_deals(int players)
{
    int total = 1;
    const int deck = leduc_mp_deck_size(players);
    for (int index = 0; index < players; ++index)
        total *= deck - index;
    return total;
}

static uint64_t leduc_mp_encode(const leduc_mp_state_t *state)
{
    uint64_t key = 0u;
    for (int player = 0; player < LEDUC_MP_MAX_PLAYERS; ++player)
        key |= (uint64_t)(state->card[player] & 7) << (3 * player);
    key |= (uint64_t)((state->public_card < 0 ? 15 : state->public_card) & 15) << 9;
    key |= (uint64_t)(state->phase & 3) << 13;
    key |= (uint64_t)(state->actor & 3) << 15;
    key |= (uint64_t)(state->raises & 3) << 17;
    key |= (uint64_t)(state->calls & 3) << 19;
    key |= (uint64_t)(state->folded & 7) << 21;
    key |= (uint64_t)(state->seq_len[0] & 7) << 24;
    for (int index = 0; index < state->seq_len[0]; ++index)
        key |= (uint64_t)(state->seq[0][index] & 3) << (27 + 2 * index);
    key |= (uint64_t)(state->seq_len[1] & 7) << 41;
    for (int index = 0; index < state->seq_len[1]; ++index)
        key |= (uint64_t)(state->seq[1][index] & 3) << (44 + 2 * index);
    return key;
}

static void leduc_mp_decode(uint64_t key, leduc_mp_state_t *state)
{
    memset(state, 0, sizeof(*state));
    for (int player = 0; player < LEDUC_MP_MAX_PLAYERS; ++player)
        state->card[player] = (int)((key >> (3 * player)) & 7u);
    {
        const int public_card = (int)((key >> 9) & 15u);
        state->public_card = public_card == 15 ? -1 : public_card;
    }
    state->phase = (int)((key >> 13) & 3u);
    state->actor = (int)((key >> 15) & 3u);
    state->raises = (int)((key >> 17) & 3u);
    state->calls = (int)((key >> 19) & 3u);
    state->folded = (int)((key >> 21) & 7u);
    state->seq_len[0] = (int)((key >> 24) & 7u);
    for (int index = 0; index < state->seq_len[0]; ++index)
        state->seq[0][index] = (int)((key >> (27 + 2 * index)) & 3u);
    state->seq_len[1] = (int)((key >> 41) & 7u);
    for (int index = 0; index < state->seq_len[1]; ++index)
        state->seq[1][index] = (int)((key >> (44 + 2 * index)) & 3u);
}

static int leduc_mp_active(int folded, int players)
{
    return ((1 << players) - 1) & ~folded;
}

static int leduc_mp_first_active(int active, int players)
{
    for (int player = 0; player < players; ++player)
        if ((active & (1 << player)) != 0)
            return player;
    return -1;
}

static int leduc_mp_next_active(int active, int player, int players)
{
    for (int step = 1; step <= players; ++step)
    {
        const int next = (player + step) % players;
        if ((active & (1 << next)) != 0)
            return next;
    }
    return -1;
}

static int leduc_mp_popcount(int mask)
{
    int count = 0;
    while (mask != 0)
    {
        count += mask & 1;
        mask >>= 1;
    }
    return count;
}

static void leduc_mp_replay(const leduc_mp_state_t *state, int players,
                            int contrib[LEDUC_MP_MAX_PLAYERS],
                            int *active_out, int *stakes_out)
{
    int active = (1 << players) - 1;
    int contrib_local[LEDUC_MP_MAX_PLAYERS] = {1, 1, 1};
    int stakes = 1;
    for (int round = 0; round < 2; ++round)
    {
        int actor = leduc_mp_first_active(active, players);
        for (int index = 0; index < state->seq_len[round]; ++index)
        {
            const int action = state->seq[round][index];
            if (action == 0)
            {
                active &= ~(1 << actor);
            }
            else if (action == 1)
            {
                contrib_local[actor] = stakes;
            }
            else
            {
                const int raise = round == 0 ? 2 : 4;
                contrib_local[actor] = stakes + raise;
                stakes += raise;
            }
            actor = leduc_mp_next_active(active, actor, players);
            if (actor < 0)
                break;
        }
    }
    for (int player = 0; player < players; ++player)
        contrib[player] = contrib_local[player];
    *active_out = active;
    *stakes_out = stakes;
}

static int leduc_mp_actions(const leduc_mp_state_t *state, int players,
                            int actions[3], int contrib[LEDUC_MP_MAX_PLAYERS],
                            int *active_out, int *stakes_out)
{
    int stakes = 0;
    int count = 0;
    leduc_mp_replay(state, players, contrib, active_out, &stakes);
    if (state->actor < 0 || state->actor >= players)
        return 0;
    if (stakes > contrib[state->actor])
        actions[count++] = 0;
    actions[count++] = 1;
    if (state->raises < 2)
        actions[count++] = 2;
    *stakes_out = stakes;
    return count;
}

static int leduc_mp_rank(int private_card, int public_card)
{
    const int private_rank = private_card / 2;
    const int public_rank = public_card / 2;
    if (private_rank == public_rank)
        return 100 + private_rank;
    return private_rank;
}

static double leduc_mp_utility(const leduc_mp_state_t *state, int players,
                               int player)
{
    int contrib[LEDUC_MP_MAX_PLAYERS] = {0, 0, 0};
    int active = 0;
    int stakes = 0;
    int pot = 0;
    leduc_mp_replay(state, players, contrib, &active, &stakes);
    (void)stakes;
    for (int index = 0; index < players; ++index)
        pot += contrib[index];
    if (leduc_mp_popcount(active) == 1)
    {
        const int winner = leduc_mp_first_active(active, players);
        const double gain = player == winner ? (double)pot : 0.0;
        return gain - (double)contrib[player];
    }
    {
        int best = -1;
        int winner_mask = 0;
        int winners = 0;
        for (int index = 0; index < players; ++index)
        {
            if ((active & (1 << index)) == 0)
                continue;
            const int score = leduc_mp_rank(state->card[index], state->public_card);
            if (score > best)
            {
                best = score;
                winner_mask = 1 << index;
                winners = 1;
            }
            else if (score == best)
            {
                winner_mask |= 1 << index;
                winners++;
            }
        }
        {
            const double gain = (winner_mask & (1 << player)) != 0
                ? (double)pot / (double)winners : 0.0;
            return gain - (double)contrib[player];
        }
    }
}

static int is_chance(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (key == EXHAUSTIVE_ROOT_KEY)
        return 1;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY ||
        adapter->kind == EXHAUSTIVE_KUHN)
        return 0;
    {
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        return decoded.phase == LEDUC_PHASE_PUBLIC;
    }
}

static uint16_t chance_count(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return key == EXHAUSTIVE_ROOT_KEY
                   ? (uint16_t)(adapter->players == 3u ? 24u : 120u)
                   : 0u;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return key == EXHAUSTIVE_ROOT_KEY ? 6u : 0u;
    {
        const int players = leduc_mp_players(adapter);
        if (key == EXHAUSTIVE_ROOT_KEY)
            return (uint16_t)leduc_mp_private_deals(players);
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        if (decoded.phase == LEDUC_PHASE_PUBLIC)
            return (uint16_t)(leduc_mp_deck_size(players) - players);
        return 0u;
    }
}

static double chance_weight(const void *state, uint16_t outcome, void *user)
{
    const uint16_t count = chance_count(state, user);
    (void)outcome;
    return count == 0u ? 0.0 : 1.0 / (double)count;
}

static const void *apply_chance(const void *state, int outcome, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
    {
        if (key != EXHAUSTIVE_ROOT_KEY || outcome < 0 ||
            outcome >= (int)chance_count(state, user))
            return NULL;
        return (const void *)(uintptr_t)kuhn_mp_apply_chance(
            adapter->players, outcome);
    }
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        static const int pairs[6][2] = {
            {0, 1}, {0, 2}, {1, 0}, {1, 2}, {2, 0}, {2, 1}
        };
        if (key != EXHAUSTIVE_ROOT_KEY || outcome < 0 || outcome >= 6)
            return NULL;
        return (const void *)(uintptr_t)kuhn_state(
            pairs[outcome][0], pairs[outcome][1], KUHN_ROOT, 0);
    }
    {
        const int players = leduc_mp_players(adapter);
        const int deck = leduc_mp_deck_size(players);
        if (key == EXHAUSTIVE_ROOT_KEY)
        {
            int pool[8];
            int remaining = deck;
            int code = outcome;
            leduc_mp_state_t dealt;
            if (outcome < 0 || outcome >= leduc_mp_private_deals(players))
                return NULL;
            memset(&dealt, 0, sizeof(dealt));
            dealt.public_card = -1;
            dealt.phase = LEDUC_PHASE_R1;
            dealt.actor = 0;
            for (int card = 0; card < deck; ++card)
                pool[card] = card;
            for (int player = 0; player < players; ++player)
            {
                const int selected = code % remaining;
                code /= remaining;
                dealt.card[player] = pool[selected];
                for (int index = selected; index + 1 < remaining; ++index)
                    pool[index] = pool[index + 1];
                remaining--;
            }
            return (const void *)(uintptr_t)leduc_mp_encode(&dealt);
        }
        {
            int held[8] = {0};
            int available[8];
            int count = 0;
            leduc_mp_state_t old_state;
            leduc_mp_decode(key, &old_state);
            if (old_state.phase != LEDUC_PHASE_PUBLIC)
                return NULL;
            for (int player = 0; player < players; ++player)
                held[old_state.card[player]] = 1;
            for (int card = 0; card < deck; ++card)
                if (held[card] == 0)
                    available[count++] = card;
            if (outcome < 0 || outcome >= count)
                return NULL;
            old_state.public_card = available[outcome];
            old_state.phase = LEDUC_PHASE_R2;
            old_state.raises = 0;
            old_state.calls = 0;
            old_state.seq_len[1] = 0;
            memset(old_state.seq[1], 0, sizeof(old_state.seq[1]));
            old_state.actor = leduc_mp_first_active(
                leduc_mp_active(old_state.folded, players), players);
            return (const void *)(uintptr_t)leduc_mp_encode(&old_state);
        }
    }
}

static int is_terminal(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (key == EXHAUSTIVE_ROOT_KEY)
        return 0;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return kuhn_mp_terminal(key);
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return ((key >> 4) & 7u) >= KUHN_TERMINAL;
    {
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        return decoded.phase == LEDUC_PHASE_TERMINAL;
    }
}

static int acting_player(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return kuhn_mp_terminal(key)
                   ? -1
                   : kuhn_mp_count(key) % kuhn_mp_players(key);
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        const int phase = (int)((key >> 4) & 7u);
        if (phase == KUHN_ROOT || phase == KUHN_P1_RESPONSE)
            return 0;
        if (phase == KUHN_P2_CHECK || phase == KUHN_P2_RESPONSE)
            return 1;
        return -1;
    }
    {
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        return decoded.phase == LEDUC_PHASE_R1 ||
                       decoded.phase == LEDUC_PHASE_R2
            ? decoded.actor : -1;
    }
}

static uint16_t action_count(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (is_terminal(state, user) || is_chance(state, user))
        return 0u;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return 2u;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return 2u;
    {
        int actions[3];
        int contrib[LEDUC_MP_MAX_PLAYERS];
        int active = 0;
        int stakes = 0;
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        return (uint16_t)leduc_mp_actions(&decoded, leduc_mp_players(adapter),
                                          actions, contrib, &active, &stakes);
    }
}

static uint64_t infoset_key(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return kuhn_mp_infoset(key);
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        int p0, p1, phase, last;
        int private_card;
        kuhn_decode(key, &p0, &p1, &phase, &last);
        (void)last;
        private_card = phase == KUHN_ROOT || phase == KUHN_P1_RESPONSE ? p0 : p1;
        return (UINT64_C(1) << 60) | ((uint64_t)private_card << 8) |
               (uint64_t)phase;
    }
    {
        leduc_mp_state_t decoded;
        uint64_t result = UINT64_C(1) << 60;
        leduc_mp_decode(key, &decoded);
        if (decoded.phase != LEDUC_PHASE_R1 && decoded.phase != LEDUC_PHASE_R2)
            return result | key;
        result |= (uint64_t)(decoded.actor & 3);
        result |= (uint64_t)(decoded.card[decoded.actor] & 7) << 2;
        result |= (uint64_t)((decoded.public_card < 0 ? 15
                                                       : decoded.public_card) & 15) << 5;
        result |= (uint64_t)(decoded.phase & 3) << 9;
        result |= (uint64_t)(decoded.seq_len[0] & 7) << 11;
        for (int index = 0; index < decoded.seq_len[0]; ++index)
            result |= (uint64_t)(decoded.seq[0][index] & 3) << (14 + 2 * index);
        result |= (uint64_t)(decoded.seq_len[1] & 7) << 28;
        for (int index = 0; index < decoded.seq_len[1]; ++index)
            result |= (uint64_t)(decoded.seq[1][index] & 3) << (31 + 2 * index);
        return result;
    }
}

static const void *apply_action(const void *state, uint16_t action, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (action >= action_count(state, user))
        return NULL;
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return (const void *)(uintptr_t)kuhn_mp_apply_action(key, action);
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return (const void *)(uintptr_t)kuhn_step(key, action);
    {
        const int players = leduc_mp_players(adapter);
        int actions[3];
        int contrib[LEDUC_MP_MAX_PLAYERS];
        int active = 0;
        int stakes = 0;
        int count;
        int code;
        int round;
        int remaining;
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        if (decoded.phase != LEDUC_PHASE_R1 && decoded.phase != LEDUC_PHASE_R2)
            return NULL;
        count = leduc_mp_actions(&decoded, players, actions, contrib, &active,
                                 &stakes);
        if ((int)action >= count)
            return NULL;
        (void)stakes;
        code = actions[action];
        round = decoded.phase == LEDUC_PHASE_R1 ? 0 : 1;
        if (decoded.seq_len[round] >= LEDUC_MP_MAX_BETS)
            return NULL;
        decoded.seq[round][decoded.seq_len[round]++] = code;
        remaining = leduc_mp_popcount(active);
        if (code == 0)
        {
            active &= ~(1 << decoded.actor);
            decoded.folded |= 1 << decoded.actor;
            remaining = leduc_mp_popcount(active);
            if (remaining == 1)
            {
                decoded.phase = LEDUC_PHASE_TERMINAL;
                return (const void *)(uintptr_t)leduc_mp_encode(&decoded);
            }
            if ((decoded.raises == 0 && decoded.calls == remaining) ||
                (decoded.raises > 0 && decoded.calls == remaining - 1))
            {
                if (round == 0)
                {
                    decoded.phase = LEDUC_PHASE_PUBLIC;
                    decoded.raises = 0;
                    decoded.calls = 0;
                }
                else
                    decoded.phase = LEDUC_PHASE_TERMINAL;
            }
            else
                decoded.actor = leduc_mp_next_active(active, decoded.actor,
                                                     players);
        }
        else if (code == 1)
        {
            decoded.calls += 1;
            if ((decoded.raises == 0 && decoded.calls == remaining) ||
                (decoded.raises > 0 && decoded.calls == remaining - 1))
            {
                if (round == 0)
                {
                    decoded.phase = LEDUC_PHASE_PUBLIC;
                    decoded.raises = 0;
                    decoded.calls = 0;
                }
                else
                    decoded.phase = LEDUC_PHASE_TERMINAL;
            }
            else
                decoded.actor = leduc_mp_next_active(active, decoded.actor,
                                                     players);
        }
        else
        {
            decoded.raises += 1;
            decoded.calls = 0;
            decoded.actor = leduc_mp_next_active(active, decoded.actor, players);
        }
        return (const void *)(uintptr_t)leduc_mp_encode(&decoded);
    }
}

static double exhaustive_utility(const exhaustive_game_user_t *adapter,
                                 uint64_t key, uint8_t player)
{
    if (adapter->kind == EXHAUSTIVE_KUHN_MULTIWAY)
        return kuhn_mp_utility(key, player);
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return player == 0u ? kuhn_utility_p0(key) : -kuhn_utility_p0(key);
    {
        leduc_mp_state_t decoded;
        leduc_mp_decode(key, &decoded);
        return leduc_mp_utility(&decoded, leduc_mp_players(adapter), player);
    }
}

static int terminal_values(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *values, uint8_t player_count,
                           void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    (void)reach;
    if (player_count != adapter->players)
        return -1;
    for (uint8_t player = 0u; player < player_count; ++player)
    {
        if (values[player].n != 1u)
            return -1;
        values[player].v[0] = exhaustive_utility(adapter, key, player);
    }
    return 0;
}

static int compare_strategy_entry(const void *left, const void *right)
{
    const exhaustive_strategy_entry_t *a = left;
    const exhaustive_strategy_entry_t *b = right;
    return a->key < b->key ? -1 : (a->key > b->key ? 1 : 0);
}

static const exhaustive_strategy_entry_t *find_strategy_entry(
    const exhaustive_game_user_t *adapter, uint64_t key)
{
    size_t low = 0u;
    size_t high = adapter->strategy_count;
    while (low < high)
    {
        const size_t middle = low + (high - low) / 2u;
        if (adapter->strategy[middle].key < key)
            low = middle + 1u;
        else
            high = middle;
    }
    if (low < adapter->strategy_count && adapter->strategy[low].key == key)
        return &adapter->strategy[low];
    return NULL;
}

static int build_strategy_index(exhaustive_game_user_t *adapter)
{
    const size_t count = pe_solver_strategy_count(adapter->solver);
    if (count > 0u)
    {
        adapter->strategy = (exhaustive_strategy_entry_t *)malloc(
            count * sizeof(*adapter->strategy));
        if (adapter->strategy == NULL)
            return -1;
    }
    adapter->strategy_count = count;
    for (size_t index = 0u; index < count; ++index)
    {
        uint64_t key = 0u;
        if (pe_solver_strategy_key_at(adapter->solver, (uint32_t)index,
                                      &key) != PE_SOLVER_OK)
            return -1;
        adapter->strategy[index].key = key;
        adapter->strategy[index].index = (uint32_t)index;
    }
    qsort(adapter->strategy, count, sizeof(*adapter->strategy),
          compare_strategy_entry);
    return 0;
}

static int solver_strategy(const void *state, uint64_t key, uint16_t action,
                           pe_value_vec_t *out, void *user)
{
    const exhaustive_game_user_t *adapter = user;
    const exhaustive_strategy_entry_t *entry;
    pe_strategy_query_t query = {0u};
    pe_strategy_view_t view = {0};
    if (adapter->solver == NULL || adapter->strategy == NULL || out == NULL ||
        out->n != 1u || action >= action_count(state, user))
        return -1;
    entry = find_strategy_entry(adapter, key);
    if (entry == NULL)
        return -1;
    query.infoset = entry->index;
    if (pe_solver_strategy(adapter->solver, &query, &view) != PE_SOLVER_OK ||
        view.combo_count != 1u ||
        view.action_count != action_count(state, user) ||
        view.count != view.action_count || view.values == NULL)
        return -1;
    out->v[0] = view.values[action];
    return 0;
}

static double enumerate_policy_value(const pe_vector_game_t *game,
                                     const void *state, uint8_t player,
                                     size_t *terminals, int *error)
{
    const uint16_t actions = game->action_count(state, game->user);
    if (game->is_chance(state, game->user))
    {
        const uint16_t count = game->chance_outcome_count(state, game->user);
        double result = 0.0;
        for (uint16_t outcome = 0u; outcome < count; ++outcome)
        {
            const void *child = game->apply_chance(state, outcome, game->user);
            if (child == NULL)
            {
                *error = 1;
                return 0.0;
            }
            result += game->chance_outcome_weight(state, outcome, game->user) *
                      enumerate_policy_value(game, child, player, terminals,
                                             error);
        }
        return result;
    }
    if (game->is_terminal(state, game->user))
    {
        ++*terminals;
        /* Re-derived terminal rules are evaluated outside the solver API. */
        return exhaustive_utility((exhaustive_game_user_t *)game->user,
                                  (uint64_t)(uintptr_t)state, player);
    }
    {
        const int actor = game->acting_player(state, game->user);
        const uint64_t key = game->infoset_key(state, game->user);
        double value = 0.0;
        if (actions == 0u || actor < 0 || actor >= game->player_count)
        {
            *error = 1;
            return 0.0;
        }
        for (uint16_t action = 0u; action < actions; ++action)
        {
            pe_value_vec_t probability = {0};
            const void *child = game->apply_action(state, action, game->user);
            probability.n = 1u;
            probability.v = (double[1]){0.0};
            if (child == NULL || game->strategy(state, key, action,
                                                &probability, game->user) != 0)
            {
                *error = 1;
                return 0.0;
            }
            value += probability.v[0] * enumerate_policy_value(
                game, child, player, terminals, error);
        }
        return value;
    }
}

static void init_game(pe_vector_game_t *game,
                      exhaustive_game_user_t *adapter,
                      exhaustive_game_kind_t kind, uint8_t players)
{
    memset(game, 0, sizeof(*game));
    adapter->kind = kind;
    adapter->solver = NULL;
    adapter->players = players;
    adapter->strategy = NULL;
    adapter->strategy_count = 0u;
    game->root = (const void *)(uintptr_t)EXHAUSTIVE_ROOT_KEY;
    game->user = adapter;
    game->player_count = adapter->players;
    game->combo_count = 1u;
    game->is_chance = is_chance;
    game->chance_outcome_count = chance_count;
    game->chance_outcome_weight = chance_weight;
    game->apply_chance = apply_chance;
    game->is_terminal = is_terminal;
    game->acting_player = acting_player;
    game->action_count = action_count;
    game->infoset_key = infoset_key;
    game->apply_action = apply_action;
    game->terminal_values = terminal_values;
}

#ifndef PE_EXHAUSTIVE_HELDOUT_ONLY
typedef struct
{
    uint64_t *keys;
    size_t capacity;
    size_t count;
} shape_infoset_set_t;

typedef struct
{
    shape_infoset_set_t infosets;
    size_t terminals;
    int error;
} shape_count_t;

static int shape_set_add(shape_infoset_set_t *set, uint64_t key)
{
    size_t slot;
    const size_t mask = set->capacity - 1u;
    if (key == 0u)
        key = 1u;
    slot = (size_t)((key * UINT64_C(11400714819323198485)) >> 32) & mask;
    while (set->keys[slot] != 0u)
    {
        if (set->keys[slot] == key)
            return 0;
        slot = (slot + 1u) & mask;
    }
    set->keys[slot] = key;
    set->count++;
    return 0;
}

static void shape_walk(const pe_vector_game_t *game, const void *state,
                       shape_count_t *count, int depth)
{
    if (count->error)
        return;
    if (depth > 64)
    {
        count->error = 1;
        return;
    }
    if (game->is_chance(state, game->user))
    {
        const uint16_t outcomes = game->chance_outcome_count(state, game->user);
        if (outcomes == 0u)
        {
            count->error = 1;
            return;
        }
        for (uint16_t outcome = 0u; outcome < outcomes; ++outcome)
        {
            const void *child = game->apply_chance(state, outcome, game->user);
            if (child == NULL)
            {
                count->error = 1;
                return;
            }
            shape_walk(game, child, count, depth + 1);
        }
        return;
    }
    if (game->is_terminal(state, game->user))
    {
        count->terminals++;
        return;
    }
    {
        const uint16_t actions = game->action_count(state, game->user);
        if (actions == 0u ||
            shape_set_add(&count->infosets,
                          game->infoset_key(state, game->user)) != 0)
        {
            count->error = 1;
            return;
        }
        for (uint16_t action = 0u; action < actions; ++action)
        {
            const void *child = game->apply_action(state, action, game->user);
            if (child == NULL)
            {
                count->error = 1;
                return;
            }
            shape_walk(game, child, count, depth + 1);
        }
    }
}

static void check_game_shape(exhaustive_game_kind_t kind, uint8_t players,
                             const char *game_name, size_t expected_infosets,
                             size_t expected_terminals)
{
    pe_vector_game_t game;
    exhaustive_game_user_t adapter;
    shape_count_t count;
    size_t capacity = 16u;
    memset(&count, 0, sizeof(count));
    init_game(&game, &adapter, kind, players);
    while (capacity < expected_infosets * 4u + 16u)
        capacity <<= 1;
    count.infosets.keys = (uint64_t *)calloc(capacity, sizeof(uint64_t));
    count.infosets.capacity = capacity;
    CHECK(count.infosets.keys != NULL, "%s shape allocation failed", game_name);
    if (count.infosets.keys == NULL)
        return;
    shape_walk(&game, game.root, &count, 0);
    CHECK(!count.error && count.infosets.count == expected_infosets,
          "%s infoset count mismatch (got %zu want %zu error=%d)",
          game_name, count.infosets.count, expected_infosets, count.error);
    CHECK(count.terminals == expected_terminals,
          "%s terminal history count mismatch (got %zu want %zu)",
          game_name, count.terminals, expected_terminals);
    printf("SHAPE {\"game\":\"%s\",\"players\":%u,\"infosets\":%zu,"
           "\"terminal_histories\":%zu}\n",
           game_name, (unsigned)players, count.infosets.count,
           count.terminals);
    free(count.infosets.keys);
}

static const void *leduc_apply_semantic(const pe_vector_game_t *game,
                                        const void *state, int code)
{
    const exhaustive_game_user_t *adapter = game->user;
    const int players = leduc_mp_players(adapter);
    const uint64_t key = (uint64_t)(uintptr_t)state;
    int actions[3];
    int contrib[LEDUC_MP_MAX_PLAYERS];
    int active = 0;
    int stakes = 0;
    int count;
    leduc_mp_state_t decoded;
    leduc_mp_decode(key, &decoded);
    count = leduc_mp_actions(&decoded, players, actions, contrib, &active,
                             &stakes);
    (void)stakes;
    for (int index = 0; index < count; ++index)
        if (actions[index] == code)
            return game->apply_action(state, (uint16_t)index, game->user);
    return NULL;
}

static const void *leduc_chance_by_cards(const pe_vector_game_t *game,
                                         const void *root, int wanted[3])
{
    const exhaustive_game_user_t *adapter = game->user;
    const uint16_t outcomes = game->chance_outcome_count(root, game->user);
    for (uint16_t outcome = 0u; outcome < outcomes; ++outcome)
    {
        const void *child = game->apply_chance(root, outcome, game->user);
        leduc_mp_state_t decoded;
        if (child == NULL)
            return NULL;
        leduc_mp_decode((uint64_t)(uintptr_t)child, &decoded);
        if (decoded.card[0] == wanted[0] && decoded.card[1] == wanted[1] &&
            decoded.card[2] == wanted[2])
            return child;
    }
    (void)adapter;
    return NULL;
}

static const void *leduc_chance_public(const pe_vector_game_t *game,
                                       const void *state, int wanted)
{
    const uint16_t outcomes = game->chance_outcome_count(state, game->user);
    for (uint16_t outcome = 0u; outcome < outcomes; ++outcome)
    {
        const void *child = game->apply_chance(state, outcome, game->user);
        leduc_mp_state_t decoded;
        if (child == NULL)
            return NULL;
        leduc_mp_decode((uint64_t)(uintptr_t)child, &decoded);
        if (decoded.public_card == wanted)
            return child;
    }
    return NULL;
}

static void check_leduc3_playthrough(void)
{
    pe_vector_game_t game;
    exhaustive_game_user_t adapter;
    const void *state;
    int deal[3] = {4, 2, 3};
    static const int round1[] = {1, 2, 1, 0};
    static const int round2[] = {2, 1};
    init_game(&game, &adapter, EXHAUSTIVE_LEDUC_MULTIWAY, 3u);
    state = leduc_chance_by_cards(&game, game.root, deal);
    CHECK(state != NULL, "3-player Leduc playthrough deal not found");
    if (state == NULL)
        return;
    for (size_t index = 0; index < sizeof(round1) / sizeof(round1[0]); ++index)
    {
        state = leduc_apply_semantic(&game, state, round1[index]);
        CHECK(state != NULL, "3-player Leduc playthrough round 1 action failed");
        if (state == NULL)
            return;
    }
    CHECK(is_chance(state, &adapter), "3-player Leduc public chance node missing");
    state = leduc_chance_public(&game, state, 1);
    CHECK(state != NULL, "3-player Leduc public card not found");
    if (state == NULL)
        return;
    for (size_t index = 0; index < sizeof(round2) / sizeof(round2[0]); ++index)
    {
        state = leduc_apply_semantic(&game, state, round2[index]);
        CHECK(state != NULL, "3-player Leduc playthrough round 2 action failed");
        if (state == NULL)
            return;
    }
    CHECK(is_terminal(state, &adapter),
          "3-player Leduc playthrough state must be terminal");
    {
        const uint64_t key = (uint64_t)(uintptr_t)state;
        const double expected[3] = {-1.0, 0.5, 0.5};
        double sum = 0.0;
        for (uint8_t player = 0u; player < 3u; ++player)
        {
            const double value = exhaustive_utility(&adapter, key, player);
            sum += value;
            CHECK(fabs(value - expected[player]) < 1e-12,
                  "3-player Leduc playthrough utility mismatch for player %u "
                  "(got %.12g want %.12g)",
                  (unsigned)player, value, expected[player]);
        }
        CHECK(fabs(sum) < 1e-12, "3-player Leduc playthrough utilities do not sum to zero");
    }
    {
        const void *fold_state = leduc_chance_by_cards(&game, game.root, deal);
        fold_state = leduc_apply_semantic(&game, fold_state, 2);
        fold_state = leduc_apply_semantic(&game, fold_state, 0);
        fold_state = leduc_apply_semantic(&game, fold_state, 0);
        CHECK(fold_state != NULL && is_terminal(fold_state, &adapter),
              "3-player Leduc fold line must be terminal");
        if (fold_state != NULL)
        {
            const uint64_t key = (uint64_t)(uintptr_t)fold_state;
            const double expected[3] = {2.0, -1.0, -1.0};
            for (uint8_t player = 0u; player < 3u; ++player)
            {
                const double value = exhaustive_utility(&adapter, key, player);
                CHECK(fabs(value - expected[player]) < 1e-12,
                      "3-player Leduc fold utility mismatch for player %u "
                      "(got %.12g want %.12g)",
                      (unsigned)player, value, expected[player]);
            }
        }
    }
    printf("PLAYTHROUGH {\"game\":\"3-player Leduc\",\"deal\":[4,2,3],"
           "\"public\":1,\"round1\":[call,raise,call,fold],"
           "\"round2\":[raise,call],\"returns\":[-1,0.5,0.5]}\n");
}

static void check_leduc3_solver_integration(void)
{
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } algorithms[] = {
        {PE_PRESET_CFR, "CFR"},
        {PE_PRESET_CFR_PLUS, "CFR+"},
        {PE_PRESET_LCFR, "LCFR"},
        {PE_PRESET_DCFR, "DCFR"},
        {PE_PRESET_WOP_CFR, "WOP-CFR"},
        {PE_PRESET_VAD_CFR, "VAD-CFR"}
    };
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } unsupported[] = {
        {PE_PRESET_PCFR_PLUS, "PCFR+"},
        {PE_PRESET_HS_PCFR_PLUS_30, "HS-PCFR+(30)"}
    };
    for (size_t index = 0u; index < sizeof(algorithms) / sizeof(algorithms[0]);
         ++index)
    {
        pe_solver_config_t config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        exhaustive_game_user_t adapter;
        pe_solver_t *solver;
        pe_solver_status_t status;
        init_game(&game, &adapter, EXHAUSTIVE_LEDUC_MULTIWAY, 3u);
        config.algorithm.preset = algorithms[index].preset;
        config.max_iterations = 1u;
        config.problem.expected_infosets = 2u;
        config.problem.expected_actions = 2u;
        config.problem.expected_combos = 1u;
        config.execution.cpu_threads = 1u;
        config.execution.deterministic = 1;
        deps.vector_game = &game;
        deps.storage = pe_storage_ram_ops();
        solver = pe_solver_create(&config, &deps);
        CHECK(solver != NULL, "3-player Leduc %s solver creation failed",
              algorithms[index].name);
        if (solver == NULL)
            continue;
        status = pe_solver_run(solver);
        CHECK(status == PE_SOLVER_OK,
              "3-player Leduc %s solve failed with status %d",
              algorithms[index].name, (int)status);
        {
            const int valid = pe_solver_average_valid(solver);
            if (algorithms[index].preset == PE_PRESET_WOP_CFR ||
                algorithms[index].preset == PE_PRESET_VAD_CFR)
                CHECK(valid == 0,
                      "3-player Leduc %s average must be invalid before warm-up",
                      algorithms[index].name);
            printf("INTEGRATION {\"game\":\"3-player Leduc\",\"algorithm\":"
                   "\"%s\",\"iterations\":1,\"status\":\"ok\","
                   "\"average_valid\":%s}\n",
                   algorithms[index].name, valid ? "true" : "false");
        }
        pe_solver_destroy(solver);
    }
    for (size_t index = 0u; index < sizeof(unsupported) / sizeof(unsupported[0]);
         ++index)
    {
        pe_solver_config_t config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        exhaustive_game_user_t adapter;
        pe_solver_t *solver;
        pe_solver_status_t status = PE_SOLVER_ERR_INVALID_CONFIG;
        init_game(&game, &adapter, EXHAUSTIVE_LEDUC_MULTIWAY, 3u);
        config.algorithm.preset = unsupported[index].preset;
        config.max_iterations = 1u;
        config.problem.expected_infosets = 2u;
        config.problem.expected_actions = 2u;
        config.problem.expected_combos = 1u;
        config.execution.cpu_threads = 1u;
        config.execution.deterministic = 1;
        deps.vector_game = &game;
        deps.storage = pe_storage_ram_ops();
        solver = pe_solver_create(&config, &deps);
        if (solver != NULL)
        {
            status = pe_solver_run(solver);
            pe_solver_destroy(solver);
        }
        CHECK(status != PE_SOLVER_OK,
              "3-player Leduc %s must be rejected explicitly",
              unsupported[index].name);
        printf("UNSUPPORTED {\"game\":\"3-player Leduc\",\"algorithm\":"
               "\"%s\",\"reason\":\"two-player-only predictive lane\"}\n",
               unsupported[index].name);
    }
}

#endif /* !PE_EXHAUSTIVE_HELDOUT_ONLY */

static void check_exhaustive_game(pe_algorithm_preset_t preset,
                                  const char *algorithm_name,
                                  exhaustive_game_kind_t kind,
                                  uint8_t players,
                                  const char *game_name,
                                  uint64_t iterations,
                                  size_t minimum_terminals,
                                  int expect_average)
{
    pe_solver_config_t config = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_vector_game_t game;
    exhaustive_game_user_t adapter;
    pe_solver_t *solver;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t measured = {0};
    double independent_value;
    size_t terminals = 0u;
    int enumeration_error = 0;

    init_game(&game, &adapter, kind, players);
    config.algorithm.preset = preset;
    config.max_iterations = iterations;
    config.problem.expected_infosets = 2u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 1u;
    config.execution.cpu_threads = 1u;
    config.execution.deterministic = 1;
    deps.vector_game = &game;
    deps.storage = pe_storage_ram_ops();

    solver = pe_solver_create(&config, &deps);
    CHECK(solver != NULL, "%s/%s solver creation failed", game_name,
          algorithm_name);
    if (solver == NULL)
        return;
    adapter.solver = solver;
    {
        const pe_solver_status_t run_status = pe_solver_run(solver);
        if (run_status != PE_SOLVER_OK)
        {
            CHECK(0, "%s/%s solve failed with status %d", game_name,
                  algorithm_name, (int)run_status);
            pe_solver_destroy(solver);
            return;
        }
    }
    game.strategy = solver_strategy;
    {
        const int average_valid = pe_solver_average_valid(solver);
        if (expect_average >= 0)
            CHECK(average_valid == expect_average,
                  "%s/%s iteration %llu averaging validity mismatch",
                  game_name, algorithm_name, (unsigned long long)iterations);
        if (!average_valid)
        {
            printf("CURVE {\"game\":\"%s\",\"algorithm\":\"%s\","
                   "\"iterations\":%llu,\"average_valid\":false,"
                   "\"exploitability\":null}\n",
                   game_name, algorithm_name, (unsigned long long)iterations);
            pe_solver_destroy(solver);
            return;
        }
    }
    CHECK(build_strategy_index(&adapter) == 0,
          "%s/%s strategy key index failed", game_name, algorithm_name);
    independent_value = enumerate_policy_value(&game, game.root, 0u,
                                               &terminals,
                                               &enumeration_error);
    CHECK(!enumeration_error && terminals >= minimum_terminals,
          "%s/%s independent oracle did not enumerate the complete tree "
          "(terminals=%zu error=%d)", game_name, algorithm_name, terminals,
          enumeration_error);
    CHECK(pe_exploitability_vector(&game, &br_config, &measured) ==
              PE_SOLVER_OK,
          "%s/%s exact exploitability evaluation failed", game_name,
          algorithm_name);
    CHECK(isfinite(independent_value) &&
              fabs(measured.policy_value[0] - independent_value) < 1e-10,
          "%s/%s policy value disagrees with exhaustive enumeration "
          "(oracle=%.12g solver=%.12g)", game_name, algorithm_name,
          independent_value, measured.policy_value[0]);
    CHECK(isfinite(measured.br_gap[0]) && isfinite(measured.br_gap[1]) &&
              measured.br_gap[0] >= -1e-10 && measured.br_gap[1] >= -1e-10 &&
              isfinite(measured.exploitability_raw),
          "%s/%s exact best response produced invalid deviation gains",
          game_name, algorithm_name);
    for (uint8_t player = 1u; player < game.player_count; ++player)
    {
        size_t player_terminals = 0u;
        const double player_value = enumerate_policy_value(
            &game, game.root, player, &player_terminals, &enumeration_error);
        CHECK(isfinite(player_value) &&
                  fabs(measured.policy_value[player] - player_value) < 1e-10,
              "%s/%s player %u value disagrees with independent enumeration",
              game_name, algorithm_name, player);
    }
    {
        double value_sum = 0.0;
        for (uint8_t player = 0u; player < game.player_count; ++player)
            value_sum += measured.policy_value[player];
        CHECK(fabs(value_sum) < 1e-10,
              "%s/%s zero-sum policy values do not cancel", game_name,
              algorithm_name);
    }
    printf("CURVE {\"game\":\"%s\",\"algorithm\":\"%s\","
           "\"iterations\":%llu,\"average_valid\":true,"
           "\"terminal_histories\":%zu,\"policy_values\":[",
           game_name, algorithm_name, (unsigned long long)iterations,
           terminals);
    for (uint8_t player = 0u; player < game.player_count; ++player)
        printf("%s%.12g", player == 0u ? "" : ",",
               measured.policy_value[player]);
    printf("],\"nashconv\":%.12g,\"exploitability\":%.12g}\n",
           measured.exploitability_raw,
           measured.exploitability_raw / (double)game.player_count);
    free(adapter.strategy);
    pe_solver_destroy(solver);
}

int main(void)
{
#ifndef PE_EXHAUSTIVE_HELDOUT_ONLY
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } training_algorithms[] = {
        {PE_PRESET_WOP_CFR, "WOP-CFR"},
        {PE_PRESET_VAD_CFR, "VAD-CFR"}
    };
    static const uint64_t training_horizons[] = {1u, 500u, 501u, 600u, 750u,
                                                 1000u};
#endif
#ifndef PE_EXHAUSTIVE_TRAINING_ONLY
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } heldout_algorithms[] = {
        {PE_PRESET_CFR, "CFR"},
        {PE_PRESET_CFR_PLUS, "CFR+"},
        {PE_PRESET_LCFR, "LCFR"},
        {PE_PRESET_DCFR, "DCFR"},
        {PE_PRESET_WOP_CFR, "WOP-CFR"},
        {PE_PRESET_VAD_CFR, "VAD-CFR"}
    };
    static const uint64_t heldout_horizons[] = {1u, 250u, 500u, 501u, 750u,
                                                1000u};
#endif

#ifndef PE_EXHAUSTIVE_HELDOUT_ONLY
    puts("OpenSpiel game shapes and staged-operation playthrough checks");
    check_game_shape(EXHAUSTIVE_KUHN_MULTIWAY, 3u, "3-player Kuhn", 48u,
                     312u);
    check_game_shape(EXHAUSTIVE_KUHN_MULTIWAY, 4u, "4-player Kuhn", 160u,
                     3960u);
    check_game_shape(EXHAUSTIVE_LEDUC, 2u, "2-player Leduc", 936u, 5520u);
    check_game_shape(EXHAUSTIVE_LEDUC_MULTIWAY, 3u, "3-player Leduc",
                     25800u, 1043952u);
    check_leduc3_playthrough();

    puts("Paper-training learning curves: 3-player Kuhn and 2-player Leduc");
    for (size_t index = 0u;
         index < sizeof(training_algorithms) / sizeof(training_algorithms[0]);
         ++index)
    {
        for (size_t point = 0u;
             point < sizeof(training_horizons) / sizeof(training_horizons[0]);
             ++point)
        {
            const int average_valid = training_horizons[point] > 500u;
            check_exhaustive_game(training_algorithms[index].preset,
                                  training_algorithms[index].name,
                                  EXHAUSTIVE_KUHN_MULTIWAY, 3u,
                                  "3-player Kuhn", training_horizons[point],
                                  312u, average_valid);
            check_exhaustive_game(training_algorithms[index].preset,
                                  training_algorithms[index].name,
                                  EXHAUSTIVE_LEDUC, 2u, "2-player Leduc",
                                  training_horizons[point], 5520u,
                                  average_valid);
        }
    }

    puts("3-player Leduc solver integration and unsupported lanes");
    check_leduc3_solver_integration();
#endif

#ifndef PE_EXHAUSTIVE_TRAINING_ONLY
    puts("Held-out learning curves: 4-player Kuhn with paper CFR baselines");
    for (size_t index = 0u;
         index < sizeof(heldout_algorithms) / sizeof(heldout_algorithms[0]);
         ++index)
    {
        for (size_t point = 0u;
             point < sizeof(heldout_horizons) / sizeof(heldout_horizons[0]);
             ++point)
        {
            const int is_wop_vad =
                heldout_algorithms[index].preset == PE_PRESET_WOP_CFR ||
                heldout_algorithms[index].preset == PE_PRESET_VAD_CFR;
            const int expect_average = is_wop_vad
                ? (heldout_horizons[point] > 500u ? 1 : 0)
                : -1;
            check_exhaustive_game(heldout_algorithms[index].preset,
                                  heldout_algorithms[index].name,
                                  EXHAUSTIVE_KUHN_MULTIWAY, 4u,
                                  "4-player Kuhn", heldout_horizons[point],
                                  3960u, expect_average);
        }
    }
#endif

    if (failures != 0)
    {
        fprintf(stderr, "%d exhaustive-game assertion(s) failed\n", failures);
        return 1;
    }
    puts("Exhaustive WOP/VAD game-tree checks passed.");
    return 0;
}
