const $ = (s) => document.querySelector(s);
let JOB = null;
let RESULT = null;
let MANUAL_ROWS = [];
let HISTORY = [];

// ---- optional access token (APP_ACCESS_TOKEN). Sent as a header, never in URLs. ----
let ACCESS_TOKEN = sessionStorage.getItem("edxso_token") || "";
const _fetch = window.fetch.bind(window);
window.fetch = async (url, opts = {}) => {
  opts.headers = { ...(opts.headers || {}), ...(ACCESS_TOKEN ? { "X-Access-Token": ACCESS_TOKEN } : {}) };
  const res = await _fetch(url, opts);
  if (res.status === 401) {
    const t = prompt("This deployment is protected. Enter access token:");
    if (t) {
      ACCESS_TOKEN = t.trim();
      sessionStorage.setItem("edxso_token", ACCESS_TOKEN);
      return window.fetch(url, opts);
    }
  }
  return res;
};
// downloads go through fetch so the token stays in a header
document.addEventListener("click", async (e) => {
  const a = e.target.closest("a[href^='/api/']");
  if (!a || !ACCESS_TOKEN) return;
  e.preventDefault();
  const res = await window.fetch(a.getAttribute("href"));
  if (!res.ok) return alert("Download failed");
  const cd = res.headers.get("content-disposition") || "";
  const name = (cd.match(/filename="?([^";]+)"?/) || [])[1] || "download";
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await res.blob());
  link.download = name;
  link.click();
});

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const SIGNAL_STAGES = [
  { key: "Phrase Input", num: "01", label: "PHRASE" },
  { key: "Post Discovery", num: "02", label: "POSTS" },
  { key: "Commenter Extraction", num: "03", label: "COMMENTERS" },
  { key: "AI Analysis", num: "04", label: "AI GUARDRAILS" },
  { key: "Ranking", num: "05", label: "RANKING" },
  { key: "Results", num: "06", label: "AUDIT SEAL" },
];

const SIG_COLORS = { pass: "#5da678", active: "#E2411A", fail: "#E2411A", warn: "#846642", idle: "#30415D" };

function drawTelemetry(caption, stageSpecs) {
  const cap = $("#signal-caption");
  const grid = $("#signal-grid");
  if (!grid) return;
  if (cap) cap.textContent = caption;
  grid.innerHTML = SIGNAL_STAGES.map((st, idx) => {
    const sp = stageSpecs[idx] || { state: "idle", bars: Array(10).fill({ h: 18, c: SIG_COLORS.idle }), sub: "READY", badge: "", title: "" };
    const barsHtml = sp.bars
      .map((b) => `<span class="sig-bar" style="height:${b.h}%;background:${b.c};opacity:${b.o ?? 0.92}"></span>`)
      .join("");
    return `<div class="sig-stage is-${esc(sp.state)}" title="${esc(sp.title || sp.sub)}">
      <div class="sig-bars">${barsHtml}</div>
      <div class="sig-title"><span>${st.num} ${st.label}</span><span>${esc(sp.badge || "")}</span></div>
      <div class="sig-sub">${esc(sp.sub)}</div>
    </div>`;
  }).join("");
}

function renderTelemetryIdle() {
  drawTelemetry(
    "LIVE PIPELINE TELEMETRY · IDLE — EXECUTE DISCOVERY OR CLICK LOAD LATEST",
    SIGNAL_STAGES.map(() => ({
      state: "idle",
      bars: Array.from({ length: 10 }, () => ({ h: 16, c: SIG_COLORS.idle, o: 0.55 })),
      sub: "READY",
      badge: "",
    }))
  );
}

function renderTelemetryRunning(job) {
  const lastLog = job.log?.[job.log.length - 1];
  const caption = job.status === "error"
    ? `LIVE PIPELINE TELEMETRY · ERROR AT STAGE 0${(job.stage ?? 0) + 1} — ${job.error || "FAILED"}`
    : `LIVE PIPELINE TELEMETRY · RUNNING STAGE 0${(job.stage ?? 0) + 1}/06 — ${lastLog ? lastLog.message : "STARTING…"}`;

  const specs = SIGNAL_STAGES.map((_, i) => {
    if (i < job.stage) {
      return {
        state: "done",
        bars: Array.from({ length: 10 }, () => ({ h: 86, c: SIG_COLORS.pass })),
        sub: "COMPLETE",
        badge: "✓",
      };
    }
    if (i === job.stage) {
      if (job.status === "error") {
        return {
          state: "fail",
          bars: Array.from({ length: 10 }, (_, k) => ({ h: k < 4 ? 72 : 20, c: k < 4 ? SIG_COLORS.fail : SIG_COLORS.idle })),
          sub: "FAILED",
          badge: "ERR",
        };
      }
      return {
        state: "active",
        bars: [42, 68, 92, 76, 100, 84, 62, 88, 70, 50].map((h) => ({ h, c: SIG_COLORS.active })),
        sub: "RUNNING…",
        badge: "LIVE",
      };
    }
    return {
      state: "idle",
      bars: Array.from({ length: 10 }, () => ({ h: 16, c: SIG_COLORS.idle, o: 0.5 })),
      sub: "QUEUED",
      badge: "",
    };
  });
  drawTelemetry(caption, specs);
}

