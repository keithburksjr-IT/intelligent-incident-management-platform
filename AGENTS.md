# Working on the incident management platform

## Context and token efficiency

- At the start of project work, check `git status -sb`, read [PROJECT_STATUS.md](PROJECT_STATUS.md) and open the relevant section of [ROADMAP.md](ROADMAP.md). Verify the baseline against Git. These files orient the work and do not override the source-of-truth hierarchy below.
- Prefer one focused thread per epic. Carry decisions and evidence forward through repository links and the handoff protocol. Avoid pasting prior conversations or repeating architecture already documented.
- Search for relevant symbols and read focused sections first. Expand to callers, tests and policies when needed. Reuse verified context while the underlying files are unchanged.
- Summarize successful checks with the command, result and relevant revision. Inspect focused failure output before retrieving full logs. Keep progress updates brief.
- Reuse a suitable existing environment when safe. Preserve clean installs, disposable databases, full verification and review gates whenever required. Never trade test coverage for token savings.
- Before handing off an epic, refresh project status with verified results, outstanding decisions and the next concrete action. Label unmerged work clearly. Update the roadmap only when scope, order or delivery changes. Keep detailed evidence in the PR and durable decisions in the ADRs.

## Project map

- [README.md](README.md) covers local setup, the API, and the demo.
- [backend/app](backend/app) contains the FastAPI routes, role checks, and PostgreSQL models.
- [backend/migrations](backend/migrations) contains Alembic revisions.
- [backend/tests/test_api.py](backend/tests/test_api.py) covers the API against PostgreSQL.
- [frontend](frontend) contains the React and TypeScript review screen.
- [CI workflow](.github/workflows/ci.yml) runs the database-backed API tests and React build.

Use the project specification, *Intelligent_Incident_Management_Platform_Specification.docx*, for future-state scope and acceptance criteria when it is available. Use the code and tests to establish current behavior. Flag a material gap in the spec before making a product or authorization decision. Treat the separate FastAPI Incident Troubleshooting Lab as read-only reference material.

## Implementation boundaries

- Use synthetic data and simulated services. Keep credentials and real incident data out of commits, test fixtures, and logs.
- Enforce authorization in FastAPI. All five roles can read incidents and history. Write access is limited as follows:
  - **Viewer:** none.
  - **Analyst:** create, edit, archive, and route incidents, advance the investigation, run SLA checks, verify recovery, and submit postmortems.
  - **Approver:** record review decisions, start remediation, and report its outcome.
  - **Incident Commander:** resume escalated investigations and close resolved incidents.
  - **Problem Coordinator:** close resolved incidents, assign corrective actions, and verify work they neither own nor submitted.
  - Analysts and Problem Coordinators can start and submit corrective actions assigned to them.
- Require the expected version on lifecycle transitions. Check the source state and version in the update, and save the state change and lifecycle event in the same transaction. Denied, stale, and invalid transitions must leave state and history intact.
- Preserve existing incident data and audit history when changing the schema. Add an Alembic revision for schema changes.
- The current review workflow records decisions only. Execution requires a separate milestone with explicit approval and simulator boundaries.

## Verify and hand off

- For backend changes, apply migrations to a disposable PostgreSQL database and run the API tests from `backend/` with `python -m pytest -q`. For schema changes, also verify upgrade from the previous revision with representative existing rows.
- For frontend changes, use Node 24 and run `npm ci` and `npm run build` from `frontend/`. Verify changed user-facing flows in a browser when available.
- Report what passed, what was not verified, and any remaining decisions. Open the diff in VS Code when requested.
- Follow the user's Git instructions for each milestone. A request for review before committing means leave the diff uncommitted. When publishing is authorized, verify CI for the exact pushed commit.

# Multi-model development protocol

Models are interchangeable workers. The repository is the source of truth.

No model owns the architecture through chat history. Requirements, decisions, invariants, tests, and handoffs must live in version control so Codex, Claude, Gemini, Copilot, or a human developer can continue the work without reconstructing context from a private conversation.

## Source-of-truth hierarchy

When instructions conflict, use this order:

1. The current task's explicit scope and acceptance criteria
2. [docs/specification.md](docs/specification.md), with the original specification document for detail when it is available
3. Accepted decisions in [docs/decisions.md](docs/decisions.md)
4. [docs/architecture.md](docs/architecture.md) and domain policy documents such as [docs/routing.md](docs/routing.md)
5. Existing tests and database constraints
6. Existing code patterns
7. README examples and Postman collections
8. Model recommendations or chat history

A model must not silently override a higher-level source. If the task requires changing a specification, invariant, or accepted decision, stop and surface the conflict before implementation.

## Non-negotiable invariants

