/* Exercise parsing and dynamic Omaha hand generation. */
#include <poker_eval/distributions/omaha_distributions.h>
#include <poker_eval/deck/deck_std.h>
#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(c, msg) do { if (!(c)) { fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, msg); ++failures; } } while (0)

static StdDeck_CardMask cards(const char *text)
{
    StdDeck_CardMask mask;
    StdDeck_CardMask_RESET(mask);
    for (size_t i = 0; i + 1 < strlen(text); i += 2) {
        char card[3] = {text[i], text[i+1], 0};
        int index = -1;
        CHECK(StdDeck.stringToCard(card, &index), "invalid fixture card");
        if (index >= 0) StdDeck_CardMask_SET(mask, index);
    }
    return mask;
}

static void parse(const char *text, int valid, int specific, int wild,
                  int ranks, OmahaSuitProperty property)
{
    OmahaHandQuery q;
    int ok = OmahaHand_Parse(text, &q);
    CHECK(!!ok == valid, text);
    if (!ok || !valid) return;
    CHECK(q.num_specific_cards == specific, text);
    CHECK(q.num_rank_wildcards == wild, text);
    CHECK(q.num_required_ranks == ranks, text);
    CHECK(q.suit_property == property, text);
}

static void required_ranks(const char *text, const int *expected, int count)
{
    OmahaHandQuery q;
    int ok = OmahaHand_Parse(text, &q);
    CHECK(ok, text);
    if (!ok) return;
    CHECK(q.num_required_ranks == count, "required rank count");
    for (int i = 0; i < count; ++i) {
        int found = 0;
        for (int j = 0; j < q.num_required_ranks; ++j)
            if (q.required_ranks[j] == expected[i]) found = 1;
        CHECK(found, "missing required rank");
    }
}

static void instantiate(const char *text, const char *dead, int expected)
{
    OmahaHandQuery q;
    OmahaHandList list = {0};
    StdDeck_CardMask blocked = cards(dead);
    int ok = OmahaHand_Parse(text, &q);
    CHECK(ok, text);
    if (!ok) return;
    int count = OmahaHand_Instantiate(&q, blocked, &list);
    CHECK(count == expected, "unexpected combo count");
    for (int i = 0; i < count; ++i) {
        CHECK(!StdDeck_CardMask_ANY_SET(list.hands[i], blocked), "blocked hand");
        for (int j = 0; j < i; ++j)
            CHECK(!StdDeck_CardMask_EQUAL(list.hands[i], list.hands[j]), "duplicate hand");
    }
    if (count == 1 && strcmp(text, "AsKdQhJc") == 0)
        CHECK(StdDeck_CardMask_EQUAL(list.hands[0], cards(text)), "wrong concrete hand");
    OmahaHandList_Free(&list);
}

int main(void)
{
    parse("AsKdQhJc", 1, 4, 0, 4, OMAHA_SUIT_PROPERTY_NONE);
    parse("AAxx", 1, 0, 2, 1, OMAHA_SUIT_PROPERTY_NONE);
    parse("AKQJds", 1, 0, 0, 4, OMAHA_SUIT_PROPERTY_DS);
    parse("AsKsQhJhds", 1, 4, 0, 4, OMAHA_SUIT_PROPERTY_DS);
    parse("AsKdQhJcr", 1, 4, 0, 4, OMAHA_SUIT_PROPERTY_RAINBOW);
    parse("AsKdQhJcQs", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    required_ranks("AKQJds", (int[]){StdDeck_Rank_ACE, StdDeck_Rank_KING,
                   StdDeck_Rank_QUEEN, StdDeck_Rank_JACK}, 4);
    required_ranks("AAxx", (int[]){StdDeck_Rank_ACE}, 1);
    parse("invalidstr", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    parse("AsKdQh", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    parse("AcAdAhAsTs", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    parse("AcAdAhXs", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    parse("AcAdAhX", 1, 3, 1, 1, OMAHA_SUIT_PROPERTY_NONE);
    parse("KQJTss", 1, 0, 0, 4, OMAHA_SUIT_PROPERTY_SS);
    parse("KQTNss", 0, 0, 0, 0, OMAHA_SUIT_PROPERTY_NONE);
    instantiate("AsKdQhJc", "", 1);
    instantiate("AsKdQhJc", "As", 0);
    instantiate("AAAx", "Kc", 188);
    instantiate("AKQJds", "", 36);
    instantiate("AsKsQhJhds", "", 1);
    instantiate("AsKdQhJcr", "", 1);
    if (failures) return 1;
    puts("Omaha parsing and instantiation passed");
    return 0;
}
