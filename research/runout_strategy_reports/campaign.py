"""Read target weights from a validated #536 campaign without running jobs."""
from pathlib import Path

from .report import _cards


def campaign_targets(path, board_bindings):
    from benchmarks.solver.batch_orchestrator import load_campaign

    campaign = load_campaign(Path(path))
    if set(board_bindings) != {job.job_id for job in campaign.jobs}:
        raise ValueError("board bindings must cover exactly the campaign jobs")
    targets = {}
    for job in campaign.jobs:
        binding = board_bindings[job.job_id]
        board = _cards(binding["board"])
        if len(board) != 3 or binding["game_sha256"] != job.game_sha256:
            raise ValueError("campaign board binding does not match game manifest")
        targets[job.job_id] = (board, job.weight)
    return targets, {"campaign_id": campaign.campaign_id,
                     "campaign_manifest_sha256": campaign.document_sha256}
