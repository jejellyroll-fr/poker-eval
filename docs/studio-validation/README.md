# Validation indépendante de Poker Eval Studio

## Verdict

**PARTIAL GO** pour lancer les quatre petits scénarios décrits et consulter les
fréquences et EV d’action après les corrections de cette branche. **NO-GO** pour
considérer les mesures affichées comme une certification de convergence ou
d’équilibre. Les EV globales des joueurs ne sont pas fournies par ce rapport
du solveur. La validation visuelle exhaustive de la version corrigée reste à
faire. La branche ne doit pas être fusionnée automatiquement.

| Variante et street | Exécution native | Verdict |
|---|---|---|
| HU Hold’em river | Rapport terminé, CLI identique, oracle exact sur le petit arbre | PARTIAL GO |
| HU PLO4 river | Rapport terminé, CLI identique, EV corrigées vérifiées à l’écran, oracle exact | PARTIAL GO |
| HU PLO4 turn → river | Rapport terminé avec décisions river, CLI identique, requêtes 4 et 5 cartes | PARTIAL GO |
| HU PLO4 flop → turn → river | Rapport terminé avec décisions sur trois streets, CLI identique, requêtes 3/4/5 cartes | PARTIAL GO |

Ce verdict couvre les fixtures et le chemin CPU testé. Les grandes ranges,
les autres variantes, les budgets longs, Linux et Windows restent à certifier.

## État et environnement

- Base de travail et SHA de master testé
  `9d613ae4da78482f10cc3723545d677e3060e694`.
- Worktree isolé `/private/tmp/poker-studio-e2e-validation`, branche
  `codex/studio-e2e-validation`. Le worktree original et ses modifications
  préexistantes ont été laissés en place. Aucun artefact scientifique figé,
  aucune baseline et aucune configuration CI n’ont été modifiés.
