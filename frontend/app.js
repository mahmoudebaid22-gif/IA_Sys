(() => {
  let token = sessionStorage.getItem("ia_jwt") || "";
  let currentLang = "ar";
  let currentUser = null;
  let cachedFactories = [];
  let cachedDepartments = [];
  let cachedRefDocs = [];
  let cachedTemplates = [];
  let cachedAudits = [];
  let cachedCapas = [];
  let cachedUsers = [];
  let activePlanForItems = null;
  let activeCapaForItems = null;
  let activeExecAudit = null;
  let activeExecSigs = [];
  let activeAuditorForCerts = null;
  let lastDashboardData = null;
  let dashCharts = {};

  const MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
  const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const I18N = {
    ar: {
      title: "منصة المراجعة الداخلية — Enterprise Portal",
      langBtn: "English",
      logout: "تسجيل الخروج",
      loginHeading: "تسجيل الدخول المؤسسي",
      loginBtn: "دخول",
      tabDashboard: "لوحة المؤشرات",
      tabMaster: "البيانات المرجعية",
      tabAudits: "المراجعات",
      tabPlans: "خطط التوزيع",
      tabChecklists: "قوائم الفحص",
      tabCapa: "الإجراءات التصحيحية (CAPA)",
      tabQualifications: "تأهيل المراجعين",
      tabFiles: "الأدلة والمرفقات",
      tabUsers: "المستخدمون",
      tabEvents: "سجل التدقيق",
      mgmtReview: "تقرير مراجعة الإدارة (A4)",
      exportCsv: "تصدير CSV",
      allLabel: "الكل",
      kpis: ["إجمالي الخطط", "الخطط المعتمدة", "إجمالي المراجعات", "المراجعات المغلقة", "CAPA مفتوحة", "بانتظار التحقق (VoE)", "نسبة الإنجاز %"],
      dashKpis: ["معدل إغلاق الخطة", "مؤشر المطابقة الفنية", "حالات عدم المطابقة & CAPA", "اعتماد الخطط الربعية", "اكتمال التوقيعات الرقمية"],
    },
    en: {
      title: "Internal Audit Platform — Enterprise Portal",
      langBtn: "العربية",
      logout: "Logout",
      loginHeading: "Enterprise Sign In",
      loginBtn: "Sign In",
      tabDashboard: "Executive Dashboard",
      tabMaster: "Master Data",
      tabAudits: "Audits",
      tabPlans: "Audit Plans",
      tabChecklists: "Checklists",
      tabCapa: "CAPA Actions",
      tabQualifications: "Auditor Qualifications",
      tabFiles: "Evidence Files",
      tabUsers: "Users",
      tabEvents: "Audit Log",
      mgmtReview: "Management Review (A4)",
      exportCsv: "Export CSV",
      allLabel: "All",
      kpis: ["Total Plans", "Approved Plans", "Total Audits", "Closed Audits", "Open CAPAs", "Pending VoE", "Completion %"],
      dashKpis: ["Audit Closure Rate", "ISO Compliance Rate", "Non-Conformities & CAPA", "Approved Plans", "Digital Signatures"],
    },
  };

  const $ = (id) => document.getElementById(id);

  function bidiEl(text) {
    const b = document.createElement("bdi");
    b.dir = "ltr";
    b.className = "bidi-ltr";
    b.textContent = String(text ?? "");
    return b;
  }

  function fmtFraction(done, total) {
    return bidiEl(`${done} / ${total}`);
  }

  function fmtPct(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
      return { isNA: true, text: "—", el: null };
    }
    const txt = `${val}%`;
    return { isNA: false, text: txt, el: bidiEl(txt) };
  }

  function appendParts(container, parts) {
    parts.forEach((p) => {
      if (p === null || p === undefined) return;
      if (typeof p === "string" || typeof p === "number") {
        container.appendChild(document.createTextNode(String(p)));
      } else {
        container.appendChild(p);
      }
    });
  }

  function showMsgParts(parts, isError = false) {
    const isLoginVisible = !$("login-view").classList.contains("hidden");
    const target = isLoginVisible && $("login-msg-slot") ? $("login-msg-slot") : $("global-msg");
    target.textContent = "";
    appendParts(target, parts);
    target.className = "msg " + (isError ? "msg-err" : "msg-ok");
    target.classList.remove("hidden");
  }

  function showMsg(text, isError = false) {
    showMsgParts([String(text ?? "")], isError);
  }

  function clearMsg() {
    $("global-msg").classList.add("hidden");
    if ($("login-msg-slot")) $("login-msg-slot").classList.add("hidden");
  }

  let currentTheme = localStorage.getItem("ia_theme") || "light";
  function applyTheme() {
    document.documentElement.classList.toggle("dark", currentTheme === "dark");
    const btn = $("theme-toggle");
    if (btn) {
      btn.textContent = currentTheme === "dark"
        ? (currentLang === "ar" ? "☀️ الوضع المضيء" : "☀️ Light Mode")
        : (currentLang === "ar" ? "🌙 الوضع المظلم" : "🌙 Dark Mode");
    }
    if (lastDashboardData) renderExecutiveCharts(lastDashboardData);
  }

  const TAB_HEADERS = {
    dashboard: { ar: ["لوحة المؤشرات التنفيذية والتحليلية", "Executive Analytics & KPIs"], en: ["Executive Analytics Dashboard", "Executive Analytics & KPIs"] },
    plans: { ar: ["خطط التوزيع الربعية والجدول التفصيلي", "Quarterly Audit Plans (F01)"], en: ["Quarterly Audit Plans & Schedule", "Audit Plans (F01)"] },
    audits: { ar: ["المراجعات وشاشة التنفيذ الموحّدة", "Audit Execution & Signatures"], en: ["Audits & Unified Execution", "Execution & Signatures"] },
    checklists: { ar: ["قوالب وبنود قوائم الفحص الميداني", "ISO 9001 Checklists"], en: ["Checklist Templates & Items", "ISO 9001 Checklists"] },
    capa: { ar: ["سجل الإجراءات التصحيحية والتحقق من الفعالية", "CAPA & VoE Tracking"], en: ["Corrective Actions & VoE", "CAPA & VoE Tracking"] },
    qualifications: { ar: ["وحدة تأهيل المراجعين الداخليين والشهادات", "ISO 19011 Qualifications"], en: ["Auditor Qualifications & Certs", "ISO 19011 Qualifications"] },
    master: { ar: ["البيانات المرجعية (المصانع والإدارات والوثائق)", "Master Reference Data"], en: ["Master Data Management", "Master Reference Data"] },
    files: { ar: ["الأدلة والمرفقات الآمنة", "Secure Evidence Vault"], en: ["Evidence Files & Attachments", "Secure Evidence Vault"] },
    users: { ar: ["إدارة المستخدمين والأدوار والنطاق المؤسسي", "RBAC & Scope Governance"], en: ["Users, Roles & Scopes", "RBAC & Scope Governance"] },
    events: { ar: ["سجل التدقيق المركزي وصندوق الإشعارات", "Audit Trail & Outbox"], en: ["Central Audit Log & Outbox", "Audit Trail & Outbox"] },
  };

  function setTabLabel(id, text) {
    const el = $(id);
    if (!el) return;
    const sp = el.querySelector("span");
    if (sp) sp.textContent = text;
    else el.textContent = text;
  }

  // ---- Unified Enterprise Modal Dialog (replaces all native prompt/confirm) ----
  function openFormModal({
    title,
    subtitle = "",
    message = "",
    fields = [],
    submitText = "حفظ",
    cancelText = "إلغاء",
    submitClass = "btn",
  }) {
    return new Promise((resolve) => {
      const backdrop = $("app-modal-backdrop");
      const titleEl = $("app-modal-title");
      const subEl = $("app-modal-subtitle");
      const msgEl = $("app-modal-message");
      const errEl = $("app-modal-error");
      const fieldsEl = $("app-modal-fields");
      const formEl = $("app-modal-form");
      const cancelBtn = $("app-modal-cancel");
      const closeBtn = $("app-modal-close");
      const submitBtn = $("app-modal-submit");

      titleEl.textContent = title || "";
      if (subtitle) {
        subEl.textContent = subtitle;
        subEl.classList.remove("hidden");
      } else {
        subEl.textContent = "";
        subEl.classList.add("hidden");
      }
      if (message) {
        msgEl.textContent = message;
        msgEl.classList.remove("hidden");
      } else {
        msgEl.textContent = "";
        msgEl.classList.add("hidden");
      }
      errEl.textContent = "";
      errEl.classList.add("hidden");

      submitBtn.textContent = submitText;
      submitBtn.className = submitClass;
      cancelBtn.textContent = cancelText;

      fieldsEl.innerHTML = "";
      const inputs = {};
      fields.forEach((f, idx) => {
        const wrap = document.createElement("div");
        wrap.className = "modal-field";
        const lbl = document.createElement("label");
        const fid = `app-modal-input-${idx}`;
        lbl.htmlFor = fid;
        lbl.textContent = f.required ? `${f.label} *` : f.label;
        wrap.appendChild(lbl);

        let inp;
        if (f.type === "textarea") {
          inp = document.createElement("textarea");
          inp.value = f.value ?? "";
        } else if (f.type === "select") {
          inp = document.createElement("select");
          (f.options || []).forEach((opt) => {
            const o = document.createElement("option");
            o.value = opt.value;
            o.textContent = opt.label;
            if (String(opt.value) === String(f.value ?? "")) o.selected = true;
            inp.appendChild(o);
          });
        } else {
          inp = document.createElement("input");
          inp.type = f.type || "text";
          inp.value = f.value ?? "";
        }
        inp.id = fid;
        if (f.placeholder) inp.placeholder = f.placeholder;
        if (f.required) inp.required = true;
        wrap.appendChild(inp);

        if (f.hint) {
          const h = document.createElement("div");
          h.className = "modal-field-hint";
          h.textContent = f.hint;
          wrap.appendChild(h);
        }
        fieldsEl.appendChild(wrap);
        inputs[f.name] = { el: inp, cfg: f };
      });

      const cleanup = () => {
        backdrop.classList.add("hidden");
        formEl.onsubmit = null;
        cancelBtn.onclick = null;
        closeBtn.onclick = null;
        backdrop.onclick = null;
        document.removeEventListener("keydown", onKeyDown);
      };

      const finish = (val) => {
        cleanup();
        resolve(val);
      };

      const onKeyDown = (ev) => {
        if (ev.key === "Escape") finish(null);
      };

      cancelBtn.onclick = () => finish(null);
      closeBtn.onclick = () => finish(null);
      backdrop.onclick = (ev) => {
        if (ev.target === backdrop) finish(null);
      };
      document.addEventListener("keydown", onKeyDown);

      formEl.onsubmit = (ev) => {
        ev.preventDefault();
        errEl.classList.add("hidden");
        const result = {};
        for (const f of fields) {
          const raw = inputs[f.name].el.value;
          const val = typeof raw === "string" ? raw.trim() : raw;
          if (f.required && !val) {
            errEl.textContent = `الحقل "${f.label}" مطلوب.`;
            errEl.classList.remove("hidden");
            inputs[f.name].el.focus();
            return;
          }
          if (f.minLength && val.length < f.minLength) {
            errEl.textContent = `الحقل "${f.label}" يجب أن يحتوي على ${f.minLength} حرفاً على الأقل (الحالي: ${val.length}).`;
            errEl.classList.remove("hidden");
            inputs[f.name].el.focus();
            return;
          }
          result[f.name] = val;
        }
        finish(result);
      };

      backdrop.classList.remove("hidden");
      const firstField = fields.length ? inputs[fields[0].name].el : submitBtn;
      setTimeout(() => firstField.focus(), 20);
    });
  }

  async function openConfirmModal({
    title = "تأكيد الإجراء",
    message = "",
    confirmText = "تأكيد",
    cancelText = "إلغاء",
    confirmClass = "btn btn-err",
  }) {
    const res = await openFormModal({
      title,
      message,
      fields: [],
      submitText: confirmText,
      cancelText,
      submitClass: confirmClass,
    });
    return res !== null;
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
      const err = new Error(detail);
      err.status = resp.status;
      throw err;
    }
    return resp;
  }

  const ROLE_TO_SIGN_SLOT = {
    auditor: "auditor",
    auditee: "auditee",
    quality_manager: "qa_manager",
  };

  const SIGN_SLOT_LABELS_AR = {
    auditor: "المراجع الداخلي (Auditor)",
    auditee: "الجهة المراجع عليها (Auditee)",
    qa_manager: "مدير توكيد الجودة (QA Manager)",
  };

  function eligibleSignSlotForRole(roleKey) {
    const key = String(roleKey || "").toLowerCase().trim();
    return Object.prototype.hasOwnProperty.call(ROLE_TO_SIGN_SLOT, key)
      ? ROLE_TO_SIGN_SLOT[key]
      : null;
  }

  function initSigFormSelectLabels() {
    const sel = $("exec-sig-form-code");
    if (!sel) return;
    const labels = {
      "IMP-IA-F04": "IMP-IA-F04 — التقرير الرسمي (إلزامي للإغلاق)",
      "IMP-IA-F03": "IMP-IA-F03 — قائمة الفحص (اختياري)",
      "IMP-IA-F02": "IMP-IA-F02 — إخطار المراجعة (اختياري)",
    };
    Array.from(sel.options).forEach((opt) => {
      if (Object.prototype.hasOwnProperty.call(labels, opt.value)) {
        opt.textContent = labels[opt.value];
      }
    });
    sel.value = "IMP-IA-F04";
  }

  function humanizeSlotCodes(text) {
    return String(text || "").replace(/IMP-IA-F0[234]:(auditor|auditee|qa_manager)/g, (_, rk) => {
      return SIGN_SLOT_LABELS_AR[rk] || rk;
    });
  }

  function formatSignError(err) {
    const status = err && err.status;
    const detail = err && err.message ? humanizeSlotCodes(err.message) : "";
    if (status === 403) {
      return `غير مصرح لك بهذا الإجراء أو خارج نطاق الصلاحية (403)${detail ? ": " + detail : ""}`;
    }
    if (status === 409) {
      return `تعارض في حالة التوقيع أو المراجعة (409)${detail ? ": " + detail : ""}`;
    }
    if (status === 422) {
      return `لا يمكن الإغلاق قبل استيفاء المتطلبات الناقصة (422)${detail ? ": " + detail : ""}`;
    }
    return detail || "تعذّر إتمام العملية";
  }

  function renderSignatureStatusBanner(sigStatus, isClosed) {
    const sigGrid = $("exec-signatures-grid");
    if (!sigGrid) return;
    let banner = $("exec-sig-status-line");
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "exec-sig-status-line";
      banner.style.fontSize = "13px";
      banner.style.fontWeight = "600";
      banner.style.margin = "8px 0 10px 0";
      banner.style.padding = "8px 12px";
      banner.style.borderRadius = "8px";
      sigGrid.parentNode.insertBefore(banner, sigGrid);
    }

    const closeBtn = $("exec-close-audit-btn");
    const missing = (sigStatus && Array.isArray(sigStatus.missing)) ? sigStatus.missing : [];
    const isComplete = Boolean(sigStatus && sigStatus.is_complete);
    const missingLabels = missing.map((m) => SIGN_SLOT_LABELS_AR[m.role_key] || m.role_key);

    if (isClosed) {
      banner.style.background = "#ecfdf5";
      banner.style.color = "#065f46";
      banner.textContent = "المراجعة مغلقة ومعتمدة بجميع التوقيعات الإلزامية.";
      if (closeBtn) {
        closeBtn.disabled = true;
        closeBtn.title = "";
      }
      return;
    }

    if (!isComplete) {
      const reasonText = `التوقيعات الإلزامية الناقصة قبل الإغلاق: ${missingLabels.join("، ")}`;
      banner.style.background = "#fef3c7";
      banner.style.color = "#92400e";
      banner.textContent = reasonText;
      if (closeBtn) {
        closeBtn.disabled = true;
        closeBtn.title = `لا يمكن إغلاق المراجعة قبل اكتمال ${reasonText}`;
      }
    } else {
      banner.style.background = "#ecfdf5";
      banner.style.color = "#065f46";
      banner.textContent = "اكتملت جميع التوقيعات الإلزامية — المراجعة جاهزة للإغلاق.";
      if (closeBtn) {
        closeBtn.disabled = false;
        closeBtn.title = "";
      }
    }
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
    setTabLabel("tab-dashboard", t.tabDashboard);
    setTabLabel("tab-master", t.tabMaster);
    setTabLabel("tab-audits", t.tabAudits);
    setTabLabel("tab-plans", t.tabPlans);
    setTabLabel("tab-checklists", t.tabChecklists);
    setTabLabel("tab-capa", t.tabCapa);
    setTabLabel("tab-qualifications", t.tabQualifications);
    setTabLabel("tab-files", t.tabFiles);
    setTabLabel("tab-users", t.tabUsers);
    setTabLabel("tab-events", t.tabEvents);
    $("mgmt-review-btn").textContent = t.mgmtReview;
    $("export-csv-btn").textContent = t.exportCsv;
    applyTheme();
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

  function cell(text, className = "") {
    const td = document.createElement("td");
    if (className) td.className = className;
    td.textContent = String(text ?? "");
    return td;
  }

  function cellBidi(text, nowrap = true) {
    const td = document.createElement("td");
    if (nowrap) td.className = "td-nowrap";
    td.appendChild(bidiEl(text));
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

  function fillSelectWithAll(selEl, items, valKey, labelFn, preserveVal = true) {
    const prev = preserveVal ? selEl.value : "";
    selEl.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = I18N[currentLang].allLabel;
    selEl.appendChild(allOpt);
    items.forEach((it) => {
      const opt = document.createElement("option");
      opt.value = String(it[valKey]);
      opt.textContent = labelFn(it);
      selEl.appendChild(opt);
    });
    if (preserveVal && [...selEl.options].some((o) => o.value === prev)) {
      selEl.value = prev;
    }
  }

  function syncDocDeptOptions(facSelectId, deptSelectId, includeAll = false) {
    const fid = $(facSelectId).value;
    const filtered = fid ? cachedDepartments.filter((d) => String(d.factory_id) === String(fid)) : cachedDepartments;
    if (includeAll) {
      fillSelectWithAll($(deptSelectId), filtered, "id", (d) => d.name, true);
    } else {
      fillSelect($(deptSelectId), filtered, "id", (d) => d.name);
    }
  }

  async function loadMasterDropdowns() {
    const [facs, depts, docs] = await Promise.all([
      (await apiFetch("/api/v1/factories")).json(),
      (await apiFetch("/api/v1/departments")).json(),
      (await apiFetch("/api/v1/reference-documents")).json(),
    ]);
    cachedFactories = facs;
    cachedDepartments = depts;
    cachedRefDocs = docs;
    fillSelect($("audit-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("plan-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("file-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("tpl-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("u-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("m-dept-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelect($("m-doc-factory"), facs, "id", (f) => `${f.code} - ${f.name}`);
    fillSelectWithAll($("aud-factory"), facs, "id", (f) => `${f.code} - ${f.name}`, true);
    fillSelectWithAll($("m-dept-filter-fac"), facs, "id", (f) => `${f.code} - ${f.name}`, true);
    fillSelectWithAll($("m-doc-filter-fac"), facs, "id", (f) => `${f.code} - ${f.name}`, true);

    fillSelect($("audit-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("file-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("tpl-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    fillSelect($("u-dept"), depts, "id", (d) => `${d.name} (F#${d.factory_id})`);
    syncDocDeptOptions("m-doc-factory", "m-doc-dept", false);
    syncDocDeptOptions("m-doc-filter-fac", "m-doc-filter-dept", true);
  }

  function destroyChart(key) {
    if (dashCharts[key]) {
      try { dashCharts[key].destroy(); } catch (_) {}
      delete dashCharts[key];
    }
  }

  function setChartEmptyState(canvasEl, isEmpty, message) {
    if (!canvasEl) return;
    const card = canvasEl.closest(".chart-card");
    if (!card) return;
    let emptyBox = card.querySelector(".chart-empty");
    if (isEmpty) {
      card.classList.add("chart-card-empty");
      if (!emptyBox) {
        emptyBox = document.createElement("div");
        emptyBox.className = "chart-empty";
        card.appendChild(emptyBox);
      }
      emptyBox.textContent = message;
    } else {
      card.classList.remove("chart-card-empty");
      if (emptyBox) emptyBox.remove();
    }
  }

  function renderExecutiveCharts(data) {
    if (typeof Chart === "undefined") return;
    const months = currentLang === "ar" ? MONTHS_AR : MONTHS_EN;
    const isDark = document.documentElement.classList.contains("dark");
    const tickColor = isDark ? "#CBD5E1" : "#475569";
    const gridColor = isDark ? "rgba(148, 163, 184, 0.14)" : "rgba(148, 163, 184, 0.22)";
    const chartPadding = { top: 8, right: 14, bottom: 12, left: 14 };

    // 1. Monthly Audits ONLY (Bar)
    destroyChart("trend");
    const trendEl = $("chart-monthly-trend");
    if (trendEl) {
      const hasAudits = (data.monthly_trend || []).some((p) => p.audits_count > 0);
      setChartEmptyState(
        trendEl,
        !hasAudits,
        currentLang === "ar" ? "لا توجد مراجعات ضمن الفلاتر الحالية" : "No audits in current filters"
      );
      if (hasAudits) {
        dashCharts.trend = new Chart(trendEl.getContext("2d"), {
          type: "bar",
          data: {
            labels: months,
            datasets: [
              {
                label: currentLang === "ar" ? "عدد المراجعات" : "Audits",
                data: data.monthly_trend.map((p) => p.audits_count),
                backgroundColor: "rgba(24, 59, 99, 0.85)",
                borderRadius: 5,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            layout: { padding: chartPadding },
            plugins: { legend: { labels: { color: tickColor } } },
            scales: {
              x: { ticks: { color: tickColor, autoSkip: false, maxRotation: 45, minRotation: 0 }, grid: { display: false } },
              y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
            },
          },
        });
      }
    }

    // 2. Monthly Non-Conformities ONLY (Line Chart connecting ONLY values > 0 via spanGaps)
    destroyChart("ncTrend");
    const ncTrendEl = $("chart-monthly-nc");
    if (ncTrendEl) {
      const hasNcMonthly = (data.monthly_trend || []).some((p) => p.nc_count > 0);
      setChartEmptyState(
        ncTrendEl,
        !hasNcMonthly,
        currentLang === "ar" ? "لا توجد حالات عدم مطابقة (NC) مسجلة في النطاق الحالي" : "No Non-Conformities (NC) recorded in current scope"
      );
      if (hasNcMonthly) {
        const ncSeries = data.monthly_trend.map((p) => (p.nc_count > 0 ? p.nc_count : null));
        dashCharts.ncTrend = new Chart(ncTrendEl.getContext("2d"), {
          type: "line",
          data: {
            labels: months,
            datasets: [
              {
                label: currentLang === "ar" ? "حالات عدم المطابقة (NC)" : "Non-Conformities (NC)",
                data: ncSeries,
                spanGaps: true,
                borderColor: "#dc2626",
                backgroundColor: "rgba(220, 38, 38, 0.15)",
                borderWidth: 3,
                tension: 0.35,
                fill: true,
                pointRadius: 5,
                pointHoverRadius: 7,
                pointBackgroundColor: "#dc2626",
                pointBorderColor: "#ffffff",
                pointBorderWidth: 2,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            layout: { padding: chartPadding },
            plugins: { legend: { labels: { color: tickColor } } },
            scales: {
              x: { ticks: { color: tickColor, autoSkip: false, maxRotation: 45, minRotation: 0 }, grid: { display: false } },
              y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
            },
          },
        });
      }
    }

    // 3. Non-Compliant ONLY by Department (Horizontal Bar)
    destroyChart("dept");
    const deptEl = $("chart-dept-compliance");
    if (deptEl) {
      const ncDepts = (data.by_department || []).filter((r) => r.non_compliant_count > 0);
      setChartEmptyState(
        deptEl,
        !ncDepts.length,
        currentLang === "ar" ? "لا توجد حالات عدم مطابقة على الإدارات في النطاق الحالي" : "No department Non-Conformities in current scope"
      );
      if (ncDepts.length) {
        dashCharts.dept = new Chart(deptEl.getContext("2d"), {
          type: "bar",
          data: {
            labels: ncDepts.map((r) => r.department_name),
            datasets: [
              {
                label: currentLang === "ar" ? "غير مطابق (NC)" : "Non-Compliant",
                data: ncDepts.map((r) => r.non_compliant_count),
                backgroundColor: "#dc2626",
                borderRadius: 4,
              },
            ],
          },
          options: {
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            layout: { padding: chartPadding },
            plugins: { legend: { labels: { color: tickColor } } },
            scales: {
              x: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
              y: { ticks: { color: tickColor }, grid: { display: false } },
            },
          },
        });
      }
    }

    // 4. Auditor Contribution Doughnut (Real Auditor Names from audit_plan_items)
    destroyChart("auditors");
    const audEl = $("chart-auditor-contrib");
    if (audEl) {
      const audRows = data.by_auditor || [];
      setChartEmptyState(
        audEl,
        !audRows.length,
        currentLang === "ar" ? "لا توجد بيانات مساهمة مراجعين في النطاق الحالي" : "No auditor contribution data in current scope"
      );
      if (audRows.length) {
        const audPalette = ["#183b63", "#059669", "#0284c7", "#d97706", "#7c3aed", "#dc2626", "#0d9488", "#4f46e5"];
        dashCharts.auditors = new Chart(audEl.getContext("2d"), {
          type: "doughnut",
          data: {
            labels: audRows.map((a) => {
              const p = fmtPct(a.share_pct);
              return `${a.auditor_name} (${a.audits_count} — ${p.text})`;
            }),
            datasets: [{
              data: audRows.map((a) => a.audits_count),
              backgroundColor: audRows.map((_, i) => audPalette[i % audPalette.length]),
              borderWidth: 2,
              borderColor: isDark ? "#111827" : "#ffffff",
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            layout: { padding: chartPadding },
            cutout: "58%",
            plugins: {
              legend: { position: "bottom", labels: { color: tickColor, boxWidth: 12, padding: 10 } },
            },
          },
        });
      }
    }

    // 5. Top NC Clauses Bar
    destroyChart("clauses");
    const clausesEl = $("chart-top-clauses");
    if (clausesEl) {
      const topC = data.top_nc_clauses || [];
      setChartEmptyState(
        clausesEl,
        !topC.length,
        currentLang === "ar" ? "لا توجد بنود مخالفة مسجلة في النطاق الحالي" : "No non-compliant clauses recorded in current scope"
      );
      if (topC.length) {
        dashCharts.clauses = new Chart(clausesEl.getContext("2d"), {
          type: "bar",
          data: {
            labels: topC.map((c) => c.clause_ref),
            datasets: [{
              label: currentLang === "ar" ? "تكرار عدم المطابقة" : "NC Count",
              data: topC.map((c) => c.nc_count),
              backgroundColor: "#dc2626",
              borderRadius: 4,
            }],
          },
          options: {
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            layout: { padding: chartPadding },
            plugins: { legend: { labels: { color: tickColor } } },
            scales: {
              x: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
              y: { ticks: { color: tickColor }, grid: { display: false } },
            },
          },
        });
      }
    }
  }

  function renderDashboardMatrix() {
    const tb = $("dash-matrix-tbody");
    tb.innerHTML = "";
    const rows = (lastDashboardData && lastDashboardData.audit_matrix) || [];
    const q = ($("dash-matrix-search").value || "").trim().toLowerCase();
    const filtered = q
      ? rows.filter((r) =>
          `${r.audit_number} ${r.factory_name} ${r.department_name} ${r.status} ${r.year} ${r.quarter}`.toLowerCase().includes(q)
        )
      : rows;
    if (!filtered.length) {
      const tr = document.createElement("tr");
      const td = cell(currentLang === "ar" ? "لا توجد مراجعات مطابقة للفلاتر" : "No matching audits");
      td.colSpan = 9;
      tr.appendChild(td);
      tb.appendChild(tr);
      return;
    }
    filtered.forEach((r, idx) => {
      const tr = document.createElement("tr");
      tr.append(
        cell(idx + 1, "td-nowrap"),
        cellBidi(r.audit_number, true),
        cell(r.factory_name),
        cell(r.department_name),
        cellBidi(`${r.year} ${r.quarter}`, true),
        cellBidi(`${r.signatures_count} / 3`, true),
        cell(r.nc_count, "td-nowrap"),
        cell(r.open_capas_count, "td-nowrap")
      );
      const stTd = document.createElement("td");
      stTd.className = "td-nowrap";
      const badge = document.createElement("span");
      badge.className = "badge " + (r.status === "CLOSED" ? "badge-ok" : r.status === "IN_PROGRESS" ? "badge-warn" : "badge-neutral");
      badge.appendChild(bidiEl(r.status));
      stTd.appendChild(badge);
      tr.appendChild(stTd);
      tb.appendChild(tr);
    });
  }

  async function loadExecutiveDashboard() {
    const params = new URLSearchParams();
    if ($("dash-filter-factory").value) params.set("factory_id", $("dash-filter-factory").value);
    if ($("dash-filter-dept").value) params.set("department_id", $("dash-filter-dept").value);
    if ($("dash-filter-year").value) params.set("year", $("dash-filter-year").value);
    if ($("dash-filter-quarter").value) params.set("quarter", $("dash-filter-quarter").value);
    if ($("dash-filter-status").value) params.set("audit_status", $("dash-filter-status").value);
    const incDrafts = $("dash-filter-include-drafts") && $("dash-filter-include-drafts").checked;
    if (incDrafts) params.set("include_drafts", "true");

    const qs = params.toString();
    const data = await (await apiFetch(`/api/v1/reports/dashboard${qs ? "?" + qs : ""}`)).json();
    lastDashboardData = data;

    // Populate filter dropdowns while preserving current selections
    fillSelectWithAll($("dash-filter-factory"), data.filter_options.factories, "id", (f) => `${f.code} - ${f.name}`, true);
    const selectedFac = $("dash-filter-factory").value;
    const deptOpts = selectedFac
      ? data.filter_options.departments.filter((d) => String(d.factory_id) === String(selectedFac))
      : data.filter_options.departments;
    fillSelectWithAll($("dash-filter-dept"), deptOpts, "id", (d) => d.name, true);
    fillSelectWithAll(
      $("dash-filter-year"),
      data.filter_options.years.map((y) => ({ id: y, label: String(y) })),
      "id",
      (x) => x.label,
      true
    );

    // Update Drafts indicator badge
    const k = data.kpis;
    const draftBadge = $("dash-draft-badge");
    if (draftBadge) {
      const draftCnt = k.draft_audits ?? 0;
      if (draftCnt > 0) {
        draftBadge.textContent = "";
        if (currentLang === "ar") {
          const lbl = incDrafts || $("dash-filter-status").value === "DRAFT"
            ? "مسودات مُضمّنة: "
            : "مسودات مستبعدة من المؤشرات: ";
          appendParts(draftBadge, [lbl, bidiEl(draftCnt)]);
        } else {
          const lbl = incDrafts || $("dash-filter-status").value === "DRAFT"
            ? "Drafts included: "
            : "Drafts excluded: ";
          appendParts(draftBadge, [lbl, bidiEl(draftCnt)]);
        }
        draftBadge.classList.remove("hidden");
      } else {
        draftBadge.classList.add("hidden");
      }
    }

    // Render Dynamic KPI Cards from Metric Registry + Saved Filter Cards
    const dGrid = $("dash-kpi-grid");
    dGrid.innerHTML = "";
    const statusLabels = currentLang === "ar"
      ? { green: "ضمن الهدف", yellow: "متابعة", red: "دون الهدف", neutral: "لا توجد بيانات" }
      : { green: "On Target", yellow: "Warning", red: "Below Target", neutral: "No Data" };
    const dynCards = Array.isArray(data.dynamic_kpi_cards) ? data.dynamic_kpi_cards : [];
    const openManual = k.open_manual_capas ?? 0;
    const pClosure = fmtPct(k.audit_closure_pct);
    const pCapa = fmtPct(k.capa_closure_pct);
    const pSig = fmtPct(k.signature_completion_pct);

    dynCards.forEach((c) => {
      const color = c.status_color || "neutral";
      const box = document.createElement("div");
      box.className = `kpi-box kpi-status-${color}`;

      const head = document.createElement("div");
      head.className = "kpi-card-head";
      const l = document.createElement("div");
      l.className = "kpi-label";
      l.textContent = currentLang === "ar" ? c.title_ar : c.title_en;
      const dot = document.createElement("span");
      dot.className = "kpi-status-dot";
      dot.textContent = statusLabels[color] || statusLabels.neutral;
      head.append(l, dot);

      const v = document.createElement("div");
      const isNA = c.value === null || c.value === undefined;
      v.className = "kpi-val" + (isNA ? " kpi-val-na" : "");
      if (isNA) {
        v.textContent = "—";
      } else if (c.unit === "percent") {
        v.appendChild(bidiEl(`${c.value}%`));
      } else if (c.unit === "days") {
        appendParts(v, [bidiEl(c.value), currentLang === "ar" ? " يوم" : " d"]);
      } else {
        v.appendChild(bidiEl(c.value));
      }

      const s = document.createElement("div");
      s.className = "kpi-sub";
      const subParts = [];
      if (c.numerator !== null && c.numerator !== undefined && c.denominator !== null && c.denominator !== undefined) {
        subParts.push(fmtFraction(c.numerator, c.denominator));
      } else if (c.denominator !== null && c.denominator !== undefined && c.denominator > 0) {
        subParts.push(currentLang === "ar" ? "العينة: " : "n=", bidiEl(c.denominator));
      }
      if (c.green_threshold !== null && c.green_threshold !== undefined) {
        const op = c.direction === "HIGHER_IS_BETTER" ? "≥" : "≤";
        const suf = c.unit === "percent" ? "%" : c.unit === "days" ? (currentLang === "ar" ? " يوم" : "d") : "";
        if (subParts.length) subParts.push(" • ");
        subParts.push(currentLang === "ar" ? "الهدف: " : "Target: ", bidiEl(`${op} ${c.green_threshold}${suf}`));
      }
      appendParts(s, subParts.length ? subParts : [currentLang === "ar" ? "لا توجد بيانات كافية" : "No sufficient data"]);

      box.append(head, v, s);

      const fltEntries = Object.entries(c.filters || {}).filter(([, fv]) => fv !== null && fv !== "");
      if (fltEntries.length) {
        const chip = document.createElement("div");
        chip.className = "kpi-filter-chip";
        const chipTxt = fltEntries
          .map(([fk, fv]) => {
            if (fk === "factory_id") {
              const fObj = (cachedFactories || []).find((x) => String(x.id) === String(fv));
              return fObj ? `${fObj.code}` : `F#${fv}`;
            }
            if (fk === "department_id") {
              const dObj = (cachedDepartments || []).find((x) => String(x.id) === String(fv));
              return dObj ? dObj.name : `D#${fv}`;
            }
            if (fk === "iso_clause_prefix") return `ISO ${fv}*`;
            return `${fk}: ${fv}`;
          })
          .join(" | ");
        chip.textContent = (currentLang === "ar" ? "فلتر: " : "Filter: ") + chipTxt;
        box.appendChild(chip);
      }

      dGrid.appendChild(box);
    });

    // Render 4 Executive Synthesis cards (strictly BiDi-isolated, natural Arabic phrasing)
    const topDept = (data.by_department || []).find((d) => d.non_compliant_count > 0);
    const topClause = (data.top_nc_clauses || [])[0];
    const topDeptPct = topDept ? fmtPct(topDept.compliance_pct) : null;

    const synthItems = currentLang === "ar"
      ? [
          {
            t: "الموقف التنفيذي للخطة",
            parts: k.total_audits > 0
              ? [
                  "تم إغلاق ", bidiEl(k.closed_audits), " من أصل ", bidiEl(k.total_audits),
                  " مراجعة (نسبة الإنجاز: ", pClosure.isNA ? "—" : pClosure.el,
                  ") — عدد الخطط المعتمدة: ", bidiEl(k.approved_plans), ".",
                ]
              : [
                  "لا توجد مراجعات نشطة في النطاق الحالي — عدد الخطط المعتمدة: ",
                  bidiEl(k.approved_plans), ".",
                ],
          },
          {
            t: "الإدارة الأعلى ملاحظات",
            parts: topDept
              ? [
                  topDept.department_name, " (", bidiEl(topDept.non_compliant_count),
                  " عدم مطابقة، نسبة المطابقة: ", topDeptPct.isNA ? "—" : topDeptPct.el, ").",
                ]
              : ["لا توجد حالات عدم مطابقة مسجلة في النطاق الحالي."],
          },
          {
            t: "أكثر البنود تأثراً",
            parts: topClause
              ? [
                  "البند ", bidiEl(topClause.clause_ref), " بتكرار ",
                  bidiEl(topClause.nc_count), " حالة عدم مطابقة.",
                ]
              : ["لا توجد بنود مخالفة مسجلة."],
          },
          {
            t: "موقف CAPA والتوقيعات",
            parts: [
              "موقف ", bidiEl("CAPA"), ": ", bidiEl(k.closed_capas), " مغلقة / ",
              bidiEl(k.open_capas), " مفتوحة (نسبة الإغلاق: ", pCapa.isNA ? "—" : pCapa.el,
              ") | اكتمال التوقيعات: ", pSig.isNA ? "—" : pSig.el, ".",
              ...(openManual > 0 && k.non_compliant_responses === 0
                ? [" — ملاحظة: توجد ", bidiEl(openManual), " إجراءات مفتوحة يدوياً أو وقائياً دون بند عدم مطابقة."]
                : []),
            ],
          },
        ]
      : [
          {
            t: "Plan Execution Status",
            parts: [
              "Closed ", fmtFraction(k.closed_audits, k.total_audits),
              " audits (", pClosure.isNA ? "N/A" : pClosure.el,
              ") — Approved plans: ", bidiEl(k.approved_plans), ".",
            ],
          },
          {
            t: "Top NC Department",
            parts: topDept
              ? [topDept.department_name, " (", bidiEl(topDept.non_compliant_count), " NCs, ", topDeptPct.isNA ? "N/A" : topDeptPct.el, " compliant)."]
              : ["No non-conformities recorded in current scope."],
          },
          {
            t: "Top Affected Clause",
            parts: topClause
              ? ["Clause ", bidiEl(topClause.clause_ref), " (", bidiEl(topClause.nc_count), " NCs)."]
              : ["No non-compliant clauses recorded."],
          },
          {
            t: "CAPA & Signatures",
            parts: [
              "CAPA: ", bidiEl(k.closed_capas), " closed / ", bidiEl(k.open_capas),
              " open (Closure: ", pCapa.isNA ? "N/A" : pCapa.el,
              ") | Signatures: ", pSig.isNA ? "N/A" : pSig.el, ".",
            ],
          },
        ];
    const sGrid = $("dash-synthesis-grid");
    sGrid.innerHTML = "";
    synthItems.forEach((it) => {
      const card = document.createElement("div");
      card.className = "synth-card";
      const tt = document.createElement("div");
      tt.className = "synth-title";
      tt.textContent = it.t;
      const bb = document.createElement("div");
      bb.className = "synth-body";
      appendParts(bb, it.parts);
      card.append(tt, bb);
      sGrid.appendChild(card);
    });

    renderExecutiveCharts(data);
    renderDashboardMatrix();
  }

  function renderMasterTables() {
    const canManage = currentUser && currentUser.role_key === "admin";
    const facMap = {};
    cachedFactories.forEach((f) => { facMap[f.id] = f; });
    const deptMap = {};
    cachedDepartments.forEach((d) => { deptMap[d.id] = d; });

    // 1. Factories Table
    const fTb = $("master-factories-tbody");
    fTb.innerHTML = "";
    cachedFactories.forEach((f) => {
      const dCnt = cachedDepartments.filter((d) => d.factory_id === f.id).length;
      const docCnt = cachedRefDocs.filter((x) => x.factory_id === f.id).length;
      const tr = document.createElement("tr");
      tr.append(cell(f.id), cell(f.code), cell(f.name), cell(f.name_en || "—"), cell(dCnt), cell(docCnt));
      const stTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (f.status === "active" ? "badge-ok" : "badge-err");
      badge.textContent = f.status;
      stTd.appendChild(badge);
      tr.appendChild(stTd);

      const actTd = document.createElement("td");
      actTd.className = "td-actions";
      if (canManage) {
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-sec btn-sm";
        editBtn.textContent = "تعديل";
        editBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `تعديل بيانات المصنع #${f.id}`,
            fields: [
              { name: "name", label: "اسم المصنع بالعربية", value: f.name, required: true },
              { name: "name_en", label: "الاسم بالإنجليزية", value: f.name_en || "" },
            ],
            submitText: "حفظ التعديلات",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/factories/${f.id}`, {
              method: "PATCH",
              body: JSON.stringify({ name: vals.name, name_en: vals.name_en }),
            });
            showMsg(`تم تحديث بيانات المصنع #${f.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        const togBtn = document.createElement("button");
        togBtn.className = f.status === "active" ? "btn btn-warn btn-sm" : "btn btn-ok btn-sm";
        togBtn.textContent = f.status === "active" ? "تعطيل" : "تفعيل";
        togBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/factories/${f.id}`, {
              method: "PATCH",
              body: JSON.stringify({ status: f.status === "active" ? "inactive" : "active" }),
            });
            showMsg(`Toggled factory #${f.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.append(editBtn, togBtn);
      } else {
        actTd.textContent = "—";
      }
      tr.appendChild(actTd);
      fTb.appendChild(tr);
    });

    // 2. Departments Table
    const dFilterFac = $("m-dept-filter-fac").value;
    const dRows = dFilterFac
      ? cachedDepartments.filter((d) => String(d.factory_id) === String(dFilterFac))
      : cachedDepartments;
    const dTb = $("master-depts-tbody");
    dTb.innerHTML = "";
    dRows.forEach((d) => {
      const tr = document.createElement("tr");
      const fName = facMap[d.factory_id] ? facMap[d.factory_id].name : `F#${d.factory_id}`;
      tr.append(cell(d.id), cell(fName), cell(d.name), cell(d.manager_name || "—"), cell(d.manager_email || "—"));
      const stTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (d.status === "active" ? "badge-ok" : "badge-err");
      badge.textContent = d.status;
      stTd.appendChild(badge);
      tr.appendChild(stTd);

      const actTd = document.createElement("td");
      actTd.className = "td-actions";
      if (canManage) {
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-sec btn-sm";
        editBtn.textContent = "تعديل";
        editBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `تعديل بيانات الإدارة #${d.id}`,
            fields: [
              { name: "name", label: "اسم الإدارة", value: d.name, required: true },
              { name: "manager_name", label: "مدير الإدارة", value: d.manager_name || "" },
              { name: "manager_email", label: "البريد الإلكتروني", type: "email", value: d.manager_email || "" },
            ],
            submitText: "حفظ التعديلات",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/departments/${d.id}`, {
              method: "PATCH",
              body: JSON.stringify({
                name: vals.name,
                manager_name: vals.manager_name,
                manager_email: vals.manager_email,
              }),
            });
            showMsg(`تم تحديث بيانات الإدارة #${d.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        const togBtn = document.createElement("button");
        togBtn.className = d.status === "active" ? "btn btn-warn btn-sm" : "btn btn-ok btn-sm";
        togBtn.textContent = d.status === "active" ? "تعطيل" : "تفعيل";
        togBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/departments/${d.id}`, {
              method: "PATCH",
              body: JSON.stringify({ status: d.status === "active" ? "inactive" : "active" }),
            });
            showMsg(`Toggled department #${d.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.append(editBtn, togBtn);
      } else {
        actTd.textContent = "—";
      }
      tr.appendChild(actTd);
      dTb.appendChild(tr);
    });

    // 3. Reference Documents Table
    const docFacFilter = $("m-doc-filter-fac").value;
    const docDeptFilter = $("m-doc-filter-dept").value;
    const docRows = cachedRefDocs.filter((x) => {
      if (docFacFilter && String(x.factory_id) !== String(docFacFilter)) return false;
      if (docDeptFilter && String(x.department_id) !== String(docDeptFilter)) return false;
      return true;
    });
    const docTb = $("master-docs-tbody");
    docTb.innerHTML = "";
    docRows.forEach((doc) => {
      const tr = document.createElement("tr");
      const fName = facMap[doc.factory_id] ? facMap[doc.factory_id].name : `F#${doc.factory_id}`;
      const dName = deptMap[doc.department_id] ? deptMap[doc.department_id].name : `D#${doc.department_id}`;
      tr.append(
        cell(doc.id),
        cell(fName),
        cell(dName),
        cellBidi(doc.doc_code, true),
        cell(doc.doc_title),
        cellBidi(`Issue ${doc.issue_no} / Rev ${doc.rev_no}`, true)
      );
      const stTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (doc.status === "active" ? "badge-ok" : "badge-err");
      badge.textContent = doc.status;
      stTd.appendChild(badge);
      tr.appendChild(stTd);

      const actTd = document.createElement("td");
      actTd.className = "td-actions";
      if (canManage) {
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-sec btn-sm";
        editBtn.textContent = "تعديل";
        editBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `تعديل الوثيقة المرجعية (${doc.doc_code})`,
            fields: [
              { name: "doc_title", label: "عنوان الوثيقة", value: doc.doc_title, required: true },
              { name: "rev_no", label: "رقم التعديل (Rev)", value: doc.rev_no || "0" },
            ],
            submitText: "حفظ التعديلات",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/reference-documents/${doc.id}`, {
              method: "PATCH",
              body: JSON.stringify({ doc_title: vals.doc_title, rev_no: vals.rev_no || "0" }),
            });
            showMsg(`تم تحديث الوثيقة #${doc.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-err btn-sm";
        delBtn.textContent = "حذف";
        delBtn.onclick = async () => {
          const ok = await openConfirmModal({
            title: "تأكيد حذف الوثيقة",
            message: `هل أنت متأكد من حذف الوثيقة المرجعية "${doc.doc_code}"؟`,
            confirmText: "حذف نهائي",
          });
          if (!ok) return;
          try {
            await apiFetch(`/api/v1/reference-documents/${doc.id}`, { method: "DELETE" });
            showMsg(`تم حذف الوثيقة #${doc.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.append(editBtn, delBtn);
      } else {
        actTd.textContent = "—";
      }
      tr.appendChild(actTd);
      docTb.appendChild(tr);
    });
  }

  async function loadDashboard() {
    clearMsg();
    const me = await (await apiFetch("/api/v1/me")).json();
    currentUser = me;
    $("user-badge").textContent = `${me.display_name} (${me.role_key})`;
    showPortal();

    const incDrafts = $("dash-filter-include-drafts") && $("dash-filter-include-drafts").checked;
    const kpis = await (await apiFetch(`/api/v1/reports/kpis${incDrafts ? "?include_drafts=true" : ""}`)).json();
    const labels = I18N[currentLang].kpis;
    const topPct = fmtPct(kpis.audit_completion_pct);
    const vals = [
      { text: String(kpis.total_plans), isNA: false },
      { text: String(kpis.approved_plans), isNA: false },
      { text: String(kpis.total_audits), isNA: false },
      { text: String(kpis.closed_audits), isNA: false },
      { text: String(kpis.open_capas), isNA: false },
      { text: String(kpis.pending_verification_capas ?? 0), isNA: false },
      { el: topPct.isNA ? null : topPct.el, text: topPct.text, isNA: topPct.isNA },
    ];
    const canManageKpis = me.role_key === "admin" || me.role_key === "quality_manager";
    if ($("capa-sla-escalate-btn")) {
      $("capa-sla-escalate-btn").classList.toggle("hidden", !canManageKpis);
    }
    if ($("dash-customize-kpis-btn")) {
      $("dash-customize-kpis-btn").classList.toggle("hidden", !canManageKpis);
    }
    const grid = $("kpi-grid");
    grid.innerHTML = "";
    labels.forEach((lbl, i) => {
      const box = document.createElement("div");
      box.className = "kpi-box";
      const l = document.createElement("div");
      l.className = "kpi-label";
      l.textContent = lbl;
      const v = document.createElement("div");
      v.className = "kpi-val" + (vals[i].isNA ? " kpi-val-na" : "");
      if (vals[i].el) v.appendChild(vals[i].el);
      else v.textContent = vals[i].text;
      box.append(l, v);
      grid.appendChild(box);
    });

    await loadMasterDropdowns();
    renderMasterTables();
    await Promise.all([loadExecutiveDashboard(), loadAudits(), loadPlans(), loadChecklists(), loadCapas(), loadQualifications(), loadFiles(), loadUsers(), loadEvents()]);
  }

  async function openPrintableHtml(urlPath) {
    try {
      const resp = await apiFetch(urlPath);
      const blob = new Blob([await resp.text()], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
    } catch (e) { showMsg(e.message, true); }
  }

  function switchToTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const isAct = b.dataset.tab === tabName;
      b.classList.toggle("active", isAct);
      b.setAttribute("aria-selected", isAct ? "true" : "false");
    });
    ["dashboard", "master", "audits", "plans", "checklists", "capa", "qualifications", "files", "users", "events"].forEach((name) => {
      $(`panel-${name}`).classList.toggle("hidden", name !== tabName);
    });
    const meta = TAB_HEADERS[tabName];
    if (meta && $("ws-page-title") && $("ws-page-badge")) {
      const pair = meta[currentLang] || meta.ar;
      $("ws-page-title").textContent = pair[0];
      $("ws-page-badge").textContent = pair[1];
    }
  }

  async function openPlanItems(plan) {
    activePlanForItems = plan;
    const fac = cachedFactories.find((f) => f.id === plan.factory_id);
    $("plan-items-title").textContent = `صفوف خطة التوزيع — ${fac ? fac.name : "F#" + plan.factory_id} (${plan.year} ${plan.quarter}) [${plan.status}]`;
    const planDepts = cachedDepartments.filter((d) => d.factory_id === plan.factory_id);
    fillSelect($("pi-dept"), planDepts, "id", (d) => d.name);
    $("plan-items-section").classList.remove("hidden");
    await loadPlanItems();
  }

  async function loadPlanItems() {
    if (!activePlanForItems) return;
    const items = await (await apiFetch(`/api/v1/audit-plans/${activePlanForItems.id}/items`)).json();
    const deptMap = {};
    cachedDepartments.forEach((d) => { deptMap[d.id] = d.name; });
    const tb = $("plan-items-tbody");
    tb.innerHTML = "";
    if (!items.length) {
      const tr = document.createElement("tr");
      const td = cell("لا توجد صفوف مسجلة في هذه الخطة بعد.");
      td.colSpan = 8;
      tr.appendChild(td);
      tb.appendChild(tr);
      return;
    }
    items.forEach((it) => {
      const tr = document.createElement("tr");
      tr.append(
        cell(it.id),
        cell(deptMap[it.department_id] || `D#${it.department_id}`),
        cell(it.auditor_name || "—"),
        cell(it.audit_number || "—"),
        cell(it.planned_date || "—"),
        cell(it.actual_date || "—")
      );
      const stTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (it.status === "COMPLETED" ? "badge-ok" : it.status === "IN_PROGRESS" ? "badge-warn" : "");
      badge.textContent = it.status;
      stTd.appendChild(badge);
      tr.appendChild(stTd);

      const actTd = document.createElement("td");
      actTd.className = "td-actions";

      if (it.linked_audit_id) {
        const openBtn = document.createElement("button");
        openBtn.className = "btn btn-ok btn-sm";
        openBtn.textContent = `فتح التنفيذ (#${it.linked_audit_id})`;
        openBtn.onclick = async () => {
          switchToTab("audits");
          await openAuditWorkspace(it.linked_audit_id);
        };
        actTd.appendChild(openBtn);
      } else {
        const startBtn = document.createElement("button");
        startBtn.className = "btn btn-sm";
        startBtn.textContent = "بدء المراجعة";
        startBtn.onclick = async () => {
          try {
            const created = await (
              await apiFetch(`/api/v1/audit-plans/${activePlanForItems.id}/items/${it.id}/start-audit`, { method: "POST" })
            ).json();
            showMsg(`تم إنشاء المراجعة #${created.id} من صف الخطة`);
            await loadDashboard();
            await loadPlanItems();
            switchToTab("audits");
            await openAuditWorkspace(created.id);
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(startBtn);

        if (activePlanForItems.status !== "APPROVED") {
          const editItemBtn = document.createElement("button");
          editItemBtn.className = "btn btn-sec btn-sm";
          editItemBtn.textContent = "تعديل";
          editItemBtn.onclick = async () => {
            const vals = await openFormModal({
              title: `تعديل صف الخطة #${it.id}`,
              fields: [
                { name: "auditor_name", label: "اسم المراجع الداخلي", value: it.auditor_name || "", required: true },
                { name: "auditor_dept", label: "إدارة المراجع", value: it.auditor_dept || "" },
                { name: "audit_number", label: "رقم المراجعة", value: it.audit_number || "", required: true },
                { name: "planned_date", label: "التاريخ المخطط", type: "date", value: (it.planned_date || "").slice(0, 10) },
                { name: "notes", label: "ملاحظات", type: "textarea", value: it.notes || "" },
              ],
              submitText: "حفظ التعديلات",
            });
            if (!vals) return;
            try {
              await apiFetch(`/api/v1/audit-plans/${activePlanForItems.id}/items/${it.id}`, {
                method: "PATCH",
                body: JSON.stringify(vals),
              });
              showMsg(`تم تحديث صف الخطة #${it.id}`);
              await loadPlanItems();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(editItemBtn);

          const delBtn = document.createElement("button");
          delBtn.className = "btn btn-err btn-sm";
          delBtn.textContent = "حذف";
          delBtn.onclick = async () => {
            const ok = await openConfirmModal({
              title: "تأكيد حذف صف الخطة",
              message: "هل أنت متأكد من حذف هذا الصف من خطة المراجعة؟",
              confirmText: "حذف الصف",
            });
            if (!ok) return;
            try {
              await apiFetch(`/api/v1/audit-plans/${activePlanForItems.id}/items/${it.id}`, { method: "DELETE" });
              showMsg("تم حذف صف الخطة");
              await loadPlanItems();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(delBtn);
        }
      }
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function openAuditWorkspace(auditId, preserveForm = false) {
    const [audit, responses, sigs, sigStatus] = await Promise.all([
      (await apiFetch(`/api/v1/audits/${auditId}`)).json(),
      (await apiFetch(`/api/v1/audits/${auditId}/checklist-responses`)).json(),
      (await apiFetch(`/api/v1/audits/${auditId}/signatures`)).json(),
      (await apiFetch(`/api/v1/audits/${auditId}/signature-status`)).json(),
    ]);
    let reopenLogs = [];
    let sigHistory = [];
    try {
      reopenLogs = await (await apiFetch(`/api/v1/audits/${auditId}/reopen-logs`)).json();
    } catch (_) {}
    try {
      sigHistory = await (await apiFetch(`/api/v1/audits/${auditId}/signature-history`)).json();
    } catch (_) {}
    const histBox = $("exec-sig-history-box");
    if (histBox) {
      const hasHistory = reopenLogs.length > 0 || sigHistory.length > 0;
      histBox.classList.toggle("hidden", !hasHistory);
      const rTb = $("exec-reopen-logs-tbody");
      if (rTb) {
        rTb.innerHTML = "";
        reopenLogs.forEach((rl) => {
          const tr = document.createElement("tr");
          tr.append(
            cell(rl.id),
            cell(`v${rl.previous_version}`),
            cell(rl.reason),
            cell(rl.reopened_by_user_id),
            cell(String(rl.reopened_at || "").slice(0, 16).replace("T", " "))
          );
          rTb.appendChild(tr);
        });
      }
      const hTb = $("exec-sig-history-tbody");
      if (hTb) {
        hTb.innerHTML = "";
        sigHistory.forEach((sh) => {
          const tr = document.createElement("tr");
          tr.append(
            cell(sh.form_code),
            cell(sh.role_key),
            cell(sh.signer_user_id),
            cell(`#${sh.reopen_log_id}`),
            cell(String(sh.signed_at || "").slice(0, 16).replace("T", " ")),
            cell(String(sh.archived_at || "").slice(0, 16).replace("T", " "))
          );
          hTb.appendChild(tr);
        });
      }
    }
    activeExecAudit = audit;
    if (!preserveForm) {
      $("exec-sig-form-code").value = "IMP-IA-F04";
    }

    const fac = cachedFactories.find((f) => f.id === audit.factory_id);
    const dept = cachedDepartments.find((d) => d.id === audit.department_id);
    const isClosed = audit.status === "CLOSED";
    const isLocked = isClosed || sigs.length > 0;

    $("exec-ws-title").textContent = `شاشة تنفيذ المراجعة الموحّدة — ${audit.audit_number} (#${audit.id})`;
    $("exec-ws-meta").textContent = `المصنع: ${fac ? fac.name : "F#" + audit.factory_id} | الإدارة: ${dept ? dept.name : "D#" + audit.department_id} | الحالة: ${audit.status} | الإصدار: v${audit.version}`;
    $("exec-summary-notes").value = audit.summary_notes || "";
    $("exec-summary-notes").disabled = isLocked;
    $("exec-save-draft-btn").disabled = isLocked;
    $("exec-save-all-chk-btn").disabled = isLocked;
    $("exec-close-audit-btn").classList.toggle("hidden", isClosed);
    $("exec-reopen-audit-btn").classList.toggle("hidden", !isClosed);

    // 1. Full Checklist Table for this audit's factory & department
    const respMap = {};
    responses.forEach((r) => { respMap[r.checklist_item_id] = r; });
    const deptTpls = cachedTemplates.filter((t) => t.factory_id === audit.factory_id && t.department_id === audit.department_id);
    const allItems = [];
    deptTpls.forEach((t) => (t.items || []).forEach((it) => allItems.push(it)));

    const chkTb = $("exec-checklist-tbody");
    chkTb.innerHTML = "";
    if (!allItems.length) {
      const tr = document.createElement("tr");
      const td = cell("لا توجد بنود قائمة فحص مسجلة لهذه الإدارة بعد. أضف قالباً من تبويب قوائم الفحص.");
      td.colSpan = 5;
      tr.appendChild(td);
      chkTb.appendChild(tr);
    } else {
      allItems.forEach((it) => {
        const saved = respMap[it.id];
        const tr = document.createElement("tr");
        tr.dataset.itemId = String(it.id);
        tr.append(cell(it.clause_ref), cell(it.question));

        const resTd = document.createElement("td");
        const sel = document.createElement("select");
        sel.className = "chk-input exec-chk-result";
        sel.disabled = isLocked;
        [["COMPLIANT", "مطابق (COMPLIANT)"], ["NON_COMPLIANT", "غير مطابق (NC)"], ["NOT_APPLICABLE", "لا ينطبق (N/A)"]].forEach(([val, lbl]) => {
          const opt = document.createElement("option");
          opt.value = val;
          opt.textContent = lbl;
          if (saved && saved.result === val) opt.selected = true;
          sel.appendChild(opt);
        });
        resTd.appendChild(sel);

        const evTd = document.createElement("td");
        const evIn = document.createElement("input");
        evIn.type = "text";
        evIn.className = "chk-input exec-chk-evidence";
        evIn.placeholder = "الدليل الميداني / الملاحظة";
        evIn.value = saved ? (saved.evidence_note || "") : "";
        evIn.disabled = isLocked;
        evTd.appendChild(evIn);

        const actTd = document.createElement("td");
        const actIn = document.createElement("input");
        actIn.type = "text";
        actIn.className = "chk-input exec-chk-action";
        actIn.placeholder = "رقم CAPA (لغير المطابق)";
        actIn.value = saved ? (saved.action_number || "") : "";
        actIn.disabled = isLocked;
        actTd.appendChild(actIn);

        tr.append(resTd, evTd, actTd);
        chkTb.appendChild(tr);
      });
    }

    // 2. 3-Role Signature Panel (auditor, auditee, qa_manager)
    activeExecSigs = sigs;
    renderSignatureStatusBanner(sigStatus, isClosed);
    renderExecSignatures(audit, sigs, isClosed);

    // 3. Linked CAPAs for this audit
    const auditCapas = cachedCapas.filter((c) => c.audit_id === audit.id);
    const capaTb = $("exec-capa-tbody");
    capaTb.innerHTML = "";
    if (!auditCapas.length) {
      const tr = document.createElement("tr");
      const td = cell("لا توجد إجراءات تصحيحية (CAPA) مسجلة لهذه المراجعة.");
      td.colSpan = 6;
      tr.appendChild(td);
      capaTb.appendChild(tr);
    } else {
      auditCapas.forEach((c) => {
        const tr = document.createElement("tr");
        tr.append(
          cell(c.action_number),
          cell(c.description),
          cell(c.responsible_person || "—"),
          cell(c.due_date || "—"),
          cell(c.voe_status || "PENDING"),
          cell(c.status)
        );
        capaTb.appendChild(tr);
      });
    }

    $("audit-execution-workspace").classList.remove("hidden");
  }

  function renderExecSignatures(audit, sigs, isClosed) {
    const sigGrid = $("exec-signatures-grid");
    sigGrid.innerHTML = "";
    const selectedForm = $("exec-sig-form-code").value;
    const eligibleSlot = eligibleSignSlotForRole(currentUser && currentUser.role_key);
    const userAlreadySignedForm = Boolean(
      currentUser &&
      sigs.some((s) => s.form_code === selectedForm && Number(s.signer_user_id) === Number(currentUser.id))
    );
    const roleDefs = [
      { key: "auditor", title: "1. المراجع الداخلي (Auditor)" },
      { key: "auditee", title: "2. الجهة المراجع عليها (Auditee)" },
      { key: "qa_manager", title: "3. مدير توكيد الجودة (QA Manager)" },
    ];
    roleDefs.forEach((rd) => {
      const matchSig = sigs.find((s) => s.role_key === rd.key && s.form_code === selectedForm);
      const slot = document.createElement("div");
      slot.className = "sig-slot" + (matchSig ? " signed" : "");
      const titleEl = document.createElement("div");
      titleEl.className = "sig-slot-title";
      titleEl.textContent = rd.title;
      const metaEl = document.createElement("div");
      metaEl.className = "sig-slot-meta";
      metaEl.textContent = matchSig
        ? `موقّع (${matchSig.form_code}) — User #${matchSig.signer_user_id} | SHA: ${matchSig.payload_hash.slice(0, 12)}...`
        : "بانتظار التوقيع الرقمي";
      slot.append(titleEl, metaEl);

      if (!isClosed && eligibleSlot === rd.key && !matchSig && !userAlreadySignedForm) {
        const signBtn = document.createElement("button");
        signBtn.type = "button";
        signBtn.className = "btn btn-sm";
        signBtn.textContent = `توقيع (${rd.key})`;
        signBtn.onclick = async () => {
          const allowedSlot = eligibleSignSlotForRole(currentUser && currentUser.role_key);
          if (allowedSlot !== rd.key) return;
          try {
            await apiFetch(`/api/v1/audits/${audit.id}/signatures`, {
              method: "POST",
              body: JSON.stringify({ form_code: $("exec-sig-form-code").value, role_key: allowedSlot }),
            });
            showMsg(`تم التوقيع بنجاح (${allowedSlot})`);
            await loadDashboard();
            await openAuditWorkspace(audit.id, true);
          } catch (e) { showMsg(formatSignError(e), true); }
        };
        slot.appendChild(signBtn);
      }
      sigGrid.appendChild(slot);
    });
  }

  async function loadAudits() {
    const rows = await (await apiFetch("/api/v1/audits")).json();
    cachedAudits = rows;
    populateFileEntitySelect();
    fillSelect($("capa-audit-id"), rows, "id", (a) => `#${a.id} — ${a.audit_number}`);
    fillSelect($("resp-audit-id"), rows, "id", (a) => `#${a.id} — ${a.audit_number}`);
    const tb = $("audits-tbody");
    tb.innerHTML = "";
    rows.forEach((a) => {
      const tr = document.createElement("tr");
      tr.append(cell(a.id), cell(a.audit_number), cell(a.factory_id), cell(a.department_id), cell(a.status), cell(`v${a.version}`));
      const actTd = document.createElement("td");
      actTd.className = "td-actions";

      const execBtn = document.createElement("button");
      execBtn.className = "btn btn-sm";
      execBtn.textContent = "تنفيذ (Execute)";
      execBtn.onclick = () => openAuditWorkspace(a.id).catch((e) => showMsg(e.message, true));
      actTd.appendChild(execBtn);

      if (a.status !== "CLOSED") {
        const eligibleSlot = eligibleSignSlotForRole(currentUser && currentUser.role_key);
        if (eligibleSlot) {
          const signBtn = document.createElement("button");
          signBtn.className = "btn btn-sec btn-sm";
          signBtn.textContent = `Sign (${eligibleSlot})`;
          signBtn.onclick = async () => {
            const allowedSlot = eligibleSignSlotForRole(currentUser && currentUser.role_key);
            if (!allowedSlot) return;
            try {
              await apiFetch(`/api/v1/audits/${a.id}/signatures`, {
                method: "POST",
                body: JSON.stringify({ form_code: "IMP-IA-F04", role_key: allowedSlot }),
              });
              showMsg(`تم التوقيع بنجاح (${allowedSlot}) — Audit #${a.id}`);
              await loadDashboard();
            } catch (e) { showMsg(formatSignError(e), true); }
          };
          actTd.appendChild(signBtn);
        }

        const closeBtn = document.createElement("button");
        closeBtn.className = "btn btn-ok btn-sm";
        closeBtn.textContent = "Close";
        closeBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/audits/${a.id}/close`, { method: "POST" });
            showMsg(`Closed audit #${a.id}`);
            await loadDashboard();
          } catch (e) { showMsg(formatSignError(e), true); }
        };
        actTd.appendChild(closeBtn);
      } else {
        const reopenBtn = document.createElement("button");
        reopenBtn.className = "btn btn-warn btn-sm";
        reopenBtn.textContent = "Reopen";
        reopenBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `إعادة فتح المراجعة #${a.id}`,
            subtitle: "سيتم أرشفة التوقيعات الحالية تلقائياً في سجل التوقيعات",
            fields: [
              { name: "reason", label: "سبب إعادة الفتح", type: "textarea", required: true, minLength: 5, hint: "5 أحرف على الأقل" },
            ],
            submitText: "إعادة فتح المراجعة",
            submitClass: "btn btn-warn",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/audits/${a.id}/reopen`, {
              method: "POST",
              body: JSON.stringify({ reason: vals.reason }),
            });
            showMsg(`تم إعادة فتح المراجعة #${a.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(reopenBtn);
      }

      ["F02", "F03", "F04"].forEach((code) => {
        const printBtn = document.createElement("button");
        printBtn.className = "btn btn-sec btn-sm";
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
      actTd.className = "td-actions";

      const itemsBtn = document.createElement("button");
      itemsBtn.className = "btn btn-sec btn-sm";
      itemsBtn.textContent = "الصفوف (Schedule)";
      itemsBtn.onclick = () => openPlanItems(p).catch((e) => showMsg(e.message, true));
      actTd.appendChild(itemsBtn);

      if (p.status !== "APPROVED") {
        const appBtn = document.createElement("button");
        appBtn.className = "btn btn-ok btn-sm";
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
      f01Btn.className = "btn btn-sm";
      f01Btn.textContent = "F01 A4";
      f01Btn.onclick = () => openPrintableHtml(`/api/v1/reports/plans/${p.id}/print`);
      actTd.appendChild(f01Btn);
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  const CAPA_STATUS_LABELS = {
    DRAFT: "مسودة",
    OPEN: "مفتوح",
    IN_PROGRESS: "قيد التنفيذ",
    PENDING_VERIFICATION: "تم التنفيذ - بانتظار التحقق",
    REOPENED: "معاد فتحه",
    CLOSED: "مغلق - فعّال",
    CANCELLED: "ملغي",
  };

  function populateCapaOwnerSelect() {
    const sel = $("capa-owner-user-id");
    if (!sel) return;
    sel.innerHTML = "";
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = "المسؤول الفعلي (اختياري)";
    sel.appendChild(blank);
    cachedUsers.forEach((u) => {
      if (!u.is_active) return;
      const o = document.createElement("option");
      o.value = String(u.id);
      o.textContent = `${u.display_name} (${u.role_key})`;
      sel.appendChild(o);
    });
  }

  function populateFileEntitySelect() {
    const typeSel = $("file-entity-type");
    const entitySel = $("file-entity-id");
    if (!typeSel || !entitySel) return;
    const etype = typeSel.value || "audit";
    entitySel.innerHTML = "";
    const list = etype === "audit" ? cachedAudits : cachedCapas;
    if (!list.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = etype === "audit" ? "لا توجد مراجعات متاحة" : "لا توجد إجراءات CAPA متاحة";
      entitySel.appendChild(o);
      return;
    }
    list.forEach((rec) => {
      const o = document.createElement("option");
      o.value = String(rec.id);
      o.dataset.factoryId = String(rec.factory_id);
      o.dataset.departmentId = rec.department_id != null ? String(rec.department_id) : "";
      o.textContent = etype === "audit"
        ? `#${rec.id} — ${rec.audit_number} (${rec.status})`
        : `#${rec.id} — ${rec.action_number} (${rec.status})`;
      entitySel.appendChild(o);
    });
    syncFileScopeFromEntity();
  }

  function syncFileScopeFromEntity() {
    const entitySel = $("file-entity-id");
    const facSel = $("file-factory");
    const deptSel = $("file-dept");
    if (!entitySel || !facSel || !deptSel) return;
    const opt = entitySel.options[entitySel.selectedIndex];
    if (!opt || !opt.dataset.factoryId) return;
    facSel.value = opt.dataset.factoryId;
    if (opt.dataset.departmentId) deptSel.value = opt.dataset.departmentId;
  }

  const CAPA_ITEM_STATUS_LABELS = {
    OPEN: "مفتوحة",
    IN_PROGRESS: "قيد التنفيذ",
    DONE: "مكتملة (DONE)",
  };

  async function openCapaItems(capaObj) {
    activeCapaForItems = capaObj;
    $("capa-items-title").textContent = `المهام التنفيذية — CAPA #${capaObj.id} (${capaObj.action_number})`;
    $("capa-items-section").classList.remove("hidden");
    await loadCapaItems();
    $("capa-items-section").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function loadCapaItems() {
    if (!activeCapaForItems) return;
    const rows = await (await apiFetch(`/api/v1/capa-actions/${activeCapaForItems.id}/items`)).json();
    const tb = $("capa-items-tbody");
    tb.innerHTML = "";
    if (!rows.length) {
      const tr = document.createElement("tr");
      const td = cell("لا توجد مهام تنفيذية مسجلة بعد — اضغط (+ مهمة فرعية) لإضافة مهمة.");
      td.colSpan = 6;
      tr.appendChild(td);
      tb.appendChild(tr);
      return;
    }
    const isTerminal = activeCapaForItems.status === "CLOSED" || activeCapaForItems.status === "CANCELLED";
    rows.forEach((it) => {
      const tr = document.createElement("tr");
      tr.append(
        cell(it.id),
        cell(it.title),
        cell(it.due_date || "—"),
        cell(CAPA_ITEM_STATUS_LABELS[it.status] || it.status),
        cell(it.completed_at ? String(it.completed_at).slice(0, 16).replace("T", " ") : "—")
      );
      const actTd = document.createElement("td");
      actTd.className = "td-actions";
      if (!isTerminal && it.status !== "DONE") {
        const doneBtn = document.createElement("button");
        doneBtn.className = "btn btn-ok btn-sm";
        doneBtn.textContent = "تم التنفيذ (DONE)";
        doneBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/capa-actions/${activeCapaForItems.id}/items/${it.id}`, {
              method: "PATCH",
              body: JSON.stringify({ status: "DONE" }),
            });
            showMsg(`تم إنهاء المهمة #${it.id}`);
            await loadCapaItems();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(doneBtn);
      } else {
        actTd.textContent = it.status === "DONE" ? "✓ مكتملة" : "—";
      }
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function loadCapas() {
    const rows = await (await apiFetch("/api/v1/capa-actions")).json();
    cachedCapas = rows;
    populateFileEntitySelect();
    const tb = $("capa-tbody");
    tb.innerHTML = "";
    rows.forEach((c) => {
      const tr = document.createElement("tr");
      const dueText = c.voe_due_date ? `${c.due_date || "—"} (VoE: ${c.voe_due_date})` : (c.due_date || "—");
      tr.append(
        cell(c.id),
        cell(c.action_number),
        cell(c.audit_id),
        cell(c.description),
        cell(c.responsible_person || "—"),
        cell(dueText)
      );
      const voeTd = document.createElement("td");
      const vBadge = document.createElement("span");
      vBadge.className = "badge " + (c.voe_status === "EFFECTIVE" ? "badge-ok" : c.voe_status === "NOT_EFFECTIVE" ? "badge-err" : "badge-warn");
      vBadge.textContent = c.voe_status || "PENDING";
      voeTd.appendChild(vBadge);
      tr.appendChild(voeTd);
      const statusLabel = CAPA_STATUS_LABELS[c.status] || c.status;
      const statusText = c.reopen_count > 0 ? `${statusLabel} (إعادة فتح: ${c.reopen_count})` : statusLabel;
      tr.append(cell(statusText));

      const actTd = document.createElement("td");
      actTd.className = "td-actions";

      const viewItemsBtn = document.createElement("button");
      viewItemsBtn.className = "btn btn-sec btn-sm";
      viewItemsBtn.textContent = "المهام";
      viewItemsBtn.onclick = () => openCapaItems(c).catch((e) => showMsg(e.message, true));
      actTd.appendChild(viewItemsBtn);

      if (c.status !== "CLOSED" && c.status !== "CANCELLED") {
        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-sec btn-sm";
        editBtn.textContent = "تحديث البيانات";
        editBtn.onclick = async () => {
          const editFields = [
            { name: "responsible_person", label: "المسؤول عن التنفيذ (نص)", value: c.responsible_person || "" },
            { name: "root_cause", label: "السبب الجذري (Root Cause)", type: "textarea", value: c.root_cause || "" },
            { name: "corrective_action", label: "الإجراء التصحيحي (Corrective Action)", type: "textarea", value: c.corrective_action || "" },
            { name: "due_date", label: "تاريخ الاستحقاق", type: "date", value: (c.due_date || "").slice(0, 10) },
          ];
          if (cachedUsers.length) {
            editFields.unshift({
              name: "owner_user_id",
              label: "المسؤول الفعلي (لفصل المهام)",
              type: "select",
              value: c.owner_user_id ? String(c.owner_user_id) : "",
              options: [
                { value: "", label: "— غير محدد —" },
                ...cachedUsers
                  .filter((u) => u.is_active)
                  .map((u) => ({ value: String(u.id), label: `${u.display_name} (${u.role_key})` })),
              ],
            });
          }
          const vals = await openFormModal({
            title: `تحديث بيانات CAPA #${c.id} (${c.action_number})`,
            fields: editFields,
            submitText: "حفظ البيانات",
          });
          if (!vals) return;
          const payload = {
            responsible_person: vals.responsible_person,
            root_cause: vals.root_cause,
            corrective_action: vals.corrective_action,
            due_date: vals.due_date,
          };
          if (vals.owner_user_id) payload.owner_user_id = Number(vals.owner_user_id);
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}`, {
              method: "PATCH",
              body: JSON.stringify(payload),
            });
            showMsg(`تم تحديث بيانات CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(editBtn);

        if (c.status === "DRAFT") {
          const subBtn = document.createElement("button");
          subBtn.className = "btn btn-sec btn-sm";
          subBtn.textContent = "تقديم";
          subBtn.onclick = async () => {
            try {
              await apiFetch(`/api/v1/capa-actions/${c.id}/submit`, { method: "POST" });
              showMsg(`تم تقديم CAPA #${c.id}`);
              await loadDashboard();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(subBtn);
        }

        const itemBtn = document.createElement("button");
        itemBtn.className = "btn btn-sec btn-sm";
        itemBtn.textContent = "+ مهمة فرعية";
        itemBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `إضافة مهمة تنفيذية لـ CAPA #${c.id}`,
            fields: [
              { name: "title", label: "عنوان المهمة التنفيذية", required: true, placeholder: "مثال: تحديث تعليمات التشغيل وتدريب الفريق" },
              { name: "due_date", label: "تاريخ استحقاق المهمة", type: "date", value: (c.due_date || "").slice(0, 10) },
            ],
            submitText: "إضافة المهمة",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}/items`, {
              method: "POST",
              body: JSON.stringify({ title: vals.title, due_date: vals.due_date }),
            });
            showMsg(`تمت إضافة مهمة لـ CAPA #${c.id}`);
            await openCapaItems(c);
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(itemBtn);

        if (c.status === "OPEN" || c.status === "REOPENED") {
          const approveBtn = document.createElement("button");
          approveBtn.className = "btn btn-sec btn-sm";
          approveBtn.textContent = "اعتماد الخطة";
          approveBtn.onclick = async () => {
            try {
              await apiFetch(`/api/v1/capa-actions/${c.id}/approve-plan`, { method: "POST" });
              showMsg(`تم اعتماد خطة CAPA #${c.id}`);
              await loadDashboard();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(approveBtn);
        }

        if (c.status === "IN_PROGRESS") {
          const compBtn = document.createElement("button");
          compBtn.className = "btn btn-sec btn-sm";
          compBtn.textContent = "إتمام التنفيذ";
          compBtn.onclick = async () => {
            const vals = await openFormModal({
              title: `إتمام تنفيذ CAPA #${c.id}`,
              subtitle: "تنتقل التذكرة إلى حالة (بانتظار التحقق) وتدخل فترة المراقبة",
              fields: [
                {
                  name: "voe_due_date",
                  label: "تاريخ استحقاق التحقق من الفعالية (VoE)",
                  type: "date",
                  value: (c.voe_due_date || "").slice(0, 10),
                  required: true,
                  hint: "يجب اختيار تاريخ مستقبلي (مثلاً بعد 30 أو 60 يوماً)",
                },
              ],
              submitText: "تأكيد إتمام التنفيذ",
              submitClass: "btn btn-ok",
            });
            if (!vals) return;
            try {
              await apiFetch(`/api/v1/capa-actions/${c.id}/complete-execution`, {
                method: "POST",
                body: JSON.stringify({ voe_due_date: vals.voe_due_date }),
              });
              showMsg(`تم إتمام تنفيذ CAPA #${c.id} وبانتظار التحقق`);
              await loadDashboard();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(compBtn);
        }

        const verifyBtn = document.createElement("button");
        verifyBtn.className = "btn btn-sec btn-sm";
        verifyBtn.textContent = "تحقق VoE";
        verifyBtn.onclick = async () => {
          const vals = await openFormModal({
            title: `التحقق من فعالية CAPA #${c.id} (VoE)`,
            subtitle: "يتطلب صلاحية التحقق (capa.verify) ولا يسمح بتحقق المسؤول لنفسه",
            fields: [
              {
                name: "voe_status",
                label: "نتيجة التحقق من الفعالية",
                type: "select",
                value: "EFFECTIVE",
                required: true,
                options: [
                  { value: "EFFECTIVE", label: "فعّال (EFFECTIVE) — جاهز للإغلاق" },
                  { value: "NOT_EFFECTIVE", label: "غير فعّال (NOT_EFFECTIVE) — إعادة فتح تلقائي" },
                ],
              },
              {
                name: "voe_notes",
                label: "ملاحظات وأدلة التحقق",
                type: "textarea",
                value: c.voe_notes || "",
                required: true,
                minLength: 20,
                placeholder: "اذكر الدليل الميداني أو السجلات التي تم فحصها...",
                hint: "حد أدنى 20 حرفاً",
              },
            ],
            submitText: "اعتماد التحقق",
            submitClass: "btn btn-ok",
          });
          if (!vals) return;
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}/verify`, {
              method: "POST",
              body: JSON.stringify({
                voe_status: vals.voe_status,
                voe_notes: vals.voe_notes,
              }),
            });
            showMsg(`تم تسجيل التحقق من الفعالية لـ CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(verifyBtn);

        const closeBtn = document.createElement("button");
        closeBtn.className = "btn btn-ok btn-sm";
        closeBtn.textContent = "إغلاق CAPA";
        closeBtn.disabled = c.voe_status !== "EFFECTIVE";
        if (closeBtn.disabled) {
          closeBtn.title = "يجب التحقق من الفعالية (EFFECTIVE) أولاً قبل الإغلاق";
        }
        closeBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}/close`, { method: "POST" });
            showMsg(`تم إغلاق CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(closeBtn);

        const cancelBtn = document.createElement("button");
        cancelBtn.className = "btn btn-warn btn-sm";
        cancelBtn.textContent = "إلغاء";
        cancelBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/capa-actions/${c.id}`, {
              method: "PATCH",
              body: JSON.stringify({ status: "CANCELLED" }),
            });
            showMsg(`تم إلغاء CAPA #${c.id}`);
            await loadDashboard();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(cancelBtn);
      }
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function openAuditorCerts(aud) {
    activeAuditorForCerts = aud;
    $("auditor-certs-title").textContent = `شهادات المراجع: ${aud.full_name} (${aud.qualification_status})`;
    $("auditor-certs-section").classList.remove("hidden");
    await loadAuditorCerts();
  }

  async function loadAuditorCerts() {
    if (!activeAuditorForCerts) return;
    const rows = await (await apiFetch(`/api/v1/auditors/${activeAuditorForCerts.id}/certificates`)).json();
    const tb = $("auditor-certs-tbody");
    tb.innerHTML = "";
    if (!rows.length) {
      const tr = document.createElement("tr");
      const td = cell("لا توجد شهادات مرفوعة لهذا المراجع بعد.");
      td.colSpan = 7;
      tr.appendChild(td);
      tb.appendChild(tr);
      return;
    }
    rows.forEach((c) => {
      const tr = document.createElement("tr");
      tr.append(cell(c.id), cell(c.cert_title), cell(c.issuer || "—"), cell(c.issue_date || "—"), cell(c.expiry_date || "—"));
      const stTd = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (c.expiry_state === "EXPIRED" ? "badge-err" : c.expiry_state === "EXPIRING_SOON" ? "badge-warn" : "badge-ok");
      badge.textContent = c.days_remaining !== null ? `${c.expiry_state} (${c.days_remaining}d)` : c.expiry_state;
      stTd.appendChild(badge);
      tr.appendChild(stTd);

      const actTd = document.createElement("td");
      actTd.className = "td-actions";
      if (c.stored_file_id) {
        const dlBtn = document.createElement("button");
        dlBtn.className = "btn btn-sec btn-sm";
        dlBtn.textContent = "تنزيل";
        dlBtn.onclick = async () => {
          try {
            const resp = await apiFetch(`/api/v1/files/${c.stored_file_id}/download`);
            const blob = await resp.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `cert_${c.id}`;
            a.click();
            URL.revokeObjectURL(url);
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(dlBtn);
      }
      if (currentUser && (currentUser.role_key === "admin" || currentUser.role_key === "quality_manager")) {
        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-err btn-sm";
        delBtn.textContent = "حذف";
        delBtn.onclick = async () => {
          const ok = await openConfirmModal({
            title: "تأكيد حذف الشهادة",
            message: `هل أنت متأكد من حذف الشهادة "${c.cert_title}"؟`,
            confirmText: "حذف الشهادة",
          });
          if (!ok) return;
          try {
            await apiFetch(`/api/v1/auditors/${activeAuditorForCerts.id}/certificates/${c.id}`, { method: "DELETE" });
            showMsg("تم حذف الشهادة");
            await loadAuditorCerts();
            await loadQualifications();
          } catch (e) { showMsg(e.message, true); }
        };
        actTd.appendChild(delBtn);
      }
      tr.appendChild(actTd);
      tb.appendChild(tr);
    });
  }

  async function loadQualifications() {
    const tb = $("auditors-tbody");
    tb.innerHTML = "";
    const alertBox = $("qual-alerts-box");
    alertBox.classList.add("hidden");
    try {
      const [auds, alerts] = await Promise.all([
        (await apiFetch("/api/v1/auditors")).json(),
        (await apiFetch("/api/v1/auditor-certificates/alerts")).json(),
      ]);
      if (alerts.length) {
        alertBox.textContent = `تنبيه صلاحية الشهادات (${alerts.length}): ` + alerts.map((a) => `${a.auditor_name} — ${a.cert_title} (${a.expiry_state}: ${a.expiry_date})`).join(" | ");
        alertBox.classList.remove("hidden");
      }
      const canManage = currentUser && (currentUser.role_key === "admin" || currentUser.role_key === "quality_manager");
      auds.forEach((au) => {
        const tr = document.createElement("tr");
        tr.append(
          cell(au.id),
          cell(au.full_name),
          cell(au.emp_code || "—"),
          cell(au.job_title || "—"),
          cell(au.auditor_dept || "—"),
          cell(au.team_role || "—"),
          cell(au.qualification_degree || "—"),
          cell(au.qualification_status),
          cell(au.certificates_count)
        );
        const actTd = document.createElement("td");
        actTd.className = "td-actions";

        const certBtn = document.createElement("button");
        certBtn.className = "btn btn-sec btn-sm";
        certBtn.textContent = "الشهادات";
        certBtn.onclick = () => openAuditorCerts(au).catch((e) => showMsg(e.message, true));
        actTd.appendChild(certBtn);

        const dossierBtn = document.createElement("button");
        dossierBtn.className = "btn btn-sm";
        dossierBtn.textContent = "ملف A4";
        dossierBtn.onclick = () => openPrintableHtml(`/api/v1/reports/auditors/${au.id}/print`);
        actTd.appendChild(dossierBtn);

        if (canManage) {
          const editAudBtn = document.createElement("button");
          editAudBtn.className = "btn btn-sec btn-sm";
          editAudBtn.textContent = "تعديل";
          editAudBtn.onclick = async () => {
            const vals = await openFormModal({
              title: `تعديل بيانات المراجع (${au.full_name})`,
              fields: [
                { name: "full_name", label: "الاسم بالكامل", value: au.full_name || "", required: true },
                { name: "emp_code", label: "كود الموظف", value: au.emp_code || "" },
                { name: "job_title", label: "الوظيفة", value: au.job_title || "" },
                { name: "auditor_dept", label: "الإدارة", value: au.auditor_dept || "" },
                { name: "team_role", label: "الدور بالفريق", value: au.team_role || "" },
                { name: "qualification_degree", label: "المؤهل", value: au.qualification_degree || "" },
                { name: "qualification_status", label: "حالة التأهيل", value: au.qualification_status || "" },
              ],
              submitText: "حفظ التعديلات",
            });
            if (!vals) return;
            try {
              await apiFetch(`/api/v1/auditors/${au.id}`, {
                method: "PATCH",
                body: JSON.stringify(vals),
              });
              showMsg(`تم تحديث بيانات المراجع #${au.id}`);
              await loadQualifications();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(editAudBtn);

          const delBtn = document.createElement("button");
          delBtn.className = "btn btn-err btn-sm";
          delBtn.textContent = "حذف";
          delBtn.onclick = async () => {
            const ok = await openConfirmModal({
              title: "تأكيد حذف المراجع",
              message: `هل أنت متأكد من حذف المراجع "${au.full_name}"؟`,
              confirmText: "حذف المراجع",
            });
            if (!ok) return;
            try {
              await apiFetch(`/api/v1/auditors/${au.id}`, { method: "DELETE" });
              showMsg("تم حذف المراجع");
              await loadQualifications();
            } catch (e) { showMsg(e.message, true); }
          };
          actTd.appendChild(delBtn);
        }
        tr.appendChild(actTd);
        tb.appendChild(tr);
      });
    } catch (_) {
      const tr = document.createElement("tr");
      const td = cell("يتطلب صلاحية عرض تأهيل المراجعين (qual.view)");
      td.colSpan = 10;
      tr.appendChild(td);
      tb.appendChild(tr);
    }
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
    cachedTemplates = tpls;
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
      cachedUsers = rows;
      populateCapaOwnerSelect();
      rows.forEach((u) => {
        const tr = document.createElement("tr");
        tr.append(cell(u.id), cell(u.username), cell(u.display_name), cell(u.role_key), cell(u.scope_mode), cell(u.is_active ? "Active" : "Disabled"));
        const td = document.createElement("td");
        td.className = "td-actions";

        const editBtn = document.createElement("button");
        editBtn.className = "btn btn-sec btn-sm";
        editBtn.textContent = "تعديل";
        editBtn.onclick = async () => {
          const curFacId = u.allowed_factory_ids && u.allowed_factory_ids.length ? String(u.allowed_factory_ids[0]) : "";
          const curDeptId = u.allowed_department_ids && u.allowed_department_ids.length ? String(u.allowed_department_ids[0]) : "";
          const vals = await openFormModal({
            title: `تعديل بيانات المستخدم (${u.username})`,
            subtitle: "اترك خانة كلمة المرور فارغة إذا لم ترد تغييرها",
            fields: [
              { name: "display_name", label: "الاسم المعروض", value: u.display_name || "", required: true },
              { name: "email", label: "البريد الإلكتروني", type: "email", value: u.email || "" },
              {
                name: "role_key",
                label: "الدور الوظيفي",
                type: "select",
                value: u.role_key,
                required: true,
                options: [
                  { value: "auditee", label: "مُدقَّق عليه (auditee)" },
                  { value: "auditor", label: "مراجع داخلي (auditor)" },
                  { value: "quality_manager", label: "مدير الجودة (quality_manager)" },
                  { value: "viewer", label: "مشاهد فقط (viewer)" },
                  { value: "admin", label: "مدير النظام (admin)" },
                ],
              },
              {
                name: "scope_mode",
                label: "نطاق الصلاحية",
                type: "select",
                value: u.scope_mode,
                required: true,
                options: [
                  { value: "all", label: "كل المصانع والإدارات (all)" },
                  { value: "factories", label: "مصنع محدد (factories)" },
                  { value: "factory_dept", label: "مصنع وإدارة محددة (factory_dept)" },
                ],
              },
              {
                name: "factory_id",
                label: "المصنع (عند اختيار factories أو factory_dept)",
                type: "select",
                value: curFacId,
                options: [
                  { value: "", label: "— غير محدد —" },
                  ...cachedFactories.map((f) => ({ value: String(f.id), label: `${f.code} - ${f.name}` })),
                ],
              },
              {
                name: "department_id",
                label: "الإدارة (عند اختيار factory_dept)",
                type: "select",
                value: curDeptId,
                options: [
                  { value: "", label: "— غير محدد —" },
                  ...cachedDepartments.map((d) => ({ value: String(d.id), label: `${d.name} (F#${d.factory_id})` })),
                ],
              },
              {
                name: "password",
                label: "كلمة مرور جديدة (اختياري)",
                type: "password",
                value: "",
                placeholder: "اتركها فارغة لعدم التغيير (8 أحرف على الأقل)",
                hint: "تُترك فارغة للإبقاء على كلمة المرور الحالية",
              },
            ],
            submitText: "حفظ التعديلات",
          });
          if (!vals) return;
          if (vals.password && vals.password.length < 8) {
            showMsg("كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل.", true);
            return;
          }
          const scopes = [];
          if (vals.scope_mode === "factories" && vals.factory_id) {
            scopes.push({ factory_id: Number(vals.factory_id), department_id: null });
          } else if (vals.scope_mode === "factory_dept" && vals.factory_id && vals.department_id) {
            scopes.push({ factory_id: Number(vals.factory_id), department_id: Number(vals.department_id) });
          }
          const payload = {
            display_name: vals.display_name,
            email: vals.email,
            role_key: vals.role_key,
            scope_mode: vals.scope_mode,
            scopes,
          };
          if (vals.password) payload.password = vals.password;
          try {
            await apiFetch(`/api/v1/users/${u.id}`, {
              method: "PATCH",
              body: JSON.stringify(payload),
            });
            showMsg(`تم تحديث بيانات المستخدم ${u.username}`);
            await loadUsers();
          } catch (e) { showMsg(e.message, true); }
        };
        td.appendChild(editBtn);

        const isSelf = currentUser && Number(currentUser.id) === Number(u.id);
        const toggleBtn = document.createElement("button");
        toggleBtn.className = u.is_active ? "btn btn-warn btn-sm" : "btn btn-ok btn-sm";
        toggleBtn.textContent = u.is_active ? "تعطيل" : "تفعيل";
        toggleBtn.disabled = !!isSelf;
        if (isSelf) toggleBtn.title = "لا يمكنك تعطيل حسابك الشخصي النشط";
        toggleBtn.onclick = async () => {
          try {
            await apiFetch(`/api/v1/users/${u.id}`, {
              method: "PATCH",
              body: JSON.stringify({ is_active: !u.is_active }),
            });
            showMsg(`تم تحديث حالة المستخدم ${u.username}`);
            await loadUsers();
          } catch (e) { showMsg(e.message, true); }
        };
        td.appendChild(toggleBtn);

        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-err btn-sm";
        delBtn.textContent = "حذف";
        delBtn.disabled = !!isSelf;
        if (isSelf) delBtn.title = "لا يمكنك حذف حسابك الشخصي النشط";
        delBtn.onclick = async () => {
          const ok = await openConfirmModal({
            title: "تأكيد حذف المستخدم",
            message: `هل أنت متأكد من حذف المستخدم "${u.username}"؟ (إذا كان مرتبطاً بتوقيعات أو سجلات سابقة سيرفض النظام الحذف حفاظاً على سجل التدقيق).`,
            confirmText: "حذف المستخدم",
          });
          if (!ok) return;
          try {
            await apiFetch(`/api/v1/users/${u.id}`, { method: "DELETE" });
            showMsg(`تم حذف المستخدم ${u.username}`);
            await loadUsers();
          } catch (e) { showMsg(e.message, true); }
        };
        td.appendChild(delBtn);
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
    const ownerVal = $("capa-owner-user-id") ? $("capa-owner-user-id").value : "";
    const initStatus = $("capa-initial-status") ? $("capa-initial-status").value : "OPEN";
    const payload = {
      audit_id: Number($("capa-audit-id").value),
      action_number: $("capa-num").value.trim(),
      description: $("capa-desc").value.trim(),
      responsible_person: $("capa-responsible").value.trim(),
      due_date: $("capa-due-date").value.trim(),
      initial_status: initStatus,
    };
    if (ownerVal) payload.owner_user_id = Number(ownerVal);
    try {
      await apiFetch("/api/v1/capa-actions", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      $("capa-num").value = "";
      $("capa-desc").value = "";
      $("capa-responsible").value = "";
      $("capa-due-date").value = "";
      if ($("capa-owner-user-id")) $("capa-owner-user-id").value = "";
      showMsg("تم تسجيل الإجراء التصحيحي بنجاح");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  if ($("capa-items-close-btn")) {
    $("capa-items-close-btn").addEventListener("click", () => {
      activeCapaForItems = null;
      $("capa-items-section").classList.add("hidden");
    });
  }

  if ($("capa-sla-escalate-btn")) {
    $("capa-sla-escalate-btn").addEventListener("click", async () => {
      try {
        const res = await (await apiFetch("/api/v1/capa-actions/escalate-overdue-voe", { method: "POST" })).json();
        showMsgParts([
          "تم فحص تأخر التحقق (",
          bidiEl(res.checked_date),
          "): ",
          bidiEl(res.overdue_count),
          " إجراءات متأخرة تم تصعيدها في صندوق الإشعارات.",
        ]);
        await loadEvents();
      } catch (err) { showMsg(err.message, true); }
    });
  }

  $("plan-items-close-btn").addEventListener("click", () => {
    activePlanForItems = null;
    $("plan-items-section").classList.add("hidden");
  });

  $("create-plan-item-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activePlanForItems) return;
    try {
      await apiFetch(`/api/v1/audit-plans/${activePlanForItems.id}/items`, {
        method: "POST",
        body: JSON.stringify({
          department_id: Number($("pi-dept").value),
          auditor_name: $("pi-auditor").value.trim(),
          auditor_dept: $("pi-auditor-dept").value.trim(),
          audit_number: $("pi-audit-num").value.trim(),
          planned_date: $("pi-planned-date").value.trim(),
          notes: $("pi-notes").value.trim(),
        }),
      });
      $("pi-auditor").value = "";
      $("pi-auditor-dept").value = "";
      $("pi-audit-num").value = "";
      $("pi-notes").value = "";
      showMsg("تم إضافة صف خطة التوزيع بنجاح");
      await loadPlanItems();
    } catch (err) { showMsg(err.message, true); }
  });

  $("exec-close-ws-btn").addEventListener("click", () => {
    activeExecAudit = null;
    activeExecSigs = [];
    $("audit-execution-workspace").classList.add("hidden");
  });

  $("exec-sig-form-code").addEventListener("change", () => {
    if (activeExecAudit) {
      renderExecSignatures(activeExecAudit, activeExecSigs, activeExecAudit.status === "CLOSED");
    }
  });

  ["F02", "F03", "F04"].forEach((code) => {
    $(`exec-${code.toLowerCase()}-btn`).addEventListener("click", () => {
      if (activeExecAudit) openPrintableHtml(`/api/v1/reports/audits/${activeExecAudit.id}/print?form=${code}`);
    });
  });

  $("exec-draft-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeExecAudit) return;
    try {
      await apiFetch(`/api/v1/audits/${activeExecAudit.id}/draft`, {
        method: "PUT",
        body: JSON.stringify({
          summary_notes: $("exec-summary-notes").value.trim(),
          expected_version: activeExecAudit.version,
        }),
      });
      showMsg("تم حفظ مسودة المراجعة");
      await loadDashboard();
      await openAuditWorkspace(activeExecAudit.id);
    } catch (err) { showMsg(err.message, true); }
  });

  $("exec-save-all-chk-btn").addEventListener("click", async () => {
    if (!activeExecAudit) return;
    const trs = [...$("exec-checklist-tbody").querySelectorAll("tr[data-item-id]")];
    if (!trs.length) {
      showMsg("لا توجد بنود قائمة فحص لحفظها", true);
      return;
    }
    const responses = trs.map((tr) => ({
      checklist_item_id: Number(tr.dataset.itemId),
      result: tr.querySelector(".exec-chk-result").value,
      evidence_note: tr.querySelector(".exec-chk-evidence").value.trim(),
      action_number: tr.querySelector(".exec-chk-action").value.trim(),
    }));
    try {
      await apiFetch(`/api/v1/audits/${activeExecAudit.id}/checklist-responses/bulk`, {
        method: "POST",
        body: JSON.stringify({ responses, auto_sync_capa: true }),
      });
      showMsg(`تم حفظ (${responses.length}) بند ومزامنة CAPA بنجاح`);
      await loadDashboard();
      await openAuditWorkspace(activeExecAudit.id);
    } catch (err) { showMsg(err.message, true); }
  });

  $("exec-close-audit-btn").addEventListener("click", async () => {
    if (!activeExecAudit) return;
    try {
      await apiFetch(`/api/v1/audits/${activeExecAudit.id}/close`, { method: "POST" });
      showMsg(`تم إغلاق المراجعة #${activeExecAudit.id}`);
      await loadDashboard();
      await openAuditWorkspace(activeExecAudit.id);
    } catch (err) { showMsg(formatSignError(err), true); }
  });

  $("exec-reopen-audit-btn").addEventListener("click", async () => {
    if (!activeExecAudit) return;
    const vals = await openFormModal({
      title: `إعادة فتح المراجعة #${activeExecAudit.id}`,
      subtitle: "سيتم أرشفة التوقيعات الحالية تلقائياً في سجل التوقيعات",
      fields: [
        { name: "reason", label: "سبب إعادة الفتح", type: "textarea", required: true, minLength: 5, hint: "5 أحرف على الأقل" },
      ],
      submitText: "إعادة فتح المراجعة",
      submitClass: "btn btn-warn",
    });
    if (!vals) return;
    try {
      await apiFetch(`/api/v1/audits/${activeExecAudit.id}/reopen`, {
        method: "POST",
        body: JSON.stringify({ reason: vals.reason }),
      });
      showMsg(`تم إعادة فتح المراجعة #${activeExecAudit.id}`);
      await loadDashboard();
      await openAuditWorkspace(activeExecAudit.id);
    } catch (err) { showMsg(err.message, true); }
  });

  if ($("file-entity-type")) {
    $("file-entity-type").addEventListener("change", () => populateFileEntitySelect());
  }
  if ($("file-entity-id")) {
    $("file-entity-id").addEventListener("change", () => syncFileScopeFromEntity());
  }

  $("upload-file-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fileInput = $("file-input");
    if (!fileInput.files || !fileInput.files.length) return;
    syncFileScopeFromEntity();
    const etype = $("file-entity-type") ? $("file-entity-type").value : "audit";
    const eid = $("file-entity-id").value.trim();
    if (!eid) {
      showMsg("اختر السجل المطلوب إرفاق الملف عليه أولاً.", true);
      return;
    }
    const fd = new FormData();
    fd.append("factory_id", $("file-factory").value);
    if ($("file-dept").value) fd.append("department_id", $("file-dept").value);
    fd.append("entity_type", etype);
    fd.append("entity_id", eid);
    fd.append("file", fileInput.files[0]);
    try {
      await apiFetch("/api/v1/files/upload", { method: "POST", body: fd }, true);
      fileInput.value = "";
      showMsg("تم رفع المرفق بنجاح");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("logout-btn").addEventListener("click", async () => {
    try { await apiFetch("/api/v1/auth/logout", { method: "POST" }); } catch (_) {}
    token = "";
    sessionStorage.removeItem("ia_jwt");
    showLogin();
  });

  if ($("theme-toggle")) {
    $("theme-toggle").addEventListener("click", () => {
      currentTheme = currentTheme === "dark" ? "light" : "dark";
      localStorage.setItem("ia_theme", currentTheme);
      applyTheme();
    });
  }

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

  ["dash-filter-factory", "dash-filter-year", "dash-filter-quarter", "dash-filter-dept", "dash-filter-status"].forEach((id) => {
    $(id).addEventListener("change", () => {
      if (id === "dash-filter-factory") {
        $("dash-filter-dept").value = "";
      }
      loadExecutiveDashboard().catch((err) => showMsg(err.message, true));
    });
  });

  if ($("dash-filter-include-drafts")) {
    $("dash-filter-include-drafts").addEventListener("change", () => {
      loadDashboard().catch((err) => showMsg(err.message, true));
    });
  }

  $("dash-reset-filters").addEventListener("click", () => {
    ["dash-filter-factory", "dash-filter-year", "dash-filter-quarter", "dash-filter-dept", "dash-filter-status"].forEach((id) => {
      $(id).value = "";
    });
    if ($("dash-filter-include-drafts")) $("dash-filter-include-drafts").checked = false;
    $("dash-matrix-search").value = "";
    loadDashboard().catch((err) => showMsg(err.message, true));
  });

  // ---- Dynamic KPI Catalog & Saved Filter Cards Customization Modal ----
  let kpiCatalogCache = [];
  let kpiConfigDrafts = [];

  function closeKpiConfigModal() {
    if ($("kpi-config-modal")) $("kpi-config-modal").classList.add("hidden");
  }

  function renderKpiConfigRows() {
    const tb = $("kpi-config-tbody");
    if (!tb) return;
    tb.innerHTML = "";
    const catMap = {};
    kpiCatalogCache.forEach((m) => { catMap[m.key] = m; });

    kpiConfigDrafts.forEach((cfg, idx) => {
      const meta = catMap[cfg.metric_key] || { name_ar: cfg.metric_key, name_en: cfg.metric_key, unit: "percent" };
      const tr = document.createElement("tr");

      // Visible checkbox
      const tdVis = document.createElement("td");
      tdVis.className = "td-nowrap";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = !!cfg.is_visible;
      chk.addEventListener("change", () => { cfg.is_visible = chk.checked; });
      tdVis.appendChild(chk);

      // Display order
      const tdOrd = document.createElement("td");
      tdOrd.className = "td-nowrap";
      const ordInp = document.createElement("input");
      ordInp.type = "number";
      ordInp.min = "1";
      ordInp.value = String(cfg.display_order ?? (idx + 1));
      ordInp.addEventListener("input", () => { cfg.display_order = Number(ordInp.value) || (idx + 1); });
      tdOrd.appendChild(ordInp);

      // Title
      const tdTitle = document.createElement("td");
      const titleInp = document.createElement("input");
      titleInp.type = "text";
      titleInp.value = cfg.custom_title_ar || meta.name_ar;
      titleInp.addEventListener("input", () => {
        const val = titleInp.value.trim();
        cfg.custom_title_ar = val === meta.name_ar ? "" : val;
      });
      tdTitle.appendChild(titleInp);

      // Green threshold
      const tdGreen = document.createElement("td");
      const gInp = document.createElement("input");
      gInp.type = "number";
      gInp.step = "0.5";
      gInp.value = cfg.green_threshold ?? "";
      gInp.addEventListener("input", () => { cfg.green_threshold = gInp.value === "" ? null : Number(gInp.value); });
      tdGreen.appendChild(gInp);

      // Yellow threshold
      const tdYellow = document.createElement("td");
      const yInp = document.createElement("input");
      yInp.type = "number";
      yInp.step = "0.5";
      yInp.value = cfg.yellow_threshold ?? "";
      yInp.addEventListener("input", () => { cfg.yellow_threshold = yInp.value === "" ? null : Number(yInp.value); });
      tdYellow.appendChild(yInp);

      // Saved filters summary
      const tdFlt = document.createElement("td");
      tdFlt.className = "td-nowrap";
      const fltKeys = Object.entries(cfg.filters || {}).filter(([, v]) => v !== null && v !== "");
      tdFlt.textContent = fltKeys.length ? fltKeys.map(([k, v]) => `${k}=${v}`).join(", ") : "عام";

      // Delete (allowed for custom saved-filter cards)
      const tdAct = document.createElement("td");
      tdAct.className = "td-nowrap";
      if (fltKeys.length || kpiConfigDrafts.filter((x) => x.metric_key === cfg.metric_key).length > 1) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-err btn-sm";
        delBtn.textContent = "حذف";
        delBtn.addEventListener("click", async () => {
          try {
            await apiFetch(`/api/v1/dashboard-kpis/configs/${cfg.id}`, { method: "DELETE" });
            kpiConfigDrafts = kpiConfigDrafts.filter((x) => x.id !== cfg.id);
            renderKpiConfigRows();
            showMsg("تم حذف الكارت المخصص");
            await loadExecutiveDashboard();
          } catch (err) {
            showMsg(err.message, true);
          }
        });
        tdAct.appendChild(delBtn);
      } else {
        tdAct.textContent = "أساسي";
      }

      tr.append(tdVis, tdOrd, tdTitle, tdGreen, tdYellow, tdFlt, tdAct);
      tb.appendChild(tr);
    });
  }

  async function openKpiConfigModal() {
    const errBox = $("kpi-config-error");
    if (errBox) errBox.classList.add("hidden");
    try {
      const [cat, cfgs] = await Promise.all([
        (await apiFetch("/api/v1/dashboard-kpis/catalog")).json(),
        (await apiFetch("/api/v1/dashboard-kpis/configs")).json(),
      ]);
      kpiCatalogCache = cat;
      kpiConfigDrafts = cfgs.map((c) => ({ ...c, filters: { ...(c.filters || {}) } }));
      renderKpiConfigRows();
      $("kpi-config-modal").classList.remove("hidden");
    } catch (err) {
      showMsg(err.message, true);
    }
  }

  if ($("dash-customize-kpis-btn")) {
    $("dash-customize-kpis-btn").addEventListener("click", () => { openKpiConfigModal(); });
  }
  if ($("kpi-config-close")) $("kpi-config-close").addEventListener("click", closeKpiConfigModal);
  if ($("kpi-config-cancel")) $("kpi-config-cancel").addEventListener("click", closeKpiConfigModal);

  if ($("kpi-config-save-btn")) {
    $("kpi-config-save-btn").addEventListener("click", async () => {
      try {
        const payload = {
          configs: kpiConfigDrafts.map((c) => ({
            id: c.id,
            custom_title_ar: c.custom_title_ar || "",
            custom_title_en: c.custom_title_en || "",
            is_visible: !!c.is_visible,
            display_order: Number(c.display_order) || 1,
            green_threshold: c.green_threshold,
            yellow_threshold: c.yellow_threshold,
          })),
        };
        await apiFetch("/api/v1/dashboard-kpis/configs", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        closeKpiConfigModal();
        showMsg("تم حفظ إعدادات مؤشرات الأداء بنجاح");
        await loadExecutiveDashboard();
      } catch (err) {
        if ($("kpi-config-error")) {
          $("kpi-config-error").textContent = err.message;
          $("kpi-config-error").classList.remove("hidden");
        }
      }
    });
  }

  if ($("kpi-add-filtered-btn")) {
    $("kpi-add-filtered-btn").addEventListener("click", async () => {
      const metricOpts = kpiCatalogCache.map((m) => ({ value: m.key, label: `${m.name_ar} (${m.key})` }));
      const facOpts = [{ value: "", label: "— حسب الفلتر العام —" }].concat(
        (cachedFactories || []).map((f) => ({ value: String(f.id), label: `${f.code} - ${f.name}` }))
      );
      const deptOpts = [{ value: "", label: "— حسب الفلتر العام —" }].concat(
        (cachedDepartments || []).map((d) => ({ value: String(d.id), label: d.name }))
      );
      const vals = await openFormModal({
        title: "إضافة كارت مؤشر مفلتر (Saved Filter KPI Card)",
        subtitle: "اختر مؤشرًا من المكتبة وخصّص له فلترًا وهدفًا مستقلًا ليظهر ككارت ثابت.",
        fields: [
          { name: "metric_key", label: "المؤشر من المكتبة", type: "select", options: metricOpts, required: true },
          { name: "custom_title_ar", label: "عنوان الكارت بالعربية", placeholder: "مثال: تأخير CAPA — مصنع 1", required: true },
          { name: "factory_id", label: "تثبيت على مصنع (اختياري)", type: "select", options: facOpts },
          { name: "department_id", label: "تثبيت على إدارة (اختياري)", type: "select", options: deptOpts },
          { name: "iso_clause_prefix", label: "بادئة بند ISO (اختياري لمؤشرات المطابقة)", placeholder: "مثال: 7.1 أو 8.5" },
          { name: "green_threshold", label: "حد اللون الأخضر (الهدف)", type: "number", placeholder: "مثال: 0 أو 95" },
          { name: "yellow_threshold", label: "حد اللون الأصفر (تحذير)", type: "number", placeholder: "مثال: 5 أو 85" },
        ],
        submitText: "+ إضافة الكارت",
        submitClass: "btn btn-ok",
      });
      if (!vals) return;
      const meta = kpiCatalogCache.find((m) => m.key === vals.metric_key);
      const allowed = new Set((meta && meta.supported_filters) || []);
      const filters = {};
      if (vals.factory_id && allowed.has("factory_id")) filters.factory_id = Number(vals.factory_id);
      if (vals.department_id && allowed.has("department_id")) filters.department_id = Number(vals.department_id);
      if (vals.iso_clause_prefix && vals.iso_clause_prefix.trim() && allowed.has("iso_clause_prefix")) {
        filters.iso_clause_prefix = vals.iso_clause_prefix.trim();
      }
      try {
        await apiFetch("/api/v1/dashboard-kpis/configs", {
          method: "POST",
          body: JSON.stringify({
            metric_key: vals.metric_key,
            custom_title_ar: vals.custom_title_ar.trim(),
            is_visible: true,
            display_order: kpiConfigDrafts.length + 1,
            green_threshold: vals.green_threshold !== "" ? Number(vals.green_threshold) : null,
            yellow_threshold: vals.yellow_threshold !== "" ? Number(vals.yellow_threshold) : null,
            filters,
          }),
        });
        showMsg("تمت إضافة الكارت المفلتر بنجاح");
        await openKpiConfigModal();
        await loadExecutiveDashboard();
      } catch (err) {
        showMsg(err.message, true);
      }
    });
  }

  $("dash-print-btn").addEventListener("click", () => { window.print(); });
  $("dash-matrix-search").addEventListener("input", () => { renderDashboardMatrix(); });

  $("dash-export-csv").addEventListener("click", () => {
    const rows = (lastDashboardData && lastDashboardData.audit_matrix) || [];
    const header = ["id", "audit_number", "factory_name", "department_name", "year", "quarter", "signatures_count", "nc_count", "open_capas_count", "status"];
    const escCsv = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [header.join(",")].concat(rows.map((r) => header.map((k) => escCsv(r[k])).join(",")));
    const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "executive_dashboard_matrix.csv";
    a.click();
    URL.revokeObjectURL(url);
  });

  $("dash-export-json").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(lastDashboardData || {}, null, 2)], { type: "application/json;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "executive_dashboard_snapshot.json";
    a.click();
    URL.revokeObjectURL(url);
  });

  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      ["factories", "departments", "documents"].forEach((name) => {
        $(`mpanel-${name}`).classList.toggle("hidden", name !== btn.dataset.msub);
      });
    });
  });

  $("m-dept-filter-fac").addEventListener("change", () => { renderMasterTables(); });
  $("m-doc-factory").addEventListener("change", () => { syncDocDeptOptions("m-doc-factory", "m-doc-dept", false); });
  $("m-doc-filter-fac").addEventListener("change", () => {
    syncDocDeptOptions("m-doc-filter-fac", "m-doc-filter-dept", true);
    renderMasterTables();
  });
  $("m-doc-filter-dept").addEventListener("change", () => { renderMasterTables(); });

  $("master-create-factory-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/factories", {
        method: "POST",
        body: JSON.stringify({
          code: $("m-fac-code").value.trim(),
          name: $("m-fac-name").value.trim(),
          name_en: $("m-fac-name-en").value.trim(),
          notes: $("m-fac-notes").value.trim(),
        }),
      });
      $("m-fac-code").value = "";
      $("m-fac-name").value = "";
      $("m-fac-name-en").value = "";
      $("m-fac-notes").value = "";
      showMsg("Factory created successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("master-create-dept-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/departments", {
        method: "POST",
        body: JSON.stringify({
          factory_id: Number($("m-dept-factory").value),
          name: $("m-dept-name").value.trim(),
          manager_name: $("m-dept-manager").value.trim(),
          manager_email: $("m-dept-email").value.trim(),
        }),
      });
      $("m-dept-name").value = "";
      $("m-dept-manager").value = "";
      $("m-dept-email").value = "";
      showMsg("Department created successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("master-create-doc-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/reference-documents", {
        method: "POST",
        body: JSON.stringify({
          factory_id: Number($("m-doc-factory").value),
          department_id: Number($("m-doc-dept").value),
          doc_code: $("m-doc-code").value.trim(),
          doc_title: $("m-doc-title").value.trim(),
          issue_no: $("m-doc-issue").value.trim() || "1",
          rev_no: $("m-doc-rev").value.trim() || "0",
        }),
      });
      $("m-doc-code").value = "";
      $("m-doc-title").value = "";
      showMsg("Reference document created successfully");
      await loadDashboard();
    } catch (err) { showMsg(err.message, true); }
  });

  $("export-xlsx-btn").addEventListener("click", async () => {
    try {
      const resp = await apiFetch("/api/v1/reports/export.xlsx");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "audit_system_export.xlsx";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { showMsg(e.message, true); }
  });

  $("auditor-certs-close-btn").addEventListener("click", () => {
    activeAuditorForCerts = null;
    $("auditor-certs-section").classList.add("hidden");
  });

  $("create-auditor-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/auditors", {
        method: "POST",
        body: JSON.stringify({
          factory_id: $("aud-factory").value ? Number($("aud-factory").value) : null,
          full_name: $("aud-name").value.trim(),
          emp_code: $("aud-code").value.trim(),
          job_title: $("aud-job").value.trim(),
          auditor_dept: $("aud-dept").value.trim(),
          team_role: $("aud-role").value.trim() || "عضو",
          qualification_degree: $("aud-degree").value.trim(),
          qualification_status: $("aud-status").value.trim() || "مؤهل",
        }),
      });
      $("aud-name").value = "";
      $("aud-code").value = "";
      $("aud-job").value = "";
      $("aud-dept").value = "";
      $("aud-degree").value = "";
      showMsg("تم إضافة المراجع بنجاح");
      await loadQualifications();
    } catch (err) { showMsg(err.message, true); }
  });

  $("create-cert-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeAuditorForCerts) return;
    const fd = new FormData();
    fd.append("cert_title", $("cert-title").value.trim());
    fd.append("issuer", $("cert-issuer").value.trim());
    fd.append("issue_date", $("cert-issue").value.trim());
    fd.append("expiry_date", $("cert-expiry").value.trim());
    const fi = $("cert-file");
    if (fi.files && fi.files.length) fd.append("file", fi.files[0]);
    try {
      await apiFetch(`/api/v1/auditors/${activeAuditorForCerts.id}/certificates`, { method: "POST", body: fd }, true);
      $("cert-title").value = "";
      $("cert-issuer").value = "";
      $("cert-issue").value = "";
      $("cert-expiry").value = "";
      fi.value = "";
      showMsg("تم تسجيل الشهادة بنجاح");
      await loadAuditorCerts();
      await loadQualifications();
    } catch (err) { showMsg(err.message, true); }
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchToTab(btn.dataset.tab);
    });
  });

  applyLang();
  initSigFormSelectLabels();
  if (token) {
    loadDashboard().catch(() => showLogin());
  } else {
    showLogin();
  }
})();
