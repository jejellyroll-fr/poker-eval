"""Lock which workflow runs may cancel each other.

A new push to a pull request must cancel the runs of the previous revision, and
nothing else may ever be cancelled or dropped: not another pull request, not
another workflow, not a re-run's neighbours, not a master, tag, scheduled,
manual or publication run. Exceptions for superseding pushes are listed in
`SUPERSEDING_PUSHES`. Read-only gate shadows can replace another shadow for
the same pull request revision.

The tests read the real workflow files, evaluate their `concurrency` expressions
with a small evaluator and replay GitHub's queueing rules on simulated events:
one running and one pending run per group by default. With `queue: max`,
up to 100 pending runs are retained. Each rule is also run against a
deliberately broken copy of the workflows, so a rule that stopped checking
anything fails too.

It needs the standard library and PyYAML:

    python3 -m pytest scripts/ci/tests/test_workflow_concurrency.py
    python3 -m unittest scripts/ci/tests/test_workflow_concurrency.py
"""

import copy
import itertools
import math
import re
import unittest
from pathlib import Path

import yaml

WORKFLOWS_DIR = Path(__file__).resolve().parents[3] / ".github" / "workflows"

# The workflows that produce the required checks on master.
REQUIRED_CHECK_WORKFLOWS = ("ci.yml", "cmake.yml", "infra-sanitizers.yml")

# These consume completed runs. The macOS watchers serialize by run ID and
# the master reporter serializes updates to one shared issue.
WATCHERS = ("macos-arm64-capacity-rerun.yml", "macos-arm64-stall-check.yml",
            "master-failure-report.yml", "required-gate-shadow.yml")

# The only runs besides a pull request's that a newer one may cancel: a push to
# these branches replaces the previous arm64 run, because that hosted pool is
# scarce and the legs are not required checks. Exact file and events; adding an
# entry is a decision to lose validations.
SUPERSEDING_PUSHES = {
    "macos-arm64.yml": ("push to master", "push to development"),
}

DEFAULT_PR_TYPES = ("opened", "synchronize", "reopened")


# --------------------------------------------------------------------------
# GitHub expression evaluator (the subset used by `concurrency` blocks)
# --------------------------------------------------------------------------

TOKEN = re.compile(
    r"\s*(?:(?P<string>'(?:[^']|'')*')"
    r"|(?P<number>\d+(?:\.\d+)?)"
    r"|(?P<op>==|!=|&&|\|\||!|\(|\)|,)"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_\-]*(?:\[\d+\])?(?:\.[A-Za-z_][A-Za-z0-9_\-]*(?:\[\d+\])?)*))"
)


def tokenize(source):
    tokens, position = [], 0
    source = source.strip()
    while position < len(source):
        match = TOKEN.match(source, position)
        if not match:
            raise ValueError(f"unsupported expression syntax: {source[position:]!r}")
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
        position = match.end()
    return tokens


def truthy(value):
    if isinstance(value, float) and math.isnan(value):
        return False
    return value not in (None, False, 0, "")


def to_number(value):
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, str):
        try:
            return float(value) if value.strip() else 0.0
        except ValueError:
            return math.nan
    if isinstance(value, (int, float)):
        return float(value)
    return math.nan


def loose_equal(left, right):
    """`==` as GitHub does it: strings ignore case, mixed types go numeric."""
    if isinstance(left, str) and isinstance(right, str):
        return left.casefold() == right.casefold()
    if left is None and right is None:
        return True
    return to_number(left) == to_number(right)


