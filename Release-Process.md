# Release Process

This page explains how a version number is cut, deployed to production and rolled back. The workflows that do it are in [[CI-Workflows]] and [[CI-Deploy-Workflows]]. Deploying and verifying the Azure side is [[Operating-DEMI-in-Azure]].

## The tag is cut at test time, on every push to main

`draft-release.yaml` ("Tag and draft release") runs on every push to `main`, and on `workflow_dispatch` guarded to `main` at the job level. It computes the next version, pushes an annotated git tag, and refreshes a single draft GitHub release. The staging deploys in [[CI-Deploy-Workflows]] ship the same push to `demi-api-fc-test` and `$web`. `azure-deploy-prod.yaml` deploys one of these tags and, only after a fully green deploy, publishes that tag's draft.

The tag exists before anything reaches production, because a draft release alone mints no git ref. Without the tag, a staging build has no name, and "deploy the tag you verified on staging" cannot be followed until a human publishes. Minting the tag at test time leaves "published" meaning one thing: the release is live.

The cost is one version per push to `main`, including a docs-only push or one whose staging deploy fails. A tag is a 40-byte ref, so an unused name costs nothing else.

## Computing the next version

`scripts/next-version.js` reads Conventional Commit messages between the last release tag and the pushed commit, then picks the next `vX.Y.Z`:

- A `!` before the colon (`feat(x)!: ...`), or a `BREAKING-CHANGE` or `BREAKING CHANGE` footer at the start of a line, bumps **major**.
- A `feat:` subject with no breaking marker bumps **minor**.
- Everything else (`fix:`, `chore:`, `docs:`, an unformatted commit, a merge commit) bumps **patch**.

Inputs come from the GitHub API (`gh api repos/.../tags` and `.../compare/<lastTag>...<sha>`), not local history. `git describe` walks only HEAD's ancestry. A tag on a non-ancestor commit would give an older base and a version lower than one already released.

- **The base is the highest existing `vX.Y.Z` tag**, not the latest published release. Every push mints a tag, so a published-release base would recompute the same number and collide.
- **The compare endpoint caps a response at 250 commits** and reports the true total separately as `total_commits`. The script fails when the returned count differs from that total, rather than score a bump from a truncated list.
- **There is no "no previous release" fallback.** The seed tag `v0.1.0` is created once by hand. If it is missing, the script fails with the exact `gh release create` command to reseed it.

## The draft release

One draft release exists at a time: the current candidate. Each run deletes the previous draft, matched to drafts by `github-actions[bot]` whose tag has the `vX.Y.Z` shape, so a hand-authored draft survives. It then creates a new draft for the version it just tagged, with `--generate-notes`.

The notes cover a different range than the version bump. The bump counts from the last tag, but `--generate-notes` starts at the last published release, so the notes of a shipped version include work from candidates that never shipped. A hand edit to draft notes is discarded on the next push, because the draft is deleted and recreated.

## Deploying to production

`azure-deploy-prod.yaml` ("Deploy DEMI to Azure production") is `workflow_dispatch` only, with a `version` input shaped `vX.Y.Z`. Merging to `main` must never ship to production by itself. Its jobs, probes and break-glass inputs are in [[CI-Deploy-Workflows]].

Prerequisites, all created by hand once and none created by the workflow:

- Resource group `rg-demi-prod` exists.
- The extractor Function App, if wanted in prod, is deployed once from `azure/modules/extractor.bicep`. The workflow ships code to it only when it exists and never runs an ARM deployment.
- UAMI `demi-cicd-prod` has the roles in [[CI-Deploy-Workflows]] and nothing on `demi-search-prod` or Storage.
- A federated credential `gh-env-prod` on that UAMI has issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange` and subject `repo:digitalspace/eagle-demi:environment:prod`.
- The `prod` GitHub environment has secrets `AZURE_CLIENT_ID` and `AZURE_TENANT_ID`, variables `AZURE_SUBSCRIPTION_ID` and `AZURE_RESOURCE_GROUP` (`rg-demi-prod`), and a deployment tag policy limited to `v*`.

Before you dispatch:

1. Run `scripts/demi-devbox.sh drift --env prod` and apply if it reports drift ([[Runbook-Search-Outage]]). The workflow's `verify-search-schema` job stops the release on drift, but running it first catches drift before a human is waiting on a dispatch.
2. Confirm someone reads the action group that mails the alerts `demi-search-failures-prod` and `demi-search-5xx-ratio-prod`, which page on the two shapes of a search outage. A third alert, `demi-search-availability-prod`, checks the public endpoint every five minutes.

The deploy jobs run in sequence even though they sit behind the same `prod` approval. The API, which serves live traffic, deploys only after the extractor feeding it is up, and a failure anywhere stops the release instead of leaving half of it shipped.

`publish-release` runs last and needs every deploy job to succeed, so nothing publishes a release for code that is not serving. It also appends the note naming any skipped search probe to the release notes.

## Rollback

Two paths exist.

The automatic path starts when `deploy-api` fails after the zip reached the app, including a failed smoke test. The `rollback` job finds the newest published (non-draft) release other than the one just deployed. It redeploys that release through `.github/actions/deploy-api-flex` and re-runs the smoke test.

The run stays red and the failed tag stays unpublished. With no published release to restore, the job fails and you redeploy by hand. [[Runbook-Search-Outage]] covers the manual trigger for a break found after the deploy.

Rollback redeploys the API only. A failure in `deploy-pdf-title` leaves the new API serving and the release unpublished, and rollback does not run.

The manual path is to dispatch `azure-deploy-prod.yaml` with an older tag. `publish-release` moves GitHub's "latest release" pointer to that tag, including backwards, because the pointer answers "what is in production". If a later `draft-release.yaml` run deleted that tag's draft, `publish-release` creates a published release for it with `--generate-notes`.

## See also

- [[CI-Workflows]]: every workflow, its trigger and concurrency group
- [[CI-Deploy-Workflows]]: prod jobs, identities and probes
- [[Operating-DEMI-in-Azure]]: deploying by hand, verifying
- [[Azure-Environments]]: subscriptions, Bicep, cost
