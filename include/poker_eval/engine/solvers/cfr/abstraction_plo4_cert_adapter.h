/*
 * Exact original-game certification for versioned abstraction strategies.
 * This adapter composes the abstraction port with the existing PLO4 river
 * certification lane; it does not add a second best-response implementation.
 */

#ifndef POKER_EVAL_ABSTRACTION_PLO4_CERT_ADAPTER_H
#define POKER_EVAL_ABSTRACTION_PLO4_CERT_ADAPTER_H

#include <poker_eval/solver/pe_abstraction.h>
#include <poker_eval/solver/pe_plo4_certification.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Evaluate a bucket strategy with both original-game and bucket-constrained
 * PLO4 river best responses.
 *
 * `bucket_strategy` is row-major [infoset][model bucket][action], with two
 * actions for each of the four infosets declared by pe_plo4_certification.h.
 * Each used row must be a normalized distribution. Optional `row_present` has
 * one byte per [infoset][bucket]; a missing row used by any range combo is an
 * error. The model must have provenance matching the exact river board and
 * EvalContext. The returned BR is measured on concrete range combos and the
 * original river tree, regardless of whether the abstraction is lossy. The
 * result also carries an abstract diagnostic whose response must use one
 * action per bucket and infoset; this value is not an original-game
 * certificate. Compare it with the original-game BR to observe abstraction
 * loss, without treating the difference as a formal error bound.
 *
 * The certification game pads unequal range lengths with blocked, zero-prior
 * combo slots. Those unreachable slots receive a deterministic first action
 * solely to satisfy the evaluator's vector shape; no real range combo receives
 * a fallback policy.
 */
pe_solver_status_t pe_abstraction_plo4_river_certify(
    const EvalContext *ctx,
    const pe_abstraction_model_t *model,
    const pe_plo4_cert_spec_t *spec,
    const double *bucket_strategy,
    const uint8_t *row_present,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_ABSTRACTION_PLO4_CERT_ADAPTER_H */