def to_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def evaluate(source, context):
    """Evaluate one expression; anything it does not know raises."""
    tokens = tokenize(source)
    position = 0

    def peek():
        return tokens[position][1] if position < len(tokens) else None

    def take(expected=None):
        nonlocal position
        if position >= len(tokens) or (expected and tokens[position][1] != expected):
            raise ValueError(f"malformed expression: {source!r}")
        token = tokens[position]
        position += 1
        return token

    def either():
        value = both()
        while peek() == "||":
            take()
            other = both()
            value = value if truthy(value) else other
        return value

    def both():
        value = comparison()
        while peek() == "&&":
            take()
            other = comparison()
            value = other if truthy(value) else value
        return value

    def comparison():
        value = unary()
        while peek() in ("==", "!="):
            operator = take()[1]
            equal = loose_equal(value, unary())
            value = equal if operator == "==" else not equal
        return value

    def unary():
        if peek() == "!":
            take()
            return not truthy(unary())
        return primary()

    def primary():
        kind, text = take()
        if kind == "string":
            return text[1:-1].replace("''", "'")
        if kind == "number":
            return float(text)
        if text == "(":
            value = either()
            take(")")
            return value
        if kind != "name":
            raise ValueError(f"malformed expression: {source!r}")
        if text in ("true", "false"):
            return text == "true"
        if text == "null":
            return None
        if peek() == "(":
            take()
            arguments = [either()]
            while peek() == ",":
                take()
                arguments.append(either())
            take(")")
            if text == "format":
                return re.sub(
                    r"\{(\d+)\}",
                    lambda m: to_text(arguments[int(m.group(1)) + 1]),
                    to_text(arguments[0]),
                )
            raise ValueError(f"unsupported function: {text}")
        root, *path = text.split(".")
        if root not in ("github", "inputs"):
            raise ValueError(f"unsupported context: {root}")
        value = context.get(root)
        for part in path:
            indexed = re.fullmatch(r"([^\[]+)\[(\d+)\]", part)
            key = indexed.group(1) if indexed else part
            value = value.get(key) if isinstance(value, dict) else None
            if indexed:
                index = int(indexed.group(2))
                value = value[index] if isinstance(value, list) and index < len(value) else None
        return value

    result = either()
    if position != len(tokens):
        raise ValueError(f"trailing tokens in expression: {source!r}")
    return result


def render(template, context):
    """A YAML value holding `${{ }}`: keep the type when it is only that."""
    if not isinstance(template, str):
        return template
    whole = re.fullmatch(r"\s*\$\{\{((?:(?!\}\}).)*)\}\}\s*", template, re.DOTALL)
    if whole:
        return evaluate(whole.group(1), context)
    return re.sub(
        r"\$\{\{(.*?)\}\}",
        lambda m: to_text(evaluate(m.group(1), context)),
        template,
        flags=re.DOTALL,
    )


# --------------------------------------------------------------------------
# Triggers
# --------------------------------------------------------------------------

def load_workflows(directory=WORKFLOWS_DIR):
    workflows = {}
    for path in sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")]):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        # YAML 1.1 reads the bare key `on` as the boolean True.
        if True in document:
            document["on"] = document.pop(True)
        triggers = document["on"]
        if isinstance(triggers, str):
            document["on"] = {triggers: None}
        elif isinstance(triggers, list):
            document["on"] = dict.fromkeys(triggers)
        workflows[path.name] = document
    return workflows


def filter_matches(patterns, name):
    """GitHub branch and tag patterns: `*` stops at `/`, `**` does not."""
    matched = False
    for pattern in patterns:
        negated = pattern.startswith("!")
        regex = "".join(
            ".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part)
            for part in re.split(r"(\*\*|\*)", pattern.lstrip("!"))
        )
        if re.fullmatch(regex, name):
            matched = not negated
    return matched


def is_triggered(document, event):
    """Path filters are assumed to match: that is the case where runs can meet."""
    name = event["event_name"]
    if name not in document["on"]:
        return False
    config = document["on"][name]
    if name == "schedule":
        return True
    config = config or {}
    if name == "push":
        kind, short = event["ref"].split("/", 2)[1:]
        wanted, other = ("tags", "branches") if kind == "tags" else ("branches", "tags")
        if wanted in config:
            return filter_matches(config[wanted], short)
        return other not in config
    if name == "pull_request":
        if event["action"] not in config.get("types", DEFAULT_PR_TYPES):
            return False
        base = event["event"]["pull_request"]["base"]
        return "branches" not in config or filter_matches(config["branches"], base)
    if name == "workflow_run":
        return event["event"]["workflow_run"]["name"] in config["workflows"]
    if name == "release":
        return event["action"] in config.get("types", [event["action"]])
    return True


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------

def pull_request(number, base="master", action="synchronize"):
    return {
        "event_name": "pull_request",
        "ref": f"refs/pull/{number}/merge",
        "action": action,
        "event": {"pull_request": {"number": number, "base": base}},
    }


