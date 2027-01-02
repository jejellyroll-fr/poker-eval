"""Exercise the privileged report script without calling GitHub."""
import json
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / '.github/workflows/master-failure-report.yml'
HARNESS = r"""
const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const calls = [];
const actions = {listJobsForWorkflowRunAttempt: 'jobs'};
const issues = {listForRepo: 'issues', listComments: 'comments',
  create: async data => calls.push(['create', data]),
  createComment: async data => calls.push(['comment', data])};
const github = {rest: {actions, issues}, paginate: async method => input[method] || []};
const context = {repo: {owner: 'owner', repo: 'repo'}, payload: {workflow_run: input.run}};
const core = {info: () => {}};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core)
  .then(() => process.stdout.write(JSON.stringify(calls)))
  .catch(error => { console.error(error); process.exitCode = 1; });
"""


class MasterFailureReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        cls.script = workflow['jobs']['report']['steps'][0]['with']['script']

    def report(self, jobs, issues=(), comments=()):
        data = dict(script=self.script, jobs=jobs, issues=issues, comments=comments,
                    run=dict(id=42, run_attempt=2, name='CI', head_sha='abc',
                             html_url='https://example.test/run/42'))
        result = subprocess.run(['node', '-e', HARNESS], input=json.dumps(data),
                                text=True, capture_output=True, check=True)
        return json.loads(result.stdout)

    def test_create_update_and_deduplicate(self):
        jobs = [dict(name='Linux', conclusion='failure', html_url='https://example.test/job',
                     steps=[dict(started_at='now', conclusion='failure')]),
                dict(name='Unassigned', conclusion='failure', steps=[]),
                dict(name='Skipped', conclusion='failure',
                     steps=[dict(started_at=None, conclusion='skipped')])]
        calls = self.report(jobs)
        self.assertEqual(calls[0][0], 'create')
        body = calls[0][1]['body']
        self.assertIn('Linux', body)
        self.assertNotIn('Unassigned', body)
        issue = dict(number=7, user=dict(login='github-actions[bot]'),
                     body='<!-- master-workflow-failure-report -->')
        self.assertEqual(self.report(jobs, [issue])[0][0], 'comment')
        self.assertEqual(self.report(jobs, [issue], [dict(user=issue['user'], body=body)]), [])
        self.assertEqual(self.report(jobs, [dict(issue, body=body)]), [])

    def test_no_executed_failure_does_not_create_issue(self):
        self.assertEqual(self.report([dict(name='Queued', conclusion='failure', steps=[])]), [])
        self.assertEqual(self.report([dict(name='OK', conclusion='success',
                                           steps=[dict(started_at='now', conclusion='success')])]), [])


if __name__ == '__main__':
    unittest.main()
