#!/usr/bin/env bash
set -euo pipefail

required_paths=(
  ".github/workflows/reusable-ci.yml"
  ".github/workflows/reusable-gate-baseline.yml"
  ".github/workflows/reusable-browser-quality.yml"
  ".github/workflows/reusable-ci-docker.yml"
  ".github/workflows/reusable-release-image.yml"
  ".github/workflows/reusable-heavy-ci-v2.yml"
  ".github/actions/classify-ci-changes/action.yml"
  ".github/actions/classify-ci-changes/classify_ci_changes.py"
  "README.md"
  "docs/testing.md"
  "docs/standards/gate-baseline.md"
  "docs/workflows/contracts/reusable-gate-baseline.md"
  "scripts/gate-baseline-scan.sh"
  "scripts/workflow-contract-test.sh"
  "scripts/heavy-ci-v2-contract-test.rb"
  "scripts/heavy-ci-rollout-docs-test.sh"
  "scripts/heavy-ci-baseline-test.sh"
  "scripts/verify-install-inputs.py"
  "tests/test_classify_ci_changes.py"
  "docs/workflows/change-aware-routing.md"
  "scripts/dependency-update-policy-test.rb"
  "scripts/dependency-update-fleet-test.rb"
  "docs/standards/dependency-update-policy.md"
  "docs/workflows/dependency-rollout-matrix.md"
  "docs/workflows/dependency-rollout-evidence-template.md"
  "docs/workflows/dependency-rollout-baseline.md"
  "docs/evidence/DEV-13-ci-billing-baseline-2026-08-12.md"
  "docs/evidence/DEV-13-dependabot-actions-baseline-2026-08-11.json"
  "docs/evidence/DEV-13-security-settings-preflight-2026-08-12.json"
  "templates/workflows/caller-gate-baseline.yml"
  "templates/docker/nuxt-ssg-nginx.Dockerfile"
)

for path in "${required_paths[@]}"; do
  if [[ ! -f "$path" ]]; then
    echo "Missing required file: $path"
    exit 1
  fi
done

retired_billing_paths=(
  ".github/workflows/ci-billing-report.yml"
  "config/ci-billing-consumers.json"
  "docs/operations/ci-billing-reporting.md"
  "scripts/ci_billing_report.py"
  "tests/test_ci_billing_report.py"
)

for path in "${retired_billing_paths[@]}"; do
  if [[ -e "$path" ]]; then
    echo "Retired CI billing component must remain absent: $path"
    exit 1
  fi
done

ruby -e '
  require "yaml"
  Dir[".github/workflows/*.{yml,yaml}"].sort.each { |file| YAML.safe_load(File.read(file), aliases: true) }
'

ruby -c scripts/heavy-ci-v2-contract-test.rb
ruby -c scripts/dependency-update-policy-test.rb
ruby -c scripts/dependency-update-fleet-test.rb
ruby -c scripts/collect-dependabot-actions-baseline.rb
bash -n scripts/heavy-ci-rollout-docs-test.sh
bash -n scripts/heavy-ci-baseline-test.sh
bash -n docs/runner/proposals/dev54-gate-backend/run-gate-candidate-preflight.sh
bash -n docs/runner/proposals/dev54-gate-backend/run-gate-pilot-transaction.sh
bash -n docs/runner/proposals/dev54-gate-backend/run-gate-pilot-rollback.sh
python3 -c 'compile(open(".github/actions/classify-ci-changes/classify_ci_changes.py", encoding="utf-8").read(), ".github/actions/classify-ci-changes/classify_ci_changes.py", "exec")'
python3 -c 'compile(open(".github/actions/tessera-selective-ci/tessera_scope.py", encoding="utf-8").read(), ".github/actions/tessera-selective-ci/tessera_scope.py", "exec")'
ruby -e 'require "yaml"; YAML.safe_load(File.read(".github/actions/tessera-selective-ci/action.yml"), aliases: true)'
python3 -c 'compile(open("scripts/umami-onepassword-handoff.py", encoding="utf-8").read(), "scripts/umami-onepassword-handoff.py", "exec")'
python3 -c 'compile(open("scripts/production-profile-executor", encoding="utf-8").read(), "scripts/production-profile-executor", "exec")'
bash -n scripts/install-production-profile-executor scripts/production-profile-bridge scripts/production-profile-executor-contract-test.sh
bash -n scripts/production-host-rehearsal-test.sh
python3 -c 'compile(open("scripts/verify-install-inputs.py", encoding="utf-8").read(), "scripts/verify-install-inputs.py", "exec")'
python3 -c 'from pathlib import Path; [compile(Path(p).read_text(), p, "exec") for p in ("scripts/production-websites.py", "scripts/verify-public-websites.py", "scripts/test-production-websites-native.py", "scripts/test_production_websites.py")]'
python3 -c 'compile(open("scripts/umami-onepassword-handoff.py", encoding="utf-8").read(), "scripts/umami-onepassword-handoff.py", "exec")'
ruby scripts/dependency-update-policy-test.rb

python3 -c 'from pathlib import Path; [compile(p.read_text(), str(p), "exec") for p in Path(".github/actions/gate-pr-security").glob("*.py")]'
ruby -c scripts/gate-pr-security-contract-test.rb

python3 -c 'compile(open("scripts/gate-pr-security-local-integration.py", encoding="utf-8").read(), "scripts/gate-pr-security-local-integration.py", "exec")'


python3 -c 'compile(open("scripts/test-signing-key-check.py", encoding="utf-8").read(), "scripts/test-signing-key-check.py", "exec")'

python3 -c 'from pathlib import Path; [compile(Path(p).read_text(encoding="utf-8"), p, "exec") for p in ("infra/authentik/verify.py", "scripts/authentik-local-test.py")]'
node --check scripts/verify-gate-release-assurance.mjs
node --check scripts/gate-observability-fingerprint.mjs
node --check scripts/collect-gate-symbols.mjs
node --check scripts/gate-verification-forwarder.mjs
python3 -B -c 'from pathlib import Path; p=Path("scripts/gate-verification-ledger.py"); compile(p.read_text(),str(p),"exec")'
node --check .github/actions/gate-observability/run.mjs
ruby -e 'require "yaml"; YAML.safe_load(File.read(".github/actions/gate-observability/action.yml"), aliases: true)'

echo "lint passed"

# The root activation entrypoint is syntax-checked only; never execute it in CI.
sh -n runner/activation/dev54-activate.sh
python3 -c 'from pathlib import Path; p=Path("runner/activation/dev54-activate.sh"); compile(p.read_text().split("3<<"+chr(39)+"PY"+chr(39)+"\n",1)[1].rsplit("\nPY",1)[0],str(p),"exec")'
python3 -c 'from pathlib import Path; p=Path("runner/activation/dev54-diagnose-v2.py"); compile(p.read_text(),str(p),"exec")'

python3 -c 'from pathlib import Path; p=Path("scripts/repair-runner-image-2338.py"); compile(p.read_text(),str(p),"exec")'



python3 -c 'from pathlib import Path; p=Path("scripts/activate-wodiq-ci-parallel.py"); compile(p.read_text(),str(p),"exec")'

# Permanent Gate operator entrypoints are parsed only, never executed by CI.
bash -n docs/runner/proposals/dev54-gate-permanent/run-integration-preflight.sh docs/runner/proposals/dev54-gate-permanent/run-permanent-activation.sh
python3 -B -c 'from pathlib import Path; [compile(p.read_text(), str(p), "exec") for p in Path("docs/runner/proposals/dev54-gate-permanent").glob("*.py")]'