function renderTelemetryFromResult(r) {
  const gates = r.trust?.quality?.gates || [];
  const timings = r.trust?.stage_timings_sec || {};
  const overall = r.trust?.quality?.overall ? r.trust.quality.overall.toUpperCase() : "LEGACY";
  const caption = `RUN ${r.run_id} · “${r.phrase}” · QUALITY ${overall} · ${r.posts.length} POSTS · ${r.commenters.length} COMMENTERS` +
    (timings.total != null ? ` · ${timings.total}s` : "");

  const topScore = r.commenters?.[0]?.relevance_score;
  const stageSummaries = [
    `“${(r.phrase || "").slice(0, 18)}”`,
    `${r.posts.length} posts` + (timings["Post Discovery"] != null ? ` · ${timings["Post Discovery"]}s` : ""),
    `${r.commenters.length} unique (${r.total_comments} raw)`,
    `${r.commenters.filter((c) => c.llm_score != null).length}/${r.commenters.length} LLM` +
      (timings["AI Analysis"] != null ? ` · ${timings["AI Analysis"]}s` : ""),
    topScore != null ? `top ${topScore.toFixed(1)}` : "ranked",
    r.trust?.quality ? `SHA-256 sealed` : "exported",
  ];

  const specs = SIGNAL_STAGES.map((st, idx) => {
    const sg = gates.filter((g) => g.stage === st.key && g.status !== "skip");
    if (!sg.length) {
      // Legacy run (no trust gates) or all skipped -> show solid completion bar
      return {
        state: "done",
        bars: Array.from({ length: 10 }, () => ({ h: 80, c: SIG_COLORS.pass, o: 0.85 })),
        sub: stageSummaries[idx],
        badge: "OK",
        title: `${st.key}: ${stageSummaries[idx]}`,
      };
    }
    const nPass = sg.filter((g) => g.status === "pass").length;
    const nWarn = sg.filter((g) => g.status === "warn").length;
    const nFail = sg.filter((g) => g.status === "fail").length;
    const total = sg.length;

    // Distribute 10 bars proportionally to real gate outcomes: pass -> warn -> fail
    const pBars = Math.round((nPass / total) * 10);
    const fBars = Math.round((nFail / total) * 10);
    const wBars = Math.max(0, 10 - pBars - fBars);
    const bars = [];
    for (let k = 0; k < pBars; k++) bars.push({ h: 90, c: SIG_COLORS.pass });
    for (let k = 0; k < wBars; k++) bars.push({ h: 56, c: SIG_COLORS.warn });
    for (let k = 0; k < fBars; k++) bars.push({ h: 36, c: SIG_COLORS.fail });
    while (bars.length < 10) bars.push({ h: 56, c: SIG_COLORS.warn });

    const state = nFail > 0 ? "fail" : nWarn > 0 ? "warn" : "done";
    const badge = `${nPass}/${total}`;
    const tip = sg.map((g) => `${g.id} [${g.status.toUpperCase()}] ${g.name}: ${g.detail}`).join("\n");
    return { state, bars: bars.slice(0, 10), sub: stageSummaries[idx], badge, title: tip };
  });
  drawTelemetry(caption, specs);
}

async function init() {
  renderTelemetryIdle();
  const cfg = await (await fetch("/api/config")).json();
  $("#status-pills").innerHTML =
    `<span class="pill ${cfg.apify ? "ok" : "off"}">Apify ${cfg.apify ? "live" : "off"}</span>` +
    `<span class="pill ${cfg.gemini ? "ok" : "off"}">Gemini ${cfg.gemini ? "live" : "fallback"}</span>` +
    `<span class="pill ok">Trust 17-Gate</span>` +
    (cfg.auth_required ? `<span class="pill ok">Protected</span>` : "");
  $("#mode").innerHTML = Object.entries(cfg.modes)
    .map(([k, v]) => `<option value="${k}" ${k === cfg.default_mode ? "selected" : ""}>${esc(v)}</option>`)
    .join("");
  $("#stages").innerHTML = cfg.stages.map((s, i) => `<li>0${i + 1} · ${esc(s)}</li>`).join("");
  $("#mode").addEventListener("change", toggleMode);
  toggleMode();
  await loadHistory();
  await loadBenchmark();
}