def push(ref="refs/heads/master"):
    return {"event_name": "push", "ref": ref, "event": {}}


def schedule():
    return {"event_name": "schedule", "ref": "refs/heads/master", "event": {}}


def dispatch(ref="refs/heads/master", inputs=None):
    return {
        "event_name": "workflow_dispatch",
        "ref": ref,
        "event": {},
        "inputs": inputs or {},
    }


def release(tag="v9.9.9"):
    return {
        "event_name": "release",
        "ref": f"refs/tags/{tag}",
        "action": "published",
        "event": {},
    }


def workflow_run(run_id, name="macOS arm64", conclusion="failure", event="push", repository="owner/repo"):
    return {
        "event_name": "workflow_run",
        "ref": "refs/heads/master",
        "event": {"workflow_run": {"id": run_id, "name": name, "conclusion": conclusion,
                                   "event": event, "head_branch": "master",
                                   "head_repository": {"full_name": repository}}},
    }


NON_PR_EVENTS = {
    "push to master": push(),
    "push to development": push("refs/heads/development"),
    "tag push": push("refs/tags/v9.9.9"),
    "schedule": schedule(),
    "manual dispatch on master": dispatch(),
    "manual dispatch on a branch": dispatch("refs/heads/feature"),
    "release published": release(),
}


# --------------------------------------------------------------------------
# GitHub's concurrency queue
# --------------------------------------------------------------------------

class Run:
    def __init__(self, workflow, event, run_id, attempt):
        self.workflow, self.event = workflow, event
        self.run_id, self.attempt = run_id, attempt
        self.group, self.state = None, "running"


class Actions:
    """Runs only finish to be re-run, so every collision that can happen does."""

    def __init__(self, workflows):
        self.workflows = workflows
        self.runs = []
        self._ids = itertools.count(50_000_000_000)

    def deliver(self, event, only=None):
        started = []
        for filename, document in self.workflows.items():
            if only and filename != only:
                continue
            if is_triggered(document, event):
                started.append(self._start(filename, event, next(self._ids), 1))
        return started

    def rerun(self, run):
        """Same event payload and run id, next attempt number.

        GitHub only re-runs a finished run, so the one behind it leaves the queue.
        """
        if run.state != "cancelled":
            run.state = "completed"
        return self._start(run.workflow, run.event, run.run_id, run.attempt + 1)

    def _start(self, filename, event, run_id, attempt):
        document = self.workflows[filename]
        run = Run(filename, event, run_id, attempt)
        concurrency = document.get("concurrency")
        context = {
            "github": {
                "workflow": document.get("name", filename),
                "event_name": event["event_name"],
                "event": event["event"],
                "repository": "owner/repo",
                "ref": event["ref"],
                "run_id": run_id,
                "run_attempt": str(attempt),
            },
            "inputs": event.get("inputs", {}),
        }
        if filename == "master-failure-report.yml":
            # A skipped job never enters its job-level concurrency group.
            job = document["jobs"]["report"]
            if not truthy(evaluate(job.get("if", "true"), context)):
                run.state = "skipped"
                self.runs.append(run)
                return run
            concurrency = job.get("concurrency", concurrency)
        if concurrency is not None:
            if isinstance(concurrency, str):
                concurrency = {"group": concurrency}
            run.group = to_text(render(concurrency["group"], context)).casefold()
            cancel = truthy(render(concurrency.get("cancel-in-progress", False), context))
            alive = [
                other
                for other in self.runs
                if other.group == run.group and other.state in ("running", "pending")
            ]
            if cancel:
                for other in alive:
                    other.state = "cancelled"
            elif alive:
                if concurrency.get("queue") == "max":
                    run.state = ("cancelled" if sum(r.state == "pending" for r in alive) >= 100
                                 else "pending")
                else:
                    for other in alive:
                        if other.state == "pending":
                            other.state = "cancelled"
                    run.state = "pending"
        self.runs.append(run)
        return run


# --------------------------------------------------------------------------
# Rules: each returns the list of what is wrong
# --------------------------------------------------------------------------

def pr_workflows(workflows):
    return [name for name, doc in workflows.items() if "pull_request" in doc["on"]]


