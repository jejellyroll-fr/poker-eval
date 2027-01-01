# PLO4 runout lock study in Studio

The Strategy locks panel opens an offline HU PLO4 high study. It uses the
existing synthetic sequence-form game in `research/node_lock_wave1/plo4_modes.py`.
The flop, ranges, two possible turn cards and two possible river cards are
fixed by that fixture. The pot is 10 bb, stacks are 100 bb, and there is no
rake. The lock point is the river decision after five checks and an IP pot bet.

## Workflow

1. Run `python3 tools/studio_plo4_editor.py` from the repository root. The Studio launcher remains disabled until native enforcement, selection manifests and paired reporting are verified.
2. Select a single runout, a native texture, or all represented runouts and
   preview. The preview shows each hand's baseline mix and joint decision
   reach, along with selected and excluded reach. Structural siblings may have
   zero baseline reach.
3. Select explicit hands, enter fold/call/pot-raise percentages and apply.
   Undo and clear restore the pending edits. A confirmation precedes application.
4. Re-solve to compare the baseline, a flop re-solve with the selected locks,
   and an IP best response to the frozen OOP policy with those locks. Results
   include root EV, constrained and unrestricted NashConv, conditional decision
   EVs by street, selected action EVs and an audit of the applied mixes.
   The comparison shows root EV deltas against the baseline and requested and
   applied action frequencies for each locked hand. Conditional action EVs are
   marked unavailable when no decision reach is recorded for that mode.
5. Save the immutable scenario and result in a dedicated directory. Reopen
   validates the scenario against the current tree and baseline. Cancel stops
   the isolated worker and discards its temporary files.

The preview freezes the selection controls. To choose another runout scope,
cancel any active solve, clear the locks and use **New selection**. This also
discards the previous selection's undo history and displayed result.

The study requires Python 3, Tk, NumPy and SciPy. Set `PE_STUDIO_PYTHON` to
the interpreter containing those dependencies before launching Studio. Texture
selection additionally prompts for the built poker-eval shared library.
The headless demonstration and tests can be run with the same interpreter.

```sh
python3 tools/studio_plo4_locks.py
python3 -m unittest tests.test_studio_plo4_locks -v
python3 tools/studio_plo4_locks.py --worker scenario.json --output result.json
```

This is a restricted synthetic research fixture. Its chance model and action
menu are limited to the represented cards and pot sizing. It does not propagate
locks into the production native solver or establish full PLO4 convergence.
