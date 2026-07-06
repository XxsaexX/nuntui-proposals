<!-- tier: content -->
# nuntui-proposals — project instructions

"GitHub-for-proposals" pilot: proposals are JSON at `proposals/<client>/<name>.json`; GitHub
branch protection (3 required approvers) is the approval engine; CI renders BASE and HEAD
documents per PR and posts previews + an approvals tally as ONE PR comment. Deliberately NO
custom UI — the PR comment is the surface until it proves insufficient.

## Stable facts
- Renderer `scripts/build_proposal.py` is vendored from the nuntui-proposal skill — pure Python +
  Edge headless, no model call, no network (the verified Step-0 precondition; keep it that way).
- `assets/nuntui-logo-vertical-dark.png` — the renderer embeds it; do not move.
- `.github/CODEOWNERS` = the 3 approvers; `.github/rulesets/proposals-3-approval.json` = apply once.
- Distinct from the `nuntui-proposal-review` SKILL (content-hash gate, per-account) — don't conflate.

## Run / test
- Local render test: `test.bat` (deps in `requirements.txt`; Edge is preinstalled on CI).

## Resume / full detail
- Wiki `[[projects/proposal-review-system]]`; plan `i-want-to-know-proud-thacker.md`.
- NEXT: push the repo + Step-1 raw-PR test. On `git init`, install the gitleaks pre-commit
  hook (copy `.git\hooks\pre-commit` from staysync-prod — standard guard since 2026-07-03).

<!-- Personal/secret notes go in a gitignored CLAUDE.local.md, not here. -->