async function loadHistory() {
  HISTORY = await (await fetch("/api/history")).json();
  const sel = $("#history-select");
  sel.innerHTML = `<option value="">— Select previous run (${HISTORY.length}) —</option>` +
    HISTORY.map((h) => {
      const tag = h.is_test_data ? "TEST" : h.data_source;
      const ver = h.has_verification ? " · verified" : "";
      const q = h.quality ? ` · ${h.quality.toUpperCase()}` : "";
      return `<option value="${esc(h.run_id)}">${esc(h.run_id)} · “${esc(h.phrase)}” (${esc(tag)}, ${h.commenters_count}${q}${ver})</option>`;
    }).join("");
  const latestBtn = $("#load-latest-btn");
  if (HISTORY.length) {
    latestBtn.classList.remove("hidden");
  }
}

async function openHistoryRun(runId) {
  if (!runId) return;
  const data = await (await fetch(`/api/history/${encodeURIComponent(runId)}`)).json();
  JOB = null;
  $("#progress-card").classList.add("hidden");
  $("#history-select").value = runId;
  render(data.result);
  if (data.integrity) showIntegrity(data.integrity);
  if (data.verification) {
    renderVerification(data.verification);
  } else {
    $("#verify-result").classList.add("hidden");
  }
}

$("#history-select").addEventListener("change", (e) => openHistoryRun(e.target.value));
$("#load-latest-btn").addEventListener("click", () => {
  const real = HISTORY.find((h) => !h.is_test_data && h.quality) || HISTORY.find((h) => !h.is_test_data) || HISTORY[0];
  if (real) openHistoryRun(real.run_id);
});

function toggleMode() {
  const m = $("#mode").value;
  $("#urls-box").classList.toggle("hidden", m !== "urls");
  $("#upload-box").classList.toggle("hidden", m !== "upload");
}

$("#run-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const mode = $("#mode").value;
  const phrase = $("#phrase").value;
  let res;
  if (mode === "upload") {
    const f = $("#upload-file").files[0];
    if (!f) return alert("Choose a JSON/CSV file");
    const fd = new FormData();
    fd.append("phrase", phrase);
    fd.append("file", f);
    res = await fetch("/api/runs/upload", { method: "POST", body: fd });
  } else {
    const body = { phrase, mode, n_posts: +$("#n-posts").value || 5 };
    if (mode === "urls") body.post_urls = $("#post-urls").value.split(/\s+/).filter(Boolean);
    res = await fetch("/api/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Failed to start run");
  startPolling(data.job_id);
});

function startPolling(jobId) {
  JOB = jobId;
  $("#run-btn").disabled = true;
  $("#progress-card").classList.remove("hidden");
  $("#results").classList.add("hidden");
  renderTelemetryRunning({ status: "running", stage: 0, log: [{ message: "Initialising pipeline…" }] });
  poll();
}

async function poll() {
  const j = await (await fetch(`/api/runs/${JOB}`)).json();
  document.querySelectorAll("#stages li").forEach((li, i) => {
    li.className = j.status === "done" || i < j.stage ? "done" : i === j.stage ? (j.status === "error" ? "err" : "active") : "";
  });
  $("#log").textContent = j.log.map((l) => `[${l.stage}] ${l.message}`).join("\n") + (j.error ? `\nERROR: ${j.error}` : "");
  if (j.status !== "done") renderTelemetryRunning(j);
  if (j.status === "running") return setTimeout(poll, 1000);
  $("#run-btn").disabled = false;
  if (j.status === "done") {
    render(j.result);
    $("#verify-result").classList.add("hidden");
    loadHistory();
  }
}