def check_names_unique(workflows):
    """Groups start with the workflow name, which GitHub compares without case."""
    seen, problems = {}, []
    for filename, document in workflows.items():
        name = document.get("name", filename).casefold()
        if name in seen:
            problems.append(f"{filename} and {seen[name]} share the name {name!r}")
        seen[name] = filename
    return problems


def check_no_job_level_concurrency(workflows):
    """Only the conditional master reporter may queue at job level."""
    return [
        f"{filename}: job {job} declares its own concurrency"
        for filename, document in workflows.items()
        for job, body in document["jobs"].items()
        if "concurrency" in body
        and (filename, job) != ("master-failure-report.yml", "report")
    ]


def check_new_revision_cancels_old(workflows):
    problems = []
    for filename in pr_workflows(workflows):
        actions = Actions(workflows)
        opened = pull_request(10, action="opened")
        labelled_push = pull_request(10)
        first = actions.deliver(opened, only=filename)
        second = actions.deliver(labelled_push, only=filename)
        third = actions.deliver(labelled_push, only=filename)
        if not (first and second and third):
            problems.append(f"{filename}: pull request to master not triggered")
        elif [first[0].state, second[0].state, third[0].state] != [
            "cancelled", "cancelled", "running",
        ]:
            problems.append(f"{filename}: a new revision does not replace the old one")
    return problems


def check_pull_requests_isolated(workflows):
    """Including a stack: #21 targets the branch of #20, #22 the branch of #21."""
    problems = []
    for filename in pr_workflows(workflows):
        actions = Actions(workflows)
        stack = [
            pull_request(20, "master"),
            pull_request(21, "feature/a"),
            pull_request(22, "feature/b"),
        ]
        runs = [run for event in stack for run in actions.deliver(event, only=filename)]
        if any(run.state != "running" for run in runs):
            problems.append(f"{filename}: one pull request cancels or queues another")
        config = workflows[filename]["on"]["pull_request"] or {}
        if "branches" not in config:
            before = actions.deliver(pull_request(21, "feature/a"), only=filename)
            after = actions.deliver(pull_request(21, "feature/a"), only=filename)
            if before[0].state != "cancelled" or after[0].state != "running":
                problems.append(f"{filename}: stacked revision not superseded")
    return problems


def check_workflows_isolated(workflows):
    actions = Actions(workflows)
    for event in (pull_request(30), *NON_PR_EVENTS.values()):
        actions.runs.clear()
        actions.deliver(event)
        collided = [run.workflow for run in actions.runs if run.state != "running"]
        if collided:
            return [f"{event['event_name']}: workflows collide: {sorted(collided)}"]
    return []


def check_reruns_isolated(workflows):
    """Re-runs of old revisions neither cancel nor wait for a newer run."""
    problems = []
    events = [pull_request(40), *NON_PR_EVENTS.values()]
    for filename in workflows:
        if filename in WATCHERS:
            continue
        for event in events:
            actions = Actions(workflows)
            oldest = actions.deliver(event, only=filename)
            if not oldest:
                continue
            older = actions.deliver(event, only=filename)
            newest = actions.deliver(event, only=filename)
            again = [actions.rerun(oldest[0]), actions.rerun(older[0])]
            if newest[0].state != "running":
                problems.append(
                    f"{filename}: re-run cancels the newer {event['event_name']} run"
                )
            if [run.state for run in again] != ["running", "running"]:
                problems.append(
                    f"{filename}: {event['event_name']} re-runs cancel or queue each other"
                )
    return problems


def check_non_pr_runs_never_cancelled(workflows):
    """Three of a kind, then every kind together: all must be running.

    The pairs in `SUPERSEDING_PUSHES` must do the opposite, keeping only the
    newest run, so that the exception cannot silently disappear either.
    """
    problems = []
    for filename in workflows:
        if filename in WATCHERS:
            continue
        for label, event in NON_PR_EVENTS.items():
            actions = Actions(workflows)
            for _ in range(3):
                actions.deliver(event, only=filename)
            states = [run.state for run in actions.runs]
            if label in SUPERSEDING_PUSHES.get(filename, ()):
                if states != ["cancelled", "cancelled", "running"]:
                    problems.append(f"{filename}: {label} no longer supersedes")
            elif any(state != "running" for state in states):
                problems.append(f"{filename}: {label} runs cancel or queue each other")
        actions = Actions(workflows)
        for event in NON_PR_EVENTS.values():
            actions.deliver(event, only=filename)
        actions.deliver(pull_request(50), only=filename)
        if any(run.state != "running" for run in actions.runs):
            problems.append(f"{filename}: events of different kinds collide")
    return problems