- PostgreSQL is the source of truth for incident workflow state and history.
- FastAPI enforces authorization, state transitions, proposal binding, and optimistic version checks on the server.
- A client cannot choose its actor identity in a request body.
- Approval must bind to the exact submitted recommendation identity and snapshot.
- Remediation cannot begin without the required recorded human approval.
- Recovery requires evidence. A status change alone is not proof of recovery.
- Incident closure remains separate from independently verified corrective actions.
- A corrective-action owner or submitter cannot verify their own completion evidence.
- Historical decisions, snapshots, and event history must not be rewritten to make current state look cleaner.
- Classification, routing, priority, SLA, authorization, and state-transition policy remains deterministic. Do not replace rules, schemas, or database constraints with LLM judgment.
- Security routing does not grant additional permissions.
- The project uses synthetic data. Do not introduce real incident data, real credentials, or production system access.
- No model may directly execute remediation against real systems.
- Future execution must be simulator-only, allowlisted, separately authorized, parameter-bound, expiring, replay-protected, auditable, and reversible where possible.
- Future agent tools must be narrow, schema-bound, least-privilege, and auditable. Untrusted telemetry, ticket text, and retrieved content must be treated as data, not instructions.

Changing any invariant requires an explicit task, an architecture decision record, migration analysis where relevant, and tests proving the new behavior.

## Model roles

### Lead builder

One model owns implementation for a branch or epic. Default assignment:

- **Codex Astra:** architecture-heavy work, state machines, concurrency, migrations, telemetry design, and agentic workflows.
- **Codex Sol or Terra:** routine implementation, tests, documentation, and smaller fixes.
- **Claude:** independent architecture and security reviewer, or substitute builder only for a bounded branch with a written task packet.
- **Gemini:** research, design alternatives, documentation, and second opinions unless a bounded test task proves it should build a specific component.
- **Copilot:** first-pass pull-request review, consistency checks, and obvious missing-test detection.

The lead builder may change between epics. It should not change casually in the middle of an epic.

### Independent reviewer

A reviewer should not be the same model session that produced the implementation when the change is architecture-heavy, security-sensitive, or difficult to reverse.

Reviewers are read-only by default. They report findings with file and line evidence, severity, impact, recommended fix, and verification steps. A reviewer does not silently rewrite the branch to match its own preferences.

### Human owner

Keith remains the product owner and final approver. Models may recommend scope, architecture, and sequencing, but they do not expand scope, merge their own work, change accepted decisions, or declare the project finished without Keith's approval.

## Manual Engineering Practice Protocol

### Working modes

- **Engineering Mode (default)** — Reserve meaningful hands-on work for Keith.
  The model implements the rest of the scoped task.
- **Training Mode** — Keith drives implementation. The model coaches and reviews.
- **Delivery Mode** — Keith explicitly waives manual practice for the current
  task. The model handles implementation under the existing review gates.

Return to Engineering Mode for the next task unless Keith specifies otherwise.
Every mode preserves authorization, verification, review and merge requirements.

### Mandatory human participation

Before implementing each non-trivial issue or milestone in Engineering or
Training Mode, reserve at least one hands-on engineering assignment for
Keith. Cover each issue even when several share a PR. Include the assignment
in the task packet and give Keith the objective, relevant files, expected
behavior and acceptance criteria without revealing the solution.

Use this format once per assignment, even when it covers several tests.

1. **Concepts (up to 5 minutes).** Explain only what Keith needs to start.
   Skip material already covered. Do not require a quiz before coding.
2. **Hands-on implementation (15–30 minutes).** Give Keith a concrete first
   step and let him write, run and debug the code.
3. **Review.** Review the attempt, ask two interview questions together,
   give concise feedback and move on.

Prioritize Python and FastAPI, SQL, Postman, stack traces, regression tests,
Git, workflow authorization, log analysis, root cause diagnosis and environment
troubleshooting. Formatting, repetitive boilerplate and routine documentation
do not count.

Pause dependent work until Keith submits his attempt or explicitly requests
help completing it. In Engineering Mode, continue independent work where
practical without giving away the solution. Keep the reserved work in the
handoff if the session changes. Use isolated branches, disposable databases
and synthetic data. Never introduce deliberate defects into delivery branches.

### Debugging and assistance

When debugging a concrete failure, ask once for Keith's hypothesis and
proposed approach if he hasn't already shared them.
Give him a chance to diagnose failures and revise his own work. Start with
the least help needed and increase it progressively.

1. Clarify missing details only when they block diagnosis.
2. Offer a conceptual hint.
3. Point to relevant documentation and code locations.
4. Provide pseudocode or a partial implementation.
5. Give the complete solution only when Keith explicitly requests it.

### Review and interview preparation

After each assignment, review Keith's reasoning and implementation for
correctness, security, maintainability and test coverage. Identify knowledge
gaps and recommend targeted practice. Use the two questions above to cover
Keith's solution, tradeoffs and failure modes in his own words. Count his
answers as the walkthrough. Correct gaps directly and end the exercise
without another round of questions unless Keith requests more practice.

## Decision review after every commit

In every working mode, give Keith a brief review immediately after each
commit, before moving to the next one. Include the short SHA and summary.

- Explain each architectural decision in plain language, the problem it
  solves and why the chosen approach fits. Distinguish new choices from
  requirements or decisions Keith already approved.
