import { useEffect, useState } from "react";

type Customer = { id: string; name: string; email: string };
type Property = { id: string; customer_id: string; address: string };
type Job = { id: string; number: string; customer_id: string; property_id: string; category: string; scope_summary: string; status: string };
type Line = {
  category: "LABOR" | "MATERIAL" | "EQUIPMENT" | "SUBCONTRACT" | "PERMIT" | "OTHER";
  description: string; quantity: string; unit_cost: string;
  labor_base_rate?: string; labor_burden_amount?: string; source_note?: string;
};
type DraftPolicy = { version: string; method: "MARKUP" | "TARGET_GROSS_MARGIN"; rate: string; contingency_rate: string; overhead_rate: string };
type Revision = { id: string; estimate_id: string; revision_no: number; version: number; state: string; scope: string; lines: Line[]; policy: DraftPolicy | null };
type Estimate = { id: string; number: string; current_revision_id: string };
type EstimateSnapshot = { estimate: Estimate; current_revision: Revision };
type Calculation = {
  direct_precont: string; contingency: string; direct_cost: string;
  direct_display_adjustment: string; overhead_recovery: string;
  priced_cost_base: string; cost_base_display_adjustment: string;
  price_before_tax: string; blockers: string[]; can_submit_or_issue: false;
};

class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method, headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null) as { detail?: unknown } | null;
  if (!response.ok) throw new ApiError(typeof data?.detail === "string" ? data.detail : `Preview API unavailable (HTTP ${response.status})`, response.status);
  if (data === null) throw new Error("Preview API returned an unreadable response");
  return data as T;
}

const displayCategory = (category: string) => category === "BOILER" ? "Sample service" : category.replaceAll("_", " ");

const initialLine: Line = {
  category: "MATERIAL", description: "Synthetic material", quantity: "1.0000", unit_cost: "100.0000"
};

