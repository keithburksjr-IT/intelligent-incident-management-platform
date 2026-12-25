import { FormEvent, useState } from "react";

type Evidence = { request_id: string; endpoint: string; status_code: number; observed_at: string };
type Recommendation = { summary: string; runbook_excerpt: string };
type LocalRole = "viewer" | "analyst" | "approver" | "incident_commander" | "problem_coordinator";
type AuditEvent = {
  id: number; decision: string; note: string; created_at: string;
  recommendation_id: string | null; recommendation_snapshot: Recommendation | null;
  actor: string | null; recommendation_author: string | null;
};
type Incident = {
  id: string; title: string; status: string; version: number; created_at: string; evidence: Evidence[];
  recommendation: Recommendation; recommendation_id: string | null; recommendation_author: string | null; audit_events: AuditEvent[];
};

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export default function App() {
  const [incident, setIncident] = useState<Incident | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [access, setAccess] = useState<{ token: string; actor: string; roles: LocalRole[] } | null>(null);
  const [checkingAccess, setCheckingAccess] = useState(false);

  async function loadIncident(token: string, incidentId?: string) {
    const path = incidentId ? `/api/v1/incidents/${incidentId}` : "/api/incidents/latest";
    const response = await fetch(`${API_URL}${path}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) throw new Error(response.status === 404 ? "No incident found. Run the seed command." : "Could not load incident.");
    setIncident(await response.json());
  }

  async function checkAccess(event: FormEvent) {
    event.preventDefault();
    const token = tokenInput.trim();
    setAccess(null);
    setIncident(null);
    setNote("");
    setError("");
    setCheckingAccess(true);
    try {
      const response = await fetch(`${API_URL}/api/local/me`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error("Could not verify the local access token.");
      const { actor, roles } = await response.json();
      setAccess({ token, actor, roles });
      setTokenInput("");
      await loadIncident(token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not check review access.");
    } finally {
      setCheckingAccess(false);
    }
  }

  const currentDecision = incident?.recommendation_id
    ? incident.audit_events.find(item => item.recommendation_id === incident.recommendation_id)
    : undefined;
  const pendingRecommendation = incident?.status === "AWAITING_APPROVAL"
    && Boolean(incident.recommendation_id) && !currentDecision;

  const canReview = Boolean(access?.roles.includes("approver"));
  const selfReview = incident?.recommendation_author != null && access?.actor === incident.recommendation_author;
  const unknownAuthor = incident?.recommendation_author == null;

  async function submitReview(event: FormEvent, decision: "approved" | "rejected") {
    event.preventDefault();
    if (!incident || !access || !pendingRecommendation || !canReview || selfReview
        || (unknownAuthor && decision === "approved")) return;
    setSaving(true); setError("");
    try {
      const response = await fetch(`${API_URL}/api/incidents/${incident.id}/reviews`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${access.token}` },
        body: JSON.stringify({
          decision, note, recommendation_id: incident.recommendation_id, expected_version: incident.version,
        }),
      });
      if (response.status === 409) {
        await loadIncident(access.token, incident.id);
        setError("The recommendation or version changed. Review the refreshed incident before deciding.");
        return;
      }
      if (response.status === 403) {
        await loadIncident(access.token, incident.id);
        setError("You do not have permission to review this recommendation.");
        return;
      }
      if (!response.ok) throw new Error("Could not save the review.");
      setNote("");
      await loadIncident(access.token, incident.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save the review.");
    } finally { setSaving(false); }
  }

  return <main className="shell">
    <section aria-label="Local access">
      <form onSubmit={checkAccess}>
        <label htmlFor="access-token">Local access token</label>
        <input id="access-token" type="password" autoComplete="off" value={tokenInput} onChange={(e) => setTokenInput(e.target.value)} />
        {" "}<button disabled={checkingAccess || saving || !tokenInput.trim()}>Check access</button>
      </form>
      {access && <p role="status">Signed in as {access.actor} ({access.roles.join(", ")}).</p>}
    </section>
    {error && <div className="alert" role="alert">{error}</div>}
    {incident && <>
    <header><span className="eyebrow">Incident review</span><h1>{incident.title}</h1><span className="status">{incident.status}</span></header>
    <section>
      <h2>Evidence</h2>
      <dl className="evidence">
        <div><dt>Request ID</dt><dd>{incident.evidence[0].request_id}</dd></div>
        <div><dt>Endpoint</dt><dd>{incident.evidence[0].endpoint}</dd></div>
        <div><dt>Status</dt><dd className="danger">{incident.evidence[0].status_code}</dd></div>
        <div><dt>Observed</dt><dd>{new Date(incident.evidence[0].observed_at).toLocaleString()}</dd></div>
      </dl>
    </section>
    <section>
      <h2>{incident.recommendation_id ? "Submitted recommendation" : "Triage guidance"}</h2><p className="recommendation">{incident.recommendation.summary}</p>
      {incident.recommendation_id && <p className="muted">Author: {incident.recommendation_author ?? "Unknown (historical)"}</p>}
      <aside><strong>Runbook excerpt</strong><p>{incident.recommendation.runbook_excerpt}</p></aside>
    </section>
    <section>
      <h2>Reviewer decision</h2>
      {currentDecision ? <p role="status">Approval recorded.</p>
      : !pendingRecommendation ? <p className="muted">No recommendation pending review.</p>
      : !canReview ? <p className="muted">Only approvers can record a decision.</p>
      : selfReview ? <p className="muted">You cannot review your own recommendation.</p>
      : <form>{unknownAuthor && <p className="muted">Author unknown. Reject and resubmit before approval.</p>}<label htmlFor="note">Note</label><textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} placeholder="Add context for the audit trail" />
        <div className="actions"><button disabled={saving || unknownAuthor} onClick={(e) => submitReview(e, "approved")}>Approve</button><button className="secondary" disabled={saving} onClick={(e) => submitReview(e, "rejected")}>Reject</button></div>
      </form>}
    </section>
    <section>
      <h2>Audit history</h2>
      {incident.audit_events.length === 0 ? <p className="muted">No reviewer decision yet.</p> : <ul className="audit">{incident.audit_events.map((item) => <li key={item.id}>
        <div><strong className={`decision ${item.decision}`}>{item.decision}</strong><time>{new Date(item.created_at).toLocaleString()}</time></div>
        <p>Reviewer: {item.actor ?? "Unknown"} · Author: {item.recommendation_author ?? "Unknown (historical)"}</p>
        <p>{item.note || "No note provided."}</p>
        {item.recommendation_snapshot && <details>
          <summary>Reviewed recommendation</summary>
          <p>{item.recommendation_snapshot.summary}</p>
          <p>{item.recommendation_snapshot.runbook_excerpt}</p>
        </details>}
      </li>)}</ul>}
    </section>
    </>}
  </main>;
}
