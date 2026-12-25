#!/usr/bin/env bash
set -euo pipefail

# Verification imports must not create runtime bytecode in scanned source paths.
export PYTHONDONTWRITEBYTECODE=1

required_dirs=(
  ".github/workflows"
  "scripts"
  "templates"
  "docs"
)

for dir in "${required_dirs[@]}"; do
  if [[ ! -d "$dir" ]]; then
    echo "Missing required directory: $dir"
    exit 1
  fi
done

./scripts/test-runner-platform.sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_runner_2338_repair.py

if ! grep -q "Auth0" "README.md"; then
  echo "README must document Auth0 direction"
  exit 1
fi

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_authentik_contract.py
./scripts/workflow-contract-test.sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/php-deploy-hostkey-test.py
ruby ./scripts/heavy-ci-v2-contract-test.rb
./scripts/heavy-ci-rollout-docs-test.sh
./scripts/heavy-ci-baseline-test.sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_classify_ci_changes.py
./scripts/production-profile-executor-contract-test.sh
ruby ./scripts/dependency-update-policy-test.rb

if [[ -n "${DEPENDABOT_FLEET_ROOT:-}" ]]; then
  ruby ./scripts/dependency-update-fleet-test.rb \
    "agent-lab=${DEPENDABOT_FLEET_ROOT}/agent-lab" \
    "devops=${DEPENDABOT_FLEET_ROOT}/devops" \
    "gate=${DEPENDABOT_FLEET_ROOT}/gate" \
    "marcel-site=${DEPENDABOT_FLEET_ROOT}/marcel-site" \
    "notify=${DEPENDABOT_FLEET_ROOT}/notify" \
    "openairco=${DEPENDABOT_FLEET_ROOT}/openairco" \
    "status=${DEPENDABOT_FLEET_ROOT}/status" \
    "tracker=${DEPENDABOT_FLEET_ROOT}/tracker" \
    "tuinstra-site=${DEPENDABOT_FLEET_ROOT}/tuinstra-site" \
    "wodiq-app=${DEPENDABOT_FLEET_ROOT}/wodiq-app" \
    "wodiq-platform=${DEPENDABOT_FLEET_ROOT}/wodiq-platform" \
    "wodiq-site=${DEPENDABOT_FLEET_ROOT}/wodiq-site"
else
  echo "DEPENDABOT_FLEET_ROOT not set; cross-repository policy check skipped"
fi

echo "test passed"

./scripts/production-host-baseline-test.sh
if command -v ansible-playbook >/dev/null 2>&1; then
  python3 scripts/test-signing-key-check.py
else
  echo "Native signing-key regression skipped: ansible-playbook is not installed"
fi
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_production_websites.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_production_website_deploy.py
node --test ./scripts/production-restricted-tracker-bridge.test.mjs
./scripts/production-host-rehearsal-test.sh
./scripts/production-umami-test.sh
./scripts/production-umami-test.sh
./scripts/production-megafoon-test.sh

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_gate_pr_security_source.py tests/test_gate_pr_security_profiles.py tests/test_gate_pr_security_evidence.py tests/test_gate_pr_security_local_integration.py
ruby scripts/gate-pr-security-contract-test.rb

PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_trusted_verification_workflow.py tests/test_notify_bundle_workflow.py tests/test_dev54_activation.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_tessera_scope_action.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_wodiq_compact_workflow.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_dev54_runner_diagnostics.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_product_ci_workflow.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_gate_compact_workflow.py tests/test_gate_release_check_read.py tests/test_gate_release_read_recovery.py tests/test_gate_release_ref_transaction.py tests/test_gate_selected_verdict.py tests/test_gate_permanent_preflight.py tests/test_gate_permanent_transaction.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=runner/manager:runner/tests python3 -B -m unittest discover -s runner/tests -p test_gate_effective_patch.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_gate_pilot_baked_php.py
python3 -B docs/runner/proposals/dev54-gate-backend/operator_checks_test.py
python3 -B docs/runner/proposals/dev54-gate-backend/gate-pilot-transaction-tests.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runner/tests/test_runner_host_org_policy.py

# The assurance action parses data only; never execute dependency install hooks.
npm ci --ignore-scripts --no-audit --no-fund --prefix .github/actions/gate-observability
node --test scripts/verify-gate-release-assurance.test.mjs scripts/gate-observability-fingerprint.test.mjs scripts/gate-observability-action.test.mjs scripts/collect-gate-symbols.test.mjs
node --test scripts/gate-verification-forwarder.test.mjs
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest tests.test_gate_verification_ledger


python3 -B -m unittest tests.test_wodiq_ci_parallel_activation
