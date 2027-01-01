# Expanded mixed minimax (v1)

Source matrix SHA-256: `ddb5a27556ab7b2e5c1493e1bd9c9cbf57c9b7df1c5910f24c171bd2eca2663b`.
Native hybrid certificates: 64.
Each randomized draw selects one complete policy before the hand.

Expanded worst-case regret: **0.534682193889 chips**.
Best pure regret: 0.815634668736 chips.
Uniform declared-ID expected EV: 19.627712435398 chips.
Old three-candidate mixture under expanded reference: 1.301946195165 chips.

| Candidate | Weight | Pure max regret | Uniform-ID EV |
|---|---:|---:|---:|
| A | 0.655541278937 | 0.815634668736 | 19.694286902358 |
| AB | 0.000000000000 | 1.743980946071 | 19.112798111854 |
| ABC | 0.000000000000 | 2.497122248495 | 18.601085368394 |
| AC | 0.000000000000 | 1.568775971161 | 19.182574158899 |
| B | 0.000000000000 | 1.826124749034 | 18.919525412139 |
| BC | 0.000000000000 | 2.875468095571 | 18.407812668680 |
| C | 0.000000000000 | 1.936942880874 | 18.989301459184 |
| certified_transfer | 0.000000000000 | 2.497122248495 | 18.601085368394 |
| none | 0.000000000000 | 1.552238805970 | 19.501014202644 |
| target_category_argmax | 0.344458721063 | 1.552238805970 | 19.501014202644 |
| target_solver | 0.000000000000 | 15.684422393509 | 10.340845016002 |

Regret reference is recomputed from the candidate family in this report.
Model IDs are a constructed finite set; no population-frequency claim is implied.
