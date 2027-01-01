# Preflop solver checkpoints and resume

`pe-preflop-solve --checkpoint FILE` saves a version 2 checkpoint, at the end
of the solve and every `--checkpoint-interval` iterations. `--resume FILE`
continues a solve from that file.

## The game fingerprint

Each solve computes one game fingerprint. It covers:

- the game and the player count;
- the root street, the board and the board abstraction;
- the blinds, the ante and the minimum raise;
- every stack;
- the per-seat root posts and the externally funded dead money (the splash);
- the postflop root pot;
- the ranges;
- the solver tree content;
- the stopping targets (exploitability, NashConv and the maximum
  best-response gap).

The fingerprint covers the game that was parsed, not the spelling of the
command line: `--street preflop` and no `--street` are the same game, and a
tree is named by its content, not by its path.

A native Monker preflop tree is seated from its own header, so the header's
posts, dead money and stacks enter the fingerprint. Importing the same header
again names the same game; changing its posts or its dead money names another
(`tests/check_pe_preflop_monker_identity.cmake`).

The checkpoint stores the fingerprint as its game hash. The report writes the
same value as `game_fingerprint`, and the `--ev-output` JSONL manifest writes
it as `context_identity` (`context_identity_kind: game_fingerprint`). A
consumer can compare the three and refuse an artifact from another game.

`--resume` loads a checkpoint only when its stored fingerprint equals the
fingerprint of the current run. A different splash, root post, blind, stack,
range, board, tree or stopping target is refused with a non-zero exit and no
report.

## Checkpoints from before this change

The fingerprint now covers the root. Checkpoints written before that change
store the old, smaller fingerprint.

`--resume` refuses such a checkpoint, even when the game and the options did
not change.

Reason: the old fingerprint did not cover the root, so it could not tell two
splash games apart.

## How to restart a solve

Start the solve again without `--resume`:

```bash
pe-preflop-solve --checkpoint spot.ckpt --output spot.json ...
```

The run starts from iteration 0 and writes a new checkpoint with the current
fingerprint. Use a new checkpoint path, or delete the old file, so you keep
the old result until you no longer need it.

A resumed solve that is refused does not modify the checkpoint and does not
write a report.
