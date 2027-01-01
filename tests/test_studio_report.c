/* Opt-in tests of the native Studio report reader. */
#define PE_STUDIO_REPORT_TEST
#ifndef PE_STUDIO_SOURCE
#define PE_STUDIO_SOURCE "../tools/poker_eval_studio.c"
#endif
#include PE_STUDIO_SOURCE

#define CHECK(condition) do { if (!(condition)) { \
    fprintf(stderr, "Failure at %s:%d: %s\n", __FILE__, __LINE__, #condition); \
    exit(1); } } while (0)

int main(void)
{
    App *app = calloc(1u, sizeof(*app));
    CHECK(app != NULL);
    CHECK(card_count("Ks9d6d2d3d") == 5);
    CHECK(card_count("Ks 9d,6d") == 3);
    CHECK(card_count("Ks 9") < 0);
    {
        char board[16];
        result_table_board("Ks 9d 6d", "3sKh6d9dKs", 5, board, sizeof(board));
        CHECK(strcmp(board, "Ks9d6d3sKh") == 0);
        result_table_board("Ks 9d 6d", "3sKh6d9dKs", 4, board, sizeof(board));
        CHECK(strcmp(board, "Ks9d6d3s") == 0);
        result_table_board("Ks 9d 6d", "3sKh6d9dAs", 5, board, sizeof(board));
        CHECK(strcmp(board, "Ks9d6d") == 0);
    }

    i_solve_capture_report(app, "telemetry\nSTRAT", strlen("telemetry\nSTRAT"));
    i_solve_capture_report(app, "EGY REPORT old\n", strlen("EGY REPORT old\n"));
    CHECK(strstr(app->strategy_output, "STRATEGY REPORT old") != NULL);
    {
        const char *next = "more\nSTRATEGY REPORT middle\nSTRATEGY REPORT new\n";
        i_solve_capture_report(app, next, strlen(next));
        CHECK(strcmp(app->strategy_output, "STRATEGY REPORT new\n") == 0);
    }
    i_solve_capture_report(app, "STRATEGY REPORT old\nSTRAT",
                           strlen("STRATEGY REPORT old\nSTRAT"));
    i_solve_capture_report(app, "EGY REPORT next\n", strlen("EGY REPORT next\n"));
    CHECK(strcmp(app->strategy_output, "STRATEGY REPORT next\n") == 0);
    {
        char block[2048];
        memset(block, 'x', sizeof(block));
        for (size_t i = 0u; i < sizeof(app->strategy_output) / sizeof(block) + 2u; ++i)
            i_solve_capture_report(app, block, sizeof(block));
        CHECK(app->strategy_capture_truncated);
        CHECK(app->strategy_output_length == sizeof(app->strategy_output) - 1u);
        i_solve_capture_report(app, "STRATEGY REP", strlen("STRATEGY REP"));
        i_solve_capture_report(app, "ORT fresh\n", strlen("ORT fresh\n"));
        CHECK(strcmp(app->strategy_output, "STRATEGY REPORT fresh\n") == 0);
        CHECK(!app->strategy_capture_truncated);
    }
    i_solve_scan_output(app, "progress iteration=1 total=10 fraction=0.1 ",
                        strlen("progress iteration=1 total=10 fraction=0.1 "));
    {
        const char *tail = "exploitability_mbb=0 target_mbb=0 br_mode=unmeasured\n";
        i_solve_scan_output(app, tail, strlen(tail));
        CHECK(app->telemetry_iteration == 1u);
        CHECK(!app->final_metrics_valid);
    }
    {
        const char *first = "KcKh9c9h\t0\tP1\tcheck=38%,bet=62%\tcheck=pending,bet=pending";
        const char *second = "QsJs8c8h\t0\tP1\tcheck=70%,bet=30%\tcheck=pending,bet=pending";
        strategy_table_add_row(app, first);
        strategy_table_add_row(app, second);
        CHECK(app->strategy_row_count == 2u);
        CHECK(!pe_finite_double(app->monker_hands[0].evs[0]));
        strategy_table_apply_ev_update_at(app, 0u,
            "ev_update\tQsJs8c8h\t0\tP1\tcheck=9,bet=8");
        CHECK(!pe_finite_double(app->monker_hands[0].evs[0]));
        strategy_table_apply_ev_update_at(app, 1u,
            "ev_update\tQsJs8c8h\t0\tP1\tbet=-1.250+/-0.750[n=8],check=0.000+/-0.000[n=8]");
        CHECK(app->monker_hands[1].evs[0] == 0.0);
        CHECK(app->monker_hands[1].evs[1] == -1.25);
        CHECK(!pe_finite_double(app->monker_hands[0].evs[1]));
        strategy_table_apply_ev_update_at(app, 0u,
            "ev_update\tKcKh9c9h\t0\tP1\tcheck=2,check=3,bet=pending");
        CHECK(!pe_finite_double(app->monker_hands[0].evs[0]));
        CHECK(!pe_finite_double(app->monker_hands[0].evs[1]));
    }
    free(app);
    puts("Studio report regression tests passed");
    return 0;
}
