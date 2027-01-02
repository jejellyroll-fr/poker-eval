# Range Explorer reference kit

Offline design and regression material for poker-eval, fpdb-3 and PreflopAdvisor. Open Range-Explorer-7-Variantes.html locally. This self-contained French prototype runs in a browser. No solver files, hand histories, player data or screenshots are required.

## Reproduce

From this directory, with Node.js 24 and a poker-eval source checkout, run the following commands. The native comparison requires Bash, Git and a C compiler. The width test uses GNU linker options on Linux.

```sh
node verifier.cjs
node mutations.cjs
bash controle-natif.sh /path/to/poker-eval
# Requires Python with Playwright and its Chromium installation.
# Set CHROMIUM to a browser executable to override the default.
python3 browser.py
# Expected to fail on the affected revisions below.
bash check-width.sh /path/to/poker-eval
```

The native comparison creates a local executable named native. The reference checks were run against poker-eval 55286dd09100515773e4ce5638e62fd29f0e5189. Width was also rechecked at ce63f3eb8669ab582aafab1cc2665a66c0d6f09f. Results on 2027-01-02 in Linux:

| Check | Result | Scope |
|---|---|---|
| verifier.cjs and native.c | 32/32 matching histograms, 66,698,728 hand evaluations per implementation and 12 extra JS checks | Two flops, turn and river for seven games with two Short Deck profiles. Hand evaluations repeat across scenarios. Comparisons are of aggregate counts. |
| mutations.cjs | 25/25 baseline cases passed and 25/25 targeted substitutions killed | JS engine in the HTML only. No production mutation score is claimed. |
| browser.py | Passed in Chromium | Seven selectors, estimates checked against exact legal counts, profile switch, invalid data, dead cards, cancellation, weighted examples, CSV row count, narrow viewport. |
| check-width.sh | **4/6 failed** at both revisions | Both PLO4 parser entry points returned 6 or 12 two-card masks for AA@100 or AA@100,KK@50. Both accepted two valid concrete four-card combos. The command should go green after the fix. |

## Reference contract

The fixture fields n, s and l mean private card count, deck profile (0 standard, 1 trips first, 2 straight first) and Low 8 enabled. The first nine counters are High categories from weakest to strongest for that profile. The remaining five are no qualifying Low, 8-high, 7-high, 6-high and 5-high. They remain zero in high-only games. High and Low are independently selected and each uses all legal, positive-weight combos. Percentages use unrounded legal mass. The tool does not calculate draws, equity, shares of a pot, strategy grades or full solver imports.

The prototype accepts explicit pockets with relative weights and an asterisk for a uniform complete range. Its local pair shorthand means at least two matching ranks. Overlapping combos use maximum weight. This convention is specific to this input mode. Repeated Omaha pair tokens are refused. Native dialects need explicit contracts and separate conformance tests.

## Provenance

AI-assisted project prototype and test harnesses created for this study. Synthetic examples and aggregate counts only. The reference histograms were derived from the prototype and checked against the independent C evaluators at the revision above. The harness includes project headers from a separate checkout. The UI is an experiment, not a released binding. Review provenance and licensing before product integration.
