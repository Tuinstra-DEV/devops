#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

bash -n "$repo_root/scripts/production-megafoon"

# Megafoon runs on Sanctuary. prod-01 stays as it is.
if grep -n megafoon "$repo_root"/infra/ansible/production/*.yml; then
  echo "an inventory of the production hosts holds settings of Megafoon" >&2
  exit 1
fi

ansible_playbook="${ANSIBLE_PLAYBOOK:-}"
if [[ -z "$ansible_playbook" ]]; then
  if command -v ansible-playbook >/dev/null 2>&1; then
    ansible_playbook="$(command -v ansible-playbook)"
  elif [[ -x "$repo_root/../.tooling/ansible/bin/ansible-playbook" ]]; then
    ansible_playbook="$repo_root/../.tooling/ansible/bin/ansible-playbook"
  else
    echo "ansible-playbook is required for Megafoon contract tests" >&2
    exit 69
  fi
fi

export ANSIBLE_CONFIG="$repo_root/infra/ansible/ansible.cfg"
export ANSIBLE_HOME="${ANSIBLE_HOME:-${TMPDIR:-/tmp}/tuinstra-ansible-${UID}}"
export ANSIBLE_REMOTE_TEMP="${ANSIBLE_REMOTE_TEMP:-${TMPDIR:-/tmp}/tuinstra-ansible-local-${UID}}"
/bin/mkdir -p "$ANSIBLE_HOME" "$ANSIBLE_REMOTE_TEMP"
/bin/chmod 0700 "$ANSIBLE_HOME" "$ANSIBLE_REMOTE_TEMP"

for playbook in production-{megafoon,megafoon-verify,login-proxy,login-proxy-verify}.yml; do
  "$ansible_playbook" \
    --inventory "$repo_root/infra/ansible/sanctuary/inventory.yml" \
    --syntax-check "$repo_root/infra/ansible/$playbook"
done
"$ansible_playbook" "$repo_root/infra/ansible/production-megafoon-template-test.yml"
PYTHONDONTWRITEBYTECODE=1 python3 "$repo_root/scripts/test_production_megafoon.py"

echo "production Megafoon contract passed"
