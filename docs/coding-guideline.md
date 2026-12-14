# Coding guideline

How code in this repository should read: the iOS app (Swift, SwiftUI), the
backend and scripts (Python), the website and Cloudflare Workers (JavaScript).
It follows the ideas of Robert C. Martin's *Clean Code* and *Clean
Architecture*, written in our own
words and fitted to this project (decision 0112). It is a yardstick for new
and touched code and for reviews, not a reason to rewrite working code.

The tools check what a tool can check (formatting, unused names, syntax; see
"Tests" in `docs/handbook.md`). This page is about what only a reader can
judge.

## How to apply it

- **Leave code cleaner than you found it.** Apply the guideline to the code a
  change touches anyway. Do not reformat or restructure unrelated code in the
  same PR.
- **Clean-up has its own PR.** A refactor is a PR of its own, titled
  `Refactor: <what>, no behaviour change`, and the owner is told each time
  (owner, 4 Nov 2026). Behaviour changes and refactors never share a commit.
- **Tests first.** Before a refactor, the code it moves must be covered: the
  sample files (`testdata/api/v1/`), the rule tables (`testdata/rules/`,
  `testdata/states/`) or a unit test. If they are not, add the test in a PR
  before the refactor, so the refactor shows no test changes.
- **Big files are split when touched** (owner, 4 Nov 2026): files aim for
  under 500 lines; a file over 1,000 lines that a change touches gets split in
  its own refactor PR.

## Names

- A name says what a thing is or does, in the words of the domain: `gustKn`,
  `waterTempC`, `steg`, `lakeView`, `rowingLight`. A reader should not need
  the code to know what it holds.
- Units go into the name where a number has one: `windMs`, `distanceKm`,
  `ageS`. Our bugs with radar mm per 5 minutes versus mm per hour show why.
- No noise words that add nothing (`data`, `info`, `manager`, `helper`,
  `obj`, `tmp`) and no abbreviations a newcomer would have to guess. Short
  names are fine for a short scope (`i`, `h` for an hour in a three-line loop).
- Booleans read as a yes/no question: `isStale`, `hasForecast`,
  `showsRadar`.
- Functions are named for what they return or do: a verb for a command
  (`publishPictures`, `saveRoute`), a noun or question for a query
  (`forecastStatus`, `isInsideLake`).
- One word per idea across all three languages: if the app calls it
  `lakeView`, the backend and website do too. Words shared with the published
  files follow `testdata/schema/v1/`.
