import { FormEvent, useState } from "react";

type Evidence = { request_id: string; endpoint: string; status_code: number; observed_at: string };
type AuditEvent = { id: number; decision: string; note: string; created_at: string };
type Incident = {
  id: string; title: string; status: string; created_at: string; evidence: Evidence[];
  recommendation: { summary: string; runbook_excerpt: string }; audit_events: AuditEvent[];
};

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export default function App() {
  const [incident, setIncident] = useState<Incident | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [access, setAccess] = useState<{ token: string; role: "viewer" | "analyst" | "approver" } | null>(null);
  const [checkingAccess, setCheckingAccess] = useState(false);

  async function loadIncident(token: string) {
    const response = await fetch(`${API_URL}/api/incidents/latest`, {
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
      const { role } = await response.json();
      setAccess({ token, role });
      setTokenInput("");
      await loadIncident(token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not check review access.");
    } finally {
      setCheckingAccess(false);
    }
  }

  async function submitReview(event: FormEvent, decision: "approved" | "rejected") {
    event.preventDefault();
    if (!incident || access?.role !== "approver") return;
    setSaving(true); setError("");
    try {
      const response = await fetch(`${API_URL}/api/incidents/${incident.id}/reviews`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${access.token}` },
        body: JSON.stringify({ decision, note }),
      });
      if (!response.ok) throw new Error("Could not save the review.");
      setNote("");
      await loadIncident(access.token);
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
      {access && <p role="status">Signed in as {access.role}.</p>}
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
      <h2>Triage recommendation</h2><p className="recommendation">{incident.recommendation.summary}</p>
      <aside><strong>Runbook excerpt</strong><p>{incident.recommendation.runbook_excerpt}</p></aside>
    </section>
    <section>
      <h2>Reviewer decision</h2>
      {access?.role === "approver" ? <form><label htmlFor="note">Note</label><textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} placeholder="Add context for the audit trail" />
        <div className="actions"><button disabled={saving} onClick={(e) => submitReview(e, "approved")}>Approve</button><button className="secondary" disabled={saving} onClick={(e) => submitReview(e, "rejected")}>Reject</button></div>
      </form> : <p className="muted">Only approvers can record a decision.</p>}
    </section>
    <section>
      <h2>Audit history</h2>
      {incident.audit_events.length === 0 ? <p className="muted">No reviewer decision yet.</p> : <ul className="audit">{incident.audit_events.map((item) => <li key={item.id}><div><strong className={`decision ${item.decision}`}>{item.decision}</strong><time>{new Date(item.created_at).toLocaleString()}</time></div><p>{item.note || "No note provided."}</p></li>)}</ul>}
    </section>
    </>}
  </main>;
}
