# Studio strategy locks

Issue #788 starts with an offline, synthetic heads-up NLHE river fixture. Open
**Strategy Locks** in Studio and launch the editor. Python 3 and Tk are required.
On macOS the default is /usr/bin/python3. Set PE_STUDIO_PYTHON to select another
interpreter. The build references the source script and the built
pe-studio-lock-demo executable. Reconfigure after moving the build tree.
The editor is currently enabled on macOS and Linux.

The fixture uses board 2c 7d Th Js Qc, a 10 bb pot, no rake, and two equally
weighted hands per player. P0 checks or bets 5 bb. P1 folds or calls after a bet.
All four private deals are legal. Each decision is keyed by the acting player's
hand, with no access to the other hand. The native helper uses the existing
CFR solver and exact Hold'em hand evaluation.

Select one or more hands at the same actor/node, enter the second action's
percentage and preview before applying. For P0 this is the bet percentage and
for P1 it is the call percentage. Selections overlapping an existing lock are
rejected. Undo and Clear restore the previous lock set or the unlocked game.
Re-solve starts with fresh storage. Cancel terminates the worker and publishes
no result. Save writes a content-addressed scenario and result into the chosen
directory without replacing existing files. Reopen verifies the baseline
digest, tree, ranges, rake, units, hand keys and action order before accepting
the locks. The baseline is generated from this fixture and is embedded in the
scenario. No opponent profiles or population percentages are imported.

Root EV and action EVs are in bb. Villain action EVs are unavailable when the
bet has zero reach. The helper enumerates pure best responses independently
for the two hands per player. Unrestricted NashConv permits deviations from
the locks. Constrained NashConv holds locked decisions fixed. The 0.05 bb
quality indicator is a demonstration threshold for the constrained gap.
Neither metric certifies a larger game.

The first release does not support arbitrary Studio trees, PLO4 runout
selection, aggregate constraints or periodic relocking. The PLO4 extension
remains dependent on the selection and reporting contracts in #789, #790,
#786 and #792.

Run the contract and native integration tests with
`ctest --test-dir <build> -R 'studio_strategy_locks|cfr_node_lock' --output-on-failure`
after building the corresponding test targets and pe-studio-lock-demo.
