# 0114. Transition code ends

- Date: 2026-12-13
- Status: accepted (owner, 13 Dec 2026, agreed with the Pi project in the shared guideline doc; first removal picked the same day)
- Where: `docs/coding-guideline.md` ("Transition code ends")

## Decision

Converters, migration tools, readers of old names, fallbacks for old files or
keys, cleanups of old saved settings and compatibility shims each carry their
end condition in a comment, get a reminder or a release-checklist line when
they are added, and are removed once the condition is met. Every review asks
whether any are past their end.

First removal (13 Dec 2026): the old connection monitor file name, lake views
in centimetres and with lights as a list, warnings without `local` on the
website, cleanups of settings saved by earlier app and site versions, and the
`PUBLISH_CLUBS_DONE` hook. Still waiting on their end: the file-name move of
decision 0100 (links until about 5 Jan 2027), the publish state converters and
the old lake list file check (a look on the Pi first), the low-power switch
cleanup (one install after 12 Dec), the GitHub run path (owner decision on
GitHub as a backup) and finished probes.

## Why

A sweep on 13 Dec 2026 found such code in both projects that had outlived its
purpose. Nothing flagged it: it was reachable, tested and documented, and
nothing recorded when it could go.
