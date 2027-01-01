// Read-only shadow evaluation of the existing required jobs.
const required = {
  'cmake.yml': ['Linux GCC', 'Linux Clang', 'Windows MSVC', 'Windows MinGW'],
  'ci.yml': ['Native Tests (ubuntu-24.04-arm)', 'Release Build & Tests'],
  'infra-sanitizers.yml': ['ASan + UBSan (full suite)'],
};

function evaluate(runs, jobs) {
  const pending = [];
  const failures = [];
  for (const [workflow, names] of Object.entries(required)) {
    const run = runs[workflow];
    if (!run || run.status !== 'completed') {
      pending.push(workflow);
      continue;
    }
    for (const name of names) {
      const matches = (jobs[workflow] || []).filter(job => job.name === name);
      if (matches.length !== 1 || matches[0].conclusion !== 'success') {
        failures.push(`${workflow}: ${name} (${matches.map(job => job.conclusion).join(', ') || 'missing'})`);
      }
    }
  }
  return { verdict: failures.length ? 'failure' : pending.length ? 'pending' : 'success', pending, failures };
}

async function collect(github, repo, sha, pr) {
  const runs = {};
  const jobs = {};
  for (const workflow of Object.keys(required)) {
    const candidates = await github.paginate(github.rest.actions.listWorkflowRuns, {
      ...repo, workflow_id: workflow, head_sha: sha, event: 'pull_request', per_page: 100,
    });
    const matching = candidates.filter(run => run.head_sha === sha &&
      (run.pull_requests || []).some(request => request.number === pr));
    matching.sort((a, b) => b.id - a.id || b.run_attempt - a.run_attempt);
    const run = matching[0];
    if (!run) continue;
    runs[workflow] = run;
    if (run.status === 'completed') {
      jobs[workflow] = await github.paginate(github.rest.actions.listJobsForWorkflowRunAttempt, {
        ...repo, run_id: run.id, attempt_number: run.run_attempt, per_page: 100,
      });
    }
  }
  return evaluate(runs, jobs);
}

module.exports = { required, evaluate, collect };
