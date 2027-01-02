const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const workflow = fs.readFileSync(path.join(__dirname,
  '../../../.github/workflows/master-failure-report.yml'), 'utf8');
const parts = workflow.split('          script: |\n');
assert.equal(parts.length, 2);
const source = parts[1].split('\n').map(line => line.replace(/^            /, '')).join('\n');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const report = new AsyncFunction('github', 'context', 'core', source);

async function invoke(jobs, issues = [], comments = []) {
  const calls = [];
  const github = {
    rest: {
      actions: { listJobsForWorkflowRunAttempt: 'jobs' },
      issues: {
        listForRepo: 'issues', listComments: 'comments',
        create: async value => calls.push(['create', value]),
        createComment: async value => calls.push(['comment', value])
      }
    },
    paginate: async (method, args) => {
      if (method === 'jobs') {
        assert.equal(args.run_id, 42);
        assert.equal(args.attempt_number, 2);
        return jobs;
      }
      if (method === 'issues') {
        assert.equal(args.state, 'open');
        assert.equal(args.per_page, 100);
        return issues;
      }
      if (method === 'comments') return comments;
      throw new Error('unexpected pagination');
    }
  };
  await report(github, { repo: { owner: 'example', repo: 'repo' },
    payload: { workflow_run: { id: 42, run_attempt: 2, name: 'CI',
      html_url: 'https://github.com/run/42', head_sha: 'abc' } } }, { info() {} });
  return calls;
}

const failed = { name: 'build [unsafe]', html_url: 'https://github.com/job/1',
  conclusion: 'failure', steps: [{ started_at: 'now', conclusion: 'failure' }] };
const bot = { login: 'github-actions[bot]' };
const issue = { number: 7, user: bot, body: '<!-- master-workflow-failure-report -->' };

test('only executed failures create an issue', async () => {
  assert.deepEqual(await invoke([{ ...failed, steps: [] },
    { ...failed, conclusion: 'cancelled' }]), []);
  const calls = await invoke([failed]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], 'create');
  assert.match(calls[0][1].body, /master-workflow-run:42:2/);
  assert.doesNotMatch(calls[0][1].body, /build \[unsafe\]/);
});

test('existing issue is updated once per run attempt', async () => {
  const calls = await invoke([failed], [issue]);
  assert.equal(calls[0][0], 'comment');
  assert.equal(calls[0][1].issue_number, 7);
  assert.deepEqual(await invoke([failed], [issue],
    [{ user: bot, body: '<!-- master-workflow-run:42:2 -->' }]), []);
  assert.deepEqual(await invoke([failed],
    [{ ...issue, body: issue.body + '<!-- master-workflow-run:42:2 -->' }]), []);
});

test('untrusted issues and comments cannot redirect or suppress reports', async () => {
  const outsider = { login: 'external-user' };
  const fake = { ...issue, number: 8, user: outsider };
  const calls = await invoke([failed], [fake, issue],
    [{ user: outsider, body: '<!-- master-workflow-run:42:2 -->' }]);
  assert.equal(calls[0][0], 'comment');
  assert.equal(calls[0][1].issue_number, 7);
  assert.equal((await invoke([failed], [fake]))[0][0], 'create');
});

test('pull requests carrying the marker cannot receive reports', async () => {
  const pr = { ...issue, number: 8, pull_request: {} };
  const calls = await invoke([failed], [pr, issue]);
  assert.equal(calls[0][0], 'comment');
  assert.equal(calls[0][1].issue_number, 7);
  assert.equal((await invoke([failed], [pr]))[0][0], 'create');
});
