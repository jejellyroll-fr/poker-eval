#include <poker_eval/solver/pe_multiboard_settlement.h>
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { pe_mb_settle_input_t input; pe_mb_settle_result_t expected; } settlement_case_t;
#include "multiboard_settlement_fixture.h"
int main(void)
{
    {
        pe_mb_board_weights_t rows[2] = {{{3, 1}}, {{0, 1}}};
        CHECK(pe_mb_board_weights_valid(rows, 2, 2, 2));
        CHECK(!pe_mb_board_weights_valid(rows, 2, 1, 2));
        CHECK(!pe_mb_board_weights_valid(NULL, 1, 2, 2));
        rows[1].board[2] = 1;
        CHECK(!pe_mb_board_weights_valid(rows, 2, 2, 2));
    }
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
        pe_mb_settle_result_t equal;
        pe_mb_board_weights_t weights[PE_MB_SETTLE_PLAYERS] = {0};
        for (int k = 0; k < result.pots; ++k)
            for (int b = 0; b < cases[i].input.boards; ++b) weights[k].board[b] = 1;
        CHECK(!pe_mb_settle_weighted(&cases[i].input, weights, (size_t)result.pots, &equal));
        CHECK(!memcmp(&result, &equal, sizeof(result)));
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
    {
        pe_mb_settle_input_t c = {0};
        pe_mb_board_weights_t w[2] = {{{3, 1, 0, 0}}, {{1, 3, 0, 0}}};
        c.players=3; c.boards=2; c.button=0;
        c.contributions[0]=5; c.contributions[1]=10; c.contributions[2]=20;
        c.high[0][0]=3; c.high[0][1]=2; c.high[0][2]=1;
        c.high[1][0]=2; c.high[1][1]=3;
        CHECK(!pe_mb_settle_weighted(&c,w,2,&result));
        CHECK(result.pots==2 && result.refunds[2]==10);
        CHECK(result.awards[0]==11 && result.awards[1]==14 && result.awards[2]==10);
        unchanged=result;
        CHECK(pe_mb_settle_weighted(&c,w,1,&result) && !memcmp(&result,&unchanged,sizeof(result)));
        w[1].board[0]=w[1].board[1]=0;
        CHECK(pe_mb_settle_weighted(&c,w,2,&result) && !memcmp(&result,&unchanged,sizeof(result)));
        w[1].board[0]=1; w[1].board[2]=1;
        CHECK(pe_mb_settle_weighted(&c,w,2,&result) && !memcmp(&result,&unchanged,sizeof(result)));
        w[1].board[2]=0; w[1].board[0]=UINT64_C(1000000000000001);
        CHECK(pe_mb_settle_weighted(&c,w,2,&result) && !memcmp(&result,&unchanged,sizeof(result)));
        /* Large products exceed uint64_t, but proportional shares remain exact. */
        c.contributions[0]=c.contributions[1]=c.contributions[2]=INT64_C(1000000000000000);
        w[0].board[0]=UINT64_C(1000000000000000); w[0].board[1]=w[0].board[0];
        CHECK(!pe_mb_settle_weighted(&c,w,1,&result));
        CHECK(result.awards[0]==INT64_C(1500000000000000) &&
              result.awards[1]==INT64_C(1500000000000000) && result.awards[2]==0);
    }
    {
        pe_mb_settle_input_t c={0};
        pe_mb_board_weights_t w={{1,2,3,4}};
        c.players=4; c.boards=4;
        for (int p=0; p<4; ++p) { c.contributions[p]=5; c.high[p][p]=1; }
        CHECK(!pe_mb_settle_weighted(&c,&w,1,&result));
        CHECK(result.awards[0]==2 && result.awards[1]==4 &&
              result.awards[2]==6 && result.awards[3]==8);
    }
    /* Independent small-integer oracle for two boards and remainder ties. */
    for (int stake=1; stake<=30; ++stake) for (int a=0; a<=7; ++a) for (int b=0; b<=7; ++b) {
        if (!a && !b) continue;
        pe_mb_settle_input_t c={0};
        pe_mb_board_weights_t w={{0}};
        c.players=2; c.boards=2;
        c.contributions[0]=c.contributions[1]=stake;
        c.high[0][0]=1; c.high[1][1]=1;
        w.board[0]=(uint64_t)a; w.board[1]=(uint64_t)b;
        int amount=2*stake, first=amount*a/(a+b), second=amount*b/(a+b);
        if (first+second<amount) {
            if (amount*a%(a+b)>=amount*b%(a+b)) ++first;
            else ++second;
        }
        CHECK(!pe_mb_settle_weighted(&c,&w,1,&result));
        CHECK(result.awards[0]==first && result.awards[1]==second);
    }
    return 0;
}
