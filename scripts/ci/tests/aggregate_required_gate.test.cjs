const test = require('node:test');
const assert = require('node:assert/strict');
const { required, evaluate, collect } = require('../aggregate_required_gate.cjs');

function complete() {
  return {
    runs: Object.fromEntries(Object.keys(required).map(name => [name, { status: 'completed' }])),
    jobs: Object.fromEntries(Object.entries(required).map(([name, checks]) =>
      [name, checks.map(check => ({ name: check, conclusion: 'success' }))])),
  };
}

test('only all seven successful jobs pass', () => {
  const { runs, jobs } = complete();
  assert.equal(evaluate(runs, jobs).verdict, 'success');
  for (const conclusion of ['failure', 'cancelled', 'skipped', 'neutral', null]) {
    jobs['cmake.yml'][0].conclusion = conclusion;
    assert.equal(evaluate(runs, jobs).verdict, 'failure', String(conclusion));
  }
});

test('missing and duplicate jobs fail closed, unfinished workflows remain pending', () => {
  const { runs, jobs } = complete();
  delete runs['ci.yml'];
  assert.equal(evaluate(runs, jobs).verdict, 'pending');
  jobs['cmake.yml'].pop();
  assert.equal(evaluate(runs, jobs).verdict, 'failure');
  const duplicate = complete();
  duplicate.jobs['ci.yml'].push(duplicate.jobs['ci.yml'][0]);
  assert.equal(evaluate(duplicate.runs, duplicate.jobs).verdict, 'failure');
});

test('collection isolates the PR and SHA and uses the latest run attempt', async () => {
  const calls = [];
  const github = {
    rest: { actions: { listWorkflowRuns: 'runs', listJobsForWorkflowRunAttempt: 'jobs' } },
    async paginate(method, args) {
      calls.push([method, args]);
      if (method === 'runs') return [
        { id: 8, run_attempt: 1, head_sha: 'abc', pull_requests: [{ number: 2 }], status: 'completed' },
        { id: 9, run_attempt: 2, head_sha: 'abc', pull_requests: [{ number: 2 }], status: 'completed' },
        { id: 10, run_attempt: 1, head_sha: 'other', pull_requests: [{ number: 2 }] },
        { id: 11, run_attempt: 1, head_sha: 'abc', pull_requests: [{ number: 3 }] },
      ];
      assert.equal(args.run_id, 9);
      assert.equal(args.attempt_number, 2);
      const workflow = Object.keys(required)[calls.filter(([m]) => m === 'jobs').length - 1];
      return required[workflow].map(name => ({ name, conclusion: 'success' }));
    },
  };
  assert.equal((await collect(github, { owner: 'o', repo: 'r' }, 'abc', 2)).verdict, 'success');
});
