# AGENT_RULES.md — IA_Sys (single source of truth)

Read this whole file before EVERY task. If a task conflicts with it, stop and ask the owner.
The owner is not a professional developer: report in short, simple Arabic, no jargon dumps.

Last updated: 2026-12-08 (added section 2a: agent pushes task branches)

---

## 0. Project facts

- Product: IA_Sys, an internal audit / QMS system for factories (sold as a product).
- Backend: FastAPI + SQLAlchemy + Alembic under `backend/app`. Frontend: single file `frontend/app.js`. Tests: `tests/` and `backend/tests/`.
- Run the full suite: `.\WPy64-313180\python\python.exe -m pytest tests backend/tests -v`
- The GitHub repository is PUBLIC. Anything committed is visible to everyone.

## 1. Hard rules (never break)

1. Never open, print, copy or commit real data: `*.db`, `*.xlsx`, `*.xlsm`, `signatures/`, `auditor_docs/`, `evidence/`, `backups/`, personal ID documents. Use synthetic data only.
2. Never rewrite Git history, never force-push (including `--force-with-lease`), never push to `master`/`main`, never delete remote branches, never push tags. Pushing a finished or work-in-progress TASK branch is allowed only as described in section 2a.
3. Never run migrations on real data. A backup comes first, and the owner does it.
4. Never add a dependency without asking (give name, version, reason).
5. Never commit files that are not part of the task. `IT_HANDOFF_CHECKLIST_AR.md` stays untracked until the owner reviews it.
6. Authorization is server-side only. Never trust role, scope, factory, entity id or any identity sent by the client.
7. Never claim a test passed if you did not run it. Never claim something works from reading code alone.

## 2. Working method

1. One task = one branch, created from the latest merged `master`. One small commit.
2. Tests first: write the failing test, show it failing, fix, show it passing.
3. Run the FULL suite at the end and report only the summary line.
4. Keep the diff small. No refactoring, renaming or moving files unless the task explicitly says so.
5. Schema changes: new Alembic revision with explicit DDL (no `create_all`/`drop_all`) and a safe downgrade. Check `alembic heads` shows exactly one head.
6. Anything new you notice (bugs, risks, ideas) goes to section 6 (Backlog). Do NOT fix it inside the current task.
7. Before asking the owner a question, check section 3 (already decided) and section 4 (already pending).
8. If a decision is needed and it is not in section 3, stop and ask with a proposed default.

## 2a. Syncing to GitHub (the agent does this itself)

The owner works from two machines (office and home), so the agent pushes its own task branches.

**Start of every session:** run `git fetch --all` and `git status`. If the current branch is behind `origin`, say so. If the working tree is clean and a fast-forward is possible, run `git pull --ff-only`. If there are local changes or the branches diverged, stop and ask.

**After a task is committed and the full suite passed**, run these checks. ALL must pass, otherwise do NOT push and tell the owner exactly which check failed:
1. `git remote -v` shows `origin` = `https://github.com/mahmoudebaid22-gif/IA_Sys.git`.
2. The branch name starts with `fix/`, `feat/` or `docs/` (never `master`/`main`).
3. `git ls-files` contains no real-data or secret files: `*.db`, `*.sqlite*`, `*.xlsx`, `*.xlsm`, `signatures/`, `auditor_docs/`, `evidence/`, `backups/`, `.env`, `*.pem`, `*.key`.
4. `IT_HANDOFF_CHECKLIST_AR.md` is not tracked and not in the commit.
5. `git diff --stat origin/master..HEAD` (or against the base branch) shows only the files expected for the task.

**Then push only the current branch:** `git push -u origin <branch-name>`. If the push is rejected, stop and report; never force.

**Credentials:** never ask the owner to paste a token or password in chat, never write credentials into any file or command, never try workarounds. If authentication fails, stop and tell the owner to sign in through the normal Git/browser login.

**Merging into `master` is done only by the owner.** The agent never merges or pushes to `master`.

**If the owner says he is leaving or switching machines:** commit what exists on the current task branch with a message starting `wip:`, run the same checks, push the branch, and say clearly that the work is unfinished and tests may fail.

## 3. Decisions made (do not ask again)

