# Contributing

Thanks for taking a look. This is a demo project built to a written plan, so
the most useful contributions are the ones that make it more correct or easier
to run, rather than ones that add features it was not designed around.

## Getting set up

Follow [Setup](README.md#setup) in the README, then confirm the environment is
sane before changing anything:

```bash
apps/api/.venv/bin/python scripts/healthcheck.py
```

It checks every service, labels each missing piece with the part of the build
that needs it, and never prints a secret value.

## The gates

CI runs these, and a pull request needs all of them green:

```bash
# Backend
cd apps/api
ruff check .
mypy app tests          # strict
alembic upgrade head && alembic check
pytest

# Frontend
cd apps/web
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

Two things worth knowing before you spend an hour on a false alarm:

- **Integration tests skip silently without a database.** `pytest` reporting
  "41 passed, 80 skipped" is not a green run. Start the test database as
  described in [Tests](README.md#tests) and check the skip count.
- **If a system-wide `PYTHONPATH` is set** (a ROS install will do it), clear it
  before running pytest or imports resolve outside the virtualenv.

CI does not run `ruff format`, and the formatter's preferences have drifted
from how parts of the tree are written. Do not reformat files you are not
otherwise changing — it buries the real diff.

## Code style

The linters cover mechanical style. What they cannot check:

- **Comments explain why, not what.** `# increment the counter` is noise. A
  comment earning its place records a constraint, a trap, or a decision that
  the next reader would otherwise have to rediscover — why a query needs
  `populate_existing`, why a check runs before the model call, why a default
  was not trusted.
- **Name things after what they mean in the domain.** `screen_eligibility`,
  not `check1`.
- **Prefer failing loudly to guessing.** A verification code that cannot be
  checked should raise, not fall back to a looser check that might pass.

## Tests

New behaviour needs a test. The ones worth writing are the ones that would
have caught a real mistake — the project's own history is full of them:

- a workflow reporting success while doing nothing
- a six-character input silently truncating an eight-digit code
- rows leaking between tests because a new table was missing from the
  truncate list

Name tests as sentences: `test_an_expired_code_is_refused` says more than
`test_expiry`.

## Commits

Write a subject line that says what changed, then a body explaining why, in
prose. Look at `git log` for the house style. A reviewer should be able to
read the message and know what problem you were solving without opening the
diff.

Please do not add co-author trailers or generated-by footers.

## Pull requests

Branch from `main`, keep one concern per PR, and say in the description how
you verified it — not just that tests pass, but what you actually observed.
If you changed anything touching approvals, document generation, eligibility
or the apply assistant, say explicitly how the four rules in the README still
hold.

## Things deliberately not done

Before proposing these, note they are choices rather than oversights:

- **The apply assistant never clicks Submit**, and never answers demographic
  questions or ticks a human check. This is not a missing feature.
- **No scraping of sites that forbid it.** Sources are public APIs and feeds.
- **No auto-apply without approval.** The approval gate is the product.