export default function App() {
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [property, setProperty] = useState<Property | null>(null);
  const [properties, setProperties] = useState<Property[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [jobEstimates, setJobEstimates] = useState<Estimate[]>([]);
  const [revision, setRevision] = useState<Revision | null>(null);
  const [calculation, setCalculation] = useState<Calculation | null>(null);
  const [customerName, setCustomerName] = useState("Fictional Client");
  const [customerEmail, setCustomerEmail] = useState("");
  const [nameCandidates, setNameCandidates] = useState<Customer[]>([]);
  const [reviewedName, setReviewedName] = useState(false);
  const [address, setAddress] = useState("10 Fictional Way");
  const [jobScope, setJobScope] = useState("Inspect fictional equipment");
  const [estimateScope, setEstimateScope] = useState("Prepare a fictional equipment service draft");
  const [lines, setLines] = useState<Line[]>([initialLine]);
  const [method, setMethod] = useState<"MARKUP" | "TARGET_GROSS_MARGIN">("TARGET_GROSS_MARGIN");
  const [rate, setRate] = useState("0.250000");
  const [overheadRate, setOverheadRate] = useState("0.100000");
  const [contingencyRate, setContingencyRate] = useState("0.000000");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [savedStatus, setSavedStatus] = useState("");
  const [dirty, setDirty] = useState(false);
  const [stale, setStale] = useState(false);
  const [recentCustomers, setRecentCustomers] = useState<Customer[]>([]);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const emailMatchesCandidate = !!customerEmail.trim() && nameCandidates.some(
    candidate => candidate.email === customerEmail.trim().toLowerCase()
  );

  async function refreshLists() {
    setListLoading(true); setListError("");
    try {
      const [customers, jobs] = await Promise.all([api<Customer[]>("/customers"), api<Job[]>("/jobs")]);
      setRecentCustomers(customers); setRecentJobs(jobs);
    } catch (err) {
      setListError(err instanceof Error ? err.message : "Recent records could not be loaded");
    } finally { setListLoading(false); }
  }

  useEffect(() => { void refreshLists(); }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); } catch (err) { setError(err instanceof Error ? err.message : "Unexpected error"); }
    finally { setBusy(false); }
  }

  function updateLine(index: number, field: keyof Line, value: string) {
    setLines(current => current.map((line, i) => i === index ? { ...line, [field]: value } : line));
    setCalculation(null); setSavedStatus(""); setDirty(true);
  }

  function resetWorksheet() {
    setEstimate(null); setRevision(null); setEstimateScope("Prepare a fictional equipment service draft");
    setLines([{ ...initialLine }]); setMethod("TARGET_GROSS_MARGIN"); setRate("0.250000");
    setOverheadRate("0.100000"); setContingencyRate("0.000000");
    setCalculation(null); setSavedStatus(""); setDirty(false); setStale(false);
  }

  function confirmDiscard(): boolean {
    return !dirty || window.confirm("Discard unsaved worksheet changes and switch records?");
  }

  async function openCustomer(customerId: string) {
    if (!confirmDiscard()) return;
    const [selectedCustomer, customerProperties] = await Promise.all([
      api<Customer>(`/customers/${customerId}`),
      api<Property[]>(`/customers/${customerId}/properties`),
    ]);
    setCustomer(selectedCustomer); setCustomerName(selectedCustomer.name);
    setCustomerEmail(selectedCustomer.email); setProperties(customerProperties);
    setProperty(customerProperties[0] ?? null); setAddress("");
    setJob(null); setJobScope(""); setJobEstimates([]); resetWorksheet();
    setNameCandidates([]); setReviewedName(false);
  }

  function startNewJob() {
    if (!confirmDiscard()) return;
    setJob(null); setJobScope(""); setJobEstimates([]); resetWorksheet();
  }

  async function createEstimate() {
    if (!job || (estimate && !confirmDiscard())) return;
    const created = await api<{estimate: Estimate; revision: Revision}>(`/jobs/${job.id}/estimates`, "POST");
    if (estimate) resetWorksheet();
    setEstimate(created.estimate); setRevision(created.revision);
    setJobEstimates(current => [...current, created.estimate]); setDirty(true);
  }

  function hydrateDraft(item: Estimate, current: Revision, calculation: Calculation | null) {
    setEstimate(item); setRevision(current); setEstimateScope(current.scope);
    setLines(current.lines);
    setMethod(current.policy?.method ?? "TARGET_GROSS_MARGIN");
    setRate(current.policy?.rate ?? "0.250000");
    setContingencyRate(current.policy?.contingency_rate ?? "0.000000");
    setOverheadRate(current.policy?.overhead_rate ?? "0.100000");
    setCalculation(calculation); setSavedStatus(""); setDirty(false); setStale(false);
  }

  async function readEstimate(estimateId: string): Promise<{ snapshot: EstimateSnapshot; calculation: Calculation | null }> {
    const snapshot = await api<EstimateSnapshot>(`/estimates/${estimateId}`);
    const calculation = snapshot.current_revision.policy
      ? await api<Calculation>(`/estimate-revisions/${snapshot.current_revision.id}/calculate?expected_version=${snapshot.current_revision.version}`, "POST") : null;
    return { snapshot, calculation };
  }

  async function openJob(jobId: string) {
    if (!confirmDiscard()) return;
    const selectedJob = await api<Job>(`/jobs/${jobId}`);
    const [selectedCustomer, selectedProperty, allProperties, allEstimates] = await Promise.all([
      api<Customer>(`/customers/${selectedJob.customer_id}`),
      api<Property>(`/properties/${selectedJob.property_id}`),
      api<Property[]>(`/customers/${selectedJob.customer_id}/properties`),
      api<Estimate[]>(`/jobs/${selectedJob.id}/estimates`),
    ]);
    if (selectedProperty.customer_id !== selectedCustomer.id) throw new Error("Saved property owner does not match this job");
    const latest = allEstimates.at(-1);
    const opened = latest ? await readEstimate(latest.id) : null;
    setCustomer(selectedCustomer); setCustomerName(selectedCustomer.name); setCustomerEmail(selectedCustomer.email);
    setProperty(selectedProperty); setProperties(allProperties); setAddress(selectedProperty.address);
    setJob(selectedJob); setJobScope(selectedJob.scope_summary); setJobEstimates(allEstimates);
    setNameCandidates([]); setReviewedName(false);
    if (opened) hydrateDraft(opened.snapshot.estimate, opened.snapshot.current_revision, opened.calculation);
    else resetWorksheet();
  }

  async function openEstimate(estimateId: string, discardConfirmed = false) {
    if (dirty && !discardConfirmed && !confirmDiscard()) return;
    const opened = await readEstimate(estimateId);
    if (!jobEstimates.some(item => item.id === opened.snapshot.estimate.id)) throw new Error("Estimate is not part of the selected job");
    hydrateDraft(opened.snapshot.estimate, opened.snapshot.current_revision, opened.calculation);
  }

  async function saveDraft() {
    if (!revision) return;
    setCalculation(null); setSavedStatus(""); setStale(false);
    let result: Revision;
    try {
      result = await api<Revision>(`/estimate-revisions/${revision.id}`, "PATCH", {
        version: revision.version, scope: estimateScope, lines,
        policy: { version: revision.policy?.version ?? "synthetic-preview-v1", method, rate,
                  contingency_rate: contingencyRate, overhead_rate: overheadRate }
      });
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setStale(true);
        throw new Error("The saved revision changed elsewhere. Your worksheet inputs are still here; reload the saved draft when ready.");
      }
      throw failure;
    }
    setRevision(result); setDirty(false);
    setSavedStatus(`Draft saved as version ${result.version}.`);
    try { setCalculation(await api<Calculation>(`/estimate-revisions/${result.id}/calculate?expected_version=${result.version}`, "POST")); }
    catch (failure) { setError(`Draft saved, but calculation failed: ${failure instanceof Error ? failure.message : "unexpected error"}`); }
  }

  return <div className="app-shell">
    <aside className="sidebar" aria-label="Workspace navigation">
      <div className="brand"><span className="brand-mark" aria-hidden="true">O/</span><span><strong>OUTLANDS</strong><small>BEYOND THE WALL</small></span></div>
      <div className="nav-caption">WORKSPACE</div>
      <nav aria-label="Workflow sections"><a className="nav-item" href="#workflow-context"><span className="nav-icon" aria-hidden="true">01</span>Workflow</a>
        <a className="nav-item" href="#customer-heading"><span className="nav-icon" aria-hidden="true">02</span>Customer</a>
        <a className="nav-item" href="#job-heading"><span className="nav-icon" aria-hidden="true">03</span>Job</a>
        <a className="nav-item active" href="#worksheet-heading"><span className="nav-icon" aria-hidden="true">04</span>Draft worksheet</a></nav>
      <div className="sidebar-bottom"><span className="sidebar-led"/> Learning workspace<br/><small>Fictional data only</small></div>
    </aside>
    <div className="app-content">
      <header className="topbar"><div className="breadcrumbs">OUTLANDS <span>/</span> Workflow Lab <span>/</span> <strong>Draft</strong></div><div className="topbar-right"><span className="environment">SYNTHETIC LAB</span><span className="avatar" aria-label="Demo operator">DO</span></div></header>
      <main className="page">
        <div className="page-heading"><div><div className="eyebrow">LEARN BY FOLLOWING THE RECORD</div><h1>Build a versioned draft</h1><p>Follow a fictional customer, location and job through saving, reopening and safe revision conflicts.</p></div><span className="draft-badge"><span/> DRAFT ONLY</span></div>
        <div className="gate-banner"><span className="gate-symbol" aria-hidden="true">!</span><div><strong>A learning lab with clear limits</strong><span>Use fictional data only. Amounts are examples, not pricing advice. No production login; submission, approval and document issue stay blocked.</span></div></div>
        {busy && <div className="activity" role="status">Working on the synthetic record…</div>}
        {error && <div className="error" role="alert"><strong>Action could not be completed.</strong> {error}{stale && estimate && <button type="button" className="secondary reload-action" disabled={busy} onClick={() => run(() => openEstimate(estimate.id, true))}>Discard local edits and reload saved draft</button>}</div>}
        {savedStatus && !error && <div className="activity" role="status">{savedStatus}</div>}
        <section className="learning-note" aria-label="What this lab teaches"><strong>Try a small experiment</strong><p>Create a record chain, save a draft, then reopen it from Recent jobs. Editing inputs clears the old calculation. A conflict keeps your local inputs until you choose to reload.</p><span>Storage mode depends on the preview entry point. The default memory adapter loses records on restart; use the documented disposable database mode to study persistence.</span></section>
        <div className="progress-strip" aria-label="Estimate preparation progress">
          <div className={customer ? "progress-step complete" : "progress-step current"}><b>01</b><span>Customer</span><small>{customer ? "Selected" : "Start here"}</small></div>
          <div className={property ? "progress-step complete" : customer ? "progress-step current" : "progress-step"}><b>02</b><span>Property</span><small>{property ? "Linked" : "Needed"}</small></div>
          <div className={job ? "progress-step complete" : property ? "progress-step current" : "progress-step"}><b>03</b><span>Job</span><small>{job ? "Opened" : "Needed"}</small></div>
          <div className={revision ? "progress-step complete" : job ? "progress-step current" : "progress-step"}><b>04</b><span>Estimate</span><small>{revision ? "Draft open" : "Needed"}</small></div>
        </div>
        <div className={revision ? "workspace-grid estimate-active" : "workspace-grid"}>
          <div className="context-column">
            <section className="panel record-panel" id="workflow-context" aria-labelledby="record-heading"><div className="panel-heading"><div><span className="section-kicker">CURRENT RECORD</span><h2 id="record-heading">Job context</h2></div><span className="subtle-badge">SAMPLE SERVICE</span></div>
              <div className="record-table" role="table" aria-label="Active record chain">
                <div role="row"><span role="cell">Customer</span><strong role="cell">{customer?.name ?? "Not selected"}</strong></div>
                <div role="row"><span role="cell">Property</span><strong role="cell">{property?.address ?? "Not linked"}</strong></div>
                <div role="row"><span role="cell">Job</span><strong role="cell">{job?.scope_summary ?? "Not opened"}</strong></div>
                <div role="row"><span role="cell">Estimate</span><strong role="cell">{estimate?.number ?? "Not created"}</strong></div>
              </div>
            </section>
            <section className="panel context-panel" aria-labelledby="customer-heading"><div className="panel-heading"><div><span className="section-kicker">01 / CUSTOMER</span><h2 id="customer-heading">Customer</h2></div><div className="panel-heading-actions"><span className={customer ? "status-dot done" : "status-dot"}>{customer ? "Ready" : "Pending"}</span></div></div>
              {customer && <p className="compact-summary">{customer.name}</p>}<div className="panel-body" id="customer-panel-body">
              <label>Name<input value={customerName} onChange={e => { setCustomerName(e.target.value); setReviewedName(false); setNameCandidates([]); }} disabled={!!customer}/></label>
              <label>Synthetic email (optional)<input type="email" value={customerEmail} placeholder="client@example.invalid" onChange={e => { setCustomerEmail(e.target.value); setReviewedName(false); setNameCandidates([]); }} disabled={!!customer}/></label>
              <button disabled={busy || !!customer || emailMatchesCandidate} onClick={() => run(async () => {
                if (!reviewedName) {
                  const query = new URLSearchParams({ name: customerName, email: customerEmail });
                  const candidates = await api<Customer[]>(`/customers/duplicate-candidates?${query}`);
                  if (candidates.length) { setNameCandidates(candidates); setReviewedName(true); return; }
                }
                setCustomer(await api<Customer>("/customers", "POST", { name: customerName, email: customerEmail }));
                await refreshLists();
              })}>{customer ? "Customer selected" : emailMatchesCandidate ? "Use the existing email record" : reviewedName ? "Create a distinct customer" : "Check and create customer"}</button>
              {!!nameCandidates.length && !customer && <div className="candidate-box"><strong>{nameCandidates.length} possible matching customer(s)</strong><p>Review these synthetic records before adding another customer. Matching email records must be reused.</p>
                <ul className="candidate-list">{nameCandidates.map(candidate => <li key={candidate.id}><span><strong>{candidate.name}</strong><small>{candidate.email || "No email recorded"} · ID {candidate.id}</small></span>
                  <button className="secondary" disabled={busy} onClick={() => run(async () => {
                    const existingProperties = await api<Property[]>(`/customers/${candidate.id}/properties`);
                    setCustomer(candidate); setProperties(existingProperties); setProperty(existingProperties[0] ?? null);
                    setCustomerName(candidate.name); setCustomerEmail(candidate.email); setAddress("");
                  })}>Use this customer</button></li>)}</ul></div>}
              {customer && <div className="record"><strong>{customer.name}</strong><small>ID {customer.id}</small></div>}
              </div></section>
            <section className="panel context-panel" aria-labelledby="property-heading"><div className="panel-heading"><div><span className="section-kicker">02 / PROPERTY</span><h2 id="property-heading">Service location</h2></div><div className="panel-heading-actions"><span className={property ? "status-dot done" : "status-dot"}>{property ? "Linked" : "Pending"}</span></div></div>
              {property && <p className="compact-summary">{property.address}</p>}<div className="panel-body" id="property-panel-body">
              <label>Service address<input value={address} onChange={e => setAddress(e.target.value)} disabled={busy || !!job}/></label>
              <button disabled={busy || !customer || !!job} onClick={() => run(async () => {
                const added = await api<Property>(`/customers/${customer!.id}/properties`, "POST", { address });
                setProperties(await api<Property[]>(`/customers/${customer!.id}/properties`)); setProperty(added); setAddress("");
              })}>{property ? "Add another property" : "Add property"}</button>
              {!!properties.length && <div className="record-choices" role="group" aria-label="Selected service property"><span className="choice-label">Selected service property</span>{properties.map(item => <button type="button" className="choice-button" key={item.id} aria-label={`Use service property ${item.address}`} aria-pressed={property?.id === item.id} disabled={busy || !!job} onClick={() => setProperty(item)}>{item.address}</button>)}</div>}
              {property && <div className="record"><strong>{property.address}</strong><small>Linked to customer</small></div>}
              </div></section>
            <section className="panel context-panel" aria-labelledby="job-heading"><div className="panel-heading"><div><span className="section-kicker">03 / JOB</span><h2 id="job-heading">Service request</h2></div><div className="panel-heading-actions"><span className={job ? "status-dot done" : "status-dot"}>{job ? "Opened" : "Pending"}</span></div></div>
              {job && <p className="compact-summary">{job.scope_summary}</p>}<div className="panel-body" id="job-panel-body">
              <label>Scope summary<input value={jobScope} onChange={e => setJobScope(e.target.value)} disabled={!!job}/></label>
              <button disabled={busy || !property || !!job} onClick={() => run(async () => { setJob(await api<Job>("/jobs", "POST", { customer_id: customer!.id, property_id: property!.id, category: "BOILER", scope_summary: jobScope })); await refreshLists(); })}>{job ? "Job opened" : "Open sample job"}</button>
              {job && <div className="record"><strong>{displayCategory(job.category)} · {job.status}</strong><small>{job.scope_summary}</small></div>}
              {job && <button type="button" className="secondary" disabled={busy} onClick={startNewJob}>Start another job for this customer</button>}
              </div></section>
            <section className="panel context-panel" aria-labelledby="estimate-heading"><div className="panel-heading"><div><span className="section-kicker">04 / ESTIMATE</span><h2 id="estimate-heading">Revision control</h2></div><div className="panel-heading-actions"><span className={revision ? "status-dot done" : "status-dot"}>{revision ? "Draft" : "Pending"}</span></div></div>
              {revision && <p className="compact-summary">{estimate?.number} · Revision {revision.revision_no} · Version {revision.version}</p>}<div className="panel-body" id="estimate-panel-body">
              {jobEstimates.length > 1 && <div className="record-choices" role="group" aria-label="Saved estimates for job"><span className="choice-label">Saved estimates for job</span>{jobEstimates.map(item => <button type="button" className="choice-button" key={item.id} aria-label={`Open estimate ${item.number}`} aria-pressed={estimate?.id === item.id} disabled={busy} onClick={() => run(() => openEstimate(item.id))}>{item.number}</button>)}</div>}
              <button disabled={busy || !job} onClick={() => run(createEstimate)}>{estimate ? "Create another draft estimate" : "Create draft estimate"}</button>
              {revision && <div className="record"><strong>Revision {revision.revision_no} · {revision.state}</strong><small>Version {revision.version}</small></div>}
              <button className="secondary" disabled={busy || dirty || !estimate || !revision} onClick={() => run(async () => { const next = await api<Revision>(`/estimates/${estimate!.id}/revisions`, "POST", { expected_revision_id: revision!.id, expected_version: revision!.version }); const updatedEstimate = { ...estimate!, current_revision_id: next.id }; setJobEstimates(current => current.map(item => item.id === updatedEstimate.id ? updatedEstimate : item)); hydrateDraft(updatedEstimate, next, null); })}>{dirty ? "Save changes before copying" : "Copy last saved draft to a new revision"}</button>
              </div></section>
          </div>
          <section className="panel estimate-panel" aria-labelledby="worksheet-heading">
            <div className="estimate-heading"><div><span className="section-kicker">05 / ESTIMATE BUILDER</span><h2 id="worksheet-heading">Draft worksheet</h2><p>Cost inputs and pricing assumptions for the active revision.</p></div><span className="unconfirmed-badge">UNCONFIRMED POLICY</span></div>
            <fieldset className="worksheet" disabled={busy}>
              <div className="scope-block"><label>Estimate scope<input value={estimateScope} onChange={e => { setEstimateScope(e.target.value); setCalculation(null); setSavedStatus(""); setDirty(true); }}/></label></div>
              <div className="subsection-heading"><div><strong>Cost lines</strong><small>Use synthetic amounts only</small></div><button className="secondary" onClick={() => { setLines(current => [...current, { ...initialLine, description: "" }]); setCalculation(null); setSavedStatus(""); setDirty(true); }}>+ Add line</button></div>
              <div className="line-grid-heading" aria-hidden="true"><span>Category</span><span>Description</span><span>Qty</span><span>Unit cost</span></div>
              {!lines.length && <p className="empty-lines">No saved cost lines. Add a line to begin this draft.</p>}
              <div className="lines">{lines.map((line, index) => <div className="line" key={index}>
                <div className="category-choices" role="group" aria-label={`Category for line ${index + 1}`}><span className="choice-label">Category</span>{["LABOR","MATERIAL","EQUIPMENT","SUBCONTRACT","PERMIT","OTHER"].map(category => <button type="button" className="choice-button" key={category} aria-pressed={line.category === category} onClick={() => updateLine(index, "category", category)}>{category.charAt(0) + category.slice(1).toLowerCase()}</button>)}</div>
                <label>Description<input value={line.description} onChange={e => updateLine(index, "description", e.target.value)}/></label>
                <label>Quantity<input inputMode="decimal" value={line.quantity} onChange={e => updateLine(index, "quantity", e.target.value)}/></label>
                <label>Unit cost<input inputMode="decimal" value={line.unit_cost} onChange={e => updateLine(index, "unit_cost", e.target.value)}/></label>
                {line.category === "LABOR" && <div className="labor-fields"><label>Base rate<input inputMode="decimal" value={line.labor_base_rate ?? ""} onChange={e => updateLine(index, "labor_base_rate", e.target.value)}/></label><label>Burden amount<input inputMode="decimal" value={line.labor_burden_amount ?? ""} onChange={e => updateLine(index, "labor_burden_amount", e.target.value)}/></label></div>}
              </div>)}</div>
              <div className="subsection-heading assumptions-heading"><div><strong>Pricing assumptions</strong><small>Draft inputs · decimal rates</small></div></div>
              <div className="fields"><div className="method-choices" role="group" aria-label="Method"><span className="choice-label">Method</span>{([ ["TARGET_GROSS_MARGIN", "Target margin"], ["MARKUP", "Markup"] ] as const).map(([value, label]) => <button type="button" className="choice-button" key={value} aria-pressed={method === value} onClick={() => { setMethod(value); setCalculation(null); setSavedStatus(""); setDirty(true); }}>{label}</button>)}</div>
                <label>Rate (decimal)<input inputMode="decimal" value={rate} onChange={e => { setRate(e.target.value); setCalculation(null); setSavedStatus(""); setDirty(true); }}/></label>
                <label>Contingency rate<input inputMode="decimal" value={contingencyRate} onChange={e => { setContingencyRate(e.target.value); setCalculation(null); setSavedStatus(""); setDirty(true); }}/></label>
                <label>Overhead rate<input inputMode="decimal" value={overheadRate} onChange={e => { setOverheadRate(e.target.value); setCalculation(null); setSavedStatus(""); setDirty(true); }}/></label></div>
              <div className="worksheet-actions"><span>{!revision ? "Create a draft estimate to save" : dirty ? "Unsaved worksheet changes" : "Saved draft inputs · no customer release"}</span><button disabled={busy || !revision} onClick={() => run(saveDraft)}>Save draft and calculate</button></div>
            </fieldset>
            {calculation ? <div className="summary" aria-label="Draft calculation"><div className="summary-heading"><strong>Estimate summary</strong><span>PRE-TAX EXAMPLE</span></div>
              <div><span>Direct cost before contingency</span><strong>${calculation.direct_precont}</strong></div><div><span>Contingency</span><strong>${calculation.contingency}</strong></div><div><span>Direct display adjustment</span><strong>${calculation.direct_display_adjustment}</strong></div><div><span>Direct estimate cost</span><strong>${calculation.direct_cost}</strong></div><div><span>Overhead recovery</span><strong>${calculation.overhead_recovery}</strong></div><div><span>Display rounding adjustment</span><strong>${calculation.cost_base_display_adjustment}</strong></div><div><span>Priced cost base</span><strong>${calculation.priced_cost_base}</strong></div>
              <div className="total"><span>Example price before tax</span><strong>${calculation.price_before_tax}</strong></div><p>High-precision calculation with rounded display reconciliation. Blocked: {calculation.blockers.join(", ").replaceAll("_", " ")}</p></div>
              : <div className="empty-summary"><span className="empty-icon" aria-hidden="true">∑</span><strong>No calculation yet</strong><p>Create a draft estimate, then save the worksheet to see a synthetic pre-tax example. Editing inputs clears an older result.</p></div>}
          </section>
        </div>
        <div className="recent-grid" aria-label="Recent synthetic records">
          <section className="panel recent-panel" aria-labelledby="recent-customers-heading"><div className="recent-heading"><div><span className="section-kicker">CUSTOMER REGISTER</span><h2 id="recent-customers-heading">Recent customers</h2></div><span>{listLoading ? "Loading…" : listError ? "Count unavailable" : `${Math.min(recentCustomers.length, 5)} shown`}</span></div>
            {listLoading ? <p className="list-state" role="status">Loading customers…</p> : listError ? <p className="list-state list-failure">Could not load customers: {listError}</p> : recentCustomers.length ? <><div className="table-scroll" tabIndex={0} role="region" aria-label="Recent customers, scroll horizontally for more columns"><table aria-label="Recent customers"><thead><tr><th>Name</th><th>Email</th><th>Action</th></tr></thead><tbody>{recentCustomers.slice(-5).reverse().map(item => <tr key={item.id}><td>{item.name}</td><td>{item.email || "—"}</td><td><button type="button" className="secondary table-action" disabled={busy} aria-label={`Open customer ${item.name}`} onClick={() => run(() => openCustomer(item.id))}>Open customer</button></td></tr>)}</tbody></table></div><p className="table-hint">Swipe or scroll sideways to see every column.</p></> : <p className="list-state">No customers yet. Start with the customer panel above.</p>}
          </section>
          <section className="panel recent-panel" aria-labelledby="recent-jobs-heading"><div className="recent-heading"><div><span className="section-kicker">JOB REGISTER</span><h2 id="recent-jobs-heading">Recent jobs</h2></div><button className="secondary" disabled={listLoading} onClick={() => void refreshLists()}>Refresh lists</button></div>
            {listLoading ? <p className="list-state" role="status">Loading jobs…</p> : listError ? <p className="list-state list-failure">Could not load jobs: {listError}</p> : recentJobs.length ? <><div className="table-scroll" tabIndex={0} role="region" aria-label="Recent jobs, scroll horizontally for more columns"><table aria-label="Recent jobs"><thead><tr><th>Scope</th><th>Sample category</th><th>Status</th><th>Action</th></tr></thead><tbody>{recentJobs.slice(-5).reverse().map(item => <tr key={item.id}><td>{item.scope_summary}</td><td>{displayCategory(item.category)}</td><td><span className="table-status">{item.status.replaceAll("_", " ")}</span></td><td><button type="button" className="secondary table-action" disabled={busy} aria-label={`Open job ${item.scope_summary}`} onClick={() => run(() => openJob(item.id))}>Open job</button></td></tr>)}</tbody></table></div><p className="table-hint">Swipe or scroll sideways to see every column.</p></> : <p className="list-state">No jobs yet. Link a property to open a job.</p>}
          </section>
        </div>
        <footer className="page-footer">OUTLANDS // BEYOND THE WALL · Synthetic learning preview. Pricing, tax, authentication and document release are not accepted production features.</footer>
      </main>
    </div>
  </div>;
}