def check_no_double_trigger(workflows):
    """A push to the branch of a pull request starts nothing next to it."""
    return [
        f"{filename}: a pull request branch also triggers `push`"
        for filename, document in workflows.items()
        if "pull_request" in document["on"]
        and "push" in document["on"]
        and any(
            is_triggered(document, push(f"refs/heads/{branch}"))
            # `development` has been a pull request head here, and the
            # inventory must not run twice for it either.
            for branch in ("feature", "codex/555-topic", "ci/topic")
            + (("development",) if filename == "licensing-inventory.yml" else ())
        )
    ]


def check_push_and_publication_coverage(workflows):
    expected = {
        "licensing-inventory.yml": [
            push(), push("refs/tags/v9.9.9"), push("refs/tags/nested/v9"),
            pull_request(60), pull_request(61, "feature/a"),
        ],
        "release.yml": [push("refs/tags/v9.9.9"), release(), dispatch()],
        "ci.yml": [push(), schedule(), dispatch()],
        "cmake.yml": [push(), push("refs/heads/development")],
        "infra-sanitizers.yml": [push(), dispatch()],
        "release-check.yml": [schedule(), dispatch()],
        "macos-arm64.yml": [push(), schedule(), dispatch()],
    }
    return [
        f"{filename}: no longer runs on {event['event_name']} {event['ref']}"
        for filename, events in expected.items()
        for event in events
        if not is_triggered(workflows[filename], event)
    ]


def check_required_checks_unfiltered(workflows):
    """A filtered required check stays Pending and blocks the merge."""
    return [
        f"{filename}: `pull_request` carries a {key} filter"
        for filename in REQUIRED_CHECK_WORKFLOWS
        for key in ("paths", "paths-ignore", "branches", "branches-ignore", "types")
        if key in (workflows[filename]["on"]["pull_request"] or {})
    ]


def check_workflow_run_consumers(workflows):
    names = {doc.get("name", filename) for filename, doc in workflows.items()}
    problems = []
    for filename, document in workflows.items():
        config = document["on"].get("workflow_run")
        if not config:
            continue
        for watched in config["workflows"]:
            if watched not in names:
                problems.append(f"{filename}: watches unknown workflow {watched!r}")
            if filename == "required-gate-shadow.yml":
                # Only read-only shadow evaluations for the same revision may
                # supersede each other. The underlying required jobs never do.
                block = document.get("concurrency", {})
                if block.get("cancel-in-progress") is not True or "queue" in block:
                    problems.append(f"{filename}: shadow evaluations must supersede duplicates")
                actions = Actions(workflows)
                def shadow_event(run_id, pr=10, sha="abc", event="pull_request", source=watched):
                    payload = workflow_run(run_id, source, event=event)
                    payload["event"]["workflow_run"].update({
                        "head_sha": sha, "pull_requests": [{"number": pr}] if pr else [],
                    })
                    return payload
                other_source = next(name for name in config["workflows"] if name != watched)
                for event in (shadow_event(1), shadow_event(2, source=other_source), shadow_event(3, sha="def"),
                              shadow_event(4, pr=11), shadow_event(5, pr=None),
                              shadow_event(6, event="push")):
                    actions.deliver(event, only=filename)
                if [run.state for run in actions.runs] != ["cancelled"] + ["running"] * 5:
                    problems.append(f"{filename}: shadow revisions are not isolated")
                continue
            if filename == "master-failure-report.yml":
                # All reports share one issue. Serialize them without replacing
                # pending reports from other runs.
                concurrency = document["jobs"]["report"].get("concurrency", {})
                if ("concurrency" in document or concurrency.get("group") != "master-failure-report" or
                        concurrency.get("queue") != "max" or
                        concurrency.get("cancel-in-progress") is not False):
                    problems.append(f"{filename}: reports must be serialized without replacement")
                actions = Actions(workflows)
                events = [workflow_run(1, watched, conclusion="success"),
                          workflow_run(2, watched, event="pull_request"),
                          workflow_run(3, watched, repository="fork/repo"),
                          workflow_run(4, watched), workflow_run(5, watched)]
                states = [actions.deliver(event, only=filename)[0].state for event in events]
                if states != ["skipped", "skipped", "skipped", "running", "pending"]:
                    problems.append(f"{filename}: only failed master pushes may enter the report queue")
                continue
            actions = Actions(workflows)
            actions.deliver(workflow_run(1, watched), only=filename)
            actions.deliver(workflow_run(2, watched), only=filename)
            # A second completion of the same run (its re-run) waits its turn.
            actions.deliver(workflow_run(1, watched), only=filename)
            # Manual inspections of two different runs do not meet either.
            for run_id in ("3", "4"):
                actions.deliver(dispatch(inputs={"run_id": run_id}), only=filename)
            states = [run.state for run in actions.runs]
            expected = ["running", "running", "pending"]
            if "workflow_dispatch" in document["on"]:
                expected += ["running", "running"]
            if states != expected:
                problems.append(f"{filename}: inspections interfere with each other")
    return problems


