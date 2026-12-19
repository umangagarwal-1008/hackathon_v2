/* React (UMD, vendored) + htm. No build step. */
const { useState, useEffect, useRef, useCallback } = React;
const html = htm.bind(React.createElement);

const api = async (path, opts) => {
  const r = await fetch("/api" + path, opts);
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch (e) {}
    throw new Error(m);
  }
  return r.json();
};
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

const LABEL = { not_started: "Not started", running: "Running", waiting: "Needs your approval", done: "Done", failed: "Failed", skipped: "Skipped" };
const RUN_LABEL = { RUNNING: "Running", WAITING_APPROVAL: "Needs your approval", COMPLETED: "Completed", FAILED: "Failed", INTERRUPTED: "Interrupted" };
const GROUPS = [
  ["Understand and plan", ["ingest", "analyze", "plan", "validate_plan", "approval"]],
  ["Generate artifacts", ["gen_notebook", "gen_repo", "gen_deployment", "gen_n8n", "gen_mentor"]],
  ["Execute, validate, deliver", ["execute_debug", "observations", "checklist", "package"]],
];

const dur = (a, b) => {
  if (!a) return "";
  const s = Math.max(0, Math.round(((b ? new Date(b) : new Date()) - new Date(a)) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
};
const J = (x) => (x === undefined || x === null ? "" : JSON.stringify(x, null, 2));

function Badge({ s, run }) {
  return html`<span class=${"badge " + s}>${(run ? RUN_LABEL : LABEL)[s] || s}</span>`;
}

/* ---------------------------------------------------------------- sidebar */
function Sidebar({ runs, sel, onSel, onNew }) {
  return html`<aside class="sidebar">
    <header class="row" style=${{ justifyContent: "space-between" }}>
      <span>Pipeline runs</span><button class="primary" onClick=${onNew}>+ New run</button>
    </header>
    <div class="runs">
      ${runs.length === 0 && html`<div class="muted" style=${{ padding: 14 }}>No runs yet.</div>`}
      ${runs.map((r) => html`<div key=${r.run_id} class=${"run-item " + (sel === r.run_id ? "sel" : "")} onClick=${() => onSel(r.run_id)}>
        <div class="t">${r.title || r.run_id}</div>
        <div class="s"><${Badge} s=${r.status} run=${true} />
          <span class="muted">${r.current_phase ? r.current_phase.replace("_", " ") : ""}</span></div>
        <div class="muted" style=${{ fontSize: 11, marginTop: 2 }}>${r.run_id}</div>
      </div>`)}
    </div>
  </aside>`;
}

/* ---------------------------------------------------------------- new run */
function NewRun({ config, onCreated }) {
  const [md, setMd] = useState(null), [zp, setZp] = useState(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const go = async () => {
    setBusy(true); setErr("");
    try {
      const fd = new FormData(); fd.append("problem", md); fd.append("dataset", zp);
      const r = await api("/runs", { method: "POST", body: fd });
      onCreated(r.run_id);
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  return html`<div class="upload card">
    <h2>Start a new run</h2>
    <p class="muted">Upload the business problem and its dataset. They are hashed, locked read-only and used as the source of truth.</p>
    <label>Business problem (.md)</label><input type="file" accept=".md" onChange=${(e) => setMd(e.target.files[0])} />
    <label>Dataset (.zip)</label><input type="file" accept=".zip" onChange=${(e) => setZp(e.target.files[0])} />
    <div style=${{ marginTop: 16 }} class="row">
      <button class="primary" disabled=${!md || !zp || busy} onClick=${go}>${busy ? "Starting..." : "Analyse and draft plan"}</button>
      ${config && !config.api_key_set && config.cassette_mode !== "replay" && html`<span class="err">OPENAI_API_KEY is not set in .env</span>`}
      ${err && html`<span class="err">${err}</span>`}
    </div>
    ${config && html`<details style=${{ marginTop: 18 }}><summary class="muted">Models per agent (.env)</summary>
      <table style=${{ marginTop: 8, fontSize: 12 }}>${Object.entries(config.agents).map(([n, c]) =>
        html`<tr key=${n}><td style=${{ paddingRight: 16 }}>${n}</td><td>${c.model}</td><td class="muted" style=${{ paddingLeft: 12 }}>${c.reasoning_effort || "-"}</td></tr>`)}</table></details>`}
  </div>`;
}

/* --------------------------------------------------------------- timeline */
function Timeline({ phases, sel, onSel }) {
  return html`<div class="timeline">${GROUPS.map(([g, ids]) => html`<div key=${g}>
    <div class="group-label">${g}</div>
    ${ids.map((id) => {
      const p = phases[id] || { status: "not_started", label: id };
      return html`<div key=${id} class=${"phase " + (sel === id ? "sel" : "")} onClick=${() => onSel(id)}>
        <span class=${"dot " + p.status}></span>
        <div><div class="name">${p.label}</div>
          <div class="sub">${LABEL[p.status]}${p.attempts ? ` - ${p.attempts} attempt(s)` : ""}${p.note ? ` - ${p.note}` : ""}</div></div>
        <span class="muted" style=${{ fontSize: 12 }}>${p.started ? dur(p.started, p.status === "running" || p.status === "waiting" ? null : p.ended) : ""}</span>
      </div>`;
    })}</div>`)}</div>`;
}

/* ------------------------------------------------------------ plan + approval */
function PlanView({ id, tick }) {
  const [d, setD] = useState(null);
  useEffect(() => { api(`/runs/${id}/plan`).then(setD).catch(() => {}); }, [id, tick]);
  if (!d || !d.plan) return html`<div class="muted">No plan yet.</div>`;
  const p = d.plan;
  return html`<div>
    <h3>${p.title} <span class="muted">v${d.version}</span></h3><p>${p.summary}</p>
    ${d.validation && html`<div class="card"><b>Plan validation:</b> <${Badge} s=${d.validation.passed ? "done" : "waiting"} />
      ${d.validation.structural && html`<span class="muted"> structure check failed</span>`}
      ${Object.entries(d.validation.rubric || {}).map(([k, r]) => html`<div key=${k}><span class="chip">${r.verdict === "pass" ? "PASS" : "FAIL"}</span> ${k.replace(/_/g, " ")}<span class="muted"> - ${r.evidence}</span></div>`)}
      ${(d.validation.issues || []).map((i, k) => html`<div class="issue" key=${k}>- ${i}</div>`)}
      ${(d.validation.minor || []).length > 0 && html`<div style=${{ marginTop: 6 }}><b>Minor notes for you to decide</b>${d.validation.minor.map((i, k) => html`<div class="muted" key=${k}>- ${i}</div>`)}</div>`}
      ${d.validation.reviewer_summary && html`<div class="muted">${d.validation.reviewer_summary}</div>`}</div>`}
    ${(p.sections || []).map((s) => html`<div class="section-card" key=${s.id}>
      <b>${s.id}</b> - ${s.title} ${s.stage && html`<span class="chip">${s.stage}</span>`}<div class="muted">${s.objective}</div>
      <div>${(s.los || []).map((l) => html`<span class="chip" key=${l}>${l}</span>`)}${(s.topics || []).map((t) => html`<span class="chip" key=${t}>${t}</span>`)}</div>
      <div style=${{ marginTop: 4 }}>${(s.steps || []).map((x, k) => html`<div key=${k}>${k + 1}. ${x}</div>`)}</div>
      <div class="muted" style=${{ marginTop: 4 }}>Outputs: ${(s.expected_outputs || []).join("; ")}</div></div>`)}
    ${[["Tech stack", p.tech_stack], ["Data access", p.data_access], ["Agents", p.agentic ? p.agents : null], ["Tools", p.agentic ? p.tools : null],
       ["Evaluation", p.evaluation], ["Method justification", p.method_justification]].filter(([, v]) => v && (!Array.isArray(v) || v.length))
      .map(([k, v]) => html`<details key=${k}><summary>${k}</summary><pre>${J(v)}</pre></details>`)}
    ${p.artifact_notes && html`<details><summary>Artifact notes, assumptions, risks</summary><pre>${J({ artifact_notes: p.artifact_notes, assumptions: p.assumptions, risks: p.risks })}</pre></details>`}
  </div>`;
}

function ApprovalPanel({ id, config, onDone }) {
  const [picked, setPicked] = useState({ mentor: true, notebook: true, repo: true, deployment: true, n8n: true });
  const [note, setNote] = useState(""), [fb, setFb] = useState(""), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const run = async (fn) => { setBusy(true); setErr(""); try { await fn(); onDone(); setFb(""); } catch (e) { setErr(e.message); } setBusy(false); };
  const chosen = Object.keys(picked).filter((k) => picked[k]);
  return html`<div class="card" style=${{ borderColor: "var(--amber)" }}>
    <h3>Your decision</h3>
    <div class="grid2">
      <div><b>Request changes</b>
        <textarea rows="4" placeholder="Feedback / modifications to the plan" value=${fb} onInput=${(e) => setFb(e.target.value)}></textarea>
        <div style=${{ marginTop: 8 }}><button disabled=${busy || !fb.trim()} onClick=${() => run(() => post(`/runs/${id}/revise`, { feedback: fb }))}>Revise plan</button></div></div>
      <div><b>Approve and choose artifacts</b>
        ${(config?.artifacts || []).map((a) => html`<label key=${a.key} style=${{ display: "flex", gap: 8, margin: "4px 0", fontWeight: 400 }}>
          <input type="checkbox" style=${{ width: "auto" }} checked=${!!picked[a.key]} onChange=${(e) => setPicked({ ...picked, [a.key]: e.target.checked })} />${a.label}</label>`)}
        <input placeholder="Approval note (optional)" value=${note} onInput=${(e) => setNote(e.target.value)} style=${{ marginTop: 6 }} />
        <div style=${{ marginTop: 8 }}><button class="primary" disabled=${busy || chosen.length === 0}
          onClick=${() => run(() => post(`/runs/${id}/approve`, { selected: chosen, note }))}>Approve plan and generate</button></div></div>
    </div>${err && html`<div class="err" style=${{ marginTop: 8 }}>${err}</div>`}</div>`;
}

/* ----------------------------------------------------------- phase detail */
function LlmCall({ id, phase, c }) {
  const [rec, setRec] = useState(null);
  const open = async () => setRec(rec ? null : await api(`/runs/${id}/llm/${phase}/${c.file}`));
  return html`<div class="card"><div class="row" style=${{ cursor: "pointer" }} onClick=${open}>
      <b>${c.agent}</b><span class="chip">${c.model}</span><span class="chip">effort: ${c.reasoning_effort || "-"}</span>
      <span class="muted">${c.latency_s}s</span>${c.usage && c.usage.prompt != null && html`<span class="muted">${c.usage.prompt}+${c.usage.completion} tokens</span>`}
      ${c.cassette && html`<span class="chip">${c.cassette}</span>`}<span class="muted">${rec ? "hide" : "show prompt and response"}</span></div>
    ${rec && html`<div style=${{ marginTop: 8 }}>
      <b>System</b><div class="codebox"><pre>${rec.system}</pre></div>
      <b>User</b><div class="codebox"><pre>${rec.user}</pre></div>
      <b>Response</b><div class="codebox"><pre>${rec.response}</pre></div></div>`}</div>`;
}

function PhaseDetail({ id, phase, run, config, tick, refresh }) {
  const [d, setD] = useState(null), [tab, setTab] = useState(null);
  useEffect(() => { setTab(null); setD(null); }, [id, phase]);
  useEffect(() => { api(`/runs/${id}/phases/${phase}`).then(setD).catch(() => {}); }, [id, phase, tick]);
  const hasPlan = ["plan", "validate_plan", "approval"].includes(phase);
  const t = tab || (hasPlan ? "plan" : "logs");
  const p = (d && d.phase) || {};
  const waiting = phase === "approval" && run.status === "WAITING_APPROVAL";
  return html`<div>
    <div class="row" style=${{ marginBottom: 10 }}><h2 style=${{ margin: 0 }}>${p.label || phase}</h2><${Badge} s=${p.status || "not_started"} />
      <span class="muted">${p.started ? dur(p.started, p.ended && p.status !== "running" ? p.ended : null) : ""}</span></div>
    ${p.error && html`<div class="card err"><pre>${p.error}</pre></div>`}
    ${waiting && html`<${ApprovalPanel} id=${id} config=${config} onDone=${refresh} />`}
    <div class="subtabs">${[...(hasPlan ? [["plan", "Plan"]] : []), ["logs", "Live logs"], ["inputs", "Inputs"], ["outputs", "Outputs"], ["llm", `LLM calls (${d ? d.llm_calls.length : 0})`]]
      .map(([k, l]) => html`<button key=${k} class=${t === k ? "on" : ""} onClick=${() => setTab(k)}>${l}</button>`)}</div>
    ${t === "plan" && html`<${PlanView} id=${id} tick=${tick} />`}
    ${t === "logs" && html`<div class="codebox">${d && d.logs.length ? d.logs.map((e) => html`<div key=${e.seq} class=${"logline t-" + e.type}><span class="ts">${e.ts.slice(11, 19)}</span> ${e.message}</div>`) : html`<span class="muted">No log lines yet.</span>`}</div>`}
    ${t === "inputs" && html`<div class="codebox"><pre>${d && d.inputs ? J(d.inputs) : "No inputs recorded yet."}</pre></div>`}
    ${t === "outputs" && html`<div class="codebox"><pre>${d && d.outputs ? J(d.outputs) : "No outputs recorded yet."}</pre></div>`}
    ${t === "llm" && html`<div>${d && d.llm_calls.length ? d.llm_calls.map((c) => html`<${LlmCall} key=${c.file} id=${id} phase=${phase} c=${c} />`) : html`<span class="muted">No LLM calls in this phase.</span>`}</div>`}
  </div>`;
}

/* ------------------------------------------------------------------ files */
function Files({ id, tick }) {
  const [list, setList] = useState([]), [sel, setSel] = useState(null), [content, setContent] = useState("");
  useEffect(() => { api(`/runs/${id}/tree`).then(setList).catch(() => {}); }, [id, tick]);
  const open = async (p) => { setSel(p); const r = await api(`/runs/${id}/file?path=${encodeURIComponent(p)}`); setContent(r.content); };
  return html`<div class="tree" style=${{ padding: 16, height: "100%" }}>
    <div class="list">${list.map((f) => html`<div key=${f.path} class=${"f " + (sel === f.path ? "sel" : "")} onClick=${() => open(f.path)}>
      <span>${f.path}</span><span class="muted">${f.size > 1024 ? Math.round(f.size / 1024) + " KB" : f.size + " B"}</span></div>`)}</div>
    <div style=${{ minWidth: 0 }}>${sel ? html`<div class="row" style=${{ marginBottom: 8 }}><b>${sel}</b>
      <a href=${`/api/runs/${id}/file?path=${encodeURIComponent(sel)}&download=true`}>download</a></div>
      <div class="codebox" style=${{ maxHeight: "75vh" }}><pre>${content}</pre></div>` : html`<span class="muted">Select a file. Every version of every artifact is kept.</span>`}</div></div>`;
}

/* -------------------------------------------------------------- run view */
function RunView({ id, config }) {
  const [run, setRun] = useState(null), [phase, setPhase] = useState(null), [view, setView] = useState("pipeline");
  const [events, setEvents] = useState([]), [tick, setTick] = useState(0);
  const manual = useRef(false), timer = useRef(null);

  const refresh = useCallback(() => {
    api(`/runs/${id}`).then(setRun).catch(() => {});
    setTick((t) => t + 1);
  }, [id]);

  useEffect(() => {
    setRun(null); setPhase(null); setEvents([]); manual.current = false; refresh();
    const es = new EventSource(`/api/runs/${id}/events?since=0`);
    es.addEventListener("trace", (m) => {
      const e = JSON.parse(m.data);
      setEvents((prev) => [...prev.slice(-1500), e]);
      if (e.type === "phase" || e.type === "run") { clearTimeout(timer.current); timer.current = setTimeout(refresh, 250); }
    });
    const poll = setInterval(refresh, 5000);
    return () => { es.close(); clearInterval(poll); };
  }, [id]);

  useEffect(() => {  // follow the active phase until the user picks one
    if (!run || manual.current) return;
    const ph = run.phases || {};
    const active = Object.keys(ph).find((k) => ["running", "waiting"].includes(ph[k].status));
    if (active) setPhase(active);
    else if (!phase) setPhase(Object.keys(ph).filter((k) => ph[k].status !== "not_started").pop() || "ingest");
  }, [run]);

  if (!run) return html`<div class="detail muted">Loading...</div>`;
  const models = run.models || {};
  return html`<div class="main">
    <div class="topbar"><h2>${run.title || run.run_id}</h2><${Badge} s=${run.status} run=${true} />
      <span class="muted">${run.run_id}</span>
      ${run.failure_reason && html`<span class="err">${run.failure_reason}</span>`}
      ${run.status === "INTERRUPTED" && html`<button class="primary" onClick=${() => post(`/runs/${id}/resume`).then(refresh)}>Resume from checkpoint</button>`}
      <span class="muted" style=${{ marginLeft: "auto" }}>${Object.keys(models).length} agent(s) used</span></div>
    <div class="tabs">${[["pipeline", "Pipeline"], ["files", "Run folder"]].map(([k, l]) =>
      html`<div key=${k} class=${"tab " + (view === k ? "on" : "")} onClick=${() => setView(k)}>${l}</div>`)}</div>
    ${view === "pipeline" ? html`<div class="body">
        <${Timeline} phases=${run.phases} sel=${phase} onSel=${(p) => { manual.current = true; setPhase(p); }} />
        <div class="detail">${phase && html`<${PhaseDetail} id=${id} phase=${phase} run=${run} config=${config} tick=${tick} refresh=${refresh} />`}</div></div>
      <div class="livelog"><${LiveLog} events=${events} /></div>`
      : html`<div style=${{ flex: 1, minHeight: 0 }}><${Files} id=${id} tick=${tick} /></div>`}
  </div>`;
}

function LiveLog({ events }) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [events.length]);
  return html`<div ref=${ref} style=${{ height: "100%", overflow: "auto" }}>
    ${events.filter((e) => e.type !== "phase").map((e) => html`<div key=${e.seq} class=${"logline t-" + e.type}>
      <span class="ts">${e.ts.slice(11, 19)}</span> <span class="ph">[${e.phase}]</span> ${e.message}</div>`)}
    ${events.length === 0 && html`<span class="muted">Waiting for events...</span>`}</div>`;
}

/* -------------------------------------------------------------------- app */
function App() {
  const [runs, setRuns] = useState([]), [config, setConfig] = useState(null);
  const [sel, setSelRaw] = useState((location.hash.match(/run=([\w-]+)/) || [])[1] || null);
  const setSel = (id) => { location.hash = id ? "run=" + id : ""; setSelRaw(id); };
  const load = () => api("/runs").then(setRuns).catch(() => {});
  useEffect(() => { load(); api("/config").then(setConfig); const t = setInterval(load, 3000); return () => clearInterval(t); }, []);
  return html`<div class="app">
    <${Sidebar} runs=${runs} sel=${sel} onSel=${setSel} onNew=${() => setSel(null)} />
    ${sel ? html`<${RunView} key=${sel} id=${sel} config=${config} />`
          : html`<div class="main" style=${{ overflow: "auto" }}><${NewRun} config=${config} onCreated=${(id) => { setSel(id); load(); }} /></div>`}
  </div>`;
}

ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