function render(r) {
  RESULT = r;
  $("#results").classList.remove("hidden");
  const warn = (r.warnings || []).map((w) => `<div class="warn">WARN · ${esc(w)}</div>`).join("");
  const replayTag = r.trust?.replayed_from ? ` · REPLAYED FROM ${esc(r.trust.replayed_from)}` : "";
  $("#banner").innerHTML =
    (r.is_test_data
      ? `<div class="test">SYNTHETIC TEST DATA · ALL PEOPLE AND POSTS ARE FICTIONAL · RUN ${esc(r.run_id)}${replayTag}</div>`
      : `<div class="real">REAL DATA · SOURCE: ${esc(r.data_source).toUpperCase()} · PHRASE: “${esc(r.phrase)}” · RUN ${esc(r.run_id)}${replayTag}</div>`) + warn;

  $("#posts-stat").textContent = `${r.posts.length} POSTS · ${r.total_comments} COMMENTS · ${r.commenters.length} UNIQUE`;

  const count = (pid) => r.commenters.filter((c) => c.commented_on_post_ids.includes(pid)).length;
  $("#posts-table tbody").innerHTML = r.posts
    .map((p, i) => `<tr>
      <td><span class="post-chip">P${i + 1}</span></td>
      <td><a class="person-link" href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.post_id)}</a></td>
      <td>${p.author_profile_url ? `<a href="${esc(p.author_profile_url)}" target="_blank" rel="noopener">${esc(p.author_name)}</a>` : esc(p.author_name)}</td>
      <td class="mono-status">${esc((p.posted_at || "").slice(0, 10))}</td>
      <td class="snip">${esc(p.snippet)}</td>
      <td class="num rank-num">${count(p.post_id)}</td>
    </tr>`)
    .join("");

  const label = Object.fromEntries(r.posts.map((p, i) => [p.post_id, `P${i + 1}`]));
  window.renderPeople = (q = "") => {
    q = q.toLowerCase();
    const reviewOnly = $("#review-only").checked;
    $("#people-table tbody").innerHTML = r.commenters
      .filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q))
      .filter((c) => !reviewOnly || c.needs_review)
      .map((c) => {
        const llmPct = c.llm_score == null ? 0 : Math.round(c.llm_score * 100);
        const embPct = Math.round(c.embedding_score * 100);
        const rulPct = Math.round(c.rule_score * 100);
        return `<tr class="${c.needs_review ? "review-row" : ""}">
          <td><span class="rank-num">${String(c.rank).padStart(2, "0")}</span></td>
          <td>
            <div class="score-readout ${c.relevance_score >= 70 ? "hi" : c.relevance_score >= 40 ? "mid" : "lo"}">${c.relevance_score.toFixed(1)}</div>
            <div class="score-bars" title="LLM ${llmPct} · Emb ${embPct} · Rules ${rulPct}">
              <span class="bar-llm" style="width:${Math.round(llmPct * 0.5)}%"></span>
              <span class="bar-emb" style="width:${Math.round(embPct * 0.3)}%"></span>
              <span class="bar-rul" style="width:${Math.round(rulPct * 0.2)}%"></span>
            </div>
            <div class="sub">L:${c.llm_score == null ? "–" : llmPct} · E:${embPct} · R:${rulPct}</div>
            ${trustBadges(c)}
          </td>
          <td>
            ${c.profile_url ? `<a class="person-link" href="${esc(c.profile_url)}" target="_blank" rel="noopener">${esc(c.name)}</a>` : `<span class="person-link">${esc(c.name)}</span>`}
            <div class="sub">${esc(c.headline || "—")}</div>
          </td>
          <td>
            <div>${esc([c.current_role, c.organisation, c.location].filter(Boolean).join(" · ") || "—")}</div>
            <div class="sub">${esc(c.persona)}</div>
          </td>
          <td>${(c.indicators || []).map((x) => `<span class="tag">${esc(x)}</span>`).join("") || `<span class="sub">—</span>`}</td>
          <td class="snip">${esc(c.explanation)}</td>
          <td>${c.commented_on_post_ids.map((pid, k) => `<a class="post-chip" href="${esc(c.commented_on_post_urls[k])}" target="_blank" rel="noopener">${label[pid] || pid}</a>`).join("")}</td>
        </tr>`;
      })
      .join("");
  };
  renderPeople();
  $("#methods").textContent = JSON.stringify({
    phrase: r.phrase, source: r.data_source, posts: r.posts.length,
    comments: r.total_comments, unique_commenters: r.commenters.length, ...r.methods
  }, null, 2);

  document.querySelectorAll("#results .downloads a").forEach((a) => {
    a.href = `/api/history/${encodeURIComponent(r.run_id)}/download/${a.dataset.kind}`;
  });
  populatePostSelectors(r.posts);
  renderManualTable();
  renderTrust(r);
  renderTelemetryFromResult(r);
}

$("#filter").addEventListener("input", (e) => window.renderPeople && renderPeople(e.target.value));
$("#review-only").addEventListener("change", () => window.renderPeople && renderPeople($("#filter").value));

function trustBadges(c) {
  const out = [];
  if ((c.flags || []).some((f) => f.startsWith("prompt_injection"))) out.push(`<span class="flag danger" title="${esc(c.flags.join(", "))}">INJECTION</span>`);
  if ((c.dropped_claims || []).length) out.push(`<span class="flag warnf" title="${esc(c.dropped_claims.join("\n"))}">${c.dropped_claims.length} DROPPED</span>`);
  if (c.needs_review) out.push(`<span class="flag review" title="${esc((c.review_reasons || []).join("\n"))}">REVIEW</span>`);
  return out.length ? `<div class="mt-xs">${out.join("")}</div>` : "";
}

