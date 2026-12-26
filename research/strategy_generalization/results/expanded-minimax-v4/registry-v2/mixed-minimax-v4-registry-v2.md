# Expanded mixed minimax (v4-registry-v2)

Source matrix SHA-256: `8256dcb6cb42f7f68cac6308742b6f98ae93763e7d0720ec94161a1523ce2417`.
Native hybrid certificates: 72.
Each randomized draw selects one complete policy before the hand.

Expanded worst-case regret: **0.534682193889 chips**.
Best pure regret: 0.815634668736 chips.
Uniform declared-ID expected EV: 19.413886608651 chips.
Old three-candidate mixture under expanded reference: 1.301946195165 chips.

| Candidate | Weight | Pure max regret | Uniform-ID EV |
|---|---:|---:|---:|
| A | 0.655541278937 | 0.815634668736 | 19.454237530784 |
| AB | 0.000000000000 | 1.743980946071 | 18.834209019520 |
| ABC | 0.000000000000 | 2.497122248495 | 18.295670880620 |
| AC | 0.000000000000 | 1.568775971161 | 18.915699391884 |
| B | 0.000000000000 | 1.826124749034 | 18.717066036443 |
| BC | 0.000000000000 | 2.875468095571 | 18.178527897543 |
| C | 0.000000000000 | 1.936942880874 | 18.798556408807 |
| certified_transfer | 0.000000000000 | 2.497122248495 | 18.295670880620 |
| none | 0.000000000000 | 1.552238805970 | 19.337094547707 |
| target_category_argmax | 0.344458721063 | 1.552238805970 | 19.337094547707 |
| target_solver | 0.000000000000 | 15.684422393509 | 10.224354748244 |

Regret reference is recomputed from the candidate family in this report.
Model IDs are a constructed finite set; no population-frequency claim is implied.
