# Contributing

All changes reach `main` through a pull request that the repository owner reviews and merges.

1. Update your copy: `git checkout main && git pull`
2. Create a branch: `git checkout -b <your-name>/<short-description>`
3. Make the change; keep data, credentials and tokens out of Git (see `.gitignore`).
4. Check it: `.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q -m "not cloud"`
5. Push the branch and open a pull request into `main`. Fill in the template.
6. The owner reviews, asks for changes if needed, and merges. Nobody pushes directly to `main`.

Databricks: the workspace Git folder tracks `main`, so merged changes appear there after a Pull.
Project rules (security, data handling, units) are in `CLAUDE.md`.
