import copy
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LANE = os.environ.get("PE_PLO4_LANE_A")


def _sampled_masks_seed_9201() -> list[int]:
    """Independent mirror of the fixture's deterministic 32-combo sampler."""
    mask64 = (1 << 64) - 1
    ranks = "23456789TJQKA"
    suits = "cdhs"
    board_text = "Ac8s6d4h"
    board = {
        ranks.index(board_text[index]) + 13 * suits.index(board_text[index + 1])
        for index in range(0, len(board_text), 2)
    }
    live = [card for card in range(52) if card not in board]
    state = 0x5EED2026 ^ ((9201 * 0x9E3779B97F4A7C15) & mask64)
    seen = [0] * 64
    hands: list[int] = []

    def next_random() -> int:
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) & mask64
        return state >> 33

    while len(hands) < 32:
        hand = 0
        while hand.bit_count() < 4:
            hand |= 1 << live[next_random() % len(live)]
        slot = ((hand ^ (hand >> 32)) & 63)
        slot = (slot * 2654435761) & 63
        while seen[slot] not in (0, hand):
            slot = (slot + 1) & 63
        if seen[slot] == hand:
            continue
        seen[slot] = hand
        hands.append(hand)
    return hands


def _range_text_from_masks(mask_rows: list[dict[str, object]]) -> str:
    ranks = "23456789TJQKA"
    suits = "cdhs"
    parts = []
    for row in mask_rows:
        hand = int(str(row["cards_mask"]), 16)
        cards = "".join(
            ranks[card % 13] + suits[card // 13]
            for card in range(52)
            if hand & (1 << card)
        )
        parts.append(f"{cards}:{row['weight']}")
    return ",".join(parts)


class NativeTurnLaneTests(unittest.TestCase):
    def setUp(self):
        # Fail rather than skip: CTest always provides the lane binary.
        self.assertTrue(LANE, "PE_PLO4_LANE_A is not set")
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    def _assert_probabilities_close(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for left, right in zip(actual, expected):
            self.assertAlmostEqual(left, right, delta=1e-12)

    def test_independent_fixed_bet_turn_best_responses(self):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / "research" / "strategy_generalization"))
        from verify_native_turn_br import compare_report, evaluate

        for first in (0, 1):
            with self.subTest(first_to_act=first):
                policy_path = self.tmp_path / f"policy-{first}.json"
                report_path = self.tmp_path / f"report-{first}.json"
                completed = subprocess.run(
                    [LANE, "--board", "Ks9d4c2h", "--combos", "16",
                     "--iterations", "20", "--seed", "11",
                     "--first-to-act", str(first),
                     "--turn-policy-export", str(policy_path),
                     "--output", str(report_path)],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                native = json.loads(policy_path.read_text())
                report = json.loads(report_path.read_text())
                result = evaluate(native)
                errors = compare_report(native, report, result)
                self.assertLess(max(errors), 1e-6)
                self.assertAlmostEqual(sum(result["policy_values"]), native["pot"], places=8)
                wrong_report = copy.deepcopy(report)
                wrong_report["seed"] += 1
                with self.assertRaisesRegex(ValueError, "identities"):
                    compare_report(native, wrong_report, result)
                wrong_report = copy.deepcopy(report)
                wrong_report["metrics"]["br_gap"][0] += 0.1
                with self.assertRaisesRegex(ValueError, "BR gaps differ"):
                    compare_report(native, wrong_report, result)

    def test_native_turn_average_policy_rows_are_exported(self):
        tmp_path = self.tmp_path
        output = tmp_path / "turn-policy.json"
        completed = subprocess.run(
            [
                LANE,
                "--board", "Ac8s6d4h",
                "--combos", "32",
                "--iterations", "2",
                "--exploitability-interval", "2",
                "--seed", "9201",
                "--turn-policy-export", str(output),
                "--output", str(tmp_path / "lane-report.json"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

        export = json.loads(output.read_text())
        self.assertEqual(export["schema"], "pe-plo4-turn-average-policy-rows/v1")
        self.assertEqual(export["producer_status"], "native_solver_export")
        self.assertEqual(export["scope"], "fixed_bet_turn_state_check_bet_fold_call")
        self.assertEqual(export["board"], "Ac8s6d4h")
        self.assertEqual(export["solver_seed"], 9201)
        self.assertEqual(export["iteration_budget"], 2)
        self.assertEqual(export["solver_progress"]["iterations"], 2)
        self.assertEqual(export["chance_semantics"], "uniform_legal_river_per_compatible_hand_pair")
        self.assertEqual(len(export["ranges"]), 2)
        self.assertEqual(len(export["rows"]), 4)

        rows_by_key = {row["infoset_key"]: row for row in export["rows"]}
        self.assertEqual(set(rows_by_key), {0, 1, 2, 3})
        for key, row in rows_by_key.items():
            self.assertEqual(row["actor"], key >> 1)
            self.assertIs(row["facing_bet"], bool(key & 1))
            self.assertEqual(row["ordered_actions"], ["fold", "call"] if key & 1 else ["check", "bet"])
            self.assertEqual(len(row["combo_policy_rows"]), len(export["ranges"][row["actor"]]["combos"]))
            for combo_row in row["combo_policy_rows"]:
                self.assertIsInstance(combo_row["present"], bool)
                probabilities = combo_row["action_probabilities"]
                self.assertEqual(len(probabilities), 2)
                self.assertTrue(all(0.0 <= probability <= 1.0 for probability in probabilities))
                self.assertAlmostEqual(sum(probabilities), 1.0, delta=1e-10)


    def test_failed_turn_export_preserves_existing_artifact(self):
        tmp_path = self.tmp_path
        output = tmp_path / "turn-policy.json"
        output.write_text('{"previous":"complete"}\n')
        completed = subprocess.run(
            [
                LANE,
                "--board", "Ac8s6d4h",
                "--combos", "8",
                "--iterations", "0",
                "--turn-policy-export", str(output),
                "--output", str(tmp_path / "lane-report.json"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(output.read_text(), '{"previous":"complete"}\n')
        self.assertEqual(list(tmp_path.glob("turn-policy.json.tmp.*")), [])


    def test_turn_export_cannot_overwrite_the_report(self):
        output = self.tmp_path / "shared.json"
        output.write_text('{"previous":"complete"}\n')
        completed = subprocess.run(
            [LANE, "--board", "Ac8s6d4h", "--combos", "8",
             "--iterations", "1", "--exploitability-interval", "1",
             "--turn-policy-export", str(output), "--output", str(output)],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("output paths must be distinct", completed.stderr)
        self.assertEqual(output.read_text(), '{"previous":"complete"}\n')

    @unittest.skipIf(os.name == "nt", "requires POSIX exec and symlinks")
    def test_turn_export_does_not_remove_or_follow_existing_temp_symlink(self):
        output = self.tmp_path / "policy.json"
        target = self.tmp_path / "target.json"
        target.write_text("untouched")
        script = (
            "import os,sys; "
            "os.symlink(sys.argv[2], sys.argv[1] + '.tmp.' + str(os.getpid())); "
            "os.execv(sys.argv[3], [sys.argv[3], '--board', 'Ac8s6d4h', "
            "'--combos', '8', '--iterations', '1', '--exploitability-interval', '1', "
            "'--turn-policy-export', sys.argv[1]])"
        )
        completed = subprocess.Popen(
            [sys.executable, "-c", script, str(output), str(target), LANE],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        _, stderr = completed.communicate()
        self.assertNotEqual(completed.returncode, 0, stderr)
        self.assertTrue(Path(str(output) + ".tmp." + str(completed.pid)).is_symlink())
        self.assertEqual(target.read_text(), "untouched")
        self.assertFalse(output.exists())

    def test_turn_export_rejects_output_path_beyond_supported_bound(self):
        tmp_path = self.tmp_path
        output = tmp_path / ("x" * 5000)
        completed = subprocess.run(
            [
                LANE,
                "--board", "Ac8s6d4h",
                "--combos", "8",
                "--iterations", "1",
                "--turn-policy-export", str(output),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot allocate turn policy path", completed.stderr)


    def test_generated_turn_policy_rows_follow_canonical_combo_masks(self):
        tmp_path = self.tmp_path
        generated_path = tmp_path / "generated-order.json"
        generated = subprocess.run(
            [
                LANE,
                "--board", "Ac8s6d4h",
                "--combos", "32",
                "--iterations", "5",
                "--exploitability-interval", "1",
                "--seed", "9201",
                "--turn-policy-export", str(generated_path),
                "--output", str(tmp_path / "generated-report.json"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(generated.returncode, 0, generated.stderr)
        generated_export = json.loads(generated_path.read_text())
        source_masks = _sampled_masks_seed_9201()
        canonical_masks = sorted(source_masks)
        self.assertEqual(source_masks[0], canonical_masks[19])
        self.assertEqual([int(row["cards_mask"], 16) for row in generated_export["ranges"][0]["combos"]], canonical_masks)

        canonical_range = _range_text_from_masks(generated_export["ranges"][0]["combos"])
        reversed_range = ",".join(reversed(canonical_range.split(",")))
        canonical_path = tmp_path / "canonical-input.json"
        canonical = subprocess.run(
            [
                LANE,
                "--board", "Ac8s6d4h",
                "--range0", reversed_range,
                "--range1", reversed_range,
                "--iterations", "5",
                "--exploitability-interval", "1",
                "--seed", "9201",
                "--turn-policy-export", str(canonical_path),
                "--output", str(tmp_path / "canonical-report.json"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(canonical.returncode, 0, canonical.stderr)
        canonical_export = json.loads(canonical_path.read_text())

        generated_rows = {row["infoset_key"]: row for row in generated_export["rows"]}
        canonical_rows = {row["infoset_key"]: row for row in canonical_export["rows"]}
        self.assertEqual(generated_rows.keys(), canonical_rows.keys())
        for infoset_key, generated_row in generated_rows.items():
            canonical_combo_rows = canonical_rows[infoset_key]["combo_policy_rows"]
            self.assertEqual(len(generated_row["combo_policy_rows"]), len(canonical_combo_rows))
            for generated_combo, canonical_combo in zip(
                generated_row["combo_policy_rows"], canonical_combo_rows
            ):
                self.assertEqual(generated_combo["combo_index"], canonical_combo["combo_index"])
                self._assert_probabilities_close(generated_combo["action_probabilities"],
                                                 canonical_combo["action_probabilities"])


    def test_native_rows_validate_and_compose_with_independent_chance(self):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / "research" / "strategy_generalization"))
        from native_turn_policy_adapter import adapt_native_turn_policy
        from solver_profile_rows import omaha_best_value
        from turn_policy_export_contract import TurnPolicyExportError
        from turn_river_chance import enumerate_turn_river_chance

        output = self.tmp_path / "policy.json"
        completed = subprocess.run(
            [LANE, "--board", "Ac8s6d4h", "--combos", "4", "--iterations", "2",
             "--exploitability-interval", "2", "--turn-policy-export", str(output),
             "--output", str(self.tmp_path / "report.json")],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        native = json.loads(output.read_text())
        contract = adapt_native_turn_policy(native)
        self.assertEqual(contract["provenance_status"], "UNVERIFIED")
        for change in (
            lambda d: d.pop("combo_order_contract"),
            lambda d: d["ranges"][0].update(hash="sha256:" + "0" * 64),
            lambda d: d["rows"][0]["combo_policy_rows"][0].update(combo_index=999),
            lambda d: d["rows"][0]["combo_policy_rows"][0].update(present=False),
            lambda d: d["rows"][0]["combo_policy_rows"][0].update(action_probabilities=[float("nan"), 1]),
            lambda d: d["rows"][0].update(actor=1 - d["rows"][0]["actor"]),
        ):
            mutated = copy.deepcopy(native)
            change(mutated)
            with self.assertRaises(TurnPolicyExportError):
                adapt_native_turn_policy(mutated)

        context = contract["context"]
        ranges = [r["combos"] for r in context["ranges"]]
        chance = enumerate_turn_river_chance(native["board"], ranges)
        nodes = {n["node_id"]: n for n in contract["nodes"]}
        first = context["first_to_act"]
        second = 1 - first
        policies = {
            node_id: {frozenset(row["cards"][i:i + 2] for i in range(0, 8, 2)):
                      row["action_probabilities"] for row in node["combo_policy_rows"]}
            for node_id, node in nodes.items()
        }
        def policy(node_id, hand):
            return policies[node_id][frozenset(hand[i:i + 2] for i in range(0, 8, 2))]
        def cards(text):
            return [text[i:i + 2] for i in range(0, len(text), 2)]

        weighted_value = 0.0
        total_weight = 0.0
        for pair in chance["pair_rows"]:
            hands = [pair["seat0_cards"], pair["seat1_cards"]]
            root_check, root_bet = policy("turn/root", hands[first])
            check_check, check_bet = policy("turn/check", hands[second])
            check_fold, check_call = policy("turn/check/bet", hands[first])
            bet_fold, bet_call = policy("turn/bet", hands[second])
            branches = [
                (root_check * check_check, None, [0.0, 0.0]),
                (root_check * check_bet * check_fold, second,
                 [native["bet_size"] if i == second else 0.0 for i in range(2)]),
                (root_check * check_bet * check_call, None, [native["bet_size"]] * 2),
                (root_bet * bet_fold, first,
                 [native["bet_size"] if i == first else 0.0 for i in range(2)]),
                (root_bet * bet_call, None, [native["bet_size"]] * 2),
            ]
            self.assertAlmostEqual(math.fsum(b[0] for b in branches), 1.0, places=10)
            rivers = pair["legal_rivers"]
            self.assertEqual(len(set(rivers)), 40)
            self.assertAlmostEqual(pair["conditional_probability_per_legal_river"], 1 / 40)
            value = 0.0
            for river in rivers:
                board = cards(native["board"]) + [river]
                ranks = [omaha_best_value(tuple(cards(hand)), board) for hand in hands]
                for probability, winner, bets in branches:
                    if winner is None:
                        winner = 0 if ranks[0] > ranks[1] else 1 if ranks[1] > ranks[0] else -1
                    pot = native["pot"] + sum(bets)
                    share = 0.5 if winner == -1 else float(winner == 0)
                    payoff0 = pot * share - native["invested"][0] - bets[0]
                    payoff1 = pot * (1 - share) - native["invested"][1] - bets[1]
                    self.assertAlmostEqual(payoff0 + payoff1,
                                           native["pot"] - sum(native["invested"]), places=10)
                    value += probability * payoff0 / len(rivers)
            weighted_value += pair["joint_weight"] * value
            total_weight += pair["joint_weight"]
        self.assertGreater(total_weight, 0)
        self.assertTrue(math.isfinite(weighted_value / total_weight))

    def test_turn_policy_export_is_json_for_a_separated_board(self):
        output = self.tmp_path / "turn-policy.json"
        completed = subprocess.run(
            [
                LANE,
                "--board", "Ac 8s\t6d,4h",
                "--combos", "8",
                "--iterations", "2",
                "--exploitability-interval", "2",
                "--turn-policy-export", str(output),
                "--output", str(self.tmp_path / "lane-report.json"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(output.read_text())["board"], "Ac8s6d4h")

    def test_turn_policy_export_rejects_river_board(self):
        tmp_path = self.tmp_path
        completed = subprocess.run(
            [LANE, "--board", "Ks9d4c2hTs", "--turn-policy-export", str(tmp_path / "x.json")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("requires a four-card turn board", completed.stderr)


class NativeTurnProvenanceTests(unittest.TestCase):
    def _assert_probabilities_close(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for left, right in zip(actual, expected):
            self.assertAlmostEqual(left, right, delta=1e-12)

    def test_checked_in_native_turn_export_matches_provenance_manifest(self):
        for version in ("v1", "v2"):
            with self.subTest(version=version):
                self._check_checked_in_export(version)

    def _check_checked_in_export(self, version: str):
        root = Path(__file__).resolve().parents[1]
        manifest_path = root / (
            "research/strategy_generalization/results/"
            f"native-turn-average-policy-demo-{version}.manifest.json"
        )
        manifest = json.loads(manifest_path.read_text())
        artifact_path = root / manifest["export"]
        # The manifest seals LF bytes; a Windows checkout may hold CRLF.
        sealed = artifact_path.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(sealed).hexdigest(), manifest["export_sha256"])
        export = json.loads(artifact_path.read_text())
        self.assertEqual(export["schema"], "pe-plo4-turn-average-policy-rows/v1")
        self.assertEqual(export["solver_progress"], manifest["solver_progress"])
        self.assertEqual(len(export["rows"]), manifest["policy_rows"])
        if version == "v2":
            self.assertTrue(manifest["combo_order_contract"].startswith("combo_policy_rows[combo_index]"))
            self.assertEqual(manifest["seed_9201_regression"]["canonical_combo_index"], 19)
            historical_path = root / (
                "research/strategy_generalization/results/"
                "native-turn-average-policy-demo-v1.json"
            )
            historical = json.loads(historical_path.read_text())
            old_rows = {row["infoset_key"]: row for row in historical["rows"]}
            new_rows = {row["infoset_key"]: row for row in export["rows"]}
            for infoset_key, new_row in new_rows.items():
                self._assert_probabilities_close(
                    new_row["combo_policy_rows"][19]["action_probabilities"],
                    old_rows[infoset_key]["combo_policy_rows"][0]["action_probabilities"])


if __name__ == "__main__":
    unittest.main()
