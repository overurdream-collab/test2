/** Administrative directory and review-only dated records; data stays in the existing session. */
import { L, el, panel, field, button, errorState, empty, toast } from "./ui.js";

const rootUrl = "/api/v1/reference/master-data";
const sections = {
  insurers: ["شركات التأمين", "Insurers"],
  providers: ["مقدمو الرعاية", "Providers"],
  beneficiaries: ["المستفيدون", "Beneficiaries"],
  families: ["الأسر", "Families"],
  memberships: ["عضوية الأسرة", "Family memberships"],
  coverage: ["سجلات التغطية", "Coverage records"],
};
const fields = {
  id: ["معرّف السجل للربط", "Record ID for linking"],
  code: ["الرمز", "Code"],
  display_name: ["اسم الجهة", "Organization name"],
  token: ["رمز المستفيد المستعار", "Pseudonymous beneficiary code"],
  kind: ["نوع مقدم الرعاية", "Provider type"],
  beneficiary_id: ["معرّف المستفيد", "Beneficiary ID"],
  insurer_id: ["معرّف شركة التأمين", "Insurer ID"],
  family_id: ["معرّف الأسرة", "Family ID"],
  contract_number: ["مرجع العقد", "Contract reference"],
  evidence_sha256: ["بصمة دليل G2 المستخرج (SHA-256)", "Extracted G2 evidence SHA-256"],
  effective_from: ["من تاريخ (شامل)", "From date (inclusive)"],
  effective_until: ["إلى تاريخ (غير شامل)", "Until date (exclusive)"],
  withdrawn_at: ["تاريخ السحب", "Withdrawn at"],
  at: ["سارية في تاريخ", "Recorded for date"],
  reason: ["سبب سحب السجل", "Withdrawal reason"],
};
const providerTypes = {
  hospital: ["مستشفى", "Hospital"], clinic: ["عيادة", "Clinic"],
  laboratory: ["مختبر", "Laboratory"], radiology: ["أشعة", "Radiology"],
  pharmacy: ["صيدلية", "Pharmacy"], other: ["أخرى", "Other"],
};
const reasons = {
  duplicate: ["سجل مكرر", "Duplicate record"],
  source_corrected: ["تصحيح المصدر", "Source corrected"],
  recorded_in_error: ["سُجّل بالخطأ", "Recorded in error"],
};
const uuid = "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";
const uuidField = { pattern: uuid, maxLength: 36 };
const code = "[A-Za-z0-9][A-Za-z0-9_.\\-]*";
const fieldOptions = {
  code: { pattern: code, maxLength: 80 }, token: { pattern: code, maxLength: 128 },
  beneficiary_id: uuidField, family_id: uuidField, insurer_id: uuidField,
  contract_number: { maxLength: 120 }, evidence_sha256: { pattern: "[0-9a-f]{64}", maxLength: 64 },
  effective_from: { type: "date" }, effective_until: { type: "date" },
};
const createFields = {
  insurers: ["code", "display_name"], providers: ["code", "display_name", "kind"],
  beneficiaries: ["token"], families: ["code"],
  memberships: ["beneficiary_id", "family_id", "evidence_sha256", "effective_from", "effective_until"],
  coverage: ["beneficiary_id", "insurer_id", "contract_number", "evidence_sha256", "effective_from", "effective_until"],
};
const isDated = (kind) => kind === "coverage" || kind === "memberships";
const options = (values) => Object.entries(values).map(([key, text]) => [key, L(...text)]);

function submitButton(label) {
  const b = button(label, null, "button primary");
  b.type = "submit";
  return b;
}

function makeField(key, overrides = {}) {
  return field(key, L(...fields[key]), {
    ...fieldOptions[key],
    ...(key === "kind" ? { options: options(providerTypes) } : {}),
    ...overrides,
  });
}

function valuesOf(form) {
  return Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
}

