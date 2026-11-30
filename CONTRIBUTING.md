# Contributing to AI-Infrastructure-Platform

Thanks for your interest. This project follows the portfolio-wide engineering standard; the
essentials are below.

## Development setup

Requirements: Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/adiacaguilar/AI-Infrastructure-Platform.git
cd AI-Infrastructure-Platform
uv sync                      # creates .venv with runtime + dev dependencies from uv.lock
uv run pytest                # run the test suite
```

## Quality gates (all enforced in CI)

```bash
uv run ruff format .         # format
uv run ruff check .          # lint (includes flake8-bandit security rules)
uv run mypy                  # strict static typing over src/, tests/, examples/
uv run pytest --cov          # tests with branch coverage; fails under 90%
```

## Tests

| Directory            | Scope                                                         |
|----------------------|---------------------------------------------------------------|
| `tests/unit/`        | One module in isolation; no filesystem, network or subprocess |
| `tests/integration/` | Several modules together, or real filesystem I/O              |
| `tests/e2e/`         | The installed CLI driven as a subprocess                      |

Every behaviour change needs a test, including at least one failure path. Do not add tests
whose only purpose is raising the coverage number.

## Branches and commits

- Branch from `main`: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `chore/<topic>`, or
  `phase-<n>/<topic>` for planned roadmap phases.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(runtime): add cancellation token`.
- Never force-push shared branches. Open a pull request; `main` is updated only via reviewed PRs.

## Pull requests

Fill in the PR template, including the verification commands you actually ran and their output.
Update `ARCHITECTURE.md` when you change component boundaries or interfaces, and add an ADR in
`docs/design-decisions/` for decisions that are expensive to reverse.

## Security

Do not open public issues for vulnerabilities — see [SECURITY.md](SECURITY.md).
