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
      tabCapa: "الإجراءات التصحيحية (CAPA)",
      tabEvents: "سجل التدقيق",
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
      tabCapa: "CAPA Actions",
      tabEvents: "Audit Log",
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

  async function apiFetch(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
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
    $("tab-capa").textContent = t.tabCapa;
    $("tab-events").textContent = t.tabEvents;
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

    await Promise.all([loadAudits(), loadPlans(), loadCapas(), loadEvents()]);
  }

  async function loadAudits() {
    const rows = await (await apiFetch("/api/v1/audits")).json();
    const tb = $("audits-tbody");
    tb.innerHTML = "";
    rows.forEach((a) => {
      const tr = document.createElement("tr");
      tr.append(cell(a.id), cell(a.audit_number), cell(a.factory_id), cell(a.department_id), cell(a.status), cell(`v${a.version}`));
      const actTd = document.createElement("td");
      if (a.status !== "CLOSED") {
        const signBtn = document.createElement("button");
        signBtn.className = "btn btn-sec";
        signBtn.textContent = "Sign F04";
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
      }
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
      tb.appendChild(tr);
    });
  }

  async function loadEvents() {
    const tb = $("events-tbody");
    tb.innerHTML = "";
    try {
      const rows = await (await apiFetch("/api/v1/audit-events?limit=30")).json();
      rows.forEach((e) => {
        const tr = document.createElement("tr");
        tr.append(cell(e.id), cell(e.action), cell(e.entity_type), cell(e.entity_id), cell(e.occurred_at));
        tb.appendChild(tr);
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
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      ["audits", "plans", "capa", "events"].forEach((name) => {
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
