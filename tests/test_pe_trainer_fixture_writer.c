#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/mpf_compact_storage.h>

#include <stdio.h>

int main(int argc, char **argv)
{
    static const double average_strategy[] = {0.7, 0.3};
    cfr_storage_t *storage;
    int result;
    if (argc != 2 || !argv[1] || !argv[1][0])
        return 2;
    storage = cfr_storage_create();
    if (!storage)
        return 1;
    cfr_storage_update_avg(storage, UINT64_C(0x1234), 2,
                           average_strategy, 1.0);
    result = pe_cfr_save_storage(storage, argv[1]);
    cfr_storage_destroy(storage);
    if (result != 0)
    {
        perror("Unable to write trainer fixture");
        return 1;
    }
    return 0;
}