RULES = (
    check_names_unique,
    check_no_job_level_concurrency,
    check_new_revision_cancels_old,
    check_pull_requests_isolated,
    check_workflows_isolated,
    check_reruns_isolated,
    check_non_pr_runs_never_cancelled,
    check_no_double_trigger,
    check_push_and_publication_coverage,
    check_required_checks_unfiltered,
    check_workflow_run_consumers,
)


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------

CONTEXT = {"github": {"run_attempt": "1", "run_id": 7, "event": {}}}


class Evaluator(unittest.TestCase):
    def test_and_or_return_operands(self):
        source = "github.run_attempt == 1 && github.event.pull_request.number || github.run_id"
        self.assertEqual(evaluate(source, CONTEXT), 7)
        with_number = {"github": {**CONTEXT["github"],
                                  "event": {"pull_request": {"number": 12}}}}
        self.assertEqual(evaluate(source, with_number), 12)

    def test_loose_equality(self):
        self.assertTrue(evaluate("'Push' == 'push'", {}))
        self.assertTrue(evaluate("null == 0", {}))
        self.assertFalse(evaluate("'2' == 1", {}))
        self.assertTrue(evaluate("!(github.run_attempt != 1)", CONTEXT))

    def test_templates(self):
        self.assertEqual(render("a-${{ github.run_id }}-b", CONTEXT), "a-7-b")
        self.assertIs(render("${{ github.run_id == 7 }}", CONTEXT), True)
        self.assertEqual(evaluate("format('pr-{0}', 'x''y')", {}), "pr-x'y")

    def test_unknown_syntax_is_refused(self):
        for source in ("hashFiles('a')", "matrix.os", "github.run_id > 1"):
            with self.assertRaises(ValueError, msg=source):
                evaluate(source, CONTEXT)

    def test_filters(self):
        self.assertTrue(filter_matches(["v*"], "v1.3.0"))
        self.assertFalse(filter_matches(["*"], "nested/v9"))
        self.assertTrue(filter_matches(["**"], "nested/v9"))


