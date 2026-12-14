# 0118. Data bots hand in a pull request instead of pushing to main

- Date: 2026-12-14
- Status: accepted (owner's pick, 14 Dec 2026, plan row 31, red-CI proposal 9)
- Where: `.github/actions/bot-pr/action.yml`, the nine data workflows (Alpine, club and DRV catalogs, fix-unknown-waters, live-check, missing-outlines, osm-club-places, river gauges, river sections), the `workflow_dispatch` inputs of `ci.yml` (`base`) and `pr-rules.yml` (`pr`).

## Decision

- A data workflow commits its changes on a new branch `bot/<name>-<date>-<run>` and opens a PR with the label `bot-data`. It never pushes to main.
- A PR opened with the workflow's own token starts no workflow, so the bot starts CI (`ci.yml`, with the commit it started from as `base`, so the iOS jobs run only if it changed something they test) and the PR rules check (`pr-rules.yml`, with the PR number) on that branch itself. This is a standing exception, for these bots only, to the rule that CI is started by hand only with the owner's OK each time.
- The bot never merges. A green PR gets the owner's merge card like any other; a red one stays open, main keeps the last good data, and a thread looks at the cause. Control Center's scan flags bot PRs that sit idle.
- If the repository does not let Actions open PRs, the run fails and names the branch and a compare link.
- The repository setting "Allow GitHub Actions to create and approve pull requests" is on (owner, 14 Dec 2026); the default token stays read-only. Before branch protection with required reviews is switched on, either turn that setting off again (and give the bots a GitHub App) or require the owner's own review (CODEOWNERS), so that no workflow can approve a bot PR.

## Why

On 21 Nov 2026 the DRV catalog bot pushed straight to main and overwrote six hand-checked launch points; two data tests failed, but no CI ran on the push (947627c, repaired by #595). Untested data went to main, the Pi (which follows main) and the website before anyone looked.

## Turned down

- Wait for a GitHub App whose PRs start CI on their own: queued with branch protection, no date. This change works with the token the workflows already have.
- Keep the direct pushes: the 21 Nov case showed the risk.
- Merge automatically when green: only after the owner writes "merge if green" beforehand, and only once branch protection exists.
