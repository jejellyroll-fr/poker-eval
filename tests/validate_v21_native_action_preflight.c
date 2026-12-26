#include "poker_eval/engine/solvers/cfr/mpf_tree.h"

#include <stdio.h>
#include <string.h>

static int fail(const char *path, const char *reason)
{
    fprintf(stderr, "%s: %s\n", path, reason);
    return 1;
}

int main(int argc, char **argv)
{
    static const char *expected_labels[] = {
        "CALL", "RAISE_25", "RAISE_33", "RAISE_50", "RAISE_75", "RAISE_100"
    };
    static const double expected_sizes[] = {0.25, 0.33, 0.50, 0.75, 1.00};
    int file_index;

    if (argc < 2)
    {
        fprintf(stderr, "usage: %s TREE.json [TREE.json ...]\n", argv[0]);
        return 2;
    }
    for (file_index = 1; file_index < argc; ++file_index)
    {
        mpf_tree_error_t error = {0};
        mpf_tree_def_t *tree = mpf_tree_load_json_file(argv[file_index], &error);
        mpf_tree_node_t *root;
        int i;
        if (tree == NULL)
        {
            return fail(argv[file_index], error.message[0] ? error.message : "parse failed");
        }
        if (!mpf_tree_validate(tree, &error))
        {
            mpf_tree_free(tree);
            return fail(argv[file_index], error.message[0] ? error.message : "validation failed");
        }
        root = &tree->nodes[tree->root_index];
        if (root->type != MPF_TREE_NODE_PLAYER || root->action_count != 6 ||
            !root->has_snapshot || root->snapshot.to_call != 0.0 ||
            root->bet_size_count != 5 || !root->use_pot_sizing)
        {
            mpf_tree_free(tree);
            return fail(argv[file_index], "root shape/sizing profile does not match v2.1 contract");
        }
        for (i = 0; i < 5; ++i)
        {
            /* MPF stores sizing fractions as IEEE-754 doubles. This tolerance
             * only accepts the binary representation of the exact rational
             * values frozen in the v2.1 action map; it is not an EV tolerance. */
            if (root->bet_sizes[i] - expected_sizes[i] > 1e-12 ||
                expected_sizes[i] - root->bet_sizes[i] > 1e-12)
            {
                mpf_tree_free(tree);
                return fail(argv[file_index], "native pot fraction changed");
            }
        }
        for (i = 0; i < 6; ++i)
        {
            char label[32];
            if (i == 0)
            {
                if (root->actions[i].type != MPF_TREE_ACTION_CALL)
                {
                    mpf_tree_free(tree);
                    return fail(argv[file_index], "semantic CHECK is not native CALL");
                }
                strcpy(label, "CALL");
            }
            else if (root->actions[i].type == MPF_TREE_ACTION_RAISE &&
                     root->actions[i].size_index == i - 1)
            {
                int percent = (int)(root->bet_sizes[i - 1] * 100.0 + 0.5);
                (void)snprintf(label, sizeof(label), "RAISE_%d", percent);
            }
            else
            {
                mpf_tree_free(tree);
                return fail(argv[file_index], "native action type/size index changed");
            }
            if (strcmp(label, expected_labels[i]) != 0)
            {
                mpf_tree_free(tree);
                return fail(argv[file_index], "native action label changed");
            }
        }
        mpf_tree_free(tree);
    }
    printf("validated %d exact v2.1 native trees\n", argc - 1);
    return 0;
}
