# Compact WODIQ verification

The new immutable revision of `reusable-trusted-verification.yml` is a
**WODIQ-only entrypoint**. Other repositories must retain their existing reviewed
pins; this revision is not a drop-in upgrade for Gate, Tracker, Notify or the
single-job adapters. Their exact previous workflow source remains in
`tests/fixtures/trusted-verification-before-wodiq-compact.yml`, with a fixed hash
and its existing offline contract tests.

The WODIQ consumer has no command, path, label, profile, trust or selection input.
One GitHub-hosted preflight verifies the current PR, merge parents, source/head/
base SHA, workflow pin, run ID and attempt against GitHub. It then checks out the
verified source without persisted credentials, selects the diff, validates the
strict version-3 plan and its ordered suite closure, and runs the existing
workspace/environment, CI-policy and secret checks. A develop-to-main release
always requires the complete plan, including a documentation-only release.

Five fixed jobs cover core/migration/client, runtime build, API, Management and
workers. Each job chooses one runner and one immutable adapter from the verified
preflight decision. Trusted labels, group, profiles, toolchain and permissions
remain fixed. Hosted fallback uses Ubuntu 24.04. Consumers require a successful
build proof on the same route. Job outputs retain the selected route and literal
verified proof; source/run/attempt/selection identities remain part of the final
consumer verdict. No matrix-output aggregation or optional final verdict is used.

This produces seven job cards for a normal WODIQ PR, including its required
`Workspace baseline`, and eight for a release including its image job. Only
selected suites execute. A skipped job uses no hosted runner. Combining selection
and admission removes one short hosted execution per run; this is not a claim
about invoice savings or Sanctuary operating costs.

## Fast and full tier (3 December 2026)

To keep GitHub-hosted minutes down, the preflight selects two tiers. A PR into
`develop` runs the **fast tier**: the heavy proof jobs `wodiq-api-c310`,
`wodiq-api-proof-coach` and `wodiq-management-personas` are left out (and, since the second cut that day, also `wodiq-api-unit-1`, `wodiq-api-unit-2` and `wodiq-api-proof-other`: the PR gate is typecheck, build and contracts), and the
platform manifest skips its full-tier steps inside the remaining jobs. A release
candidate (`develop` or `release/*` into `main`) runs the **full tier**: every
selected job and step, exactly as before. The platform nightly also runs the
full tier on `develop`. Nothing reaches `main` without the full tier. The
preflight mirrors `bundleSelection(plan, { fullTier })` from wodiq-platform
`scripts/ci/bundle-selection.mjs`; `RELEASE_CANDIDATE` is the tier input.

## One fast-tier job, `wodiq-fast` (16 December 2026)

CI budget B3 (wodiq-platform `docs/plans/2026-12-16-ci-binnen-budget-30.md`): the
fast tier is no longer six jobs (core, migration, runtime build, API isolation,
Management, Worker) but **one job, `wodiq-fast`**. It does one checkout, one
`npm ci` and one Prisma client, then runs the fast-tier steps of exactly the
suites those six jobs selected. Every suite runs to the end even after another
suite failed; the job then fails with one annotation per red suite. The runtime
artifact is not uploaded or downloaded in the fast tier (nothing consumed it).

The preflight mirror selects `["wodiq-fast"]` for a PR into `develop` with any
selected check or build, `[]` for a documentation-only PR, and the unchanged
twelve-key topology for a release candidate. `wodiq-fast` is never selected in the
full tier, and the twelve keys are never selected in the fast tier; the platform's
`check-bundle-results.mjs` requires every unselected job to be `skipped`. A pin
without `wodiq-fast`, or a platform without it, therefore fails closed. Required
checks are unchanged: only `Workspace baseline` is required. The check run
`Platform verification / wodiq-fast verification` is new and not required.

## Release reuse of a green release run (3 December 2026, changed 18 December 2026)

Since CI budget B2 a release is verified on its own code: a release PR
(`release/platform-v*` into `main`) **never reuses a nightly** any more, even a green
one on the same commit. It reuses only a green `ci.yml` pull-request run from a
`release/platform-v*` branch on its exact head whose twelve full-tier jobs,
`Workspace baseline` and `Release candidate verdict` all succeeded in that attempt
(for example after closing and reopening the PR), and only when the tested merge tree
equals the head tree. The preflight then outputs `reuse-run` and selects no suite. The
platform's `Release candidate verdict` job and `Workspace baseline` re-verify that run
with `scripts/ci/nightly-evidence.mjs`. Any API error or doubt means no reuse.

## Release lanes (CI budget B2, 18 December 2026)

Every release candidate gets a lane, `full`, `dependency` or `hotfix`, decided by
`scripts/ci/release-lane.mjs` **from the base commit (`main`)**: the preflight extracts
`scripts/ci` of the base with `git archive` and runs that classifier before any code of the
PR runs, so a release cannot pick a lighter lane for itself. No classifier on `main`, a
classifier failure, an unknown lane, a reused full run or the PR label `release:full`
all mean `full`. The step summary shows the lane and why.

- `full`: the full plan and the twelve full-tier keys (as before).
- `dependency`: the full plan in the fast tier, so exactly `wodiq-fast`.
- `hotfix`: only when the PR carries the label `release:hotfix` (Marcel, 18 December
  2026; read live, the preflight then passes `--hotfix` to main's classifier, which still
  answers `full` on any full-suite trigger). The path plan must equal the plan main's
  classifier returned, with the full-tier keys that plan selects (possibly none for
  documentation only). The `dependency` lane needs no label.

The plan contract rejects a release candidate without a lane, a lane outside a release
candidate, a `full`/`dependency` lane without the full plan, and reuse outside lane
`full`. The preflight outputs `release-lane`; the platform's `check-results.mjs` and
`check-bundle-results.mjs` require it to match the tier and the plan.

## Rollout boundary

1. Run `make lint`, `make test`, and the compact workflow tests locally; review
   the DevOps PR. Do not modify the running manager, resource limits or credentials.
2. After merge, a DevOps operator admits the **exact reviewed commit reference**
   through the existing runner-group/manager workflow-reference procedure. Preserve
   all pins still used by other consumers. Do not append a sixth pin or relax the
   configured policy limits; reconcile the existing consumer pins first if needed.
3. Only then update WODIQ's consumer pin and corresponding verdict identity in
   one commit, together with the version-3 selector and compact result checks.
   A missing admission is an explicit rollout blocker, not permission to route an
   unverified source to Sanctuary or silently change its proof route.
4. Verify one complete PR run before merge. Release images and promotion still
   require their own full exact-source release proof. No deployment is included.

Rollback is a normal consumer PR restoring the prior workflow pin, selector and
verdict contracts together. Existing immutable pins and image proofs are retained.
