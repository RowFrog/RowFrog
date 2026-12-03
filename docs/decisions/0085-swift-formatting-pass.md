# 0085. One swift-format pass, then the formatting rules are enforced

- Date: 2026-11-29
- Status: decided (owner, optimization map thread, 29 Nov 2026 20:31 CET (19:31 UTC): "Can we fix that?" about the 3,561 Swift lint findings and the 33 % iOS coverage, answered with this plan)
- Where: `.github/workflows/swift-format.yml`, `ios/swift-lint-enforced.json`, `docs/handbook.md`.

## Decision

- A workflow run by hand formats every Swift file with the swift-format of the newest Xcode (the one the CI lint step uses) and `.swift-format`, and commits that to a named branch as one pure formatting commit. Cloud sessions have no swift-format, so this is how the formatting PR is made.
- The formatting PR goes in when no other Swift PR is open, as it touches nearly every Swift file (the good-practice plan of 12 Nov said the same).
- Afterwards the formatting rules swift-format fixes by itself join `ios/swift-lint-enforced.json` with 0 allowed, so new code stays formatted. Rules it can't fix (lowerCamelCase names, 11 on 29 Nov) get their own small PR.
- iOS unit coverage (33 % on 29 Nov, app 28 %, widget 75 %) rises with tests for the pure-logic files with the lowest coverage first; CI then gets a floor that only goes up.

## Why

On 29 Nov the lint step counted 3,561 findings in rules not enforced yet: Indentation 1,656, AddLines 1,001, LineLength 423, DoNotUseSemicolons 409, TrailingComma 40, RemoveLine 15, AlwaysUseLowerCamelCase 11, Spacing 3, OrderedImports 2, TrailingWhitespace 1. All but the 11 names are formatting that swift-format fixes itself.

## Turned down

- Fixing them by hand or a rule at a time: thousands of lines, same result.
- Formatting on the owner's Mac: the CI runner's swift-format is the one that judges, and the Mac may have another Xcode.

## Done

- 30 Nov 2026: the formatting pass (7baddf3, #748). Afterwards only the 11 lowerCamelCase findings were left (CI on #746, 2 Dec).
- 3 Dec 2026: the 11 names (Open-Meteo's column names in `OwnPlaces.swift`, now Swift names with `CodingKeys`) renamed, and AddLines, AlwaysUseLowerCamelCase, DoNotUseSemicolons, Indentation, LineLength, OrderedImports, RemoveLine, Spacing, TrailingComma and TrailingWhitespace enforced at 0.
