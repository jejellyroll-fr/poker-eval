/*
 * monker_differential_dump.c - test-only decoder output for the optional
 * PreflopAdvisor differential harness.
 *
 * Reads a real .tree/.mkr pair through the C Monker adapter and writes the
 * decoded strategy rows to a binary file that
 * test_monker_preflop_advisor_diff.py compares with PreflopAdvisor.  This
 * helper holds no fixture and no private data: the Python test skips when the
 * environment variables naming a pair are absent.
 *
 * Binary layout (all integers little-endian, doubles IEEE-754 little-endian):
 *   magic            8 bytes  "PEMKDIFF"
 *   format version   uint32   1
 *   decoder version  uint32   pe_monker_strategy_decoder_version()
 *   class count      uint32
 *   node count       uint32
 *   decision count   uint32
 *   root index       uint32
 *   street           uint32
 *   for each decision node in ascending node index:
 *     node index     uint32
 *     action count   uint32
 *     for each class in class index order:
 *       specified    uint32   1 = byte-quantized row, 0 = absent row
 *       step sum     uint32   decoded half-point sum (0 for an absent row)
 *       probabilities action count x double, in tree child order
 */

#include <poker_eval/engine/solvers/cfr/mpf_tree.h>
#include <poker_eval/solver/pe_monker.h>
#include <poker_eval/solver/pe_monker_classes.h>
#include <poker_eval/solver/pe_monker_strategy.h>

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DUMP_MAX_ACTIONS 32u

static int put_u32(FILE *file, uint32_t value)
{
    unsigned char bytes[4];
    bytes[0] = (unsigned char)value;
    bytes[1] = (unsigned char)(value >> 8);
    bytes[2] = (unsigned char)(value >> 16);
    bytes[3] = (unsigned char)(value >> 24);
    return fwrite(bytes, 1u, sizeof(bytes), file) == sizeof(bytes) ? 0 : -1;
}

static int put_f64(FILE *file, double value)
{
    uint64_t bits;
    unsigned char bytes[8];
    unsigned index;
    if (sizeof(value) != sizeof(bits))
        return -1;
    memcpy(&bits, &value, sizeof(bits));
    for (index = 0u; index < 8u; ++index)
        bytes[index] = (unsigned char)(bits >> (8u * index));
    return fwrite(bytes, 1u, sizeof(bytes), file) == sizeof(bytes) ? 0 : -1;
}