class Queue(unittest.TestCase):
    """The queueing behaviour the rules rely on."""

    @staticmethod
    def workflows(cancel):
        return {"a.yml": {"name": "A", "on": {"push": None}, "jobs": {},
                          "concurrency": {"group": "g", "cancel-in-progress": cancel}}}

    def states(self, cancel):
        actions = Actions(self.workflows(cancel))
        for _ in range(3):
            actions.deliver(push())
        return [run.state for run in actions.runs]

    def test_pending_run_is_dropped_even_without_cancel(self):
        self.assertEqual(self.states(False), ["running", "cancelled", "pending"])

    def test_cancel_in_progress(self):
        self.assertEqual(self.states(True), ["cancelled", "cancelled", "running"])

    def test_master_report_retains_pending_runs_until_queue_is_full(self):
        workflows = load_workflows()
        actions = Actions(workflows)
        for run_id in range(102):
            actions.deliver(workflow_run(run_id, "CI Pipeline"), only="master-failure-report.yml")
        self.assertEqual([run.state for run in actions.runs],
                         ["running"] + ["pending"] * 100 + ["cancelled"])

    def test_successes_do_not_fill_master_report_queue(self):
        actions = Actions(load_workflows())
        for run_id in range(150):
            actions.deliver(workflow_run(run_id, "CI Pipeline", conclusion="success"),
                            only="master-failure-report.yml")
        for run_id in (151, 152):
            actions.deliver(workflow_run(run_id, "CI Pipeline"), only="master-failure-report.yml")
        self.assertEqual([run.state for run in actions.runs], ["skipped"] * 150 + ["running", "pending"])
        self.assertTrue(all(run.group is None for run in actions.runs[:150]))


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflows = load_workflows()

    def test_rules_hold_on_the_real_workflows(self):
        for rule in RULES:
            with self.subTest(rule=rule.__name__):
                self.assertEqual(rule(self.workflows), [])

    def test_watcher_list_matches_the_workflow_run_consumers(self):
        consumers = [n for n, d in self.workflows.items() if "workflow_run" in d["on"]]
        self.assertEqual(sorted(consumers), sorted(WATCHERS))

    def test_same_repository_push_starts_each_workflow_once(self):
        actions = Actions(self.workflows)
        actions.deliver(push("refs/heads/feature"))
        actions.deliver(pull_request(70))
        started = [run.workflow for run in actions.runs]
        self.assertEqual(len(started), len(set(started)))

    def test_label_events_restart_only_the_arm64_workflow(self):
        for action in ("labeled", "unlabeled"):
            actions = Actions(self.workflows)
            before = actions.deliver(pull_request(80))
            after = actions.deliver(pull_request(80, action=action))
            self.assertEqual([run.workflow for run in after], ["macos-arm64.yml"])
            self.assertEqual(
                [run.workflow for run in before if run.state == "cancelled"],
                ["macos-arm64.yml"],
            )


def concurrency_of(workflows, filename):
    return workflows[filename]["concurrency"]


def copy_arm64_concurrency(filename):
    def mutate(workflows):
        workflows[filename]["concurrency"] = dict(
            concurrency_of(workflows, "macos-arm64.yml")
        )
    return mutate


def set_group(filename, group, cancel=None):
    def mutate(workflows):
        block = concurrency_of(workflows, filename)
        block["group"] = group
        if cancel is not None:
            block["cancel-in-progress"] = cancel
    return mutate


def set_on(filename, event, value):
    def mutate(workflows):
        workflows[filename]["on"][event] = value
    return mutate


def set_key(filename, key, value):
    def mutate(workflows):
        workflows[filename][key] = value
    return mutate


def drop_concurrency(workflows):
    del workflows["ci.yml"]["concurrency"]


PR_NUMBER = "github.event.pull_request.number"