- Code is in English. Texts the user sees go through the translations
  (`tr()` in the app with its German table in `Localization.swift`, `t()` in
  the website's `i18n.js`), never as German literals in code.

## Functions

- **One job per function, at one level of detail.** A function that loads,
  works out and draws does three jobs. If its body needs headings in comments
  ("# read files", "# build table"), each heading wants to be a function.
- **Short.** Most of our functions are under 10 lines. Aim for under 40; a
  function over 80 lines needs a reason. Long `main()` functions in research
  scripts that run once are the exception.
- **Type hints** on public Python functions.
- **Few arguments.** Up to three is normal. With four or more, the values
  usually belong together: pass a struct, dataclass or object (as
  `ClubInputs` did for the forecast builder).
- **No flag arguments** that switch a function between two jobs
  (`build(club, forLake: true)`). Write two functions that share a helper.
- **No hidden side effects.** A function named like a query does not write
  files, change globals or start downloads. A function either answers
  something or changes something, not both.
- **No hidden inputs.** Settings from the environment, the clock, the network
  and files are read at the edge (the run's start, the store, the view model)
  and passed in. That keeps code testable without the live services (owner,
  5 Dec 2026), and the backend tests already clear machine settings
  (`backend/tests/conftest.py`).

## Comments

- Code says *what*; comments say *why*: the decision, the source, the
  measurement, the date. This project's comments that name a decision record,
  a PR or a measured number are exactly right; keep writing them.
- A comment that repeats the code goes. If a block needs a comment to say
  what it does, try a well-named function first.
- No commented-out code; git keeps the history. No `TODO` without a plan row
  or thread that owns it.
- A comment that has become wrong is worse than none: change the comment in
  the same commit as the code.

## Structure and files

- **One reason to change per type and file.** A SwiftUI view lays out and
  draws; working out lights, texts and colours belongs in a model or rule type
  with tests (the ongoing "logic out of views" work). The same holds for the
  website: rules in `logic.js`, drawing in the page files.
- **Files stay small enough to read.** Aim for under 500 lines; split by
  topic, not by size alone (a card's view, its model, its rule).
- **No duplication, no dead code.** The same logic twice becomes one function
  or one table. Unused functions, settings and files are deleted; git keeps
  them.
- **Don't repeat a rule.** A rule that exists in the app, the backend and the
  website gets a shared table in `testdata/` that all sides test against
  (limits, units, reasons, colours, routes, states). Inside one language,
  a rule lives in one place.
- **Keep layers apart.** Fetching (sources), working out (score, lake view,
  forecast builder) and writing or showing (publisher, views) do not reach
  into each other's private parts; the backend test that bans `api._` in the
  publisher (`test_publish.py`) is the model.
- **Constants have names.** A limit, a timeout or a size gets a named
  constant with a comment that says where the number comes from, not a bare
  number in the middle of code.

## Architecture

After the ideas of Robert C. Martin's *Clean Architecture*, in our words.

- **Dependencies point inward.** The rules (when a light turns amber, how
  waves grow, when ice is likely) are the core. They know nothing of web
  frameworks, HTTP clients, file layouts or SwiftUI. Fetchers, publishers and
  views depend on the rules, never the other way round. `score.py`, with no
  input or output at all, is the model.
- **The core owns its types.** Rule code takes its own plain input types; a
  source adapter (`backend/rowfrog/sources/`) converts a provider's reply into
  them. Swapping a provider (as with DWD visibility in Dec 2026) then touches
  only the adapter.
- **Use cases are plain functions or types.** "Build a club's forecast",
  "publish a run", "load a club page" live in modules without a web framework
  or UI, so the forecast run, a test and a server can all call them.
- **One gateway per outside world.** All network calls of a program go
  through one client (timeouts, caching, data saver, logging), behind an
  interface tests replace with a fake. The same for settings and stored
  values (`AppSettings`, `DefaultsKey` in the app).
- **Boundaries are data.** Between programs, a file with a JSON Schema and a
  sample is the contract (`testdata/schema/`). Neither side reads the other's
  code.
- **Folders or repositories say what the system does.** Group code by
  feature (club page, lake view, routes, settings, widgets) with a small shared
  core.
- **Programs are thin.** A program (the forecast run, a job, a script) is a
  thin entry point that calls use-case modules. One program never imports
  another program; shared parts go into a common module. Shell wrappers and
  workflow files only start a program and hold no rules.
- **Shared code points one way.** The backend package (`backend/rowfrog/`)
  never imports the scripts or programs that use it.
- **In proportion.** A script under about 300 lines may keep fetching,
  working out and writing in one file, as separate functions. The layers are
  for code that grows, not a reason to split small scripts.
- **Details decided late.** Hosting, storage and providers sit behind the
  gateways; moving hosts or weather sources should not touch the rules.

## Rules from safety-critical code

Taken from Gerard Holzmann's "Power of 10" rules (NASA JPL, 2006), written for
C on spacecraft; agreed with the Pi project on 13 Dec 2026. The rest of them
(no memory allocation after start, preprocessor and pointer limits, no
recursion) don't apply to Swift, Python, JavaScript or shell.

- **Every loop, retry and wait has a fixed upper limit.** A retry has a set
  number of tries, every network call a timeout, every job and helper a time
  limit, every queue a maximum length. When a limit is hit, the code logs it
  and goes on with the last good value or a clear failure. Reviews ask: what
  stops this loop?
- **Every result that can fail is checked.** No `try?` on a write, no empty
  `catch` or `except`, no ignored exit code in shell (`set -euo pipefail`;
  `|| true` only with a comment why). Where giving up is normal, a comment
  says so. Input from outside (files, APIs, the Pi's state files) is checked
  where it comes in.
- **Assertions where a wrong value is dangerous.** Only in the code that
  decides the rowing light, warnings and safety notices: inputs and results
  are checked for values that can't happen (negative wind, an hour without a
  time, a light outside green, amber and red, an empty forecast marked fresh).
  A failed check never shows green: it logs and falls back to no advice. Tests
  cover each check.
- **Zero new warnings, small functions, data in the smallest scope** are
  covered above and by decision 0113.

## Errors

- **Fail loudly or handle on purpose.** A caught error is either handled
  (fallback with a log line saying so) or passed on. No bare `except:` or
  `except Exception: pass`, no `try?` that throws away an error the user or
  the run's log should know about, no empty `catch`.
- **Error handling is its own concern.** Keep the happy path readable; move
  retries and fallbacks into small functions around it.
- **One failing source must not stop the others** (the backend's fetch
  rule): catch at the level of one club, one station, one model, and log it.
- **Prefer an optional or result type to a magic value.** No `-1`, `999` or
  empty string meaning "missing"; use `nil`/`None`/`null`, which the file
  schemas already allow where a value can be missing. Return one only where
  "no result" is a normal answer, and handle it in the caller at once instead
  of passing it on.
- **Log lines** use one format per program, the right level (an expected retry
  is INFO, not ERROR), and English.
- **No force unwraps (`!`, `try!`) in app code** except for values that can
  only be missing through a programming mistake, with a comment saying why.

## Tests

- A test reads like a short story: set up, act, check. One behaviour per
  test, named for that behaviour.
- Tests are fast, independent of each other and of the order they run in,
  repeatable on GitHub CI, the Mac and the Pi, and run without the network
  (offline test kit; live services only with the owner's per-case OK).
- Test code is held to the same standard as production code. Copy-paste in
  tests turns into a helper or a table in `testdata/`.
- New code files need a test that names them (decision 0092); coverage floors
  only go up (decision 0091).

## Formatting

Left to the tools: swift-format (`.swift-format`), ruff (`backend/pyproject.toml`)
and ESLint (`eslint.config.mjs`). Beyond them: related lines stay together,
blank lines separate steps, and a file reads top-down, with the main entry
first and its helpers below in the order they are called.

## Shared with the Pi project

This guideline is the RowFrog copy of a guideline shared with the Pi project
(its common part is agreed by both). Rules for files the projects pass to each
other: one JSON Schema and one sample per file (`testdata/schema/files/`); a
renamed field, key or file is read under both names for 30 days, then the old
name goes. No secrets in the repository: only example files, real tokens stay
in the keychain or in secret files on the machine.

## Decision ledger

Agreed with the Pi project on 13 Dec 2026. Every pick or decision of the owner
gets a row in the project's ledger, kept in the shared guideline doc (the
owner's wording stays there, not in this public repository; a decision that
changes the code also gets its file in `docs/decisions/`). A row is done only
with proof: the merged PR with its checks green on the merged commit, and for
anything deployed the deploy shown. Before saying "done", go through the rows
for that work and name every row without proof as open. Rows open longer than
seven days are listed to the owner once a week.

## Transition code ends

Code that only bridges from an old state to the current one (converters,
migration tools, readers of old names, fallbacks for old files or keys,
cleanups of old saved settings, compatibility shims) is removed once nothing
old is left.

1. It carries a comment with its end condition, for example "remove once every
   Pi ran the rename" or "remove after 8 Jan 2027".
2. When it is added, a reminder is set for that date or condition, or a line
   goes into the release checklist.
3. When the condition is met (often confirmed by a short look on the devices),
   it goes in the next release.
4. Every review also asks whether any transition code is past its end
   condition; that needs the facts on the devices (Pis, app installs, R2), not
   only the code. Here the app has no installs but the owner's, so app-side
   transition code can go once his phone runs a build without the old reader.

## In reviews

A review names the guideline section a finding belongs to, the file and line,
and why it matters for this code (a bug it invites, a test it blocks, a
reader it slows). Findings are ranked by benefit for effort. "It could be
shorter" alone is not a finding.

## How it is checked

Decision 0113 puts this guideline into practice: `CLAUDE.md` gives every
session the short rules, the `PR rules` workflow fails a PR with personal data
or another git identity, ruff's readability findings may shrink but never grow
(`testdata/lint-counts.json`), and the PR template asks five questions. The
code is reviewed against the guideline every three months.
