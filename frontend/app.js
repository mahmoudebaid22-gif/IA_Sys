(() => {
  let token = sessionStorage.getItem("ia_jwt") || "";
  let currentLang = "ar";
  let currentUser = null;

  const I18N = {
    ar: {
      title: "منصة المراجعة الداخلية — Enterprise Portal",
      langBtn: "English",
      logout: "تسجيل الخروج",
      loginHeading: "تسجيل الدخول المؤسسي",
      loginBtn: "دخول",
      tabAudits: "المراجعات",
      tabPlans: "خطط التوزيع",
      tabChecklists: "قوائم الفحص",
      tabCapa: "الإجراءات التصحيحية (CAPA)",
      tabFiles: "الأدلة والمرفقات",
      tabUsers: "المستخدمون",
      tabEvents: "سجل التدقيق",
      mgmtReview: "تقرير مراجعة الإدارة (A4)",
      exportCsv: "تصدير CSV",
      kpis: ["إجمالي الخطط", "الخطط المعتمدة", "إجمالي المراجعات", "المراجعات المغلقة", "CAPA مفتوحة", "نسبة الإنجاز %"],
    },
    en: {
      title: "Internal Audit Platform — Enterprise Portal",
      langBtn: "العربية",
      logout: "Logout",
      loginHeading: "Enterprise Sign In",
      loginBtn: "Sign In",
      tabAudits: "Audits",
      tabPlans: "Audit Plans",
      tabChecklists: "Checklists",
      tabCapa: "CAPA Actions",
      tabFiles: "Evidence Files",
      tabUsers: "Users",
      tabEvents: "Audit Log",
      mgmtReview: "Management Review (A4)",
      exportCsv: "Export CSV",
      kpis: ["Total Plans", "Approved Plans", "Total Audits", "Closed Audits", "Open CAPAs", "Completion %"],
    },
  };

  const $ = (id) => document.getElementById(id);

  function showMsg(text, isError = false) {
    const box = $("global-msg");
    box.textContent = text;
    box.className = "msg " + (isError ? "msg-err" : "msg-ok");
    box.classList.remove("hidden");
  }

  function clearMsg() {
    $("global-msg").classList.add("hidden");
  }

  async function apiFetch(path, options = {}, isFormData = false) {
    const headers = Object.assign({}, options.headers || {});
    if (!isFormData && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    if (token) headers["Authorization"] = "Bearer " + token;
    const resp = await fetch(path, Object.assign({}, options, { headers }));
    if (resp.status === 401) {
      token = "";
      sessionStorage.removeItem("ia_jwt");
      showLogin();
      throw new Error("Unauthorized / Session expired");
    }
    if (!resp.ok) {
      let detail = resp.statusText;
      try {
        const j = await resp.json();
        detail = j.detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return resp;
  }

  function applyLang() {
    const t = I18N[currentLang];
    document.documentElement.lang = currentLang;
    document.documentElement.dir = currentLang === "ar" ? "rtl" : "ltr";
    $("app-title").textContent = t.title;
    $("lang-toggle").textContent = t.langBtn;
    $("logout-btn").textContent = t.logout;
    $("login-heading").textContent = t.loginHeading;
    $("login-submit").textContent = t.loginBtn;
    $("tab-audits").textContent = t.tabAudits;
    $("tab-plans").textContent = t.tabPlans;
    $("tab-checklists").textContent = t.tabChecklists;
    $("tab-capa").textContent = t.tabCapa;
    $("tab-files").textContent = t.tabFiles;
    $("tab-users").textContent = t.tabUsers;
    $("tab-events").textContent = t.tabEvents;
    $("mgmt-review-btn").textContent = t.mgmtReview;
    $("export-csv-btn").textContent = t.exportCsv;
  }

  function showLogin() {
    $("login-view").classList.remove("hidden");
    $("portal-view").classList.add("hidden");
    $("logout-btn").classList.add("hidden");
    $("user-badge").classList.add("hidden");
  }

  function showPortal() {
    $("login-view").classList.add("hidden");
    $("portal-view").classList.remove("hidden");
    $("logout-btn").classList.remove("hidden");
    $("user-badge").classList.remove("hidden");
  }

  function cell(text) {
    const td = document.createElement("td");
    td.textContent = String(text ?? "");
    return td;
  }

  function fillSelect(selEl, items, valKey, labelFn) {
    selEl.innerHTML = "";
    items.forEach((it) => {
      const opt = document.createElement("option");
      opt.value = String(it[valKey]);
      opt.textContent = labelFn(it);
      selEl.appendChild(opt);
    });
  }

  async function loadMasterDropdowns() {
    const [facs, depts] = await Promise.all([
      (await apiFetch("/api/v1/factories")).json(),
      (await apiFetch("/api/v1/departments")).json(),
    ]);
    fillSelect($("audit-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("plan-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("file-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("tpl-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("u-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("audit-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("file-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("tpl-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("u-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
  }

  async function loadDashboard() {
    clearMsg();
    const me = await (await apiFetch("/api/v1/me")).json();
    currentUser = me;
    $("user-badge").textContent = `${me.display_name} (${me.role_key})`;
    showPortal();

    const kpis = await (await apiFetch("/api/v1/reports/kpis")).json();
    const labels = I18N[currentLang].kpis;
    const vals = [
      kpis.total_plans,
      kpis.approved_plans,
      kpis.total_audits,
      kpis.closed_audits,
      kpis.open_capas,
      `${kpis.audit_completion_pct}%`,
    ];
    const grid = $("kpi-grid");
    grid.innerHTML = "";
    labels.forEach((lbl, i) => {
      const box = document.createElement("div");
      box.className = "kpi-box";
      const l = document.createElement("div");
      l.className = "kpi-label";
      l.textContent = lbl;
      const v = document.createElement("div");
      v.className = "kpi-val";
      v.textContent = String(vals[i]);
      box.append(l, v);
      grid.appendChild(box);
    });

    await loadMasterDropdowns();
    await Promise.all([loadAudits(), loadPlans(), loadChecklists(), loadCapas(), loadFiles(), loadUsers(), loadEvents()]);
  }

  async function openPrintableHtml(urlPath) {
    try {
      const resp = await apiFetch(urlPath);
      const blob = new Blob([await resp.text()], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
    } catch (e) { showMsg(e.message, true); }
  }

  async function loadAudits() {
    const rows = await (await apiFetch("/api/v1/audits")).json();
    fillSelect($("capa-audit-id"), rows, "id", (a) => `#${a.id} — ${a.audit_number}`);
    fillSelect($("resp-audit-id"), rows, "id", (a) => `#${a.id} — ${a.audit_number}`);
    const tb = $("audits-tbody");
    tb.innerHTML = "";
    rows.forEach((a) => {
      const tr = document.createElement("tr");
      tr.append(cell(a.id), cell(a.audit_number), cell(a.factory_id), cell(a.department_id), cell(a.status), cell(`v${a.version}`));
      const actTd = document.createElement("td");
      actTd.style.display = "flex";
      actTd.style.gap = "6px";
      actTd.style.flexWrap = "wrap";

      if (a.status !== "CLOSED") {
        const signBtn = document.createElement("button");
        signBtn.className = "btn btn-sec";
        signBtn.textContent = "Sign";
        signBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/audits/${a.id}/signatures`, {
              method: "POST",
              body: JSON.stringify({ form_code: "IMP-IA-F04", role_key: currentUser.role_key === "auditee" ? "auditee" : "auditor" }),
            });
            showMsg(`Signed audit #${a.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(signBtn);

        const closeBtn = document.createElement("button");
        closeBtn.className = "btn btn-ok";
        closeBtn.textContent = "Close";
        closeBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/audits/${a.id}/close`, { method: "POST" });
            showMsg(`Closed audit #${a.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(closeBtn);
      } else {
        const reopenBtn = document.createElement("button");
        reopenBtn.className = "btn btn-warn";
        reopenBtn.textContent = "Reopen";
        reopenBtn.onclick = async () => {
          const reason = window.prompt("سبب إعادة الفتح (5 أحرف على الأقل):");
          if (!reason) return;
          try {
            await apiFetch(`/api/v1/audits/${a.id}/reopen`, {
              method: "POST",
              body: JSON.stringify({ reason }),
            });
            showMsg(`Reopened audit #${a.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(reopenBtn);
      }

      ["F02", "F03", "F04"].forEach((code) => {
        const printBtn = document.createElement("button");
        printBtn.className = "btn";
        printBtn.textContent = code;
        printBtn.onclick = () => openPrintableHtml(`/api/v1/reports/audits/${a.id}/print?form=${code}`);
        actTd.appendChild(printBtn);
      });

      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function loadPlans() {
    const rows = await (await apiFetch("/api/v1/audit-plans")).json();
    const tb = $("plans-tbody");
    tb.innerHTML = "";
    rows.forEach((p) => {
      const tr = document.createElement("tr");
      tr.append(cell(p.id), cell(p.factory_id), cell(p.year), cell(p.quarter), cell(p.status));
      const actTd = document.createElement("td");
      actTd.style.display = "flex";
      actTd.style.gap = "6px";
      if (p.status !== "APPROVED") {
        const appBtn = document.createElement("button");
        appBtn.className = "btn btn-ok";
        appBtn.textContent = "Approve";
        appBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/audit-plans/${p.id}/approve`, { method: "POST" });
            showMsg(`Approved plan #${p.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(appBtn);
      }
      const f01Btn = document.createElement("button");
      f01Btn.className = "btn";
      f01Btn.textContent = "F01 A4";
      f01Btn.onclick = () => openPrintableHtml(`/api/v1/reports/plans/${p.id}/print`);
      actTd.appendChild(f01Btn);
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function loadCapas() {
    const rows = await (await apiFetch("/api/v1/capa-actions")).json();
    const tb = $("capa-tbody");
    tb.innerHTML = "";
    rows.forEach((c) => {
      const tr = document.createElement("tr");
      tr.append(cell(c.id), cell(c.action_number), cell(c.audit_id), cell(c.description), cell(c.status));
      const actTd = document.createElement("td");
      actTd.style.display = "flex";
      actTd.style.gap = "6px";
      if (c.status !== "CLOSED" && c.status !== "CANCELLED") {
        const closeBtn = document.createElement("button");
        closeBtn.className = "btn btn-ok";
        closeBtn.textContent = "Close CAPA";
        closeBtn.onclick = async () => {
          const rootCause = window.prompt("السبب الجذري (Root Cause):", c.root_cause || "");
          if (!rootCause || !rootCause.trim()) return;
          const correctiveAction = window.prompt("الإجراء التصحيحي (Corrective Action):", c.corrective_action || "");
          if (!correctiveAction || !correctiveAction.trim()) return;
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}`, {
              method: "PATCH",
              body: JSON.stringify({
                root_cause: rootCause.trim(),
                corrective_action: correctiveAction.trim(),
                status: "CLOSED",
              }),
            });
            showMsg(`Closed CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(closeBtn);

        const cancelBtn = document.createElement("button");
        cancelBtn.className = "btn btn-warn";
        cancelBtn.textContent = "Cancel";
        cancelBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}`, {
              method: "PATCH",
              body: JSON.stringify({ status: "CANCELLED" }),
            });
            showMsg(`Cancelled CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(cancelBtn);
      }
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function loadFiles() {
    const rows = await (await apiFetch("/api/v1/files")).json();
    const tb = $("files-tbody");
    tb.innerHTML = "";
    rows.forEach((f) => {
      const tr = document.createElement("tr");
      tr.append(cell(f.id), cell(f.original_name), cell(f.content_type), cell(f.size_bytes), cell(`${f.sha256_checksum.slice(0, 12)}...`));
      const dlTd = document.createElement("td");
      const dlBtn = document.createElement("button");
      dlBtn.className = "btn btn-sec";
      dlBtn.textContent = "Download";
      dlBtn.onclick = async () => {
        try {
          const resp = await apiFetch(`/api/v1/files/${f.id}/download`);
          const blob = await resp.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = f.original_name;
          a.click();
          URL.revokeObjectURL(url);
        } catch (e) { showMsg(e.message, true); }
      };
      dlTd.appendChild(dlBtn);
      tr.appendChild(dlTd);
      tb.appendChild(tr);
    });
  }

  async function loadChecklists() {
    const tpls = await (await apiFetch("/api/v1/checklist-templates")).json();
    const allItems = [];
    tpls.forEach((t) => (t.items || []).forEach((it) => allItems.push({ id: it.id, label: `[${t.title}] ${it.clause_ref} — ${it.question}` })));
    fillSelect($("resp-item-id"), allItems, "id", (x) => x.label);
    await loadAuditResponses();
  }

  async function loadAuditResponses() {
    const aid = $("resp-audit-id").value;
    const tb = $("responses-tbody");
    tb.innerHTML = "";
    if (!aid) return;
    try {
      const rows = await (await apiFetch(`/api/v1/audits/${aid}/checklist-responses`)).json();
      rows.forEach((r) => {
        const tr = document.createElement("tr");
        tr.append(cell(r.checklist_item_id), cell(r.result), cell(r.evidence_note), cell(r.action_number));
        tb.appendChild(tr);
      });
    } catch (_) {}
  }

  async function loadUsers() {
    const tb = $("users-tbody");
    tb.innerHTML = "";
    try {
      const rows = await (await apiFetch("/api/v1/users")).json();
      rows.forEach((u) => {
        const tr = document.createElement("tr");
        tr.append(cell(u.id), cell(u.username), cell(u.display_name), cell(u.role_key), cell(u.scope_mode), cell(u.is_active ? "Active" : "Disabled"));
        const td = document.createElement("td");
        const toggleBtn = document.createElement("button");
        toggleBtn.className = u.is_active ? "btn btn-warn" : "btn btn-ok";
        toggleBtn.textContent = u.is_active ? "Disable" : "Enable";
        toggleBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/users/${u.id}`, {
              method: "PATCH",
              body: JSON.stringify({ is_active: !u.is_active }),
            });
            showMsg(`Updated user #${u.id}`);
            await loadUsers();
          } catch (e) { showMsg(e.message, true); }
        };
        td.appendChild(toggleBtn);
        tr.appendChild(td);
        tb.appendChild(tr);
      });
    } catch (_) {
      const tr = document.createElement("tr");
      const td = cell("Admin permission required (user.manage)");
      td.colSpan = 7;
      tr.appendChild(td);
      tb.appendChild(tr);
    }
  }

  async function loadEvents() {
    const tb = $("events-tbody");
    tb.innerHTML = "";
    const obTb = $("outbox-tbody");
    obTb.innerHTML = "";
    try {
      const [rows, outboxRows] = await Promise.all([
        (await apiFetch("/api/v1/audit-events?limit=30")).json(),
        (await apiFetch("/api/v1/audit-events/outbox?limit=30")).json(),
      ]);
      rows.forEach((e) => {
        const tr = document.createElement("tr");
        tr.append(cell(e.id), cell(e.action), cell(e.entity_type), cell(e.entity_id), cell(e.occurred_at));
        tb.appendChild(tr);
      });
      outboxRows.forEach((o) => {
        const tr = document.createElement("tr");
        tr.append(cell(o.id), cell(o.event_type), cell(o.recipient_email), cell(o.subject), cell(o.status), cell(o.attempts));
        obTb.appendChild(tr);
      });
    } catch (_) {
      const tr = document.createElement("tr");
      const td = cell("Admin permission required (audit_log.view)");
      td.colSpan = 5;
      tr.appendChild(td);
      tb.appendChild(tr);
    }
  }

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearMsg();
    try {
      const resp = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          organization_id: Number($("org-id").value),
          username: $("username").value.trim(),
          password: $("password").value,
        }),
      });
      if (!resp.ok) throw new Error("Invalid credentials");
      const data = await resp.json();
      token = data.access_token;
      sessionStorage.setItem("ia_jwt", token);
      await loadDashboard();
    } catch (err) {
      showMsg(err.message, true);
    }
  });

  $("create-plan-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/audit-plans", {
        method: "POST",
        body: JSON.stringify({
          factory_id: Number($("plan-factory").value),
          year: Number($("plan-year").value),
          quarter: $("plan-quarter").value,
        }),
      });
      showMsg("Plan created successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("create-audit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/audits", {
        method: "POST",
        body: JSON.stringify({
          factory_id: Number($("audit-factory").value),
          department_id: Number($("audit-dept").value),
          audit_number: $("audit-num").value.trim(),
          summary_notes: $("audit-notes").value.trim(),
        }),
      });
      $("audit-num").value = "";
      $("audit-notes").value = "";
      showMsg("Audit created successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("create-capa-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/capa-actions", {
        method: "POST",
        body: JSON.stringify({
          audit_id: Number($("capa-audit-id").value),
          action_number: $("capa-num").value.trim(),
          description: $("capa-desc").value.trim(),
        }),
      });
      $("capa-num").value = "";
      $("capa-desc").value = "";
      showMsg("CAPA recorded successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("upload-file-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fileInput = $("file-input");
    if (!fileInput.files || !fileInput.files.length) return;
    const fd = new FormData();
    fd.append("factory_id", $("file-factory").value);
    if ($("file-dept").value) fd.append("department_id", $("file-dept").value);
    fd.append("entity_type", "capa");
    fd.append("entity_id", $("file-entity-id").value.trim() || "1");
    fd.append("file", fileInput.files[0]);
    try {
      await apiFetch("/api/v1/files/upload", { method: "POST", body: fd }, true);
      fileInput.value = "";
      showMsg("Evidence file uploaded securely");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("logout-btn").addEventListener("click", async () => {
    try { await apiFetch("/api/v1/auth/logout", { method: "POST" }); } catch (_) {}
    token = "";
    sessionStorage.removeItem("ia_jwt");
    showLogin();
  });

  $("lang-toggle").addEventListener("click", () => {
    currentLang = currentLang === "ar" ? "en" : "ar";
    applyLang();
    if (token) loadDashboard().catch(() => {});
  });

  $("resp-audit-id").addEventListener("change", () => { loadAuditResponses(); });

  $("create-template-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/checklist-templates", {
        method: "POST",
        body: JSON.stringify({
          factory_id: Number($("tpl-factory").value),
          department_id: Number($("tpl-dept").value),
          title: $("tpl-title").value.trim(),
          items: [{ clause_ref: $("tpl-clause").value.trim(), question: $("tpl-question").value.trim(), sort_order: 1 }],
        }),
      });
      $("tpl-title").value = "";
      $("tpl-clause").value = "";
      $("tpl-question").value = "";
      showMsg("Checklist template created");
      await loadChecklists();
    } catch (err) { showMsg(err.message, true); }
  });

  $("save-response-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const aid = $("resp-audit-id").value;
    try {
      await apiFetch(`/api/v1/audits/${aid}/checklist-responses`, {
        method: "POST",
        body: JSON.stringify({
          checklist_item_id: Number($("resp-item-id").value),
          result: $("resp-result").value,
          evidence_note: $("resp-evidence").value.trim(),
          action_number: $("resp-action").value.trim(),
        }),
      });
      $("resp-evidence").value = "";
      $("resp-action").value = "";
      showMsg("Checklist response saved");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("create-user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const mode = $("u-scope-mode").value;
    const scopes = [];
    if (mode === "factories" && $("u-factory").value) {
      scopes.push({ factory_id: Number($("u-factory").value) });
    } else if (mode === "factory_dept" && $("u-factory").value && $("u-dept").value) {
      scopes.push({ factory_id: Number($("u-factory").value), department_id: Number($("u-dept").value) });
    }
    try {
      await apiFetch("/api/v1/users", {
        method: "POST",
        body: JSON.stringify({
          username: $("u-username").value.trim(),
          display_name: $("u-display").value.trim(),
          email: $("u-email").value.trim(),
          role_key: $("u-role").value,
          scope_mode: mode,
          password: $("u-password").value,
          scopes,
        }),
      });
      $("u-username").value = "";
      $("u-display").value = "";
      $("u-email").value = "";
      $("u-password").value = "";
      showMsg("User created successfully");
      await loadUsers();
    } catch (err) { showMsg(err.message, true); }
  });

  $("mgmt-review-btn").addEventListener("click", () => { openPrintableHtml("/api/v1/reports/management-review/print"); });

  $("export-csv-btn").addEventListener("click", async () => {
    try {
      const resp = await apiFetch("/api/v1/reports/audits-export.csv");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "audits_export.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { showMsg(e.message, true); }
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      ["audits", "plans", "checklists", "capa", "files", "users", "events"].forEach((name) => {
        $(`panel-${name}`).classList.toggle("hidden", name !== btn.dataset.tab);
      });
    });
  });

  applyLang();
  if (token) {
    loadDashboard().catch(() => showLogin());
  } else {
    showLogin();
  }
})();