function renderTrust(r) {
  const t = r.trust || {};
  const q = t.quality;
  if (!q) {
    $("#trust-card").classList.add("hidden");
    return;
  }
  $("#trust-card").classList.remove("hidden");
  $("#quality-badge").className = `badge ${q.overall}`;
  $("#quality-badge").textContent = `QUALITY: ${q.overall.toUpperCase()} · ${q.counts.pass} PASS · ${q.counts.warn} WARN · ${q.counts.fail} FAIL`;
  $("#audit-link").href = `/api/history/${encodeURIComponent(r.run_id)}/download/audit`;

  const g = t.guardrails || {}, p = t.privacy || {}, u = t.usage || {};
  const w = (r.methods || {}).weights || {};
  if (w.llm != null) $("#rw-llm").value = w.llm;
  if (w.embeddings != null) $("#rw-emb").value = w.embeddings;
  if (w.rules != null) $("#rw-rul").value = w.rules;

  $("#trust-metrics").innerHTML = [
    [g.screened ?? 0, "Profiles Screened", false],
    [g.injection_flagged ?? 0, "Injection Blocked", (g.injection_flagged ?? 0) > 0],
    [g.ungrounded_claims_dropped ?? 0, "Hallucinations Dropped", (g.ungrounded_claims_dropped ?? 0) > 0],
    [g.needs_review ?? 0, "Human Review Queue", false],
    [((p.pii_redacted || {}).emails || 0) + ((p.pii_redacted || {}).phones || 0), "PII Redacted", false],
    [`$${u.estimated_cost_usd ?? 0}`, "Est. Run Cost", true],
  ].map(([v, l, hi]) => `<div class="metric"><div class="metric-val ${hi ? "accent" : ""}">${esc(v)}</div><div class="sub">${esc(l)}</div></div>`).join("");

  $("#gates-table tbody").innerHTML = q.gates.map((x) => `<tr>
    <td class="mono-status">${esc(x.id)}</td>
    <td>${esc(x.stage)}</td>
    <td>${esc(x.name)}</td>
    <td><span class="status ${esc(x.status)}">${esc(x.status.toUpperCase())}</span></td>
    <td class="snip">${esc(x.detail)}</td>
  </tr>`).join("");

  const li = (items) => items.map((s) => `<li>${s}</li>`).join("");
  $("#guardrail-list").innerHTML = li([
    `Prompt-injection screening on third-party text → flagged profiles skip LLM, capped at ${esc(g.injection_score_cap)}`,
    `Untrusted text fenced in <code>&lt;untrusted_profile&gt;</code> blocks, sanitised &amp; length-capped`,
    `LLM role / organisation / location / indicator claims verified against source text`,
    `LLM vs embedding disagreement ≥ ${esc(g.disagreement_threshold)} → human review`,
    g.injection_people?.length ? `Flagged: ${esc(g.injection_people.join(", "))}` : "No injection attempts detected in this run",
  ]);
  $("#privacy-list").innerHTML = li([
    `Emails redacted: ${esc((p.pii_redacted || {}).emails ?? 0)} · phones redacted: ${esc((p.pii_redacted || {}).phones ?? 0)}`,
    `Opt-out suppression list: ${esc(p.suppression_list_size ?? 0)} entries · ${esc(p.suppressed_commenters ?? 0)} suppressed`,
    `Post authors excluded by default: ${esc(p.post_authors_excluded ?? 0)}`,
    `Retention: runs auto-purged after ${esc(p.retention_days ?? "–")} days`,
    `Right to erasure: <code>DELETE /api/privacy/person</code> (re-seals manifest)`,
  ]);
  const calls = u.gemini_calls ? Object.entries(u.gemini_calls).map(([k, v]) => `${k}: ${v}`).join(", ") : "none";
  const tm = t.stage_timings_sec || {};
  $("#usage-list").innerHTML = li([
    `Apify actor runs: ${esc(u.apify_actor_runs ?? 0)} / cap ${esc((u.caps || {}).apify_runs ?? "–")}`,
    `Apify items: ${esc(u.apify_items ?? 0)} / cap ${esc((u.caps || {}).apify_items ?? "–")}`,
    `Gemini calls: ${esc(u.gemini_calls_total ?? 0)} / cap ${esc((u.caps || {}).gemini_calls ?? "–")} (${esc(calls)})`,
    `Estimated cost: $${esc(u.estimated_cost_usd ?? 0)}`,
    `Total pipeline time: ${esc(tm.total ?? "–")}s`,
  ]);
  $("#integrity-result").classList.add("hidden");
}

