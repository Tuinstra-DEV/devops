"""WODIQ has one admitted route per fixed suite, with unchanged trust checks."""
import json
from pathlib import Path
import re
import subprocess
import unittest
import tempfile
from unittest.mock import patch

from tests import test_trusted_verification_workflow as legacy

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/reusable-trusted-verification.yml'
# CI speed step 2 job topology (wodiq-platform scripts/ci/bundle-selection.mjs). CI budget B3
# (16 Dec 2026): wodiq-fast is the whole fast tier; KEYS are the twelve full-tier jobs.
FAST = 'wodiq-fast'
KEYS = ['wodiq-core', 'wodiq-runtime-build', 'wodiq-migration', 'wodiq-api-unit-1', 'wodiq-api-unit-2',
        'wodiq-api-isolation', 'wodiq-api-c310', 'wodiq-api-proof-coach', 'wodiq-api-proof-other',
        'wodiq-management', 'wodiq-management-personas', 'wodiq-worker']
RUNTIME = {'wodiq-api-proof-coach': 'api', 'wodiq-api-proof-other': 'api', 'wodiq-management': 'management',
           'wodiq-management-personas': 'management', 'wodiq-worker': 'worker'}


class WodiqCompactTests(unittest.TestCase):
    def test_plan_contract_rejects_missing_suites_unknown_keys_and_release_narrowing(self):
        import copy
        import hashlib
        import os
        import textwrap
        script = textwrap.dedent(re.search(r"^          python3 - <<'PLAN'\n(.*?)^          PLAN$", WORKFLOW.read_text(), re.M | re.S).group(1))
        plan = {'version': 3, **dict.fromkeys(['core','migration','api','management','worker','client'], False),
                'builds': {'api': True, 'management': True, 'worker': False},
                'proofs': dict.fromkeys(['all','api','management','worker','activity','coach','managementAuth','garmin'], False)}
        plan['management'] = plan['proofs']['management'] = True
        # Fast tier (PR into develop, B3): exactly the one job wodiq-fast.
        selection = {'schemaVersion': 1, 'jobs': [{'job-key': FAST, 'plan': plan}]}
        def execute(p, s, release='false'):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'output'
                with patch.dict(os.environ, {'PLAN': json.dumps(p), 'SELECTION': json.dumps(s),
                                            'RELEASE_CANDIDATE': release, 'GITHUB_OUTPUT': str(output)}, clear=True):
                    exec(compile(script, str(WORKFLOW), 'exec'), {})
                return dict(line.split('=', 1) for line in output.read_text().splitlines())
        actual = execute(plan, selection)
        self.assertEqual(json.loads(actual['selected-jobs']), [FAST])
        self.assertEqual(actual['selection-sha256'], hashlib.sha256(json.dumps(selection, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
        bad_key = copy.deepcopy(selection)
        bad_key['jobs'][0]['job-key'] = 'arbitrary-command'
        old_fast = {'schemaVersion': 1, 'jobs': [{'job-key': key, 'plan': plan} for key in ['wodiq-runtime-build','wodiq-management']]}
        for bad in [bad_key, {'schemaVersion': 1, 'jobs': []}, old_fast,
                    {'schemaVersion': 1, 'jobs': [*selection['jobs'], *selection['jobs']]},
                    {'schemaVersion': 1, 'jobs': [*selection['jobs'], {'job-key': 'wodiq-management', 'plan': plan}]}]:
            with self.subTest(bad=bad), self.assertRaises(SystemExit): execute(plan, bad)
        with self.assertRaises(SystemExit): execute(plan, selection, 'true')
        malformed = copy.deepcopy(plan)
        malformed['builds']['api'] = False
        with self.assertRaises(SystemExit): execute(malformed, selection)

    def test_only_preflight_wodiq_fast_and_the_twelve_fixed_step2_suites_exist(self):
        source = WORKFLOW.read_text()
        self.assertEqual(re.findall(r'^  ([a-z][a-z0-9-]*):$', source.split('jobs:\n', 1)[1], re.M),
                         ['preflight', FAST, *KEYS])
        self.assertNotIn('CI_API_SHARD', source)  # devops main's unused 36d8ad15 matrix stays out
        self.assertNotIn('matrix:', source)  # one job per key: bundle results are per job, never a collapsed matrix
        self.assertNotIn('tracker-', source)
        self.assertNotIn('gate-php', source)
        self.assertNotIn('self-hosted', source)
        self.assertNotIn('sanctuary', source)
        self.assertIn('npm run scan:secrets', source)
        self.assertIn('--release-candidate', source)
        self.assertIn('fetch-depth: 0', source)
        for key in [FAST, *KEYS]:
            block = source.split(f'  {key}:\n', 1)[1].split('\n  wodiq-', 1)[0]
            self.assertIn(f'job-key: {key}\n', block)
            self.assertIn(f"contains(fromJSON(needs.preflight.outputs.selected-jobs || '[]'), '{key}')", block)
            if key in RUNTIME:
                self.assertIn('needs: [preflight, wodiq-runtime-build]', block)
                self.assertIn("needs.wodiq-runtime-build.outputs.verified == 'true'", block)
                self.assertIn(f'runtime-download: ${{{{ fromJSON(needs.preflight.outputs.plan).builds.{RUNTIME[key]} }}}}', block)
            elif key != 'wodiq-runtime-build':
                self.assertIn('needs: preflight\n', block)
                self.assertIn("runtime-download: 'false'", block)
            self.assertRegex(block, r"runs-on: .*fromJSON\(needs.preflight.outputs.(?:medium|heavy)-runner\)")
            self.assertIn("if: needs.preflight.outputs.trusted == 'true'", block)
            self.assertIn("if: needs.preflight.outputs.trusted == 'false'", block)
            self.assertIn('trusted-bundle-trusted@7c284a1b4405d844e581ad369b754885ab2415cc', block)
            self.assertIn('trusted-bundle-hosted@7c284a1b4405d844e581ad369b754885ab2415cc', block)
            self.assertIn('route: ${{', block)

    def test_release_candidate_covers_develop_and_frozen_release_branches_into_main(self):
        # wodiq-platform ADR 0005: a release PR comes from a frozen release/platform-vX.Y.Z
        # branch. Selection and plan validation must both treat it as a release candidate.
        source = WORKFLOW.read_text()
        expression = ("RELEASE_CANDIDATE: ${{ github.event.pull_request.base.ref == 'main' && "
                      "(github.event.pull_request.head.ref == 'develop' || "
                      "startsWith(github.event.pull_request.head.ref, 'release/')) }}")
        self.assertEqual(source.count(expression), 2)
        self.assertEqual(source.count('RELEASE_CANDIDATE: ${{'), 2)

    def test_preflight_selection_matches_the_platform_bundle_selection(self):
        # Fixture generated by wodiq-platform scripts/ci/bundle-selection.mjs: the
        # preflight must accept exactly that ordered selection for every plan.
        import os
        import textwrap
        script = textwrap.dedent(re.search(r"^          python3 - <<'PLAN'\n(.*?)^          PLAN$", WORKFLOW.read_text(), re.M | re.S).group(1))
        cases = json.loads((Path(__file__).parent / 'fixtures' / 'wodiq-step2-selection.json').read_text())['cases']
        self.assertGreaterEqual(len(cases), 10)
        # Both tiers are covered: the full plan as a fast-tier PR and as a release candidate.
        self.assertEqual({case['release'] for case in cases if case['plan']['proofs']['all']}, {True, False})
        for case in cases:
            selection = {'schemaVersion': 1, 'jobs': [{'job-key': key, 'plan': case['plan']} for key in case['keys']]}
            release = 'true' if case['release'] else 'false'
            heavy = {'wodiq-api-c310', 'wodiq-api-proof-coach', 'wodiq-management-personas',
                     'wodiq-api-unit-1', 'wodiq-api-unit-2', 'wodiq-api-proof-other'}
            if not case['release']: self.assertIn(case['keys'], ([], [FAST]), case['paths'])
            else: self.assertNotIn(FAST, case['keys'])
            self.assertFalse(heavy & set(case['keys']) and not case['release'], case['paths'])
            with self.subTest(paths=case['paths'], release=release), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'output'
                with patch.dict(os.environ, {'PLAN': json.dumps(case['plan']), 'SELECTION': json.dumps(selection),
                                            'RELEASE_CANDIDATE': release, 'GITHUB_OUTPUT': str(output)}, clear=True):
                    exec(compile(script, str(WORKFLOW), 'exec'), {})
                lines = dict(line.split('=', 1) for line in output.read_text().splitlines())
                self.assertEqual(json.loads(lines['selected-jobs']), case['keys'])

    def test_identity_preserves_exact_attempt_pin_current_head_and_merge_checks(self):
        # Execute the existing GitHub identity negatives against the NEW entrypoint.
        case = legacy.TrustedVerificationWorkflowTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        def script():
            match = re.search(r"^          python3 - <<'IDENTITY'\n(.*?)^          IDENTITY$", WORKFLOW.read_text(), re.M | re.S)
            import textwrap
            return textwrap.dedent(match.group(1))
        with patch.object(legacy, 'identity_script', script):
            identity = case.execute_identity()
            self.assertEqual(identity['trusted'], 'true')
            self.assertEqual(json.loads(identity['medium-runner']), 'ubuntu-24.04')
            self.assertEqual(json.loads(identity['heavy-runner']), 'ubuntu-24.04')
            case.env['GITHUB_ACTOR'] = 'untrusted-user'
            identity = case.execute_identity()
            self.assertEqual(identity['trusted'], 'false')
            self.assertEqual(json.loads(identity['heavy-runner']), 'ubuntu-24.04')
            case.env['GITHUB_ACTOR'] = 'marcel-tuinstra'
            case.run['run_attempt'] = 2
            with self.assertRaises(SystemExit):
                case.execute_identity()
            case.run['run_attempt'] = 1
            case.pr['head']['sha'] = legacy.BASE
            with self.assertRaises(SystemExit):
                case.execute_identity()

    def test_release_pr_reuses_only_a_complete_green_nightly_on_the_exact_head_tree(self):
        # CI minutes (3 Dec 2026): mirrors wodiq-platform scripts/ci/nightly-evidence.mjs.
        import copy
        import os
        import textwrap
        import urllib.request
        script = textwrap.dedent(re.search(r"^          python3 - <<'IDENTITY'\n(.*?)^          IDENTITY$", WORKFLOW.read_text(), re.M | re.S).group(1))
        required = ['Nightly plan', 'Nightly wodiq-runtime-build', 'Nightly wodiq-core', 'Nightly verdict'] + [
            f'Nightly {key}' for key in KEYS if key not in ('wodiq-core', 'wodiq-migration', 'wodiq-runtime-build')]
        tree = 'e' * 40

        def scenario(mutate=lambda state: None, api_error_on=None):
            case = legacy.TrustedVerificationWorkflowTests()
            case.setUp()
            self.addCleanup(case.doCleanups)
            ref = 'release/platform-v1.0.7'
            for head in (case.event['pull_request']['head'], case.pr['head']):
                head['ref'] = ref
            case.event['pull_request']['base']['ref'] = 'main'
            case.pr['base']['ref'] = 'main'
            case.run['head_branch'] = ref
            case.ref['ref'] = 'refs/heads/' + ref
            case.merge['tree'] = {'sha': tree}
            repo = {'full_name': legacy.REPO}
            state = {
                'head': {'sha': legacy.SHA, 'tree': {'sha': tree}},
                'run': {'id': 900, 'run_attempt': 1, 'conclusion': 'success', 'status': 'completed',
                        'head_sha': legacy.SHA, 'path': '.github/workflows/nightly.yml', 'head_branch': 'develop',
                        'event': 'schedule', 'repository': repo, 'head_repository': repo},
                'jobs': [{'name': name, 'conclusion': 'success', 'run_id': 900, 'run_attempt': 1} for name in required],
                'case': case,
            }
            mutate(state)
            case.event_path.write_text(json.dumps(case.event))
            case.output_path.write_text('')

            def urlopen(request, timeout):
                url = request.full_url
                if api_error_on and api_error_on in url:
                    raise OSError('simulated GitHub API outage')
                if '/actions/workflows/nightly.yml/runs' in url:
                    value = {'workflow_runs': [state['run']]}
                elif '/actions/runs/900/attempts/1/jobs' in url:
                    value = {'jobs': state['jobs']}
                elif '/actions/runs/123' in url:
                    value = case.run
                elif '/pulls?state=open&head=' in url:
                    value = case.open_prs
                elif '/pulls/17' in url:
                    value = case.pr
                elif '/git/ref/heads/' in url:
                    value = case.ref
                elif f'/git/commits/{legacy.MERGE}' in url:
                    value = case.merge
                elif f'/git/commits/{legacy.SHA}' in url:
                    value = state['head']
                else:
                    raise AssertionError(f'unexpected identity API path: {url}')
                return legacy.FakeResponse(json.dumps(value).encode())
            with patch.dict(os.environ, case.env, clear=True), patch.object(urllib.request, 'urlopen', side_effect=urlopen):
                exec(compile(script, str(WORKFLOW), 'exec'), {'__name__': '__main__'})
            return dict(line.split('=', 1) for line in case.output_path.read_text().splitlines())

        self.assertEqual(scenario()['nightly-run'], '900')
        dispatch = lambda state: state['run'].update(event='workflow_dispatch')
        self.assertEqual(scenario(dispatch)['nightly-run'], '900')
        negatives = {
            'skipped proof job (unchanged-develop skip)': lambda state: state['jobs'][5].update(conclusion='skipped'),
            'missing verdict job': lambda state: state['jobs'].pop(3),
            'job from another attempt': lambda state: state['jobs'][0].update(run_attempt=2),
            'merge tree differs from head tree': lambda state: state['head'].update(tree={'sha': 'f' * 40}),
            'nightly on another branch': lambda state: state['run'].update(head_branch='feature/x'),
            'nightly on another head': lambda state: state['run'].update(head_sha='d' * 40),
            'red nightly': lambda state: state['run'].update(conclusion='failure'),
            'pull_request event': lambda state: state['run'].update(event='pull_request'),
            'PR into develop': lambda state: (state['case'].event['pull_request']['base'].update(ref='develop'),
                                              state['case'].pr['base'].update(ref='develop')),
        }
        for name, mutate in negatives.items():
            with self.subTest(name=name):
                self.assertEqual(scenario(mutate)['nightly-run'], '')
        self.assertEqual(scenario(api_error_on='nightly.yml')['nightly-run'], '')

    def test_plan_contract_accepts_nightly_reuse_only_for_a_full_release_with_no_suites(self):
        import os
        import textwrap
        script = textwrap.dedent(re.search(r"^          python3 - <<'PLAN'\n(.*?)^          PLAN$", WORKFLOW.read_text(), re.M | re.S).group(1))
        cases = json.loads((Path(__file__).parent / 'fixtures' / 'wodiq-step2-selection.json').read_text())['cases']
        full = next(case['plan'] for case in cases if case['plan']['proofs']['all'])
        narrow = next(case['plan'] for case in cases if not case['plan']['proofs']['all'])
        def execute(plan, keys, release, nightly):
            selection = {'schemaVersion': 1, 'jobs': [{'job-key': key, 'plan': plan} for key in keys]}
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'output'
                with patch.dict(os.environ, {'PLAN': json.dumps(plan), 'SELECTION': json.dumps(selection),
                                            'RELEASE_CANDIDATE': release, 'NIGHTLY_RUN': nightly,
                                            'GITHUB_OUTPUT': str(output)}, clear=True):
                    exec(compile(script, str(WORKFLOW), 'exec'), {})
                return json.loads(dict(line.split('=', 1) for line in output.read_text().splitlines())['selected-jobs'])
        self.assertEqual(execute(full, [], 'true', '900'), [])
        for keys, release, nightly, plan in [(KEYS, 'true', '900', full), ([], 'false', '900', full),
                                              ([], 'true', '900', narrow), ([], 'true', 'abc', full)]:
            with self.subTest(release=release, nightly=nightly, keys=len(keys)), self.assertRaises(SystemExit):
                execute(plan, keys, release, nightly)

    def test_previous_multi_project_workflow_fixture_remains_exact(self):
        import hashlib
        fixture = ROOT / 'tests/fixtures/trusted-verification-before-wodiq-compact.yml'
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(), '38c01851c4c53a17c04b01aac405a8bd4e9dd3fe2292bad036934385e3883b69')

    def test_yaml_parses(self):
        result = subprocess.run(['ruby', '-e', "require 'yaml'; YAML.safe_load(File.read(ARGV[0]), aliases: true)", str(WORKFLOW)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
