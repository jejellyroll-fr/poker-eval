"""Synthetic contract tests for the separate R2 reference generation."""
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
import native_process as native
import prospective_reference_r2 as r2
import run_prospective_economic_reference_r2 as runner


def synthetic_program(body):
    """Instrument the synthetic Python child without recording input contents."""
    log = ROOT / "child-access.jsonl"
    return (f"#!{sys.executable}\n"
            "import os, sys\n"
            f"_fd = os.open({str(log)!r}, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)\n"
            "os.write(_fd, b'CHILD_STARTED\\n')\n"
            "def _audit(event, args):\n"
            "    if event == 'open': os.write(_fd, b'CHILD_OPEN\\n')\n"
            "    if event == 'subprocess.Popen': os.write(_fd, b'CHILD_LAUNCH\\n')\n"
            "sys.addaudithook(_audit)\n" + body + "\n").encode()


def fixture(binary=b"synthetic"):
    identities = {key: "a" * 64 for key in r2.IDENTITIES}
    identities["native_lane_sha256"] = hashlib.sha256(binary).hexdigest()
    contexts = []
    for kind in ("positive", "negative"):
        for number in (1, 2):
            contexts.append({
                "context_id": f"development-{kind}-{number}", "split": "development",
                "coverage_expectation": "positive" if kind == "positive" else "negative_control",
                "board": "2c3d4h5s6c", "range0": "synthetic-a", "range1": "synthetic-b",
                "pot": 2, "stack": 10, "invested": [0, 0], "big_blind": 1,
                "min_raise": 1, "first_to_act": 0, "bet_fractions": [0.5], "seed": number,
                "solver": {"iterations": 1, "exploitability_interval": 1, "algorithm": "synthetic"},
            })
    document = {"schema": "pe-555-development-projection/r2", "identities": identities,
                "contexts": contexts}
    raw = json.dumps(document, sort_keys=True).encode()
    return document, raw, dict(identities, production_projection_sha256=r2.digest(raw))