function showIntegrity(res) {
  const el = $("#integrity-result");
  el.classList.remove("hidden");
  const files = Object.entries(res.files || {}).map(([f, s]) => `${f}: ${s}`).join(" · ");
  const label = res.status === "intact"
    ? "SHA-256 INTEGRITY VERIFIED — ALL EXPORTED FILES MATCH THE SEALED AUDIT MANIFEST."
    : res.status === "no_manifest"
      ? "NO AUDIT MANIFEST — LEGACY RUN CREATED BEFORE TRUST LAYER."
      : "INTEGRITY CHECK FAILED — EXPORTED FILES WERE MODIFIED AFTER SEALING.";
  el.textContent = `${label} ${files}`;
  el.className = `integrity-banner ${res.status === "intact" ? "ok-text" : res.status === "tampered" ? "bad-text" : ""}`;
}

$("#integrity-btn").addEventListener("click", async () => {
  if (!RESULT) return;
  const res = await (await fetch(`/api/history/${encodeURIComponent(RESULT.run_id)}/integrity`)).json();
  showIntegrity(res);
});

$("#replay-btn").addEventListener("click", async () => {
  if (!RESULT) return;
  const body = {
    source_run_id: RESULT.run_id,
    w_llm: +$("#rw-llm").value,
    w_embed: +$("#rw-emb").value,
    w_rules: +$("#rw-rul").value,
  };
  const res = await fetch("/api/runs/replay", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Replay failed");
  startPolling(data.job_id);
  window.scrollTo({ top: 0, behavior: "smooth" });
});

// ==================== MANUAL VERIFICATION & SCREENSHOT EXTRACTION ====================

function populatePostSelectors(posts) {
  const opts = posts.map((p, i) => `<option value="${esc(p.url)}">P${i + 1} · ${esc(p.author_name || p.post_id)}</option>`).join("") +
    `<option value="">Custom URL…</option>`;
  ["#ss-post-select", "#paste-post-select"].forEach((id) => {
    const el = $(id);
    el.innerHTML = opts;
    const urlInput = id === "#ss-post-select" ? $("#ss-post-url") : $("#paste-post-url");
    urlInput.value = posts[0]?.url || "";
    el.onchange = () => { if (el.value) urlInput.value = el.value; };
  });
}

document.querySelectorAll("#manual-tabs .tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#manual-tabs .tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll("#manual-verify-card .tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.panel !== btn.dataset.tab);
    });
  });
});

function postLabel(url) {
  if (!RESULT) return url;
  const idx = RESULT.posts.findIndex((p) => p.url === url || (url && url.includes(p.post_id)));
  return idx >= 0 ? `P${idx + 1}` : (url || "").slice(0, 32);
}