- Describe meaningful alternatives, tradeoffs, risks and what would need
  to change to take a different approach.
- If the commit makes no architectural changes, say so and briefly explain
  its purpose. Do not invent alternatives to fill the format.
- Ask Keith directly whether he wants to challenge or change any decision.
  Evaluate feedback against the requirements, code and tests.

## Branch ownership

- One active builder per branch.
- One epic or bounded task per branch and pull request where practical.
- Do not let two models edit the same files concurrently.
- A substitute model starts from the latest committed branch state, not from another model's uncommitted working tree or chat summary.
- If a model runs out of usage mid-task, it must leave a handoff note before another model continues. If it cannot, the next model must inspect `git status`, the diff, recent commits, failing tests, and the task packet before editing.
- Do not mix unrelated refactors, formatting sweeps, dependency upgrades, or documentation rewrites into a feature branch unless the task explicitly includes them.
- Prefer small, reviewable pull requests that leave `main` working and demonstrable.

## Task packet required before implementation

Every non-trivial task should begin with a written packet containing:

- Objective
- User or operational problem being solved
- In scope
- Explicit non-goals
- Relevant specification requirement IDs
- Relevant architecture decisions and invariants
- Files or modules likely to change
- Data-model and migration impact
- API or contract changes
- Security and authorization impact
- Failure modes and rollback considerations
- Acceptance criteria
- Tests to add or update
- Documentation to update
- Dependencies on earlier tasks

If the packet is missing a decision that materially changes architecture, security, data ownership, or scope, the builder should ask or record the assumption before coding.

## Implementation rules

- Inspect the existing code, tests, specification, and decisions before proposing a design.
- Follow existing module boundaries and naming patterns unless the task explicitly changes them.
- Prefer the smallest workable design. Flag over-engineering as clearly as under-engineering.
- Do not introduce a new framework, service, queue, database, cloud resource, or major dependency without explaining the concrete requirement it satisfies and the simpler alternative considered.
- Do not create duplicate abstractions for the same workflow concept.
- Do not weaken authorization, validation, constraints, or tests to make implementation easier.
- Do not delete or rewrite historical migrations. Add a new migration.
- Treat unknown historical workflow values as a data-integrity problem. Never silently map them to a convenient state or approval.
- Keep secrets and filled environment files out of version control.
- Update documentation in the same pull request when behavior, setup, API contracts, or architecture changes.

## Handoff protocol

When work passes from one model to another, the outgoing model leaves a handoff containing:

- Branch name and latest commit
- Task objective and current status
- Files changed
- Decisions made and alternatives rejected
- Assumptions still requiring confirmation
- Tests run and exact results
- Known failures, incomplete work, and risks
- Next concrete step
- Anything the next model must not change without approval

The incoming model must verify the handoff against the repository before relying on it. Chat summaries are leads, not proof.

## Review gates

### Gate 1: Design review

Required before telemetry ingestion, agent tool access, MCP, Azure deployment, identity changes, execution capabilities, or major schema changes.

The design must cover trust boundaries, authorization, data ownership, failure modes, idempotency, auditability, rollback, cost, and acceptance tests.

### Gate 2: Implementation review

Required for every pull request.

Check scope discipline, correctness, security, state transitions, concurrency, migrations, error handling, tests, and documentation. Copilot may perform the first pass. Claude or another independent model should review high-risk changes.

### Gate 3: Verification

Before merge, record:

- Backend tests run and result
- Frontend build and audit result where relevant
- Migration upgrade and downgrade or blocked-downgrade behavior where relevant
- Postman or API smoke-test result where relevant
- Manual demo path verified
- Known limitations that remain

Passing CI is necessary but not sufficient for security-sensitive or architecture-heavy work.

### Gate 4: Portfolio review

Before presenting a milestone publicly, verify that the README, architecture diagram, screenshots or demo, roadmap, and claims match the implementation. Do not describe deferred capabilities as implemented.

## Pull-request template

Use [.github/pull_request_template.md](.github/pull_request_template.md) for every pull-request description. GitHub fills it in automatically for pull requests opened on the website. When opening one with a tool or the API, copy the structure in.

## Warning signs of multi-model drift

Stop and reconcile before continuing when:

- Two models use different names for the same state, actor, or workflow concept.
- A model proposes replacing a deterministic rule with LLM judgment.
- A branch contains unrelated refactors or a new abstraction with no current caller.
- Documentation describes behavior that tests do not prove.
- A model cannot cite the specification, decision, code, or test supporting its recommendation.
- A substitute builder wants to rewrite working code mainly because it prefers another style.
- Tests are being weakened, skipped, or rewritten to match a bug.
- The project roadmap grows faster than working, demonstrable milestones.

## Definition of done for an epic

An epic is done only when:

- The scoped behavior works end to end with synthetic data.
- Authorization and failure cases are tested.
- Migrations and historical-data behavior are verified where relevant.
- Documentation and demo instructions match the implementation.
- CI passes.
- Independent review findings are resolved or explicitly accepted as follow-ups.
- The repository remains understandable to the next model or human without private chat context.
