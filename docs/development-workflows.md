# Development Workflows

## Validate locally

Select the Terraform version in `terraform/.terraform-version`, then run:

```bash
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform init -backend=false -lockfile=readonly
terraform -chdir=terraform validate
python -m unittest discover -s terraform/scripts -p 'test_*.py'
terraform -chdir=terraform test
node --test maintenance/worker.test.mjs
git diff --check
```

Terraform tests use isolated synthetic data; they do not call Cloudflare or
change Terraform state. Backend-aware plans
use the normal environment workflows and locking. Never run local `terraform
apply` or direct state mutation.

## Plans and deployments

On non-draft PRs, `opened`, `synchronize`, `reopened` and `ready_for_review`
trigger PR Verify, which runs the required `terraform-plan-dev` check. It
requires a successful `terraform-preview-dev` by default, or a successful
`terraform-plan-and-apply-dev` when `deploy-dev` is present. The separate branch
push plan (`terraform-plan-dev-push`) does not satisfy this check. Source events
honor labels still present.

Label additions trigger only PR Controls, which calls PR Verify for one exact
request. Its jobs are prefixed with `terraform-control /` in a separate check
suite, so label activity cannot replace or refresh the required source check.
Adding a label requests only its own work:

- `deploy-dev` selects a Development plan **and apply** instead of the default
  plan. Dependabot PRs cannot apply. If neither job ran, the required check
  fails. Remove an ineligible `deploy-dev` label and revalidate with a new
  source event, not a rerun of the old event.
- `run-prd-plan` requests a Production plan without applying.
- `verify-private-plans` requests private Development and Production plans
  only for same-repository PRs by owners, members or collaborators without
  `deploy-dev`. Source events require a successful development plan first.

Other label additions skip the PR Controls job, and removing a label triggers
neither workflow. Both workflows guard the label, the PR author and repository
boundaries. PR Verify also checks which workflow invoked it. PR Controls passes
only `CLOUDFLARE_API_KEY` by name, never `secrets: inherit`; PR Verify requires
that mapping, and only Production-bound jobs resolve its environment-scoped
value. Called jobs receive no extra token permissions and use the same
environments and Azure OIDC as source runs. Fork PRs receive neither Azure OIDC
nor environment secrets, so their state-backed jobs start but cannot
authenticate; that failure is expected, not a regression.

Use the successful source run for the current head, not a skipped or control
job, as evidence. State-backed PR jobs and the branch push plan use
`queue: max` in their shared environment groups, so they do not replace pending
work. Deployment workflows in those groups keep the default policy. A new
workflow run does not interrupt an active plan or apply.
Use the repository workflows for applies. A local plan does not authorize or
replace a deployment review.

The optional `verify-private-plans` job uploads a bundle that can contain
credentials or sensitive state, even if the displayed plan appears harmless.
Keep that bundle private and handle it according to the storage access and
retention controls for the backend.

Before deploying Cloudflare changes, inspect the complete environment plan and
confirm every action is expected. Stop on unintended creates, updates, destroys,
drift or ambiguous ownership. Configuration and service ownership are described
in [`architecture-overview.md`](architecture-overview.md) and represented in
`terraform/zones/*.json`.

## Guarded strict origin TLS

The manual `deploy-strict-origin-tls` workflow is restricted to the exact
`redirect.xtremeidiots.net` rule. Its
[plan guard](../terraform/scripts/guard_strict_tls_plan.py) accepts only a
complete, drift-free in-place addition or removal of that rule with no
unrelated changes. The workflow binds execution to the reviewed source and
applies the same saved plan it validates.

For managed zones, the guard obtains the expected zone ID from the named
managed-zone value in the saved plan. It does not depend on a committed zone ID.
Tests cover the CLI entrypoint, identity ambiguity and both source bindings.

The guard cannot establish certificate health or live traffic behavior, nor
prevent out-of-band changes after refresh. Verify certificate readiness before
an addition and verify the live rule and HTTP/HTTPS behavior after deployment.
Coordinate with ordinary and scheduled Production deployments; the workflow's
concurrency group does not prevent out-of-band writes.

## Cloudflare configuration

`terraform/zones/*.json` is the configuration entry point; Terraform resources
in the root configuration implement the declared controls. Follow those
definitions when changing supported controls and verify the plan before
deployment.

The `xtremeidiots.com` managed WAF exception for Invision ACP application
uploads skips only rule `0f2da91cec674eb58006929e824b817c` in the Cloudflare
Managed Ruleset. It precedes managed execution and requires a `POST` to
`/admin/` on `test.xtremeidiots.com`, `xtremeidiots.com`, or
`www.xtremeidiots.com`, with `app=core`, `module=applications`,
`controller=applications`, and `do=upload`. Query argument order and additional
arguments do not matter; missing or conflicting repeated values do not match.
Other managed rulesets, rules, custom firewall protection, and rate limits
remain enabled. Verify matching and non-matching requests using Cloudflare
Trace with `skip_response=true`; do not submit a real application upload.
Both forum hosts are in the production Terraform zone configuration; the
Development Terraform environment intentionally has no public zones.

Keep workload- or controller-owned DNS, rulesets and Worker routes with their
current owners. Do not add a second Terraform binding for a resource already managed elsewhere.
When ownership is ambiguous, stop and reconcile with the owner rather than
masking drift.