function renderManualTable() {
  $("#manual-count").textContent = String(MANUAL_ROWS.length);
  const tbody = $("#manual-table tbody");
  if (!MANUAL_ROWS.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="sub">No manual rows added yet. Upload a screenshot, upload a CSV, or paste names above.</td></tr>`;
    return;
  }
  tbody.innerHTML = MANUAL_ROWS.map((r, i) => `<tr>
    <td><span class="post-chip" title="${esc(r.post_url)}">${esc(postLabel(r.post_url))}</span></td>
    <td><input data-i="${i}" data-k="commenter_name" value="${esc(r.commenter_name)}" /></td>
    <td><input data-i="${i}" data-k="commenter_headline" value="${esc(r.commenter_headline)}" placeholder="Headline" /></td>
    <td><input data-i="${i}" data-k="commenter_profile_url" value="${esc(r.commenter_profile_url)}" placeholder="Optional" /></td>
    <td><input data-i="${i}" data-k="comment_text" value="${esc(r.comment_text)}" placeholder="Optional" /></td>
    <td><button type="button" class="icon-btn" data-del="${i}" title="Remove">✕</button></td>
  </tr>`).join("");

  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      MANUAL_ROWS[+inp.dataset.i][inp.dataset.k] = inp.value;
    });
  });
  tbody.querySelectorAll("button[data-del]").forEach((btn) => {
    btn.addEventListener("click", () => {
      MANUAL_ROWS.splice(+btn.dataset.del, 1);
      renderManualTable();
    });
  });
}

$("#ss-extract-btn").addEventListener("click", async () => {
  const postUrl = ($("#ss-post-url").value || $("#ss-post-select").value || "").trim();
  const files = $("#ss-files").files;
  if (!postUrl) return alert("Choose a post or enter its LinkedIn URL.");
  if (!files || !files.length) return alert("Select one or more LinkedIn comment screenshots.");
  const fd = new FormData();
  fd.append("post_url", postUrl);
  for (const f of files) fd.append("files", f);
  $("#ss-extract-btn").disabled = true;
  $("#ss-status").textContent = "Reading screenshot(s) with Gemini Vision…";
  try {
    const res = await fetch("/api/manual/extract-screenshot", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Extraction failed");
    MANUAL_ROWS.push(...(data.rows || []));
    renderManualTable();
    $("#ss-status").textContent = `Extracted ${data.rows.length} commenter(s). Review below, then click Verify.`;
    $("#ss-files").value = "";
  } catch (err) {
    $("#ss-status").textContent = `Error: ${err.message}`;
  } finally {
    $("#ss-extract-btn").disabled = false;
  }
});

$("#verify-csv-btn").addEventListener("click", async () => {
  if (!RESULT) return alert("Run or load a pipeline result first.");
  const f = $("#verify-csv-file").files[0];
  if (!f) return alert("Choose a CSV file first.");
  const fd = new FormData();
  fd.append("run_id", RESULT.run_id);
  fd.append("file", f);
  $("#verify-csv-btn").disabled = true;
  $("#csv-status").textContent = "Verifying…";
  try {
    const res = await fetch("/api/verify/csv", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Verification failed");
    MANUAL_ROWS = data.rows || [];
    renderManualTable();
    renderVerification(data.report);
    $("#csv-status").textContent = `Verified ${MANUAL_ROWS.length} rows.`;
    loadHistory();
  } catch (err) {
    $("#csv-status").textContent = `Error: ${err.message}`;
  } finally {
    $("#verify-csv-btn").disabled = false;
  }
});

$("#paste-add-btn").addEventListener("click", () => {
  const postUrl = ($("#paste-post-url").value || $("#paste-post-select").value || "").trim();
  if (!postUrl) return alert("Choose a post or paste its LinkedIn URL.");
  const lines = $("#paste-lines").value.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return alert("Paste at least one commenter line.");
  for (const line of lines) {
    const [name = "", headline = "", profileUrl = "", comment = ""] = line.split("|").map((x) => x.trim());
    if (!name) continue;
    MANUAL_ROWS.push({
      post_url: postUrl,
      commenter_name: name,
      commenter_headline: headline,
      commenter_profile_url: profileUrl,
      comment_text: comment,
    });
  }
  $("#paste-lines").value = "";
  renderManualTable();
});

$("#add-empty-row-btn").addEventListener("click", () => {
  const postUrl = ($("#paste-post-url").value || $("#paste-post-select").value || RESULT?.posts?.[0]?.url || "").trim();
  MANUAL_ROWS.push({ post_url: postUrl, commenter_name: "", commenter_headline: "", commenter_profile_url: "", comment_text: "" });
  renderManualTable();
});

$("#clear-manual-btn").addEventListener("click", () => {
  MANUAL_ROWS = [];
  renderManualTable();
});

$("#export-manual-csv-btn").addEventListener("click", () => {
  if (!MANUAL_ROWS.length) return alert("No manual rows to export.");
  const cols = ["post_url", "commenter_name", "commenter_profile_url", "commenter_headline", "comment_text"];
  const q = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const csv = [cols.join(","), ...MANUAL_ROWS.map((r) => cols.map((c) => q(r[c])).join(","))].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `manual_commenters_${RESULT?.run_id || "export"}.csv`;
  a.click();
});

$("#run-verify-btn").addEventListener("click", async () => {
  if (!RESULT) return alert("Load or run a pipeline result first.");
  const valid = MANUAL_ROWS.filter((r) => r.post_url && r.commenter_name);
  if (!valid.length) return alert("Add at least one manual commenter row first.");
  $("#run-verify-btn").disabled = true;
  $("#verify-status").textContent = "Comparing against pipeline…";
  try {
    const res = await fetch("/api/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: RESULT.run_id, rows: valid }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Verification failed");
    renderVerification(data.report);
    $("#verify-status").textContent = "Saved verification_report.md to outputs/" + RESULT.run_id + "/";
    loadHistory();
  } catch (err) {
    $("#verify-status").textContent = `Error: ${err.message}`;
  } finally {
    $("#run-verify-btn").disabled = false;
  }
});

$("#run-manual-ai-btn").addEventListener("click", async () => {
  const valid = MANUAL_ROWS.filter((r) => r.post_url && r.commenter_name);
  if (!valid.length) return alert("Add at least one manual commenter row first.");
  const missingHeadlines = valid.filter((r) => !r.commenter_headline).length;
  if (missingHeadlines === valid.length && !confirm("None of your rows have headlines, so the AI will have little context to rank on. Continue anyway?")) {
    return;
  }
  const res = await fetch("/api/runs/manual-rows", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ phrase: $("#phrase").value || RESULT?.phrase || "K12 B2B Sales", rows: valid }),
  });
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Failed to start manual AI run");
  startPolling(data.job_id);
  window.scrollTo({ top: 0, behavior: "smooth" });
});

function renderVerification(rep) {
  $("#verify-result").classList.remove("hidden");
  const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
  const s = rep.summary;
  $("#verify-summary").innerHTML = [
    [s.posts_checked, "Posts Checked", false],
    [s.manual_total, "Manual Total", false],
    [s.pipeline_total, "Pipeline Total", false],
    [s.matched_total, "Matched", false],
    [pct(s.recall), "Recall", true],
    [pct(s.precision), "Precision", true],
  ].map(([v, l, hi]) => `<div class="metric"><div class="metric-val ${hi ? "accent" : ""}">${esc(v)}</div><div class="sub">${esc(l)}</div></div>`).join("");

  const rows = rep.posts.filter((p) => p.checked);
  $("#verify-table tbody").innerHTML = rows.map((p) => {
    const diffs = [];
    if (p.missing_from_pipeline?.length) diffs.push(`Missing: ${p.missing_from_pipeline.join(", ")}`);
    if (p.extra_in_pipeline?.length) diffs.push(`Extra: ${p.extra_in_pipeline.join(", ")}`);
    return `<tr>
      <td><a class="post-chip" href="${esc(p.post_url)}" target="_blank" rel="noopener">${esc(postLabel(p.post_url) || p.post_id)}</a></td>
      <td class="mono-status">${p.manual}</td>
      <td class="mono-status">${p.pipeline}</td>
      <td class="mono-status">${p.matched}</td>
      <td><strong class="accent">${pct(p.recall)}</strong></td>
      <td><strong>${pct(p.precision)}</strong></td>
      <td class="snip">${esc(diffs.join(" · ") || "Exact match")}</td>
    </tr>`;
  }).join("");
  document.querySelectorAll("#verify-downloads a").forEach((a) => {
    a.href = `/api/history/${encodeURIComponent(rep.run_id)}/download/${a.dataset.kind}`;
  });
}

// ==================== BENCHMARK & ABLATION ====================

async function loadBenchmark() {
  try {
    const data = await (await fetch("/api/evaluation/latest")).json();
    if (data.exists && data.report) renderBenchmark(data.report);
  } catch (_) {}
}

$("#run-eval-btn").addEventListener("click", async () => {
  $("#run-eval-btn").disabled = true;
  $("#eval-status").textContent = "Running 30-profile ablation benchmark…";
  try {
    const res = await fetch("/api/evaluation/run", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Benchmark failed");
    renderBenchmark(data.report);
    $("#eval-status").textContent = "Benchmark complete · saved to outputs/benchmark_report.md";
  } catch (err) {
    $("#eval-status").textContent = `Error: ${err.message}`;
  } finally {
    $("#run-eval-btn").disabled = false;
  }
});

function renderBenchmark(rep) {
  $("#eval-body").classList.remove("hidden");
  $("#eval-dl-md").classList.remove("hidden");
  $("#eval-dl-json").classList.remove("hidden");
  const prod = rep.ablations.find((a) => a.name.includes("production")) || rep.ablations[0];
  const it = rep.injection_test || {};
  $("#eval-summary").innerHTML = [
    [rep.total_profiles, "Graded Profiles", false],
    [prod ? prod.metrics.ndcg_10.toFixed(3) : "–", "Hybrid NDCG@10", true],
    [prod ? `${Math.round(prod.metrics.p_at_10 * 100)}%` : "–", "Hybrid Precision@10", true],
    [prod ? prod.metrics.spearman.toFixed(3) : "–", "Spearman ρ", false],
    [it.caught && it.kept_out_of_top10 ? `BLOCKED #${it.rank}` : "FAIL", "Injection Stress Test", true],
  ].map(([v, l, hi]) => `<div class="metric"><div class="metric-val ${hi ? "accent" : ""}">${esc(v)}</div><div class="sub">${esc(l)}</div></div>`).join("");

  $("#eval-table tbody").innerHTML = rep.ablations.map((a) => {
    const m = a.metrics;
    const isProd = a.name.includes("production");
    return `<tr class="${isProd ? "highlight-row" : ""}">
      <td><strong>${esc(a.name)}</strong></td>
      <td class="mono-status">${m.ndcg_5.toFixed(3)}</td>
      <td class="mono-status">${m.ndcg_10.toFixed(3)}</td>
      <td class="mono-status">${Math.round(m.p_at_5 * 100)}%</td>
      <td class="mono-status ${isProd ? "accent" : ""}">${Math.round(m.p_at_10 * 100)}%</td>
      <td class="mono-status">${Math.round(m.recall_10 * 100)}%</td>
      <td class="mono-status">${m.map.toFixed(3)}</td>
      <td class="mono-status">${m.spearman.toFixed(3)}</td>
      <td class="mono-status">${a.top10_false_positives}</td>
    </tr>`;
  }).join("");
}

init();
