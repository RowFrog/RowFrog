# 0081. The publisher lists the files gone since the last run

- Date: 2026-11-29
- Status: decided (owner, optimization map thread, 29 Nov 2026 19:27 CET (18:27 UTC): "Go" for the RowFrog half of making the last copy to R2 cheaper; the Pi side's use of the list is the Pi project's to decide)
- Where: `scripts/publish_static.py` (`record_deleted_files`), `backend/tests/test_publish.py`, `docs/handbook.md`.

## Decision

At the end of every run the publisher lists every file under the site folder (`v1`) and keeps the list next to the state (`site-files.txt.gz`, about 15 KB). The paths in the last run's list that are not on disk any more go to `deleted-files.txt` next to the state, one path per line, relative to `v1`. An empty file means nothing is gone. The run's info (decision 0074) carries `deleted_files` with the count.

- There is no `deleted-files.txt` after the first run (no list to compare with), or when the folder could not be read. The Pi then does a full sync.
- The list names only the files gone between two runs. If the Pi skips its last copy for a run, the next list does not name that run's deletions, so the Pi falls back to a full sync.

## Why

Files already go to R2 one by one during the run (`PUBLISH_UPLOAD`). The last pass, `rclone sync --checksum --fast-list` over the whole site, reads every file from the SD card and lists the whole bucket every run. It is the safety net for failed uploads and the only thing that deletes on R2. The Pi project asked on 29 Nov whether the publisher knows which files it deleted, so the last pass could be skipped or made lighter when no upload failed. It did not: files go in several places (old satellite tiles and overviews, replaced tile folders, the first version's picture). Comparing the folder with the last run's list covers all of them at once.

## Turned down

- Recording each delete where it happens: a new delete elsewhere would be missed without anyone noticing.
