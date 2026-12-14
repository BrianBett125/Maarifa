<!--
Thanks for the pull request. Keep it small and green. Fill in the sections below;
delete a section only when it genuinely does not apply.
-->

## What and why

<!-- One or two sentences: what changed, and what it moves (the metric, workflow
step, or user-visible behavior). "It works" is not an outcome. -->

## How it was tested

<!-- The exact commands you ran (the lane you chose and why), and the result. -->

## Checklist

- [ ] The change stays inside the service/module it belongs to, or a contract
      change is called out and both sides are updated.
- [ ] Tests cover the change. A bug fix ships the regression test that would have
      caught it.
- [ ] `ruff check .` passes.
- [ ] `djlint theme/templates --lint` passes (only if a template changed).
- [ ] `python manage.py makemigrations --check --dry-run` is clean (only if a
      model changed).
- [ ] `pytest` passes, and the coverage floor in CI still holds.
- [ ] **`README.md` is updated for any significant change** (see below).
- [ ] **The coverage badge is regenerated if the test suite changed**
      (`python bin/update_coverage_badge.py`, then commit
      `.github/badges/coverage.json`).
- [ ] No secrets, no committed binaries, no `--no-verify`.

## README currency

The README is the project's single source of truth, so it is part of the change,
not an afterthought. Update it when your change:

- Adds, removes, or renames a user-visible feature, URL, or setting.
- Changes the quick start, a dependency, or an environment variable (also update
  `.env.example` and the Environment Variables table).
- Changes the architecture, the project structure, or where a new file lives.
- Changes deployment, CI, or the way the project is tested.
- Adds a new phase to the roadmap or ships one from Project Status.

If none of these apply, say so here:

<!-- "README not affected because ..." -->

## What to restart

<!-- Which service/system needs a restart for this to take effect, or "nothing". -->
