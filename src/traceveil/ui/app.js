(() => {
  const PAGE_SIZE = 25;
  const state = {
    report: null,
    activeWorkspace: "",
    activeTab: "overview",
    selectedRequestId: null,
    selectedDetailSubtab: "findings",
    selectedEvidenceId: null,
    page: 1,
    filteredRequests: [],
    simRules: [],
  };

  const $ = (id) => document.getElementById(id);
  const esc = (val) =>
    String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  function setStatus(text, kind = "ok") {
    const badge = $("statusBadge");
    badge.textContent = text;
    badge.className = "status-pill" + (kind === "loading" ? " loading" : kind === "error" ? " error" : "");
  }

  async function apiJson(url, options = {}) {
    const res = await fetch(url, options);
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function initTheme() {
    const saved = localStorage.getItem("traceveil-theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    $("themeToggleBtn").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("traceveil-theme", next);
    });
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
  }

  function renderCapabilities(caps) {
    if (!caps) return;
    const pdfPill = `<span class="cap-pill ${caps.pdf ? "on" : "off"}">PDF: ${caps.pdf ? "Ready" : "Unavailable"}</span>`;
    const ocrPill = `<span class="cap-pill ${caps.ocr ? "on" : "off"}">OCR: ${caps.ocr ? "Tesseract Ready" : "Unavailable"}</span>`;
    $("capabilityPills").innerHTML = pdfPill + ocrPill;
  }

  async function loadWorkspacesAndHealth() {
    const [health, wsData] = await Promise.all([apiJson("/api/health"), apiJson("/api/workspaces")]);
    $("appVersion").textContent = `v${health.version}`;
    renderCapabilities(health.capabilities);
    const select = $("workspaceSelect");
    select.innerHTML = "";
    wsData.workspaces.forEach((ws) => {
      const opt = document.createElement("option");
      opt.value = ws.path;
      opt.textContent = ws.label;
      if (ws.path === wsData.active) opt.selected = true;
      select.appendChild(opt);
    });
    if (wsData.active && !wsData.workspaces.some((w) => w.path === wsData.active)) {
      const opt = document.createElement("option");
      opt.value = wsData.active;
      opt.textContent = wsData.active;
      opt.selected = true;
      select.appendChild(opt);
    }
    state.activeWorkspace = wsData.active;
  }

  async function loadInitialAudit() {
    setStatus("Auditing...", "loading");
    try {
      const data = await apiJson("/api/audit");
      applyAuditPayload(data);
      setStatus("Ready", "ok");
    } catch (err) {
      setStatus("Error", "error");
      $("workspaceMeta").textContent = err.message;
    }
  }

  async function runAudit(workspacePath) {
    setStatus("Running audit...", "loading");
    $("runAuditBtn").disabled = true;
    try {
      const data = await apiJson("/api/audit/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace: workspacePath }),
      });
      applyAuditPayload(data);
      await loadWorkspacesAndHealth();
      await loadValidation();
      setStatus(`Audited in ${data.duration_ms} ms`, "ok");
    } catch (err) {
      setStatus("Audit failed", "error");
      alert(`Audit failed: ${err.message}`);
    } finally {
      $("runAuditBtn").disabled = false;
    }
  }

  function applyAuditPayload(data) {
    state.report = data.report;
    state.activeWorkspace = data.report.workspace_path || state.activeWorkspace;
    const s = data.report.summary || {};
    const ms = data.report.manifest_summary || {};
    renderCapabilities(ms.capabilities);
    $("workspaceMeta").textContent = `${data.report.workspace} • ${s.requests || 0} requests • ${ms.total_records || 0} evidence records (${data.duration_ms || 0} ms)`;
    $("tabRequestsCount").textContent = String(s.requests || 0);
    $("tabEvidenceCount").textContent = String(ms.total_sources || 0);
    $("overviewTimestamp").textContent = `Generated ${data.report.generated_at || ""}`;

    renderOverview();
    populateSystemFilter();
    applyRequestFilters();
    renderManifestTable();
    seedSimulatorRules();
  }

  function renderOverview() {
    const r = state.report;
    const s = r.summary || {};
    const a = r.analytics || {};
    const sev = a.severity_counts || {};
    const cards = [
      { label: "Total Requests", value: s.requests || 0, sub: `${r.manifest_summary?.total_sources || 0} evidence sources`, filter: "" },
      { label: "Action Required", value: s.action_required || 0, sub: `${sev.CRITICAL || 0} critical • ${sev.HIGH || 0} high`, filter: "ACTION_REQUIRED", color: "var(--danger)" },
      { label: "Indeterminate", value: s.indeterminate || 0, sub: `${(a.unmapped_categories || []).length} unmapped categories`, filter: "INDETERMINATE", color: "var(--warn)" },
      { label: "Clear", value: s.clear || 0, sub: "Verified compliant", filter: "CLEAR", color: "var(--ok)" },
      { label: "Not Applicable", value: s.not_applicable || 0, sub: "Non-deletion requests", filter: "NOT_APPLICABLE", color: "var(--neutral)" },
    ];
    $("kpiGrid").innerHTML = cards
      .map(
        (c) => `<div class="kpi-card" data-filter-decision="${esc(c.filter)}">
          <div class="kpi-label">${esc(c.label)}</div>
          <div class="kpi-value" style="${c.color ? `color:${c.color}` : ""}">${c.value}</div>
          <div class="kpi-sub">${esc(c.sub)}</div>
        </div>`
      )
      .join("");
    $("kpiGrid").querySelectorAll(".kpi-card").forEach((card) => {
      card.addEventListener("click", () => {
        $("reqDecisionFilter").value = card.dataset.filterDecision || "";
        applyRequestFilters();
        switchTab("requests");
      });
    });

    const total = Math.max(1, s.requests || 0);
    const segs = [
      { label: "Action Required", val: s.action_required || 0, color: "var(--danger)" },
      { label: "Indeterminate", val: s.indeterminate || 0, color: "var(--warn)" },
      { label: "Clear", val: s.clear || 0, color: "var(--ok)" },
      { label: "Not Applicable", val: s.not_applicable || 0, color: "var(--neutral)" },
    ];
    const sevRows = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "NONE"].map((lvl) => {
      const cnt = sev[lvl] || 0;
      const pct = Math.round((cnt / total) * 100);
      const colors = { CRITICAL: "#ef4444", HIGH: "#f97316", MEDIUM: "#f59e0b", LOW: "#38bdf8", NONE: "#64748b" };
      return `<div class="sev-row">
        <span>${lvl}</span>
        <div class="sev-track"><div class="sev-fill" style="width:${pct}%;background:${colors[lvl]}"></div></div>
        <span class="muted">${cnt}</span>
      </div>`;
    });

    $("distributionViz").innerHTML = `
      <div class="stacked-bar">
        ${segs.map((sg) => `<div class="stacked-seg" style="width:${(sg.val / total) * 100}%;background:${sg.color}" title="${esc(sg.label)}: ${sg.val}"></div>`).join("")}
      </div>
      <div class="legend">
        ${segs.map((sg) => `<span class="legend-item"><span class="swatch" style="background:${sg.color}"></span>${esc(sg.label)} (${sg.val})</span>`).join("")}
      </div>
      <div class="sev-bars">${sevRows.join("")}</div>
    `;

    const prettify = (key) => key.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
    const findingsEntries = Object.entries(a.findings_by_kind || {});
    const remEntries = Object.entries(a.remediation_by_action || {});
    const allStats = [
      ...findingsEntries.map(([k, v]) => ({ label: `Finding: ${prettify(k)}`, raw: k, val: v })),
      ...remEntries.map(([k, v]) => ({ label: `Action: ${prettify(k)}`, raw: k, val: v })),
    ];
    $("findingsBreakdown").innerHTML = allStats.length
      ? allStats.map((item) => `<div class="mini-stat" title="${esc(item.raw)}"><div class="name">${esc(item.label)}</div><div class="num">${item.val}</div></div>`).join("")
      : `<div class="empty-state">No findings or remediation actions required.</div>`;

    const sysBody = $("systemMatrixTable").querySelector("tbody");
    const systems = a.system_summary || [];
    sysBody.innerHTML = systems.length
      ? systems
          .map(
            (sys) => `<tr class="clickable" data-system="${esc(sys.system_id)}">
              <td><strong>${esc(sys.system_id)}</strong></td>
              <td>${sys.records}</td><td>${sys.present}</td><td>${sys.absent}</td>
              <td>${sys.findings ? `<span class="badge badge-action_required">${sys.findings}</span>` : "0"}</td>
              <td>${sys.active_flows}</td><td>${sys.restore_risks}</td>
              <td>${sys.unmapped ? `<span class="badge badge-warn">${sys.unmapped}</span>` : "0"}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="8" class="muted">No matched system records yet.</td></tr>`;
    sysBody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        $("reqSystemFilter").value = tr.dataset.system || "";
        applyRequestFilters();
        switchTab("requests");
      });
    });

    const unmapped = a.unmapped_categories || [];
    $("unmappedCountBadge").textContent = `${unmapped.length} unmapped`;
    const catBody = $("categoryCoverageTable").querySelector("tbody");
    const cats = a.category_summary || [];
    catBody.innerHTML = cats.length
      ? cats
          .map(
            (cat) => `<tr>
              <td><code>${esc(cat.category)}</code></td>
              <td><span class="badge ${cat.treatment === "UNMAPPED" ? "badge-warn" : "badge-clear"}">${esc(cat.treatment)}</span></td>
              <td>${cat.records}</td><td>${cat.present}</td><td>${cat.absent}</td><td>${cat.unknown}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No category observations recorded.</td></tr>`;
  }

  function populateSystemFilter() {
    const sel = $("reqSystemFilter");
    const current = sel.value;
    const systems = (state.report?.analytics?.system_summary || []).map((s) => s.system_id);
    sel.innerHTML = `<option value="">All Systems</option>` + systems.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
    if (systems.includes(current)) sel.value = current;
  }

  function applyRequestFilters() {
    if (!state.report) return;
    const q = $("reqSearch").value.trim().toLowerCase();
    const dec = $("reqDecisionFilter").value;
    const sev = $("reqSeverityFilter").value;
    const sys = $("reqSystemFilter").value;
    const fkind = $("reqFindingFilter").value;
    const sortBy = $("reqSort").value;

    const filtered = state.report.results.filter((r) => {
      if (dec && r.decision !== dec) return false;
      if (sev && (r.severity || "NONE") !== sev) return false;
      if (sys && !(r.systems_touched || []).includes(sys)) return false;
      if (fkind && !(r.findings || []).some((f) => f.kind === fkind)) return false;
      if (q) {
        const hay = [
          r.request_id,
          r.subject_id,
          r.request_text,
          ...(r.systems_touched || []),
          ...(r.matched_records || []).map((m) => `${m.resource_id} ${m.category}`),
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (sortBy === "risk_desc") return (b.risk_score || 0) - (a.risk_score || 0) || a.request_id.localeCompare(b.request_id);
      if (sortBy === "findings_desc") return (b.findings?.length || 0) - (a.findings?.length || 0) || a.request_id.localeCompare(b.request_id);
      if (sortBy === "audit_desc") return String(b.audit_at || "").localeCompare(String(a.audit_at || ""));
      return String(a.request_id || "").localeCompare(String(b.request_id || ""));
    });

    state.filteredRequests = filtered;
    state.page = 1;
    renderRequestsTable();
  }

  function renderRequestsTable() {
    const total = state.filteredRequests.length;
    const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    state.page = Math.min(Math.max(1, state.page), totalPages);
    const start = (state.page - 1) * PAGE_SIZE;
    const rows = state.filteredRequests.slice(start, start + PAGE_SIZE);

    $("reqResultsMeta").textContent = `Showing ${rows.length} of ${total} matching requests`;
    $("pageLabel").textContent = `${state.page} / ${totalPages}`;
    $("prevPageBtn").disabled = state.page <= 1;
    $("nextPageBtn").disabled = state.page >= totalPages;

    const tbody = $("requestsTable").querySelector("tbody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No requests match your filters.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map((r) => {
        const decClass = `badge-${String(r.decision || "").toLowerCase()}`;
        const sevClass = `badge-${String(r.severity || "NONE").toLowerCase()}`;
        const selected = r.request_id === state.selectedRequestId ? " selected" : "";
        return `<tr class="clickable${selected}" data-req-id="${esc(r.request_id)}">
          <td><code>${esc(r.request_id)}</code></td>
          <td><code>${esc(r.subject_id || "-")}</code></td>
          <td><span class="badge ${decClass}">${esc(r.decision)}</span></td>
          <td><span class="badge ${sevClass}">${esc(r.severity || "NONE")}</span></td>
          <td><strong>${r.risk_score || 0}</strong></td>
          <td>${(r.matched_records || []).length}</td>
          <td>${(r.findings || []).length}</td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.selectedRequestId = tr.dataset.reqId;
        renderRequestsTable();
        renderRequestDetail();
      });
    });

    if (!state.selectedRequestId && rows.length) {
      state.selectedRequestId = rows[0].request_id;
      renderRequestDetail();
    }
  }

  function renderRequestDetail() {
    const panel = $("requestDetailPanel");
    const req = state.report?.results.find((r) => r.request_id === state.selectedRequestId);
    if (!req) {
      panel.innerHTML = `<div class="empty-state">Select a request to inspect provenance, findings, remediation, and uncertainty.</div>`;
      return;
    }

    const decClass = `badge-${String(req.decision || "").toLowerCase()}`;
    const sevClass = `badge-${String(req.severity || "NONE").toLowerCase()}`;
    const idsHtml = (req.resolved_identifiers || [])
      .map((id) => `<span class="chip">${esc(id.identifier_type)}: <code>${esc(id.masked_value)}</code> <span class="muted">(${esc(id.source_ref)})</span></span>`)
      .join("");

    const subtab = state.selectedDetailSubtab;
    let bodyHtml = "";
    if (subtab === "findings") {
      const fCards = (req.findings || []).map(
        (f) => `<div class="finding-card danger">
          <strong>${esc(f.kind)}</strong> &middot; <code>${esc(f.system_id)}/${esc(f.resource_id)}</code>
          <div class="muted">Evidence: <code>${esc(f.evidence_id)}</code>${f.category ? ` &middot; Category: ${esc(f.category)}` : ""}</div>
          ${f.details ? `<div>${esc(f.details)}</div>` : ""}
          ${f.fields ? `<div class="chip-list">${f.fields.map((fld) => `<span class="chip">${esc(fld)}</span>`).join("")}</div>` : ""}
        </div>`
      );
      const rCards = (req.remediation || []).map(
        (rem) => `<div class="finding-card warn">
          <strong>Proposed Action: ${esc(rem.action)}</strong> &middot; <code>${esc(rem.system_id)}/${esc(rem.resource_id)}</code>
          ${rem.fields ? `<div class="chip-list">${rem.fields.map((fld) => `<span class="chip">${esc(fld)}</span>`).join("")}</div>` : ""}
        </div>`
      );
      const vCards = (req.verification || []).map(
        (v) => `<div class="finding-card ok">
          <strong>Check: ${esc(v.check)}</strong> &middot; <code>${esc(v.system_id)}/${esc(v.resource_id)}</code>
          ${v.evidence_id ? `<span class="muted"> (verified in ${esc(v.evidence_id)})</span>` : ""}
        </div>`
      );
      bodyHtml = `
        <h4>Findings (${req.findings?.length || 0})</h4>
        ${fCards.length ? fCards.join("") : `<div class="muted">No policy violations or recreation risks detected.</div>`}
        <h4>Proposed Remediation (${req.remediation?.length || 0})</h4>
        ${rCards.length ? rCards.join("") : `<div class="muted">No remediation actions proposed.</div>`}
        <h4>Verification Checks (${req.verification?.length || 0})</h4>
        ${vCards.length ? vCards.join("") : `<div class="muted">No verification checks generated.</div>`}
      `;
    } else if (subtab === "records") {
      const recs = req.matched_records || [];
      bodyHtml = recs.length
        ? recs
            .map(
              (m) => `<div class="finding-card">
                <div class="detail-title">
                  <div><strong>${esc(m.system_id)}</strong> &middot; <code>${esc(m.resource_id)}</code></div>
                  <button class="btn btn-ghost btn-sm inspect-ev-btn" data-ev-id="${esc(m.provenance?.evidence_id || "")}" type="button">Inspect Source</button>
                </div>
                <div class="chip-list">
                  <span class="chip">Category: <code>${esc(m.category)}</code></span>
                  <span class="chip">State: <strong>${esc(m.state)}</strong></span>
                  <span class="chip">Treatment: <strong>${esc(m.treatment)}</strong></span>
                  <span class="chip">Evidence: <code>${esc(m.provenance?.evidence_id || "")}</code></span>
                </div>
                <div class="muted" style="margin-top:0.35rem;">Matched via: ${esc((m.provenance?.matched_identifiers || []).map((x) => `${x.field} → ${x.identifier_type}`).join(", ") || "-")}</div>
              </div>`
            )
            .join("")
        : `<div class="empty-state">No matched records for this request.</div>`;
    } else {
      const notes = req.uncertainty || [];
      bodyHtml = notes.length
        ? `<ul class="diag-list">${notes.map((n) => `<li class="diag-item warn">${esc(n)}</li>`).join("")}</ul>`
        : `<div class="empty-state">No uncertainty notes recorded.</div>`;
    }

    panel.innerHTML = `
      <div class="detail-header">
        <div class="detail-title">
          <h3><code>${esc(req.request_id)}</code> &middot; Subject <code>${esc(req.subject_id || "none")}</code></h3>
          <div>
            <span class="badge ${decClass}">${esc(req.decision)}</span>
            <span class="badge ${sevClass}">${esc(req.severity || "NONE")} (${req.risk_score || 0})</span>
          </div>
        </div>
        <div class="detail-meta-grid">
          <div class="meta-box"><div class="k">Audit Cutoff</div><div>${esc(req.audit_at || "-")}</div></div>
          <div class="meta-box"><div class="k">Requested At</div><div>${esc(req.requested_at || "-")}</div></div>
          <div class="meta-box"><div class="k">Authorization</div><div>${esc(req.authorization || "-")}</div></div>
          <div class="meta-box"><div class="k">Post-Audit Excluded</div><div>${req.excluded_post_audit_count || 0}</div></div>
        </div>
        ${req.request_text ? `<div class="quote-box">${esc(req.request_text)}</div>` : ""}
        ${idsHtml ? `<div class="chip-list">${idsHtml}</div>` : ""}
      </div>
      <div class="subtabs">
        <button class="subtab ${subtab === "findings" ? "active" : ""}" data-subtab="findings">Findings &amp; Actions (${req.findings?.length || 0})</button>
        <button class="subtab ${subtab === "records" ? "active" : ""}" data-subtab="records">Matched Records (${req.matched_records?.length || 0})</button>
        <button class="subtab ${subtab === "uncertainty" ? "active" : ""}" data-subtab="uncertainty">Uncertainty (${req.uncertainty?.length || 0})</button>
      </div>
      <div>${bodyHtml}</div>
    `;

    panel.querySelectorAll(".subtab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedDetailSubtab = btn.dataset.subtab;
        renderRequestDetail();
      });
    });
    panel.querySelectorAll(".inspect-ev-btn").forEach((btn) => {
      btn.addEventListener("click", () => openEvidenceModal(btn.dataset.evId));
    });
  }

  function renderManifestTable() {
    const sources = state.report?.manifest_summary?.sources || [];
    const q = $("evidenceSearch").value.trim().toLowerCase();
    const filtered = sources.filter((s) =>
      !q || `${s.evidence_id} ${s.system_id} ${s.path} ${s.format}`.toLowerCase().includes(q)
    );
    const tbody = $("manifestTable").querySelector("tbody");
    tbody.innerHTML = filtered.length
      ? filtered
          .map(
            (s) => `<tr class="clickable${s.evidence_id === state.selectedEvidenceId ? " selected" : ""}" data-ev-id="${esc(s.evidence_id)}">
              <td><code>${esc(s.evidence_id)}</code></td>
              <td>${esc(s.system_id)}</td>
              <td>${esc(s.format)}</td>
              <td>${s.record_count}</td>
              <td><span class="badge ${s.status === "ok" ? "badge-clear" : "badge-warn"}">${esc(s.status)}</span></td>
              <td class="muted">${esc(s.captured_at)}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No manifest sources match filter.</td></tr>`;

    tbody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.selectedEvidenceId = tr.dataset.evId;
        renderManifestTable();
        previewEvidenceInto(tr.dataset.evId, $("evidencePreviewPanel"));
      });
    });
  }

  async function previewEvidenceInto(evidenceId, container) {
    container.innerHTML = `<div class="empty-state">Loading preview for <code>${esc(evidenceId)}</code>...</div>`;
    try {
      const url = `/api/evidence/preview?workspace=${encodeURIComponent(state.activeWorkspace)}&evidence_id=${encodeURIComponent(evidenceId)}`;
      const data = await apiJson(url);
      let body = "";
      if (data.kind === "image") {
        body = `
          <img class="preview-image" src="${esc(data.image_url)}" alt="${esc(data.path)}" />
          <h4>Extracted OCR Text</h4>
          ${data.ocr_error ? `<div class="diag-item warn">OCR Error: ${esc(data.ocr_error)}</div>` : ""}
          <pre class="preview-code">${esc(data.ocr_text || "(No text detected)")}</pre>
        `;
      } else {
        body = `
          ${data.error ? `<div class="diag-item warn">${esc(data.error)}</div>` : ""}
          <pre class="preview-code">${esc(data.content || "(Empty file)")}</pre>
          ${data.truncated ? `<div class="muted">Preview truncated to first 25,000 characters.</div>` : ""}
        `;
      }
      container.innerHTML = `
        <div class="panel-header">
          <div>
            <h3><code>${esc(data.evidence_id)}</code> &middot; ${esc(data.system_id)}</h3>
            <div class="muted">${esc(data.path)} (${data.size_bytes} bytes) &middot; Captured ${esc(data.captured_at || "-")}</div>
          </div>
        </div>
        ${body}
      `;
    } catch (err) {
      container.innerHTML = `<div class="diag-item err">Failed to load preview: ${esc(err.message)}</div>`;
    }
  }

  function openEvidenceModal(evidenceId) {
    $("modalTitle").textContent = `Evidence Preview — ${evidenceId}`;
    $("evidenceModal").hidden = false;
    previewEvidenceInto(evidenceId, $("modalBody"));
  }

  function seedSimulatorRules() {
    const unmapped = state.report?.analytics?.unmapped_categories || [];
    state.simRules = unmapped.length
      ? unmapped.map((cat) => ({ category: cat, required_action: "RETAIN", allowed_fields: "resource_id;subject_id;system_id;category" }))
      : [{ category: "customer_profile", required_action: "DELETE", allowed_fields: "" }];
    renderSimRules();
  }

  function renderSimRules() {
    const box = $("simRulesContainer");
    if (!state.simRules.length) {
      box.innerHTML = `<div class="empty-state">Add one or more policy rules to simulate their impact.</div>`;
      return;
    }
    box.innerHTML = state.simRules
      .map(
        (rule, idx) => `<div class="sim-rule-row" data-idx="${idx}">
          <input type="text" class="sim-cat" value="${esc(rule.category)}" placeholder="Category (e.g. unclassified)" />
          <select class="sim-act">
            ${["DELETE", "REDACT", "ANONYMIZE", "RETAIN"].map((a) => `<option value="${a}" ${rule.required_action === a ? "selected" : ""}>${a}</option>`).join("")}
          </select>
          <input type="text" class="sim-fields" value="${esc(rule.allowed_fields)}" placeholder="Allowed fields (semicolon-separated)" />
          <button type="button" class="btn btn-ghost btn-sm sim-remove">Remove</button>
        </div>`
      )
      .join("");
    box.querySelectorAll(".sim-rule-row").forEach((row) => {
      const idx = Number(row.dataset.idx);
      row.querySelector(".sim-cat").addEventListener("input", (e) => (state.simRules[idx].category = e.target.value));
      row.querySelector(".sim-act").addEventListener("change", (e) => (state.simRules[idx].required_action = e.target.value));
      row.querySelector(".sim-fields").addEventListener("input", (e) => (state.simRules[idx].allowed_fields = e.target.value));
      row.querySelector(".sim-remove").addEventListener("click", () => {
        state.simRules.splice(idx, 1);
        renderSimRules();
      });
    });
  }

  async function runSimulation() {
    const panel = $("simResultsPanel");
    panel.style.display = "block";
    panel.innerHTML = `<div class="empty-state">Running policy simulation...</div>`;
    try {
      const data = await apiJson("/api/policy/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace: state.activeWorkspace, rules: state.simRules }),
      });
      const b = data.baseline_summary;
      const sim = data.simulated_summary;
      const d = data.diff;
      const deltaBadge = (val) => (val === 0 ? "0" : val > 0 ? `+${val}` : String(val));
      panel.innerHTML = `
        <div class="panel-header">
          <h2>Simulation Results</h2>
          <span class="badge badge-low">${d.changed_count} request(s) changed</span>
        </div>
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">Action Required</div><div class="kpi-value">${sim.action_required}</div><div class="kpi-sub">Baseline ${b.action_required} (${deltaBadge(d.summary_delta.action_required)})</div></div>
          <div class="kpi-card"><div class="kpi-label">Indeterminate</div><div class="kpi-value">${sim.indeterminate}</div><div class="kpi-sub">Baseline ${b.indeterminate} (${deltaBadge(d.summary_delta.indeterminate)})</div></div>
          <div class="kpi-card"><div class="kpi-label">Clear</div><div class="kpi-value">${sim.clear}</div><div class="kpi-sub">Baseline ${b.clear} (${deltaBadge(d.summary_delta.clear)})</div></div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Request</th><th>Subject</th><th>Decision Transition</th><th>Findings Delta</th></tr></thead>
            <tbody>
              ${d.transitions.slice(0, 100).map((t) => `<tr>
                <td><code>${esc(t.request_id)}</code></td>
                <td><code>${esc(t.subject_id || "-")}</code></td>
                <td><span class="badge badge-muted">${esc(t.from_decision)}</span> &rarr; <span class="badge badge-${esc(t.to_decision.toLowerCase())}">${esc(t.to_decision)}</span></td>
                <td>${t.from_findings} &rarr; ${t.to_findings} (${deltaBadge(t.finding_delta)})</td>
              </tr>`).join("") || `<tr><td colspan="4" class="muted">No request decisions changed under these rules.</td></tr>`}
            </tbody>
          </table>
        </div>
      `;
    } catch (err) {
      panel.innerHTML = `<div class="diag-item err">Simulation failed: ${esc(err.message)}</div>`;
    }
  }

  async function loadValidation() {
    if (!state.activeWorkspace) return;
    const panel = $("validationPanel");
    panel.innerHTML = `<div class="muted">Validating workspace...</div>`;
    try {
      const data = await apiJson(`/api/validate?workspace=${encodeURIComponent(state.activeWorkspace)}`);
      const st = data.stats || {};
      const items = [
        `<div class="diag-item ${data.valid ? "ok" : "err"}"><strong>Status:</strong> ${data.valid ? "Valid workspace structure" : "Validation errors found"}</div>`,
        ...(data.errors || []).map((e) => `<div class="diag-item err">Error: ${esc(e)}</div>`),
        ...(data.warnings || []).map((w) => `<div class="diag-item warn">Warning: ${esc(w)}</div>`),
      ];
      panel.innerHTML = `
        <div class="breakdown-grid">
          <div class="mini-stat"><div class="name">Requests</div><div class="num">${st.requests ?? 0}</div></div>
          <div class="mini-stat"><div class="name">Identities</div><div class="num">${st.identities ?? 0}</div></div>
          <div class="mini-stat"><div class="name">Policies</div><div class="num">${st.policies ?? 0}</div></div>
          <div class="mini-stat"><div class="name">Manifest Sources</div><div class="num">${st.manifest_sources ?? 0}</div></div>
        </div>
        <div class="diag-list">${items.join("")}</div>
      `;
    } catch (err) {
      panel.innerHTML = `<div class="diag-item err">Validation failed: ${esc(err.message)}</div>`;
    }
  }

  async function runReportDiff() {
    const file = $("diffFileInput").files[0];
    if (!file) {
      alert("Select a baseline JSON report file first.");
      return;
    }
    const panel = $("diffResultsPanel");
    panel.innerHTML = `<div class="muted">Comparing reports...</div>`;
    try {
      const baseline = JSON.parse(await file.text());
      const diff = await apiJson("/api/diff", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ baseline }),
      });
      const delta = diff.summary_delta;
      const fmt = (n) => (n > 0 ? `+${n}` : String(n));
      panel.innerHTML = `
        <div class="diag-item ok"><strong>Changed requests:</strong> ${diff.changed_count} (Clear ${fmt(delta.clear)}, Action Required ${fmt(delta.action_required)}, Indeterminate ${fmt(delta.indeterminate)})</div>
        <div class="table-wrap" style="margin-top:0.75rem;">
          <table>
            <thead><tr><th>Request</th><th>Transition</th><th>Findings</th></tr></thead>
            <tbody>
              ${diff.transitions.slice(0, 100).map((t) => `<tr>
                <td><code>${esc(t.request_id)}</code></td>
                <td>${esc(t.from_decision)} &rarr; ${esc(t.to_decision)}</td>
                <td>${t.from_findings} &rarr; ${t.to_findings}</td>
              </tr>`).join("") || `<tr><td colspan="3" class="muted">Reports are identical.</td></tr>`}
            </tbody>
          </table>
        </div>
      `;
    } catch (err) {
      panel.innerHTML = `<div class="diag-item err">Diff failed: ${esc(err.message)}</div>`;
    }
  }

  function bindEvents() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    $("runAuditBtn").addEventListener("click", () => {
      const custom = $("customWorkspaceInput").value.trim();
      const target = custom || $("workspaceSelect").value;
      if (target) runAudit(target);
    });
    $("workspaceSelect").addEventListener("change", (e) => {
      $("customWorkspaceInput").value = "";
      runAudit(e.target.value);
    });

    $("exportJsonBtn").addEventListener("click", () => (window.location.href = "/api/export/json"));
    $("exportCsvBtn").addEventListener("click", () => (window.location.href = "/api/export/csv"));
    $("exportHtmlBtn").addEventListener("click", () => (window.location.href = "/api/export/html"));

    ["reqSearch", "reqDecisionFilter", "reqSeverityFilter", "reqSystemFilter", "reqFindingFilter", "reqSort"].forEach((id) => {
      $(id).addEventListener("input", applyRequestFilters);
      $(id).addEventListener("change", applyRequestFilters);
    });
    $("clearFiltersBtn").addEventListener("click", () => {
      $("reqSearch").value = "";
      $("reqDecisionFilter").value = "";
      $("reqSeverityFilter").value = "";
      $("reqSystemFilter").value = "";
      $("reqFindingFilter").value = "";
      $("reqSort").value = "risk_desc";
      applyRequestFilters();
    });

    $("prevPageBtn").addEventListener("click", () => { state.page -= 1; renderRequestsTable(); });
    $("nextPageBtn").addEventListener("click", () => { state.page += 1; renderRequestsTable(); });
    $("evidenceSearch").addEventListener("input", renderManifestTable);

    $("addSimRuleBtn").addEventListener("click", () => {
      state.simRules.push({ category: "", required_action: "DELETE", allowed_fields: "" });
      renderSimRules();
    });
    $("runSimBtn").addEventListener("click", runSimulation);
    $("revalidateBtn").addEventListener("click", loadValidation);
    $("runDiffBtn").addEventListener("click", runReportDiff);

    $("closeModalBtn").addEventListener("click", () => ($("evidenceModal").hidden = true));
    document.querySelector(".modal-backdrop").addEventListener("click", () => ($("evidenceModal").hidden = true));
  }

  async function boot() {
    initTheme();
    bindEvents();
    await loadWorkspacesAndHealth();
    await loadInitialAudit();
    await loadValidation();
  }

  boot();
})();
