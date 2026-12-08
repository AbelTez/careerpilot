---
name: Bug report
about: Something behaves differently from what the README or code says
labels: bug
---

**What happened, and what you expected instead**

**How to reproduce**

**Output of the health check**

```
apps/api/.venv/bin/python scripts/healthcheck.py
```

<!-- It never prints secret values, so the output is safe to paste. It also
     says which part of the build each missing piece belongs to. -->

**Environment**

- OS:
- Python / Node:
- Running via `scripts/dev.sh` or Docker Compose:

**Anything already ruled out**

<!-- Two that catch people out: pytest skipping integration tests silently
     without a database, and a system-wide PYTHONPATH breaking imports. -->
