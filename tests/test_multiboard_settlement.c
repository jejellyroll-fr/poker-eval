#include <poker_eval/solver/pe_multiboard_settlement.h>
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { pe_mb_settle_input_t input; pe_mb_settle_result_t expected; } settlement_case_t;
#include "multiboard_settlement_fixture.h"
int main(void)
{
    pe_mb_settle_result_t result, unchanged;
    for (size_t i = 0; i < sizeof(cases)/sizeof(cases[0]); ++i) {
        CHECK(!pe_mb_settle(&cases[i].input, &result));
        CHECK(result.pots == cases[i].expected.pots);
        int64_t total = 0, awarded = 0;
        for (int p = 0; p < cases[i].input.players; ++p) {
            CHECK(result.awards[p] == cases[i].expected.awards[p]);
            CHECK(result.refunds[p] == cases[i].expected.refunds[p]);
            total += cases[i].input.contributions[p]; awarded += result.awards[p];
        }
        CHECK(total == awarded);
    }
    pe_mb_settle_input_t bad = cases[0].input;
    memset(&unchanged, 0x5a, sizeof(unchanged)); result = unchanged;
    bad.folded = (1u << bad.players) - 1u;
    CHECK(pe_mb_settle(&bad, &result) && !memcmp(&result, &unchanged, sizeof(result)));
    bad = cases[0].input; bad.contributions[0] = -1;
    CHECK(pe_mb_settle(&bad, &result) && !memcmp(&result, &unchanged, sizeof(result)));
    bad = cases[0].input; bad.hilo = 0; bad.low_qualified[0] = 1;
    CHECK(pe_mb_settle(&bad, &result));
    {
        pe_mb_settle_input_t c = {0};
        c.players = 3; c.boards = 2; c.button = 0; c.hilo = 1;
        c.contributions[0] = c.contributions[1] = c.contributions[2] = 5;
        c.high[0][0] = 3; c.high[1][0] = c.high[1][1] = 2;
        c.low_qualified[0] = 6; c.low[0][1] = c.low[0][2] = 1;
        CHECK(!pe_mb_settle(&c, &result));
        CHECK(result.awards[0] == 7 && result.awards[1] == 6 && result.awards[2] == 2);
        c.hilo = 0; c.low_qualified[0] = 0;
        c.contributions[1] = 10; c.contributions[2] = 20;
        c.high[0][1] = 2; c.high[0][2] = 1; c.high[1][1] = 3;
        CHECK(!pe_mb_settle(&c, &result));
        CHECK(result.pots == 2 && result.refunds[2] == 10);
        CHECK(result.awards[0] == 8 && result.awards[1] == 17 && result.awards[2] == 10);
        c.contributions[0] = c.contributions[1] = c.contributions[2] = INT64_C(1000000000000000);
        CHECK(!pe_mb_settle(&c, &result));
        CHECK(result.awards[0] + result.awards[1] + result.awards[2] == INT64_C(3000000000000000));
    }
    return 0;
}
