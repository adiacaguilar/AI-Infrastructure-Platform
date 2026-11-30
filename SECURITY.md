# Security Policy

## Supported versions

`ai-infrastructure-platform` is pre-1.0 (pre-alpha). Only the latest commit on `main` receives fixes.

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private vulnerability reporting:
**Security → Report a vulnerability** on
<https://github.com/adiacaguilar/AI-Infrastructure-Platform/security/advisories/new>.

Include affected version/commit, reproduction steps, and impact. You can expect an initial
acknowledgement within 7 days. This is a personal open-source project maintained on a
best-effort basis; there is no bug bounty.

## Security posture (what is and is not in place)

In place:

- CI runs with a read-only `GITHUB_TOKEN` by default; jobs that need more request it explicitly.
- `actions/checkout` does not persist credentials.
- `pip-audit` scans the full locked dependency set on every push and PR.
- `dependency-review-action` blocks PRs that introduce known-vulnerable dependencies.
- CodeQL (`security-and-quality` queries) runs on PRs, `main`, and weekly.
- Dependabot opens weekly update PRs for Python dependencies and GitHub Actions.
- Ruff's `S` (flake8-bandit) rule set is enforced.
- Untrusted input crossing a public interface is validated with Pydantic models that reject
  unknown fields.

Not in place / known gaps:

- No third-party security audit has been performed. This project makes **no** security
  certification or assurance claim.
- GitHub Actions are pinned to major-version tags, not commit SHAs.
- No signed releases or SBOM publication yet.

See the *Security boundaries* section of [ARCHITECTURE.md](ARCHITECTURE.md) for the threat
surface specific to this project.