- Mandatory signatures before closing an audit: ONLY form `IMP-IA-F04`, slots `auditor`, `auditee`, `qa_manager`. Forms F02 and F03 are optional and never block closing.
- Slot eligibility: `auditor` = role `auditor`; `auditee` = role `auditee` with scope on the audit; `qa_manager` = role `quality_manager`. `admin` does NOT sign any slot (read-only).
- One user cannot sign two slots on the same form. An already-signed slot returns 409. Replacing a signature is possible only through the reopen flow.
- Reopening an audit archives signatures into `audit_signature_history` (append-only) instead of deleting them.
- The UI selects `IMP-IA-F04` by default and shows it as the mandatory form.
- Tests may use helper users with scope `all`, but signing in tests must go through the real API with users whose roles match each slot (no direct DB inserts, no bypassing the eligibility check).

## 4. Pending decisions (stop and ask; do not guess)

- CAPA closure vs effectiveness check (VoE): Option A = a CAPA cannot be CLOSED unless VoE is EFFECTIVE, set by a separate verify action (permission `capa.verify`) that requires notes and a date, verifier different from implementer if the model has that field. Option B = closing allowed while VoE stays PENDING, with a mandatory due date and an open-VoE list. Recommended: A. The owner decides.
- Allowed `entity_type` values for file upload (derive from the code and show the list to the owner first).
- Who may read `signature-history`: currently `audit_log.view` (admin only). Confirm with the owner.
- Restrict the `auditor` slot to the assigned auditor: needs a migration adding `assigned_auditor_id`. Deferred.
- Snapshot v2 (include checklist question text, template version, auditor identity): needs a snapshot schema version stored with each signature, otherwise old signatures break. Deferred.

## 5. Task queue (status is maintained by the owner)

| Task | What | Status |
|---|---|---|
| 1 | Bind signature slot to eligible signer, block silent overwrite | done on branch |
| 1b | Sign UI aligned with slot rules | done on branch |
| 2 | Required signature matrix before close + `GET /audits/{id}/signature-status` | done on branch |
| 2b | UI: show missing signatures in Arabic, disable Close, default to F04 | done on branch, manual browser test pending |
| 3 | Archive signatures on reopen (`audit_signature_history`, migration 0006) | in review |
| 4 | File upload hardening (entity binding, immutability, size enforcement) | todo |
| 5 | CAPA closure vs VoE | blocked on the decision in section 4 |

Later (not started): APPROVED-plan guard on item add/patch, login hardening, PostgreSQL in CI, replace `create_all/drop_all` in migration 0001, snapshot v2.

## 6. Backlog (log here, do not fix unless the owner promotes it)

- `plans.py`: no APPROVED guard seen on adding items; PATCH not verified.
- Login: in-memory rate limiter (per IP+org+username), no account lockout, failed logins not audited, PBKDF2 at 120k iterations without rehash on login.
- Migration 0001 uses `create_all/drop_all`; its downgrade drops every table.
- CI has no PostgreSQL service. Concurrency tests were never run on PostgreSQL. There is no concurrent-signing test.
- Upload reads the whole body before checking size; main.py checks only the Content-Length header (Task 4 covers this).
- Frontend: JWT stored in `sessionStorage`; about 16 `prompt()` calls should become forms.
- Files not yet read by the reviewer: `organizations.py`, `reports.py`, `capa.py`, `qualifications.py`, `storage.py`, `main.py` (headers/CORS), most of `app.js`, Caddy config.
- Repository is public: review `IT_HANDOFF_CHECKLIST_AR.md` before any push; confirm no real data exists anywhere in Git history.
- Independent security review is required before any wide sale.

## 7. Report format (end of every task, keep it short)

1. Branch name.
2. `git diff --stat` (only the expected files).
3. New tests: names, "failed before / passed after", and the full-suite summary line.
4. Not verified (browser, PostgreSQL, anything you could not run).
5. Follow-ups: list them for section 6; do not do them.
6. Pushed: yes/no, branch name and `git log -1 --oneline`. If not pushed, say which check in section 2a failed.

Do not paste long diffs or full files unless the owner asks.

## 8. How this file changes

- Only the owner edits sections 3, 4 and 5. The agent may append items to section 6 and must say so in its report.
- When something new is agreed, add one line to the right section and update "Last updated".
- Keep this file under about 150 lines. Delete entries that are done and no longer matter.