int main(int argc, char **argv)
{
    const char *tree_path;
    const char *mkr_path;
    const char *output_path;
    mpf_tree_def_t *tree = NULL;
    pe_monker_mkr_t archive;
    pe_monker_mkr_metadata_t metadata;
    pe_monker_mkr_strategy_t stored;
    pe_monker_classes_t *classes = NULL;
    pe_monker_strategy_t *view = NULL;
    pe_monker_tree_header_t header;
    char entry[32];
    FILE *output = NULL;
    uint32_t class_count;
    uint32_t decision_count = 0u;
    uint32_t node;
    int exit_code = 1;

    memset(&archive, 0, sizeof(archive));
    memset(&metadata, 0, sizeof(metadata));
    memset(&stored, 0, sizeof(stored));
    memset(&header, 0, sizeof(header));

    if (argc != 4) {
        fprintf(stderr,
                "usage: %s <tree> <mkr> <output>\n",
                argc > 0 ? argv[0] : "monker_differential_dump");
        return 2;
    }
    tree_path = argv[1];
    mkr_path = argv[2];
    output_path = argv[3];

    if (pe_monker_tree_load(tree_path, &tree) != PE_MONKER_OK || tree == NULL) {
        fprintf(stderr, "FAILED: C reader rejected tree %s\n", tree_path);
        goto cleanup;
    }
    if (pe_monker_tree_read_header(tree_path, &header) != PE_MONKER_OK) {
        fprintf(stderr, "FAILED: C reader could not read the header of %s\n",
                tree_path);
        goto cleanup;
    }
    if (header.street < 0 || header.street > 3) {
        fprintf(stderr, "FAILED: unsupported tree street %d\n",
                (int)header.street);
        goto cleanup;
    }
    if (snprintf(entry, sizeof(entry), "storedstrategy%d",
                 (int)header.street) >= (int)sizeof(entry)) {
        fprintf(stderr, "FAILED: stored strategy entry name overflow\n");
        goto cleanup;
    }
    if (pe_monker_mkr_read(mkr_path, &archive) != PE_MONKER_MKR_OK) {
        fprintf(stderr, "FAILED: C reader rejected archive %s\n", mkr_path);
        goto cleanup;
    }
    if (pe_monker_mkr_read_metadata(&archive, &metadata) !=
            PE_MONKER_MKR_OK ||
        metadata.version != PE_MONKER_MKR_SUPPORTED_VERSION) {
        fprintf(stderr,
                "FAILED: metadata version is missing or not the supported %d\n",
                (int)PE_MONKER_MKR_SUPPORTED_VERSION);
        goto cleanup;
    }
    if (pe_monker_mkr_read_strategy(&archive, entry, &stored) !=
        PE_MONKER_MKR_OK) {
        fprintf(stderr, "FAILED: C reader could not read %s from %s\n",
                entry, mkr_path);
        goto cleanup;
    }
    if (pe_monker_classes_create(&classes) != PE_MONKER_OK || classes == NULL) {
        fprintf(stderr, "FAILED: could not build the four-card class table\n");
        goto cleanup;
    }
    if (pe_monker_strategy_open(tree, &stored, classes, &view) !=
            PE_MONKER_OK ||
        view == NULL) {
        fprintf(stderr,
                "FAILED: strategy slots do not bind to %s\n", tree_path);
        goto cleanup;
    }

    class_count = pe_monker_strategy_class_count(view);
    for (node = 0u; node < (uint32_t)tree->node_count; ++node)
        if (tree->nodes[node].action_count > 0)
            ++decision_count;
    if (class_count == 0u || decision_count == 0u) {
        fprintf(stderr, "FAILED: strategy has no classes or decisions\n");
        goto cleanup;
    }

    output = fopen(output_path, "wb");
    if (output == NULL) {
        fprintf(stderr, "FAILED: could not open %s for writing\n", output_path);
        goto cleanup;
    }
    if (fwrite("PEMKDIFF", 1u, 8u, output) != 8u ||
        put_u32(output, 1u) != 0 ||
        put_u32(output, pe_monker_strategy_decoder_version()) != 0 ||
        put_u32(output, class_count) != 0 ||
        put_u32(output, (uint32_t)tree->node_count) != 0 ||
        put_u32(output, decision_count) != 0 ||
        put_u32(output, (uint32_t)tree->root_index) != 0 ||
        put_u32(output, (uint32_t)header.street) != 0) {
        fprintf(stderr, "FAILED: could not write the dump header\n");
        goto cleanup;
    }

    for (node = 0u; node < (uint32_t)tree->node_count; ++node) {
        const mpf_tree_node_t *tree_node = &tree->nodes[node];
        uint32_t class_index;
        int action_count = tree_node->action_count;
        if (action_count <= 0)
            continue;
        if (action_count > (int)DUMP_MAX_ACTIONS) {
            fprintf(stderr,
                    "FAILED: node %u has %d actions, above the %u supported\n",
                    node, action_count, DUMP_MAX_ACTIONS);
            goto cleanup;
        }
        if (put_u32(output, node) != 0 ||
            put_u32(output, (uint32_t)action_count) != 0) {
            fprintf(stderr, "FAILED: could not write node %u\n", node);
            goto cleanup;
        }
        for (class_index = 0u; class_index < class_count; ++class_index) {
            int cards[4];
            double probabilities[DUMP_MAX_ACTIONS];
            pe_monker_strategy_row_provenance_v1_t provenance;
            uint16_t provenance_actions;
            uint32_t specified;
            int action;

            if (pe_monker_class_representative(classes, class_index,
                                               cards) != PE_MONKER_OK ||
                pe_monker_strategy_probs_with_provenance_v1(
                    view, (int)node, cards, probabilities,
                    (size_t)DUMP_MAX_ACTIONS, &provenance) != PE_MONKER_OK) {
                fprintf(stderr,
                        "FAILED: could not decode node %u class %u\n",
                        node, class_index);
                goto cleanup;
            }
            provenance_actions = provenance.action_count;
            if (provenance_actions != (uint16_t)action_count) {
                fprintf(stderr,
                        "FAILED: node %u class %u decoded %u actions, expected %d\n",
                        node, class_index, (unsigned)provenance_actions,
                        action_count);
                goto cleanup;
            }
            specified =
                provenance.encoding == PE_MONKER_STRATEGY_ROW_BYTE_QUANTIZED
                    ? 1u
                    : 0u;
            if (put_u32(output, specified) != 0 ||
                put_u32(output, (uint32_t)provenance.stored_step_sum) != 0) {
                fprintf(stderr,
                        "FAILED: could not write node %u class %u header\n",
                        node, class_index);
                goto cleanup;
            }
            for (action = 0; action < action_count; ++action)
                if (put_f64(output, probabilities[action]) != 0) {
                    fprintf(stderr,
                            "FAILED: could not write node %u class %u row\n",
                            node, class_index);
                    goto cleanup;
                }
        }
    }
    if (fflush(output) != 0 || fclose(output) != 0) {
        output = NULL;
        fprintf(stderr, "FAILED: could not finish %s\n", output_path);
        goto cleanup;
    }
    output = NULL;
    exit_code = 0;

cleanup:
    if (output != NULL)
        fclose(output);
    pe_monker_strategy_close(view);
    pe_monker_classes_destroy(classes);
    pe_monker_mkr_strategy_free(&stored);
    pe_monker_mkr_metadata_free(&metadata);
    pe_monker_mkr_free(&archive);
    mpf_tree_free(tree);
    return exit_code;
}
