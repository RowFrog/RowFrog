"""A PR carries no personal data and only the project's git identity (decision 0113).

  gh api repos/OWNER/REPO/pulls/N > pr.json
  gh api "repos/OWNER/REPO/pulls/N/commits?per_page=100" > commits.json
  python3 scripts/check_pr_rules.py --pr pr.json --commits commits.json

Checks, and lists every miss for the run summary:
- title and description: no hidden HTML comment, no "Requested by" line, no
  e-mail address other than the project's, no @-mention outside code (put
  code such as `@MainActor` in backticks);
- nobody assigned, no review requested;
- every commit: author and committer are the project identity (GitHub's own
  committer for a merge made on github.com is fine), and its message has no
  "Requested by" line and no other e-mail than the allowed ones.
Dependabot's PRs are left alone (their notes quote upstream authors).
Exits 1 on any miss. The rule list names no person on purpose: everything
that isn't allowed fails.
"""
import argparse
import json
import re
import sys

PROJECT_EMAIL = "344322998+RowFrog@users.noreply.github.com"
# GitHub commits merges and edits made on github.com as itself.
GITHUB_COMMITTER = "noreply@github.com"
# The co-author line of Claude Code's commits.
ALLOWED_EMAILS = {PROJECT_EMAIL.lower(), "noreply@anthropic.com"}
BOTS = {"dependabot[bot]"}

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
MENTION = re.compile(r"(?<![\w.`/])@([A-Za-z0-9][A-Za-z0-9-]*)")
REQUESTED_BY = re.compile(r"requested\s+by", re.I)
FENCE = re.compile(r"```.*?```", re.S)
CODE_SPAN = re.compile(r"`[^`\n]*`")


def without_code(text):
    return CODE_SPAN.sub("", FENCE.sub("", text))


def text_misses(where, text):
    """Misses in a title, description or commit message."""
    misses = []
    if "<!--" in text:
        misses.append(f"{where}: hidden HTML comment (`<!--`); remove it")
    if REQUESTED_BY.search(text):
        misses.append(f"{where}: a \"Requested by\" line")
    for email in sorted({e.lower() for e in EMAIL.findall(text)} - ALLOWED_EMAILS):
        misses.append(f"{where}: e-mail address `{email}`")
    for name in sorted(set(MENTION.findall(without_code(text)))):
        misses.append(f"{where}: @-mention of `{name}` (put code in backticks)")
    return misses


def pr_misses(pr):
    misses = text_misses("title", pr.get("title") or "")
    misses += text_misses("description", pr.get("body") or "")
    if pr.get("assignees"):
        misses.append("someone is assigned; remove the assignee")
    if pr.get("requested_reviewers") or pr.get("requested_teams"):
        misses.append("a review is requested; remove the request")
    return misses


def commit_misses(commits):
    misses = []
    for c in commits:
        sha, commit = c["sha"][:7], c["commit"]
        author = commit["author"]["email"].lower()
        committer = commit["committer"]["email"].lower()
        if author != PROJECT_EMAIL.lower():
            misses.append(f"commit {sha}: author is not the project identity")
        if committer not in (PROJECT_EMAIL.lower(), GITHUB_COMMITTER):
            misses.append(f"commit {sha}: committer is not the project identity")
        misses += text_misses(f"commit {sha} message", commit.get("message") or "")
    return misses


def check(pr, commits):
    if (pr.get("user") or {}).get("login") in BOTS:
        return []
    return pr_misses(pr) + commit_misses(commits)


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", required=True)
    parser.add_argument("--commits", required=True)
    args = parser.parse_args(argv)
    with open(args.pr, encoding="utf-8") as f:
        pr = json.load(f)
    with open(args.commits, encoding="utf-8") as f:
        commits = json.load(f)
    misses = check(pr, commits)
    print("### PR rules (no personal data, project git identity)\n")
    if not misses:
        print(f"All {len(commits)} commits and the PR text pass.")
        return 0
    print("\n".join(f"- {m}" for m in misses))
    print("\nSee docs/coding-guideline.md and decision 0113. Messages printed here name no person.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