class ReferenceTests(unittest.TestCase):
    def test_platform_snapshot_names_with_synthetic_dispatch(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        script = b"synthetic executable bytes"
        for platform, expected in (("posix", "pe-plo4-lane-a"), ("nt", "pe-plo4-lane-a.exe")):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                calls = []

                async def dispatch(executable, directory, arguments, env, timeout, calls=calls):
                    calls.append((executable.name, directory, env, timeout))
                    return native.NativeResult("", 0)

                with (patch.object(native, "os", SimpleNamespace(name=platform)),
                      patch.object(native, "_execute", dispatch),
                      native.verified_reference_lane(script, r2.digest(script)) as launch):
                    launch(r2._arguments(row, root), output_dir=root, timeout=5)
                self.assertEqual(calls, [(expected, root, {"LANG": "C", "LC_ALL": "C"}, 5)])

    def test_transient_snapshot_replacement_is_detected_before_return(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        binary = b"synthetic executable bytes"
        detected = False

        async def substitute(executable, directory, arguments, env, timeout):
            original = executable.with_name("original")
            executable.rename(original)
            executable.write_bytes(b"synthetic replacement")
            executable.unlink()
            original.rename(executable)
            return native.NativeResult("", 0)

        with (tempfile.TemporaryDirectory() as temp,
              patch.object(native, "_execute", substitute),
              self.assertRaisesRegex(native.NativeProcessError, "changed"),
              native.verified_reference_lane(binary, r2.digest(binary)) as launch):
            with self.assertRaisesRegex(native.NativeProcessError, "changed"):
                launch(r2._arguments(row, Path(temp).resolve()), output_dir=Path(temp), timeout=5)
            detected = True
        self.assertTrue(detected)

    def test_runner_rejects_noncanonical_paths_before_reading(self):
        with patch.object(runner, "load_reference", return_value=(None, {})):
            with self.assertRaisesRegex(ValueError, "projection"):
                runner.run_reference_r2(Path("untrusted.json"), Path("unused"), runner.OUTPUT)
            with self.assertRaisesRegex(ValueError, "separate R2 destination"):
                runner.run_reference_r2(runner.PROJECTION, Path("unused"), Path("untrusted"))

    def test_pinned_sources_and_missing_production_attestation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "synthetic.py"
            source.write_bytes(b"synthetic source")
            pins = {source.name: r2.digest(source.read_bytes())}
            with (patch.object(runner, "ROOT", root),
                  patch.object(runner, "PINNED_SOURCES", pins),
                  patch.object(runner, "PRODUCTION_PROJECTION_SHA256", None)):
                with self.assertRaisesRegex(ValueError, "attestation unavailable"):
                    runner.load_reference()
                source.write_bytes(b"synthetic replacement")
                with self.assertRaisesRegex(ValueError, "source identity"):
                    runner.load_reference()

    def test_isolated_worker_uses_captured_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sources = {
                "native_process.py": b"VALUE = 'verified'\n",
                "prospective_reference_r2.py": (
                    b"from native_process import VALUE\n"
                    b"def _run_reference(*args): return {'value': VALUE}\n"
                ),
            }
            for name, source in sources.items():
                (root / name).write_bytes(source)
            pins = {name: r2.digest(source) for name, source in sources.items()}
            projection = root / "projection.json"
            binary = root / "binary"
            projection.write_bytes(b"synthetic")
            binary.write_bytes(b"synthetic")
            destination = root / "output"
            with (patch.object(runner, "ROOT", root),
                  patch.object(runner, "PINNED_SOURCES", pins),
                  patch.object(runner, "PRODUCTION_PROJECTION_SHA256", "a" * 64),
                  patch.object(runner, "PROJECTION", projection),
                  patch.object(runner, "OUTPUT", destination)):
                captured = runner.load_reference()
                (root / "native_process.py").write_text("raise RuntimeError('stale')", encoding="utf-8")
                with patch.object(runner, "load_reference", return_value=captured):
                    self.assertEqual(runner.run_reference_r2(projection, binary, destination),
                                     {"value": "verified"})

    def test_publication_lock_can_be_reacquired(self):
        with tempfile.TemporaryDirectory() as temp:
            lock = Path(temp) / "output.lock"
            with r2._publication_lock(lock):
                with self.assertRaises(OSError):
                    with r2._publication_lock(lock):
                        self.fail("concurrent lock acquired")
            with r2._publication_lock(lock):
                self.assertTrue(lock.is_file())

    def test_pinned_bytes_and_single_decode(self):
        _, raw, manifest = fixture()
        self.assertEqual(len(r2._verify_projection(raw, manifest)["contexts"]), 4)
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            r2._verify_projection(raw + b" ", manifest)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            r2._verify_projection(raw, dict(manifest, production_projection_sha256=None))

    def test_rejects_rewritten_document_and_digest(self):
        document, _, manifest = fixture()
        document["identities"]["r1_runner_sha256"] = "b" * 64
        raw = json.dumps(document).encode()
        manifest["production_projection_sha256"] = r2.digest(raw)
        with self.assertRaisesRegex(ValueError, "provenance"):
            r2._verify_projection(raw, manifest)

    def test_rejects_schema_split_duplicates_and_parameters(self):
        original, _, manifest = fixture()
        mutations = (
            lambda d: d.update(schema="wrong"),
            lambda d: d["contexts"][0].update(split="reserved-synthetic"),
            lambda d: d["contexts"][0].pop("solver"),
            lambda d: d["contexts"][0].update(seed=float("nan")),
            lambda d: d["contexts"][0].update(seed=True),
            lambda d: d["contexts"][0].update(pot=-1),
            lambda d: d["contexts"][0].update(range0="@/tmp/range.txt"),
            lambda d: d["contexts"][0].update(range1="@relative.txt"),
            lambda d: d["contexts"][0]["solver"].update(iterations=0),
            lambda d: d["contexts"][0].update(invested=[0, 1]),
            lambda d: d["contexts"].__setitem__(0, copy.deepcopy(d["contexts"][1])),
            lambda d: d["contexts"][0].update(coverage_expectation="negative_control"),
        )
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                document = copy.deepcopy(original)
                mutate(document)
                raw = json.dumps(document).encode()
                with self.assertRaises(ValueError):
                    r2._verify_projection(raw, dict(manifest, production_projection_sha256=r2.digest(raw)))

    def test_duplicate_json_keys_rejected(self):
        _, raw, manifest = fixture()
        raw = raw.replace(b'"schema":', b'"schema":"duplicate","schema":', 1)
        with self.assertRaises(ValueError):
            r2._verify_projection(raw, dict(manifest, production_projection_sha256=r2.digest(raw)))

    def test_duplicate_context_is_rejected_at_first_repeat(self):
        document, _, manifest = fixture()
        document["contexts"][1] = copy.deepcopy(document["contexts"][0])
        raw = json.dumps(document).encode()
        with self.assertRaisesRegex(ValueError, "duplicate development identity"):
            r2._verify_projection(raw, dict(manifest, production_projection_sha256=r2.digest(raw)))

    @unittest.skipIf(os.name == "nt", "Synthetic executable scripts require POSIX")
    def test_native_snapshot_change_is_detected_after_error(self):
        script = synthetic_program("from pathlib import Path\n"
                  "Path(__file__).write_bytes(b'changed')\n"
                  "raise SystemExit(4)\n")
        _, raw, manifest = fixture(script)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            row = r2._verify_projection(raw, manifest)["contexts"][0]
            checked_immediately = False
            with (self.assertRaisesRegex(native.NativeProcessError, "changed"),
                  native.verified_reference_lane(script, r2.digest(script)) as launch):
                with self.assertRaisesRegex(native.NativeProcessError, "changed"):
                    launch(r2._arguments(row, root), output_dir=root, timeout=5)
                checked_immediately = True
            self.assertTrue(checked_immediately)

    def test_staging_failure_and_existing_destination(self):
        binary = b"synthetic"
        _, raw, manifest = fixture(binary)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            target = root / "output"
            with self.assertRaises(ValueError):
                r2._run_reference(raw, manifest, b"wrong", target)
            self.assertFalse(target.exists())
            target.mkdir()
            with self.assertRaises(FileExistsError):
                r2._run_reference(raw, manifest, binary, target)

    def test_success_and_partial_failure_use_synthetic_launcher(self):
        _, raw, manifest = fixture()
        from contextlib import contextmanager

        @contextmanager
        def fake_lane(binary, expected):
            self.assertEqual(r2.digest(binary), expected)

            def launch(args, **kwargs):
                values = dict(zip(args[::2], args[1::2]))
                board = values["--board"]
                tree = {"schema": "pe-plo4-river-tree/v1", "board": board,
                        "tree_hash": "sha256:" + "1" * 64, "ranges": [{"hash": "sha256:" + c * 64} for c in "ab"],
                        "pot": 2, "stacks": [10, 10], "big_blind": 1, "first_to_act": 0}
                profile = {"schema": "pe-plo4-frozen-strategy/v1",
                           "board": [board[i:i + 2] for i in range(0, len(board), 2)],
                           "tree_hash": "sha256:" + "1" * 64, "range_hashes": ["sha256:" + c * 64 for c in "ab"]}
                report = {"schema": "pe-plo4-lane-a/v6", "board": board, "seed": int(values["--seed"]),
                          "pot": 2, "stack": 10, "big_blind": 1, "first_to_act": 0,
                          "tree": {"hash": tree["tree_hash"]}, "range_hashes": profile["range_hashes"]}
                for flag, document in zip(("--tree-manifest", "--frozen-strategy", "--output"),
                                          (tree, profile, report)):
                    Path(values[flag]).write_text(json.dumps(document), encoding="utf-8")
            yield launch

        with tempfile.TemporaryDirectory() as temp, patch.object(r2, "verified_reference_lane", fake_lane):
            target = Path(temp).resolve() / "output"
            report = r2._run_reference(raw, manifest, b"synthetic", target)
            self.assertEqual(len(report["records"]), 4)
            self.assertEqual(report["execution_status"], "NOT EXECUTED")
            self.assertTrue((target / "manifest.json").is_file())

    def test_partial_or_inconsistent_outputs_never_publish(self):
        from contextlib import contextmanager

        _, raw, manifest = fixture()

        @contextmanager
        def partial_lane(binary, expected):
            def launch(args, **kwargs):
                Path(args[-1]).write_text("{}", encoding="utf-8")
            yield launch

        with tempfile.TemporaryDirectory() as temp, patch.object(r2, "verified_reference_lane", partial_lane):
            target = Path(temp).resolve() / "output"
            with self.assertRaises(ValueError):
                r2._run_reference(raw, manifest, b"synthetic", target)
            self.assertFalse(target.exists())

    @unittest.skipIf(os.name == "nt", "Synthetic executable scripts require POSIX")
    def test_native_timeout_and_output_limit(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        for body, error in (("import time; time.sleep(2)", native.NativeTimeoutError),
                            ("import sys; sys.stdout.write('x' * 10000)", native.NativeProcessError)):
            script = synthetic_program(body)
            with tempfile.TemporaryDirectory() as temp, patch.object(native, "MAX_OUTPUT_BYTES", 128):
                root = Path(temp).resolve()
                with (native.verified_reference_lane(script, r2.digest(script)) as launch,
                      self.assertRaises(error)):
                    launch(r2._arguments(row, root), output_dir=root, timeout=0.2)

    @unittest.skipIf(os.name == "nt", "Synthetic executable scripts require POSIX")
    def test_native_rejects_injection_paths_and_nonzero(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        script = synthetic_program("raise SystemExit(7)")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with native.verified_reference_lane(script, r2.digest(script)) as launch:
                args = r2._arguments(row, root)
                with self.assertRaisesRegex(native.NativeProcessError, "exited"):
                    launch(args, output_dir=root, timeout=5)
                for index, value in ((1, "--injected"), (-1, str(root.parent / "escape.json"))):
                    changed = list(args)
                    changed[index] = value
                    with self.assertRaisesRegex(native.NativeProcessError, "arguments|output path"):
                        launch(changed, output_dir=root, timeout=5)
                changed = list(args)
                changed[0] = "--unknown"
                with self.assertRaisesRegex(native.NativeProcessError, "arguments"):
                    launch(changed, output_dir=root, timeout=5)
                link = root / "link.json"
                try:
                    link.symlink_to(root / "absent.json")
                except OSError:
                    return  # Symlinks may require privileges on Windows.
                changed = list(args)
                changed[-1] = str(link)
                with self.assertRaises(native.NativeProcessError):
                    launch(changed, output_dir=root, timeout=5)

    @unittest.skipIf(os.name == "nt", "Synthetic executable scripts require POSIX")
    def test_native_rejects_wrong_identity_and_between_calls(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        script = synthetic_program("print('synthetic')")
        with (self.assertRaisesRegex(native.NativeProcessError, "identity"),
              native.verified_reference_lane(script, "0" * 64)):
            self.fail("unverified executable accepted")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            rejected_before_launch = False
            with (self.assertRaisesRegex(native.NativeProcessError, "changed"),
                  native.verified_reference_lane(script, r2.digest(script)) as launch):
                launch(r2._arguments(row, root), output_dir=root, timeout=5)
                # The snapshot is private to the launcher. Simulate replacement
                # through the invocation's captured executable in a controlled double.
                with patch.object(native, "_execute", side_effect=AssertionError("must not launch")) as execute:
                    closure = dict(zip(launch.__code__.co_freevars, launch.__closure__))
                    verify = closure["verify"].cell_contents
                    cells = dict(zip(verify.__code__.co_freevars, verify.__closure__))
                    cells["executable"].cell_contents.write_bytes(b"replacement")
                    with self.assertRaisesRegex(native.NativeProcessError, "changed"):
                        launch(r2._arguments(row, root), output_dir=root, timeout=5)
                    execute.assert_not_called()
                    rejected_before_launch = True
            self.assertTrue(rejected_before_launch)

    def test_output_schema_and_identity_rejections(self):
        _, raw, manifest = fixture()
        row = r2._verify_projection(raw, manifest)["contexts"][0]
        documents = [
            {"schema": "pe-plo4-river-tree/v1", "board": row["board"], "tree_hash": "sha256:" + "1" * 64,
             "ranges": [{"hash": "sha256:" + c * 64} for c in "ab"], "pot": 2, "stacks": [10, 10],
             "big_blind": 1, "first_to_act": 0},
            {"schema": "pe-plo4-frozen-strategy/v1",
             "board": [row["board"][i:i + 2] for i in range(0, 10, 2)], "tree_hash": "sha256:" + "1" * 64,
             "range_hashes": ["sha256:" + c * 64 for c in "ab"]},
            {"schema": "pe-plo4-lane-a/v6", "board": row["board"], "seed": row["seed"],
             "pot": 2, "stack": 10, "big_blind": 1, "first_to_act": 0,
             "tree": {"hash": "sha256:" + "1" * 64},
             "range_hashes": ["sha256:" + c * 64 for c in "ab"]},
        ]
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / str(i) for i in range(3)]
            for path, doc in zip(paths, documents):
                path.write_text(json.dumps(doc))
            self.assertEqual(len(r2._validate_outputs(paths, row)), 3)
            for index, key, value in ((0, "schema", "wrong"), (2, "schema", "wrong"), (1, "tree_hash", "wrong"),
                                      (2, "seed", -1), (2, "board", "2c3d4h5s7c"),
                                      (2, "tree", {"hash": "sha256:" + "2" * 64}),
                                      (2, "range_hashes", ["sha256:" + c * 64 for c in "ba"]),
                                      (2, "tree", None), (2, "range_hashes", None),
                                      (0, "tree_hash", "malformed")):
                changed = copy.deepcopy(documents[index])
                changed[key] = value
                paths[index].write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    r2._validate_outputs(paths, row)
                paths[index].write_text(json.dumps(documents[index]))
            paths[1].unlink()
            with self.assertRaises(ValueError):
                r2._validate_outputs(paths, row)


if __name__ == "__main__":
    unittest.main()
