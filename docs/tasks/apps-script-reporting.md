# Apps Script reporting task packet

Status: planned. Decision: [ADR 007](../decisions.md#adr-007--add-automation-portfolio-demos-outside-the-core).
Depends on no open issue.

## Objective

An employer can open one link and see incident reporting automated in Google
Workspace. The user problem is knowing which work is overdue without opening
each incident. Relates to FR-15 and FR-17, neither of which this completes.

## In scope

1. A script in `integrations/apps-script/export/` that reads the local API
   with GET requests only, follows pagination and writes one JSON snapshot.
   It copies an allowlist of fields and records the export time.
2. An Apps Script import that loads the snapshot into Google Sheets.
   Re-importing the same snapshot gives the same rows.
3. A scheduled digest of overdue corrective actions and SLA breaches, sent
   only to the script owner.
4. A Gemini-drafted summary, labeled as AI-written. The digest still sends,
   with the figures, if Gemini fails.
5. A read-only web app: overview, one incident timeline and a digest preview.

Deliver steps 1–3 first, then 4 and 5 in separate pull requests.

## Not in scope

Writes to the core, a public API, live sync, sign-in, sending to other
people, and rebuilding the React screens.

## Rules

- **Overdue action:** status is not `CLOSED` and the due date is before the
  snapshot date. Actions without a due date are listed as undated.
- **SLA breach:** use the status in the export. Do not recalculate it. Missing
  routing shows as unknown, never as met.
- Show the snapshot date on every view and in every digest.
- Write text to Sheets as literal values, so a leading `=`, `+`, `-` or `@`
  never runs as a formula. Escape it in HTML.
- Page visits never call Gemini. They show the stored summary.
- Keep the API token in the environment and the Gemini key in Script
  Properties. Neither goes in the repository, the snapshot or the Sheet.
- Export only the synthetic demo database. Read the snapshot before it is
  uploaded or made public.

## Run logging and alerts

- Each import and digest run records its start and end time, result, snapshot
  date and row counts in a run log sheet. The web app does not show this log.
- A failed run emails the script owner with the step and the error. A Gemini
  failure that falls back to figures only is logged as such.
- A trigger that never fires raises no error. A separate daily check alerts the
  owner when the last successful digest is older than its schedule allows.
- Logs and alerts never contain tokens, keys or incident free text.

## Acceptance and verification

- Tests cover pagination, the field allowlist and both rules above, including
  empty data and missing routing.
- The export leaves incident and history rows unchanged.
- A formula-like title and an instruction-like description appear as plain
  text, and the latter does not alter the figures.
- A signed-out browser can view the web app and can change nothing.
- The README gives setup steps and links the demo and a 60–90 second video.
- A forced import failure and a forced digest failure each appear in the run
  log and send one alert. A missed digest is reported by the daily check.
- The README says how to find out why a run failed.

## Failure and rollback

A bad snapshot is rejected whole and the previous one stays. To withdraw the
demo, remove the trigger and web app deployment and delete the Gemini key.
The core is unaffected. No schema, migration or API change.