- La PR [#1013](https://github.com/jejellyroll-fr/poker-eval/pull/1013)
  était fusionnée le 31 décembre 2026 à 16:53 UTC, merge
  `72fa0771fed6e07c3009b540e9ac5ff60a1d0d7a`, tête
  `f7ca457cec15d98083f7f73df1119f020b8854dd`. La recherche des PR ouvertes
  dont le titre contient Studio ne renvoyait aucun résultat à la vérification.
- Issues ouvertes examinées [#784](https://github.com/jejellyroll-fr/poker-eval/issues/784)
  (estimation mémoire et limites avant calcul),
  [#787](https://github.com/jejellyroll-fr/poker-eval/issues/787)
  (études de boards, file et reprise),
  [#788](https://github.com/jejellyroll-fr/poker-eval/issues/788)
  (verrous explicites et comparaison à la baseline).
- macOS 27.0.1 ARM64, Apple Clang 21, CMake 4.4.0, NAppGUI 1.7.0.7497
  (`e6e7df24d7fb37125eadffda6d6cdf8df4aa37b9`), OpenMP Homebrew.
  Construction de Studio et de `pe-preflop-solve`, `pe-preflop-tree`,
  `pe-plo4-lane-a`, `pe-plo4-certify`, `pe-plo4-lock-solve` et
  `pe-studio-lock-demo`. Les bibliothèques dynamiques du solveur ont été
  chargées lors des exécutions. NAppGUI est lié statiquement.
- L’interface native a été ouverte avec un bundle macOS temporaire contenant
  un lien vers le binaire compilé. Aucun paquet d’installation macOS n’a été
  validé. Le démon Docker était indisponible. Aucun test graphique Linux ou
  Windows n’a été exécuté. Le compilateur a signalé un décalage entre la
  version du SDK macOS et celle de l’hôte, sans échec au lancement.

## Exécutions et méthode

Les fixtures sont dans [fixtures](fixtures/) et les sorties brutes dans
[evidence](evidence/). Les arbres multistreet prolongent la branche
check/check par une nouvelle ronde de mises. Les branches de mise/call
terminent par un déroulement jusqu’au showdown. Le générateur est
`tests/generate_studio_multistreet_fixtures.py`. Les premières fixtures
turn/flop sans décisions ultérieures ont aussi été exécutées et conservées
comme contrôles de déroulement seul. Les fichiers `*-multistreet` sont ceux
qui vérifient les décisions ultérieures.

Pour chaque calcul, le bouton Solve this spot a lancé le solveur natif. Un
enregistreur local a relayé sans transformation les octets du solveur et
enregistré les arguments. La CLI a été relancée avec les mêmes arguments,
sans mode interactif et avec la seed par défaut rendue explicite. Le rapport
entre `STRATEGY REPORT` et `report_phase=complete` est identique octet pour
octet dans les six exécutions. Les lignes `guarantee=` sont également
identiques. Les arguments et sorties originaux sont conservés comme preuves.
Les chemins locaux dans les traces sont ceux de la session de test.

Paramètres communs `external-mccfr`, `cpu_ref`, f64, un thread, 200
itérations, seed `0x50455f5052464c42`, 256 échantillons BR, 8
échantillons par EV d’action, pot initial 4 BB, mise 2 BB, deux combos par
joueur, sans abstraction de board. Les ranges CLI remplacent les ranges des
fichiers quand elles diffèrent. Le budget court sert à tester le chemin
technique. Il ne garantit aucune convergence.

| Calcul | Lignes du rapport | Exploitabilité / NashConv CLI et Studio, mBB | Gap BR max / moyen, mBB |
|---|---:|---:|---:|
| Hold’em river | 8 | 1142,578125 / 1142,578125 | 687,500 / 571,289062 |
| PLO4 river | 8 | 630,859375 / 630,859375 | 437,500 / 315,429688 |
| PLO4 turn multistreet | 145 | 730,468750 / 730,468750 | 558,593750 / 365,234375 |
| PLO4 flop multistreet | 257 | 796,875000 / 796,875000 | 445,312500 / 398,437500 |

Ce sont les chiffres **empiriques** du solveur, avec `br_mode=sampled`,
`br_estimator=confidence-guided` et 1024 observations rapportées. Les
chiffres ne sont pas des bornes certifiées. `unit=chips/game` et 1000 mBB
par BB pour une grosse blind de 1. Les probabilités des lignes sont
imprimées à 0,1 point de pourcentage et les EV à trois décimales dans la
trace, deux décimales dans la grille. Le test accepte 0,002 sur la somme
des probabilités imprimées et 0,0005 unité sur une EV imprimée.

### Oracle river

Un évaluateur de mains indépendant applique les règles Hold’em et, en
PLO4, exactement deux cartes privées et trois cartes du board. Les EV de
fold sont nulles dans la convention du rapport. Les calls dont toutes les
mains adverses légales donnent le même résultat sont contrôlés exactement
à l’arrondi près. Pour les autres, le test vérifie les bornes des paiements.

`tests/studio_river_oracle.py` énumère en plus les 16 stratégies pures de
chaque joueur et leurs 256 paires, avec les deals légaux équiprobables.
SciPy propose des stratégies mixtes, puis un certificat primal/dual est
vérifié en fractions exactes. La valeur est centrée en retranchant 2 au gain
du joueur 0. Le NashConv indépendant ci-dessous utilise la stratégie du
rapport **arrondie à 0,1 %** et une meilleure réponse exhaustive à cette
stratégie arrondie.

| River | Valeur d’équilibre exacte centrée | EV P0 / P1 de la stratégie arrondie, BB | NashConv indépendant, BB |
|---|---:|---:|---:|
| Hold’em | -4/3 | 0,691033 / 3,308967 | 0,346594 |
| PLO4 | -2/3 | 1,303408 / 2,696592 | 0,398859 |

Les EV globales de cette table sont calculées par l’oracle, elles ne sont
pas affichées par Studio. Les NashConv exhaustifs diffèrent des estimations
BR du tableau précédent. Le test ne valide donc pas la métrique empirique
comme un NashConv exact. Aucun oracle d’équilibre exact n’a été calculé
pour les arbres multistreet. Les EV d’action non terminales sont des
estimations conditionnelles à huit échantillons avec incertitude.

### Interface et captures

- [Avant calcul](evidence/studio-before.png)
- [Hold’em river](evidence/studio-holdem-river.png)
- [PLO4 river avant correction](evidence/studio-plo4-river.png) et
  [après correction des EV](evidence/studio-plo4-river-fixed.png)
- [Turn multistreet](evidence/studio-plo4-turn-multistreet.png) et
  [board cinq cartes](evidence/studio-plo4-turn-board5.png)
- [Flop multistreet](evidence/studio-plo4-flop-multistreet.png),
  [3 cartes](evidence/studio-plo4-flop-board3.png),
  [4 cartes](evidence/studio-plo4-flop-board4.png),
  [5 cartes](evidence/studio-plo4-flop-board5.png) et
  [décision river avant correction du dessin](evidence/studio-plo4-flop-river-node.png)
  et [décision river corrigée](evidence/studio-plo4-flop-river-final.png).

La grille river corrigée affiche par exemple pour `9cKc9hKh` au nœud 0
check 93,3 % / bet 6,7 %, EV -1,25 / -2,00, conformément à la trace.
Pour le nœud 16 de la requête `Ks9d6dKh3s`, la capture affiche
`8c8hJsQs` à 50 % / 50 %, EV -0,50 / -0,50, comme
[la réponse du solveur](evidence/plo4-flop-query5-sampled.txt).
Les requêtes sur 2d et 3d n’ont trouvé aucune ligne dans cette exécution
flop. Une absence de données peut donc être légitime. Les nœuds doivent
être sélectionnés sur la street correspondante. Le dessin de table montrait
seulement les cartes du board racine sur une décision river. La correction
finale reconstruit le board affiché à partir du root et de la sélection.
Elle est testée unitairement et confirmée sur la capture river corrigée.
Certaines étiquettes de statut
sont visiblement tronquées dans les captures macOS.

L’arrêt avant la première mesure a affiché `br_mode=unmeasured`, sans
présenter zéro comme mesure finale. Un pilote `/usr/bin/false` a produit
`SOLVE ERROR` et un code 1. Release solver a été actionné après un calcul
terminé. La reprise CLI avec checkpoint compatible a réussi, celle avec
pot modifié a été rejetée. La reprise interactive après interruption forcée
n’a pas été certifiée. La grille s’est actualisée après changement de board
et sélection de nœud. Les requêtes sans résultat peuvent donner une grille
vide, et leur libellé mérite une validation supplémentaire. Les petits
rapports ont terminé sans gel observé. Aucun test de réactivité chronométré
sur un rapport réel de plusieurs mégaoctets n’a été effectué.

### Défauts et corrections

1. Les suffixes `+/-…[n=…]` faisaient échouer la conversion des EV et
   affichaient zéro. Le parseur associe désormais les EV par nom d’action,
   conserve les valeurs non mesurées sous forme de tiret et rejette les
   doublons ambigus.
2. Le champ BR était vide à l’ouverture. Il est initialisé à 256.
3. Le compteur ne reconnaissait pas les boards compacts. Il accepte les
   paires rang/couleur contiguës et les séparateurs. Les requêtes plus
   courtes que la street racine sont évitées.
4. La capture conserve le dernier marqueur de rapport dans un bloc et
   reconnaît les marqueurs fragmentés. Les tests couvrent le remplacement
   et la saturation du tampon.
5. Le dessin de table utilise désormais le runout sélectionné lorsqu’il
   contient le board racine, dans la limite de la street affichée.

## Tests et reproduction

Depuis la racine du dépôt, après construction de Studio avec
`bash build_studio.sh` et configuration de `build-studio`
avec NAppGUI

```sh
cmake --build build-studio --target pe-studio-report-test
build-studio/tools/pe-studio-report-test
python3 tests/studio_report_mutations.py
python3 tests/studio_e2e.py --binary build-studio/tools/pe-preflop-solve
python3 tests/studio_river_oracle.py
```

Le test natif inclut le lecteur réel. Il couvre les lectures fragmentées,
le remplacement, la saturation, les valeurs non mesurées, l’identité
main/nœud/joueur, l’ordre des EV et le calcul du board de table. Six
mutations compilées séparément ont toutes été détectées. Le script de
mutation requiert un build Unix Makefiles et ne modifie que des copies
temporaires. L’oracle d’équilibre requiert SciPy et NumPy.

Pour enregistrer une nouvelle exécution graphique bornée, copier une fixture
dans un répertoire temporaire, puis lancer Studio avec
`PE_STUDIO_AUDIT_BINARY` pointant vers le solveur et
`PE_STUDIO_AUDIT_DIR` vers un répertoire inexistant. Sélectionner
`tests/studio_audit_runner.py` comme pilote. Le script écrit les arguments
et la sortie brute sans modifier leur contenu. Pour les essais d’arrêt forcé,
utiliser directement le pilote natif. Le test de rejeu vérifie également
les réponses aux requêtes de board enregistrées contre la CLI.

Les 16 tests des modules board studies, PLO4 native et PLO4 locks ont
réussi avec les exécutables natifs. Les 8 tests des verrous Studio ont
également réussi. Ces tests utilisent des répertoires temporaires.

## CI et limites

Au moment du relevé, plusieurs exécutions `Required gate shadow` de la
[base](https://github.com/jejellyroll-fr/poker-eval/actions) étaient en
file d’attente, et des contrôles macOS ARM64 étaient marqués skipped.
Sur la [PR #1025](https://github.com/jejellyroll-fr/poker-eval/pull/1025),
les contrôles du commit `e8049411653405bf4cf773ba5e42649a024b0286`
étaient en file d’attente ou ignorés lors du relevé. Aucun résultat CI
positif n’était encore disponible. Consulter la PR pour leur état actuel.
La CI n’a pas été modifiée. Les résultats locaux ne remplacent pas la CI
multiplateforme ni une certification scientifique.

**Peut-on utiliser Poker Eval Studio aujourd’hui pour lancer des simulations
et faire confiance aux résultats affichés ?** Oui pour lancer ces petits
calculs et contrôler les fréquences et EV d’action avec les corrections de
cette branche. Les mesures de convergence sont empiriques, les EV globales
restent indisponibles et la validation complète des grands rapports et des
autres plateformes reste à faire.