MUTATIONS = (
    # (what breaks, mutation, rule that has to notice)
    ("no concurrency at all", drop_concurrency, check_new_revision_cancels_old),
    ("nothing is ever cancelled",
     lambda w: concurrency_of(w, "cmake.yml").update({"cancel-in-progress": False}),
     check_new_revision_cancels_old),
    ("unique group per run",
     set_group("cmake.yml", "${{ github.run_id }}"), check_new_revision_cancels_old),
    ("one group for every pull request",
     set_group("ci.yml", "${{ github.workflow }}-${{ github.event_name }}"),
     check_pull_requests_isolated),
    ("workflow name missing from the group",
     lambda w: [
         set_group(name, "${{ github.run_attempt == 1 && " + PR_NUMBER
                   + " || github.run_id }}")(w)
         for name in ("ci.yml", "cmake.yml")
     ],
     check_workflows_isolated),
    ("run_attempt ignored",
     set_group("ci.yml", "${{ github.workflow }}-${{ " + PR_NUMBER
               + " || github.run_id }}"),
     check_reruns_isolated),
    ("cancel-in-progress always true, grouped by ref",
     set_group("cmake.yml", "${{ github.workflow }}-${{ github.ref }}", True),
     check_non_pr_runs_never_cancelled),
    ("shared master group without cancel still drops pending runs",
     set_group("ci.yml", "${{ github.workflow }}-${{ " + PR_NUMBER
               + " || github.ref }}", False),
     check_non_pr_runs_never_cancelled),
    ("former release-check group",
     set_group("release-check.yml", "release-check-${{ github.ref }}", True),
     check_non_pr_runs_never_cancelled),
    ("group on a publication workflow",
     set_key("release.yml", "concurrency",
             {"group": "release", "cancel-in-progress": False}),
     check_non_pr_runs_never_cancelled),
    ("arm64 push exception copied to a required check",
     copy_arm64_concurrency("cmake.yml"), check_non_pr_runs_never_cancelled),
    ("arm64 nightly and dispatch superseding again",
     set_group("macos-arm64.yml",
               "macos-arm64-${{ github.event_name }}-"
               "${{ github.run_attempt == 1 && github.ref || github.run_id }}"),
     check_non_pr_runs_never_cancelled),
    ("arm64 pushes no longer superseding",
     set_group("macos-arm64.yml", "${{ github.workflow }}-${{ "
               "github.run_attempt == 1 && " + PR_NUMBER + " || github.run_id }}"),
     check_non_pr_runs_never_cancelled),
    ("arm64 re-run joining the push group",
     set_group("macos-arm64.yml",
               "macos-arm64-${{ github.event_name }}-${{ github.ref }}"),
     check_reruns_isolated),
    ("unfiltered push next to pull_request",
     set_on("licensing-inventory.yml", "push", None), check_no_double_trigger),
    ("inventory run twice for a development pull request",
     set_on("licensing-inventory.yml", "push",
            {"branches": ["master", "development"], "tags": ["**"]}),
     check_no_double_trigger),
    ("tags no longer inventoried",
     set_on("licensing-inventory.yml", "push", {"branches": ["master"]}),
     check_push_and_publication_coverage),
    ("tag filter that misses nested tags",
     set_on("licensing-inventory.yml", "push",
            {"branches": ["master"], "tags": ["*"]}),
     check_push_and_publication_coverage),
    ("paths filter on a required check",
     set_on("ci.yml", "pull_request", {"paths": ["src/**"]}),
     check_required_checks_unfiltered),
    ("duplicate workflow name",
     set_key("cmake.yml", "name", "ci pipeline"), check_names_unique),
    ("watcher cancelling its own inspections",
     lambda w: concurrency_of(w, "macos-arm64-stall-check.yml").update(
         {"group": "stall", "cancel-in-progress": True}),
     check_workflow_run_consumers),
    ("shadow evaluations share a group across revisions",
     set_group("required-gate-shadow.yml", "required-gate-shadow", True),
     check_workflow_run_consumers),
    ("shadow evaluations no longer supersede duplicates",
     set_group("required-gate-shadow.yml", "required-gate-shadow-${{ github.run_id }}", False),
     check_workflow_run_consumers),
    ("renamed watched workflow",
     set_key("macos-arm64.yml", "name", "macOS ARM"), check_workflow_run_consumers),
    ("job-level concurrency",
     lambda w: w["ci.yml"]["jobs"]["test-release"].update({"concurrency": "x"}),
     check_no_job_level_concurrency),
)


class Mutations(unittest.TestCase):
    """Breaking a rule in a copy of the workflows must be noticed."""

    def test_every_mutation_is_caught(self):
        original = load_workflows()
        for label, mutate, rule in MUTATIONS:
            with self.subTest(mutation=label):
                broken = copy.deepcopy(original)
                mutate(broken)
                self.assertNotEqual(broken, original)
                self.assertNotEqual(rule(broken), [])

    def test_arm64_exception_does_not_widen(self):
        """No other workflow may supersede its pushes the way arm64 does."""
        original = load_workflows()
        others = [
            name for name, document in original.items()
            if name not in SUPERSEDING_PUSHES
            and any(is_triggered(document, NON_PR_EVENTS[label])
                    for label in ("push to master", "push to development"))
        ]
        self.assertIn("cmake.yml", others)
        for filename in others:
            with self.subTest(workflow=filename):
                broken = copy.deepcopy(original)
                copy_arm64_concurrency(filename)(broken)
                self.assertTrue(any(
                    problem.startswith(f"{filename}: push to ")
                    for problem in check_non_pr_runs_never_cancelled(broken)
                ))

    def test_every_rule_has_a_mutation(self):
        self.assertEqual(set(RULES), {rule for _, _, rule in MUTATIONS})


if __name__ == "__main__":
    unittest.main()
