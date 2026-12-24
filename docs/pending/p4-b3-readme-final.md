# Pending: README, pictures and counts as they are today (branch p4-b3-readme-final, stacked on #103)

For a later session to fold into STATUS.md, decisions.md and resume_log.md. METRICS.md and README.md are changed on the branch itself.

## STATUS

### Done this session
- README.md: phone picture and three serve-mode lines near the top; what leaves the laptop; "Results at a glance" dbt row replaced and a tests row added; serve mode in the architecture chart.
- METRICS.md: new dbt count rows and one pytest-collected row (2026-12-24).
- docs/img: Activity, Wrapped and Ask retaken (synthetic); wrapped-phone.png new.
- scripts/readme_screenshots.py (new): retakes all four pictures.
- tests/test_readme_links.py (new): every relative link, anchor and repo path in the README exists.
- Resolved open issues: the old labels in docs/img/wrapped.png; the old dbt counts in README "Results at a glance". The GitHub description is still the owner's to set (command in the PR).

### Deviations from brief
- "Nothing but counts leaves the laptop" was not written as such: a serve link also sends member names, the chat's name, reaction emoji and topic and mood estimates. The README says no message text leaves and lists what a link sends.
- A first session stopped at its usage limit after the README commit; a second added the metric rows, this file and the PR.
- CI was not watched (the launch prompt said not to).

## Making the pictures again
One command, from the repo, on a built, embedded and tagged gcw_dev:

    uv run --no-project --with playwright==1.66.1 python scripts/readme_screenshots.py

Look at each picture before committing it. The script's docstring covers missing Chromium system libraries. Afterwards `make down` stops the dev stack.

## Decisions
none
