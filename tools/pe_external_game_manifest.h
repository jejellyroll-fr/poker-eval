#ifndef PE_EXTERNAL_GAME_MANIFEST_H
#define PE_EXTERNAL_GAME_MANIFEST_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/solver/pe_external_traversal.h>

typedef struct pe_external_game_manifest_node_t pe_external_game_manifest_node_t;

typedef struct
{
    pe_external_game_t game;
    pe_external_game_manifest_node_t *nodes;
    size_t node_count;
    uint32_t root_id;
    uint8_t player_count;
    uint8_t version;
    uint8_t hand_card_count;
    char source_sha256[72];
    char tree_sha256[72];
    char range_provenance_sha256[72];
    char chance_provenance_sha256[72];
} pe_external_game_manifest_t;

/* Load the versioned, host-supplied game port used by exact reach reporting.
 * Both file bytes and nodes are bounded by caller supplied non-zero limits. */
int pe_external_game_manifest_load(const char *path, size_t max_bytes,
                                   size_t max_nodes,
                                   pe_external_game_manifest_t *out);
void pe_external_game_manifest_close(pe_external_game_manifest_t *manifest);

/* Decision-state accessors for the report's strict context validator. */
uint64_t pe_external_game_manifest_node_key(const void *state);
uint8_t pe_external_game_manifest_node_actor(const void *state);
int pe_external_game_manifest_node_hand_mask(const void *state,
                                             uint64_t *out_mask);
const char *pe_external_game_manifest_node_context_id(const void *state);
const char *pe_external_game_manifest_node_context_hash(const void *state);
uint16_t pe_external_game_manifest_node_action_count(const void *state);
const char *pe_external_game_manifest_node_action(const void *state,
                                                  uint16_t action);
double pe_external_game_manifest_chance_probability(const void *state,
                                                    uint32_t outcome,
                                                    void *user);

#endif
