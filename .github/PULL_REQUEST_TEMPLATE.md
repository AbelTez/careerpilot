## What this changes

<!-- What problem does this solve? Why this approach? -->

## How you verified it

<!-- Not just "tests pass" -- what did you actually observe? If you ran it,
     say what you saw. If a test would have caught the bug, say which one. -->

- [ ] `ruff check .` and `mypy app tests` clean
- [ ] `pytest` passes **and the skip count is zero** (integration tests skip silently without a database)
- [ ] `alembic check` reports no drift, if models changed
- [ ] `pnpm lint && pnpm typecheck && pnpm test` clean, if the frontend changed

## If this touches approvals, documents, eligibility or the apply assistant

<!-- Say how the four rules in the README still hold: a person approves every
     application, documents contain only verified facts, unknown is not a pass,
     and the assistant never presses Submit. Delete this section otherwise. -->
