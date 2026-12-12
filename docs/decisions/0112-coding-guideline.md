# 0112. A coding guideline after Clean Code

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread "Apply Clean Code guidelines to RowFrog": "Both: guideline, then review")
- Where: `docs/coding-guideline.md`

## Decision

The project gets its own coding guideline, written in our words after the ideas of Robert C. Martin's *Clean Code* and *Clean Architecture* and fitted to Swift, Python and JavaScript here: names, functions, comments, structure, architecture, errors, tests, formatting. It applies to new and touched code and to reviews; clean-up goes into separate `Refactor: …, no behaviour change` PRs. A review of the code against it follows.

## Why

The owner asked whether we can use *Clean Code*. The book's text is copyrighted and not at hand, so a short written guideline gives every thread the same rules and the review a clear yardstick.

## Turned down

- Reviewing against the book directly, without a written guideline: nobody could quote or check the rules.
- Rewriting working code to the guideline in one go: too much risk for no change the user sees.