export function renderMasterData({ root, context, api, demo }) {
  if (demo) {
    root.append(empty(L("غير متاحة في العرض الاصطناعي", "Not available in synthetic preview"),
      L("سجّل الدخول للاتصال بسجلات مؤسستك.", "Sign in to connect to your institution’s registry.")));
    return;
  }
  const mayWrite = context.permissions.includes("master_data.write");
  const shell = panel(L("دليل المؤسسة والتغطيات الزمنية", "Institution directory and dated coverage"),
    L("هذه سجلات إدارية موثقة للمراجعة، ولا تثبت الاستحقاق أو تغير أي مبلغ.",
      "These are administrative evidence records. They do not establish eligibility or change any amounts."));
  const tabs = el("div", null, "actions");
  const body = el("div");
  shell.append(tabs, body);
  root.append(shell);
  // Once navigation/logout detaches this page, discard in-flight results.
  let generation = 0;
  const tabButtons = new Map();
  for (const [kind, label] of Object.entries(sections)) {
    const b = button(L(...label), () => show(kind));
    tabs.append(b);
    tabButtons.set(kind, b);
  }

  function show(kind) {
    const view = ++generation;
    for (const [name, b] of tabButtons) b.setAttribute("aria-pressed", String(kind === name));
    const controls = el("form", null, "form-grid");
    const results = el("div"), editor = el("div");
    const generalStatus = el("div");
    generalStatus.setAttribute("role", "status");
    const selector = isDated(kind) ? ["beneficiary_id", "at"] : [kind === "beneficiaries" ? "token" : "code"];
    for (const key of selector) {
      controls.append(makeField(key, { required: false, ...(key === "at" ? { type: "date" } : {}) }).wrap);
    }
    controls.append(submitButton(isDated(kind) ? L("تصفية", "Filter") : L("بحث بالرمز المطابق", "Search exact code")),
      button(L("مسح البحث", "Clear search"), () => { controls.reset(); void load(); }));
    body.replaceChildren(el("h3", L(...sections[kind])), controls, generalStatus, results, editor);
    let requestNumber = 0;
    const current = () => root.isConnected && generation === view;
    controls.addEventListener("submit", (event) => { event.preventDefault(); void load(); });

    async function load(after = null) {
      const requestId = ++requestNumber;
      const valid = () => current() && requestNumber === requestId;
      const filters = valuesOf(controls);
      const term = !isDated(kind) && filters[selector[0]];
      const query = new URLSearchParams({ limit: "25" });
      if (after) query.set("after", after);
      if (isDated(kind)) {
        for (const key of selector) if (filters[key]) query.set(key, filters[key]);
      }
      generalStatus.textContent = L("جارٍ التحميل…", "Loading…");
      results.replaceChildren();
      try {
        const page = term
          ? await api.request(`${rootUrl}/${kind}/search`, { method: "POST", body: { code: term } })
          : await api.request(`${rootUrl}/${kind}?${query}`);
        if (!valid()) return;
        generalStatus.textContent = "";
        if (isDated(kind) && page.items.length) {
          generalStatus.textContent = L(
            "قد تتداخل السجلات؛ لم يُرجّح النظام أي سجل. السجلات المسحوبة تظهر عند مسح تصفية التاريخ.",
            "Records can overlap; no record is preferred. Clear the date filter to see withdrawals.");
        }
        renderRows(page, after);
      } catch (error) {
        if (!valid() || error.name === "AbortError") return;
        generalStatus.textContent = "";
        results.replaceChildren(errorState(error, () => void load(after)));
      }
    }

    function renderRows(page, after) {
      if (!page.items.length) {
        results.append(empty(L("لا توجد سجلات مطابقة", "No matching records"),
          L("راجع معايير البحث أو أضف سجلاً بصلاحية الكتابة.", "Check the filters or add a record if you have write access."),
          "beneficiaries", true));
      } else {
        const keys = [...createFields[kind], "id", ...(isDated(kind) ? ["withdrawn_at"] : [])];
        const table = el("table"), header = el("thead"), headerRow = el("tr");
        const tableBody = el("tbody"), scroll = el("div", null, "table-scroll");
        for (const key of keys) {
          const th = el("th", L(...fields[key]));
          th.scope = "col";
          headerRow.append(th);
        }
        if (mayWrite && (isDated(kind) || ["insurers", "providers"].includes(kind))) {
          const th = el("th", L("إجراء إداري", "Administrative action"));
          th.scope = "col";
          headerRow.append(th);
        }
        for (const item of page.items) {
          const tr = el("tr");
          for (const key of keys) {
            const val = item[key], translated = key === "kind" && providerTypes[val];
            const cell = el("td", translated ? L(...translated) : val ?? "—");
            if (key === "id" || key.endsWith("_id") || key === "evidence_sha256") {
              cell.classList.add("table-id");
              cell.dir = "ltr";
            }
            tr.append(cell);
          }
          if (mayWrite && isDated(kind)) {
            const action = el("td");
            if (!item.withdrawn_at) action.append(button(L("سحب السجل", "Withdraw record"), () =>
              mutationForm("withdraw", item)));
            tr.append(action);
          } else if (mayWrite && ["insurers", "providers"].includes(kind)) {
            const action = el("td");
            action.append(button(L("تعديل اسم الجهة", "Rename organization"), () => mutationForm("rename", item)));
            tr.append(action);
          }
          tableBody.append(tr);
        }
        header.append(headerRow);
        table.append(header, tableBody);
        scroll.append(table);
        results.append(scroll);
      }
      if (after) results.append(button(L("الصفحة الأولى", "First page"), () => void load()));
      if (page.next_cursor) results.append(button(L("الصفحة التالية", "Next page"), () => void load(page.next_cursor)));
    }

    function mutationForm(mode, item) {
      const create = mode === "create", rename = mode === "rename";
      const form = el("form", null, "form-grid"), area = panel(
        create ? L("إضافة سجل", "Add record") : rename ? L("تعديل اسم الجهة", "Rename organization")
          : L("تأكيد سحب السجل", "Confirm record withdrawal"));
      if (create) {
        for (const key of createFields[kind]) form.append(makeField(key).wrap);
        if (isDated(kind)) area.append(el("p", L(
          "انسخ معرّفات الربط من الدليل، والبصمة من مستند G2 المستخرج في مؤسستك.",
          "Copy linked record IDs from the directory and the SHA-256 from an extracted G2 document in your institution.")));
      } else {
        area.append(el("p", item.id, "table-id"));
        form.append(rename
          ? makeField("display_name", { value: item.display_name }).wrap
          : makeField("reason", { options: [["", L("اختر السبب", "Select a reason")], ...options(reasons)] }).wrap);
      }
      const save = submitButton(create ? L("حفظ السجل", "Save record") : rename ? L("حفظ الاسم", "Save name")
        : L("تأكيد السحب", "Confirm withdrawal"));
      const status = el("div");
      form.append(save, status);
      if (!create) form.append(button(L("إلغاء", "Cancel"), () => mutationForm("create")));
      area.append(form);
      editor.replaceChildren(area);
      if (!create) form.querySelector("input, select")?.focus();
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const payload = valuesOf(form);
        if (create && isDated(kind) && payload.effective_from >= payload.effective_until) {
          status.replaceChildren(errorState(new Error(L("يجب أن يسبق تاريخ البدء تاريخ الانتهاء.",
            "The start date must be before the end date."))));
          return;
        }
        save.disabled = true;
        status.replaceChildren();
        try {
          const path = create ? `${rootUrl}/${kind}` : `${rootUrl}/${kind}/${encodeURIComponent(item.id)}${rename ? "" : "/withdraw"}`;
          if (rename) payload.expected_version = item.version;
          await api.request(path, { method: rename ? "PATCH" : "POST", body: payload });
          if (!current()) return;
          if (form.isConnected) mutationForm("create");
          controls.reset();
          toast(L("تم حفظ الإجراء الإداري.", "Administrative change saved."));
          void load();
        } catch (error) {
          if (!current() || !form.isConnected || error.name === "AbortError") return;
          status.replaceChildren(errorState(error));
        } finally {
          save.disabled = false;
        }
      });
    }

    if (mayWrite) mutationForm("create");
    void load();
  }
  show("insurers");
}
