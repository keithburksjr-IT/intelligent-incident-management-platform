# Power Platform approvals task packet

Status: planned, blocked on an environment (see below). Decision:
[ADR 007](../decisions.md#adr-007--add-automation-portfolio-demos-outside-the-core).

## Objective

Show Power Apps, Power Automate and Dataverse in a small, standalone
change-request approval demo that an employer can follow in two minutes.

## In scope

- A canvas app to submit a synthetic change request and see its status.
- A Dataverse table for requests and decisions.
- A Power Automate flow that routes each request to an approver.
- A requester cannot approve their own request, enforced outside the screen.
- A decision applies to the submitted text. Editing needs a new submission.
- The exported solution in `integrations/power-platform/`, with screenshots
  and a short video. No credentials, tenant IDs or personal addresses.

## Not in scope

Any connection to the incident API or database, premium or custom connectors,
executing changes, and production or employer tenants.

## Run logging and alerts

- Each request records the flow run that handled it and the last result, so a
  stuck request can be traced without relying only on flow run history.
- A failure or timeout branch records the error and notifies the flow owner.
- The app shows a request that could not be routed as pending with a problem,
  never as approved or rejected.
- Logs and notifications contain no credentials or request free text.

## Blocker to resolve first

Confirm which environment to use. The Power Apps Developer Plan has needed a
work or school account, so a Gmail address may not qualify, and Microsoft has
changed how developer environments are created. Check
[the current terms](https://learn.microsoft.com/en-us/power-platform/developer/plan)
and the cost of any trial before building. Do not use an employer's tenant
without permission.

## Acceptance and verification

- With two test users, submit, approve and reject all work.
- Self-approval fails, including through direct table access by the requester.
- A decided request cannot be silently changed.
- The exported solution and setup notes are enough to review it, and the video
  still works as evidence after a trial expires.
- A forced flow failure records the error, notifies the owner once and leaves
  the request pending. The setup notes say how to trace it.

## Failure and rollback

A failed or timed-out flow leaves the request pending, never approved. Delete
the environment to roll back. The core is unaffected.
