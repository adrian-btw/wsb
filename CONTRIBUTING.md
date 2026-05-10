# Contributing (strict policy)

## Workflow (required)

- **Do not commit to `main`.** Create a branch and open a pull request.
- **CI must pass** before merging. CI runs:
  - Python: `ruff check .` and `ruff format --check .`
  - Web: `cd web && npm ci && npm run lint && npm run build`
- Prefer small PRs that keep diffs reviewable.

## Local setup

### Python lint/format (Ruff)

Ruff docs: `https://docs.astral.sh/ruff/`

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
ruff format .
```

### Pre-commit (recommended)

pre-commit docs: `https://pre-commit.com/`

```bash
pre-commit install
pre-commit run --all-files
```

## Branch protection (GitHub UI)

To enforce “no direct commits to main” and “must pass CI”:

1. Repo → **Settings** → **Branches** → **Branch protection rules** → **Add rule**
2. Branch name pattern: `main`
3. Enable:
   - **Require a pull request before merging**
   - **Require status checks to pass before merging** (select the `CI` checks after the workflow has run at least once)
4. Optional (recommended for strictness):
   - **Require branches to be up to date before merging**
   - **Include administrators** / disallow bypassing protections

