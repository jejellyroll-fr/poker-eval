"""Synthetic regression probes for the development native launcher. No study data is read."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "research/strategy_generalization/run_prospective_economic_v2_development.py"
spec = importlib.util.spec_from_file_location("wave4_dev", SOURCE)
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    output = tmp_path / "output with spaces"
    output.mkdir()
    monkeypatch.setattr(dev, "OUTPUT_DIR", output)
    script = (f"#!{sys.executable}\n"
              "import json, os, sys\n"
              "args = sys.argv[1:]\n"
              "board = args[1]\n"
              "if board == 'FAIL':\n"
              "    sys.stderr.write('synthetic failure'); sys.exit(7)\n"
              "if board == 'INVALID':\n"
              "    sys.stdout.buffer.write(bytes([255])); sys.exit(0)\n"
              "if board == 'STDERR': sys.stderr.write('synthetic warning')\n"
              "print(json.dumps({'args': args, 'cwd': os.getcwd(), 'sentinel': os.environ.get('WAVE4_SENTINEL')}))\n").encode()
    monkeypatch.setattr(dev, "FROZEN_NATIVE_LANE_SHA256", hashlib.sha256(script).hexdigest())
    command = ["/nonexistent/ignored"]
    for option in dev.NATIVE_OPTIONS:
        value = str(output / (option[2:] + ".json")) if option in ("--tree-manifest", "--frozen-strategy", "--output") else "valid"
        command.extend((option, value))
    return command, script, output


def set_value(command, option, value):
    command[command.index(option) + 1] = value


def test_s01_valid(setup):
    command, script, _ = setup
    result = dev._run_verified(command, script)
    assert result.returncode == 0
    assert json.loads(result.stdout)["args"] == command[1:]


def test_s02_missing_caller_executable_is_never_used(setup):
    command, script, _ = setup
    command[0] = "/definitely/missing/wave4"
    assert dev._run_verified(command, script).returncode == 0


def test_s03_reject_unapproved_bytes(setup):
    command, script, _ = setup
    with pytest.raises(ValueError, match="SHA-256"):
        dev._run_verified(command, script + b"changed")


def test_s04_relative_caller_path_cannot_select_executable(setup):
    command, script, _ = setup
    command[0] = "./untrusted"
    assert dev._run_verified(command, script).returncode == 0


def test_s05_spaces_preserved(setup):
    command, script, _ = setup
    set_value(command, "--range0", "a b c")
    assert json.loads(dev._run_verified(command, script).stdout)["args"] == command[1:]


def test_s06_malformed_arguments_rejected(setup):
    command, script, _ = setup
    for bad in (command[:-1], [*command, "extra"]):
        with pytest.raises(ValueError):
            dev._run_verified(bad, script)
    set_value(command, "--range0", "bad\0value")
    with pytest.raises(ValueError):
        dev._run_verified(command, script)


def test_s06_empty_value_rejected(setup):
    command, script, _ = setup
    set_value(command, "--range0", "")
    with pytest.raises(ValueError):
        dev._run_verified(command, script)


def test_s07_shell_metacharacters_are_literal(setup, tmp_path):
    command, script, _ = setup
    marker = tmp_path / "injected"
    payload = f"$(touch {marker}); echo injected"
    set_value(command, "--range0", payload)
    result = dev._run_verified(command, script)
    assert json.loads(result.stdout)["args"][3] == payload
    assert not marker.exists()


def test_s08_option_like_value_rejected(setup):
    command, script, _ = setup
    set_value(command, "--range0", "--output")
    with pytest.raises(ValueError):
        dev._run_verified(command, script)


def test_s09_output_escape_rejected(setup, tmp_path):
    command, script, _ = setup
    set_value(command, "--output", str(tmp_path / "outside.json"))
    with pytest.raises(ValueError, match="output path"):
        dev._run_verified(command, script)


def test_s10_symlink_escape_rejected(setup, tmp_path):
    command, script, output = setup
    link = output / "escape"
    link.symlink_to(tmp_path, target_is_directory=True)
    set_value(command, "--output", str(link / "outside.json"))
    with pytest.raises(ValueError, match="output path"):
        dev._run_verified(command, script)


def test_s11_environment_is_restricted(setup, monkeypatch):
    command, script, _ = setup
    monkeypatch.setenv("WAVE4_SENTINEL", "synthetic-only")
    result = json.loads(dev._run_verified(command, script).stdout)
    assert result["sentinel"] is None


def test_s13_nonzero_exit_preserved(setup):
    command, script, _ = setup
    set_value(command, "--board", "FAIL")
    result = dev._run_verified(command, script)
    assert result.returncode == 7
    assert result.stderr == "synthetic failure"


def test_s14_timeout_configured(setup, monkeypatch):
    command, script, _ = setup
    observed = {}
    def fake_run(*args, **kwargs):
        observed.update(kwargs)
        return dev.subprocess.CompletedProcess(args[0], 0, "", "")
    monkeypatch.setattr(dev.subprocess, "run", fake_run)
    dev._run_verified(command, script)
    assert observed.get("timeout", 0) > 0
    assert observed.get("shell") is False


def test_s15_invalid_stdout_raises(setup):
    command, script, _ = setup
    set_value(command, "--board", "INVALID")
    with pytest.raises(UnicodeDecodeError):
        dev._run_verified(command, script)


def test_s16_stderr_preserved(setup):
    command, script, _ = setup
    set_value(command, "--board", "STDERR")
    result = dev._run_verified(command, script)
    assert result.returncode == 0 and result.stderr == "synthetic warning"


def test_s18_repeatable_arguments(setup):
    command, script, _ = setup
    first = json.loads(dev._run_verified(command, script).stdout)["args"]
    second = json.loads(dev._run_verified(command, script).stdout)["args"]
    assert first == second == command[1:]


def test_s19_existing_files_untouched(setup):
    command, script, output = setup
    historical = output / "historical.json"
    historical.write_bytes(b"synthetic historical sentinel")
    dev._run_verified(command, script)
    assert historical.read_bytes() == b"synthetic historical sentinel"


def test_s20_launch_does_not_read_protocol_or_fixture(setup, monkeypatch):
    command, script, _ = setup
    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError("protocol access: " + name)
    for name in ("FIXTURE", "PROTOCOL", "REFERENCE_GENERATION", "REPORT"):
        monkeypatch.setattr(dev, name, Forbidden())
    assert dev._run_verified(command, script).returncode == 0


def test_s21_unicode_preserved(setup):
    command, script, _ = setup
    set_value(command, "--range0", "é ♠ 東京")
    assert json.loads(dev._run_verified(command, script).stdout)["args"] == command[1:]


def test_s22_exact_arguments(setup):
    command, script, _ = setup
    assert json.loads(dev._run_verified(command, script).stdout)["args"] == command[1:]


def test_s24_cwd_independent(setup, tmp_path, monkeypatch):
    command, script, _ = setup
    other = tmp_path / "unrelated cwd"
    other.mkdir()
    monkeypatch.chdir(other)
    result = json.loads(dev._run_verified(command, script).stdout)
    assert result["cwd"] != str(other)

@pytest.fixture
def synthetic_development(tmp_path, monkeypatch):
    # All documents below are invented in the temporary directory.
    contexts = []
    for sign in ("positive", "negative"):
        for number in (1, 2):
            contexts.append({
                "context_id": f"development-{sign}-{number}", "split": "development",
                "coverage_expectation": "synthetic", "invested": [1, 1], "board": "synthetic",
                "range0": "a", "range1": "b", "pot": 2, "stack": 10, "big_blind": 1,
                "min_raise": 1, "first_to_act": 0, "bet_fractions": [0.5],
                "solver": {"iterations": 1, "exploitability_interval": 1, "algorithm": "synthetic"},
                "seed": 1,
            })
    contexts.append({"context_id": "synthetic-unselected", "split": "synthetic-unselected"})
    def document(name, value):
        path = tmp_path / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path, hashlib.sha256(path.read_bytes()).hexdigest()
    fixture, fixture_hash = document("fixture.json", {"contexts": contexts})
    protocol, protocol_hash = document("protocol.json", {
        "schema": "pe-555-prospective-economic-protocol/v2", "fixture_sha256": fixture_hash,
        "execution_status": "NOT EXECUTED",
        "context_manifest": [{"context_id": c["context_id"]} for c in contexts],
    })
    lane = tmp_path / "synthetic-lane"
    lane.write_bytes(b"synthetic executable bytes; never launched")
    lane_hash = hashlib.sha256(lane.read_bytes()).hexdigest()
    generation, generation_hash = document("generation.json", {
        "schema": "pe-555-prospective-economic-protocol/v2",
        "reference_generation": {
            "schema": "pe-555-economic-native-reference-generation/v1",
            "status": "FROZEN_BEFORE_REFERENCE_RUN",
            "parent_protocol_sha256": protocol_hash, "fixture_sha256": fixture_hash,
            "native_lane_binary_sha256": lane_hash,
        },
    })
    for name, value in {
        "FIXTURE": fixture, "PROTOCOL": protocol, "REFERENCE_GENERATION": generation,
        "FROZEN_FIXTURE_SHA256": fixture_hash, "FROZEN_PROTOCOL_SHA256": protocol_hash,
        "FROZEN_REFERENCE_GENERATION_SHA256": generation_hash,
        "FROZEN_NATIVE_LANE_SHA256": lane_hash, "OUTPUT_DIR": tmp_path / "outputs",
        "REPORT": tmp_path / "report.json",
    }.items():
        monkeypatch.setattr(dev, name, value)
    return lane


def test_s17_partial_outputs_rejected(synthetic_development, monkeypatch):
    def partial(command, _):
        path = Path(command[command.index("--tree-manifest") + 1])
        path.write_text("synthetic partial", encoding="utf-8")
        return dev.subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr(dev, "_run_verified", partial)
    with pytest.raises(RuntimeError, match="native outputs incomplete"):
        dev.run_development(synthetic_development)
    assert not dev.REPORT.exists()
    with pytest.raises(FileExistsError, match="not empty"):
        dev.run_development(synthetic_development)


def test_s23_business_error_preserved(synthetic_development, monkeypatch):
    def failure(command, _):
        return dev.subprocess.CompletedProcess(command, 7, "", "synthetic failure")
    monkeypatch.setattr(dev, "_run_verified", failure)
    with pytest.raises(RuntimeError, match="native development solve failed.*synthetic failure"):
        dev.run_development(synthetic_development)
    assert not dev.REPORT.exists()

def test_s12_invalid_working_directory_failure_propagates(setup, monkeypatch):
    command, script, _ = setup
    def invalid_cwd(*args, **kwargs):
        raise FileNotFoundError("synthetic invalid working directory")
    monkeypatch.setattr(dev.subprocess, "run", invalid_cwd)
    with pytest.raises(FileNotFoundError, match="invalid working directory"):
        dev._run_verified(command, script)


def test_s20_synthetic_unselected_context_never_launched(synthetic_development, monkeypatch):
    seen = []
    def fake(command, _):
        seen.append(command[command.index("--output") + 1])
        for option in ("--tree-manifest", "--frozen-strategy", "--output"):
            Path(command[command.index(option) + 1]).write_text("{}", encoding="utf-8")
        return dev.subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr(dev, "_run_verified", fake)
    protocol = json.loads(dev.PROTOCOL.read_text())
    for entry in protocol["context_manifest"]:
        entry["range_spec_sha256"] = "synthetic"
    # Preserve the protocol's synthetic identity bindings for this test.
    dev.PROTOCOL.write_text(json.dumps(protocol), encoding="utf-8")
    new_hash = hashlib.sha256(dev.PROTOCOL.read_bytes()).hexdigest()
    monkeypatch.setattr(dev, "FROZEN_PROTOCOL_SHA256", new_hash)
    generation = json.loads(dev.REFERENCE_GENERATION.read_text())
    generation["reference_generation"]["parent_protocol_sha256"] = new_hash
    dev.REFERENCE_GENERATION.write_text(json.dumps(generation), encoding="utf-8")
    monkeypatch.setattr(dev, "FROZEN_REFERENCE_GENERATION_SHA256",
                        hashlib.sha256(dev.REFERENCE_GENERATION.read_bytes()).hexdigest())
    result = dev.run_development(synthetic_development)
    assert len(seen) == 4 and all("development-" in path for path in seen)
    assert result["validation_or_final_test_executed"] is False

def test_s14_timeout_propagates(setup, monkeypatch):
    command, script, _ = setup
    def timeout(*args, **kwargs):
        raise dev.subprocess.TimeoutExpired(args[0], kwargs.get("timeout"))
    monkeypatch.setattr(dev.subprocess, "run", timeout)
    with pytest.raises(dev.subprocess.TimeoutExpired):
        dev._run_verified(command, script)
