# Independent PLO4 Flop Call EV Oracle

`oracle.py` is the independent evidence path for issue #659. It uses only the
Python standard library and rational arithmetic, and it does not link or
import the poker-eval library. It reads the versioned fixture attached to the
issue and reproduces the exact win/tie/split counts, compatible mass, call
price, rake and incremental call EV.

Run it directly:

```
python3 research/plo4_flop_call_ev/oracle.py \
    --fixture tests/fixtures/plo4_flop_call_ev_v1.json
```

The fixture is `tests/fixtures/plo4_flop_call_ev_v1.json`; its digest is in
`tests/fixtures/plo4_flop_call_ev_v1.sha256`. The fixture keeps conditional
holdings, weights and rake in separate blocks and uses synthetic inputs only,
matching the anonymised closing-decision prefix shape from
`jejellyroll-fr/fpdb-3#1282`. The evidence path in
`jejellyroll-fr/poker-claims-lab#51` can consume the same fixture and
counts without building this repository.
