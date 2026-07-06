# nuntui-proposals

The **proposal review & approval workflow** — "GitHub-for-proposals." Proposals live
here as JSON configs; GitHub branch protection is the approval engine; a CI Action
renders each PR's *before* and *after* documents and posts them (plus a live approval
tally) back to the PR.

> Decision record + Council red-team verdict: the Nuntui wiki, `[[projects/proposal-review-system]]`.
> This repo is the **thin pilot** the Council scoped (Steps 0–2). It deliberately ships
> **no custom UI** — the PR comment is the surface until the comment proves insufficient.

---

## How it works

```
U1 opens a PR adding/editing proposals/<client>/<name>.json
        │
        ▼
CI (render-preview.yml, windows-latest):
   • renders the HEAD version  → dist/head/<name>/<name>.{html,pdf}
   • renders the BASE version  → dist/base/<name>/<name>.{html,pdf}   (current main)
   • uploads both as the `proposal-previews` artifact
   • posts/updates ONE PR comment: preview links + "approvals: N/3" + 🔒/✅ gate
        │
        ▼
U2 revises → new commit → CI re-renders AND GitHub dismisses stale approvals
        │
        ▼
P1, P2, P3 each Approve (via GitHub's review UI)
        │
        ▼
3/3 approvals → merge unlocks → merge = "it rolls" (final)
```

The renderer (`scripts/build_proposal.py`, vendored from the `nuntui-proposal` skill)
is **pure Python + Microsoft Edge headless** — no model call, no network, no PII leaves
the runner. That's the Council precondition (Step 0), verified.

## Layout

```
proposals/<client>/<name>.json     the proposals (the source of truth)
scripts/build_proposal.py          vendored deterministic renderer (JSON → HTML+PDF)
assets/nuntui-logo-vertical-dark.png  logo the renderer embeds (do not move)
requirements.txt                   PyMuPDF (overflow check); Edge is preinstalled on CI
.github/workflows/render-preview.yml  the CI dual-render + comment bot
.github/CODEOWNERS                 the 3 required approvers (edit the usernames!)
.github/rulesets/proposals-3-approval.json  the branch-protection ruleset (apply once)
```

---

## One-time setup

1. **Create a _private_ repo** (proposals contain client PII + commercial terms) and push:
   ```powershell
   cd C:\Users\sergi\Desktop\NUNTUI\EXPERIMENTS\nuntui-proposals
   git init -b main
   git add .
   git commit -m "Scaffold nuntui-proposals review workflow"
   gh repo create XxsaexX/nuntui-proposals --private --source . --push
   ```

2. **Set the three approvers** in `.github/CODEOWNERS` — replace `@APPROVER-P1/P2/P3`
   with real GitHub usernames. Commit + push. (They must have write access to the repo.)

3. **Apply the ruleset** (requires the CODEOWNERS file to be on `main` first):
   ```powershell
   gh api repos/XxsaexX/nuntui-proposals/rulesets `
     --method POST --input .github/rulesets/proposals-3-approval.json
   ```
   This enforces: PR required · **3** approvals · **dismiss stale approvals on push** ·
   require code-owner review · require last-push approval · `render-preview` must pass ·
   no force-push / no branch deletion.

4. **(Optional, Council constraint 4) one logged break-glass admin.** Leave `bypass_actors`
   empty to start. To add a single auditable bypass later, append to the ruleset:
   ```json
   "bypass_actors": [
     { "actor_id": <USER_OR_TEAM_ID>, "actor_type": "RepositoryRole|Team|Integration", "bypass_mode": "pull_request" }
   ]
   ```
   Bypasses show in the PR timeline — review them monthly.

---

## Step 1 — the raw-PR stress test (do this before building anything else)

The Council's kill-gate. Run **one** proposal through and watch the gate behave:

1. Branch + edit the sample, open a PR:
   ```powershell
   git checkout -b proposal/acme-demo-edit
   # change a price in proposals/acme-demo/acme-demo.json, e.g. 4,500 -> 5,200
   git commit -am "U2: revise Acme pricing"
   git push -u origin proposal/acme-demo-edit
   gh pr create --fill
   ```
2. **Confirm CI renders** → the PR comment appears with `head ✅ · vs base ✅` and links to
   the `proposal-previews` artifact. Download it, open `base/…` and `head/…` side by side —
   verify you're comparing **rendered documents**, never raw JSON.
3. Have **P1 + P2** approve. Confirm the comment/Reviewers panel shows `2/3` and **merge is blocked**.
4. **Push another commit.** Confirm **the two approvals are dismissed** (this is the spec's
   "edits invalidate approvals" — the single most important behaviour to verify).
5. Re-approve with **P1 + P2 + P3** → `3/3` → confirm **merge unlocks**. Merge = it rolls.

### The kill-gate decision (this is spec #2 — the comment bot)
The PR comment already delivers **preview + gate visibility + audit trail with zero OAuth
and zero custom surface.** After Step 1, answer honestly:

> Can the 3–5 person team live with GitHub's native **Approve** button + this comment?

- **Yes →** you're done. The branded dashboard/editor surface is a *nice-to-have*, not a
  requirement. Don't spend the 1–2 weeks on Steps 3–4.
- **No, the native approve button is real friction →** *then* build the surface (GitHub App
  + Cloudflare Worker for act-as-user approval). Only then.

Make the surface **earn** its build cost. The demos at
`Desktop/NUNTUI/proposal-review-demo.html` and `…-editor-demo.html` show what it would look like.

---

## Local rendering

```powershell
python scripts\build_proposal.py proposals\acme-demo\acme-demo.json --out _render
# → _render\Nuntui-Propuesta-AcmeDemo\Nuntui-Propuesta-AcmeDemo.{html,pdf}
```

## Known pilot gaps (tracked, not yet built)

- **Comment tally is push-time, not live.** It refreshes when CI runs (on push). Between
  pushes, the always-current count is GitHub's Reviewers panel. A `pull_request_review`
  trigger or the eventual surface would make it live.
- **Artifacts download as a ZIP.** Fine for the internal pilot; production wants a thin
  authenticated preview server (Cloudflare Worker streaming the HTML) — post-pilot.
- **No post-merge canonical artifact yet.** Add a push-to-`main` job that renders the merged
  config and attaches the PDF to a private signed release tag (the version of record).
- **Pure-prose proposals** fall outside this JSON gate — policy TBD (Markdown-in-repo vs.
  Google Drive Approvals).
- **PII retention** on artifacts/releases — define a redaction/archive policy before production.
- **CODEOWNERS counts.** Three named owners works; arbitrary per-path approval *counts* would
  need separate branches or a custom check (post-pilot).
