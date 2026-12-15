"use strict";

// Halaman admin Indikator Pembangunan: jenis tagging (dokumen), indikator,
// serta isian target dan capaian per dokumen.
(() => {
const $ = (selector) => document.querySelector(selector);

const CATEGORY_LABELS = {
  rpjpd: "RPJPD", rpjmd: "RPJMD", rkpd: "RKPD", renstra: "Renstra", tematik: "Tematik",
};
const LEVEL_LABELS = { daerah: "Daerah", perangkat_daerah: "Perangkat daerah", program: "Program" };
const INDICATOR_PAGE_SIZE = 50;
const VALUES_LIMIT = 500;
const NUMBER_PATTERN = /^-?\d+([.,]\d+)?$/;
// Isian yang hanya berisi angka/titik/koma tapi bukan angka sah (mis. "1.234,5")
// dianggap salah ketik, bukan target teks.
const NUMERIC_CHARS_PATTERN = /^[-\d.,\s]+$/;

const elements = {
  identity: $("#admin-identity"),
  mode: $("#indicator-mode"),
  pageStatus: $("#indicator-page-status"),
  sections: {
    values: $("#values-section"),
    indicators: $("#indicators-section"),
    types: $("#types-section"),
    import: $("#import-section"),
  },
  // Target dan capaian
  valuesType: $("#values-type"),
  valuesSearch: $("#values-search"),
  valuesNote: $("#values-note"),
  valuesHead: $("#values-head"),
  valuesBody: $("#values-body"),
  // Indikator
  indicatorNew: $("#indicator-new"),
  indicatorForm: $("#indicator-form"),
  indicatorFormTitle: $("#indicator-form-title"),
  indicatorCode: $("#indicator-code"),
  indicatorName: $("#indicator-name"),
  indicatorUnit: $("#indicator-unit"),
  indicatorLevel: $("#indicator-level"),
  indicatorPolarity: $("#indicator-polarity"),
  indicatorDepartment: $("#indicator-department"),
  indicatorDepartmentHint: $("#indicator-department-hint"),
  indicatorProgramField: $("#indicator-program-field"),
  indicatorProgram: $("#indicator-program"),
  indicatorSource: $("#indicator-source"),
  indicatorDefinition: $("#indicator-definition"),
  indicatorTaggings: $("#indicator-taggings"),
  indicatorSubmit: $("#indicator-submit"),
  indicatorCancel: $("#indicator-cancel"),
  filterQ: $("#indicator-filter-q"),
  filterType: $("#indicator-filter-type"),
  filterLevel: $("#indicator-filter-level"),
  filterDepartment: $("#indicator-filter-department"),
  indicatorBody: $("#indicator-body"),
  indicatorPrev: $("#indicator-prev"),
  indicatorNext: $("#indicator-next"),
  indicatorPageInfo: $("#indicator-page-info"),
  // Jenis tagging
  typeForm: $("#type-form"),
  typeCategory: $("#type-category"),
  typeCode: $("#type-code"),
  typeName: $("#type-name"),
  typeYearStart: $("#type-year-start"),
  typeYearEnd: $("#type-year-end"),
  typeDepartment: $("#type-department"),
  typeDepartmentHint: $("#type-department-hint"),
  typeReference: $("#type-reference"),
  typeDescription: $("#type-description"),
  typeSubmit: $("#type-submit"),
  typeCancel: $("#type-cancel"),
  typeBody: $("#type-body"),
  // Impor Excel
  importType: $("#import-type"),
  importTemplateEmpty: $("#import-template-empty"),
  importTemplateFilled: $("#import-template-filled"),
  importForm: $("#import-form"),
  importFile: $("#import-file"),
  importCheck: $("#import-check"),
  importApply: $("#import-apply"),
  importReport: $("#import-report"),
  importHistory: $("#import-history"),
};

const state = {
  csrfToken: "",
  units: [],
  departments: [],
  programs: [],
  types: [],
  editingTypeId: null,
  editingIndicator: null,
  indicatorOffset: 0,
  indicatorTotal: 0,
  indicators: [],
  valuesRows: [],
  checkedFile: null,
};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, { ...options, csrfToken: state.csrfToken, loginRedirect: true });
}

function setStatus(message, kind = "") {
  elements.pageStatus.textContent = message;
  elements.pageStatus.classList.toggle("is-error", kind === "error");
  elements.pageStatus.classList.toggle("is-success", kind === "success");
}

function debounce(callback, delay = 300) {
  let timer = 0;
  return (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => callback(...args), delay);
  };
}

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function button(label, className, onClick, ariaLabel = "") {
  const node = element("button", `button ${className}`, label);
  node.type = "button";
  if (ariaLabel) node.setAttribute("aria-label", ariaLabel);
  node.addEventListener("click", onClick);
  return node;
}

function messageRow(body, colspan, message, isError = false) {
  const row = element("tr");
  const cell = element("td", `indicator-empty${isError ? " is-error" : ""}`, message);
  cell.colSpan = colspan;
  row.append(cell);
  body.replaceChildren(row);
}

function fillSelect(select, items, emptyLabel, selected = "") {
  const fragment = document.createDocumentFragment();
  if (emptyLabel !== null) fragment.append(new Option(emptyLabel, ""));
  for (const [value, label, title] of items) {
    const option = new Option(label, String(value));
    if (title) option.title = title;
    fragment.append(option);
  }
  select.replaceChildren(fragment);
  select.value = String(selected ?? "");
}

function formatNumber(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(".", ",");
}

function typeById(id) {
  return state.types.find((item) => item.id === Number(id)) || null;
}

function typeLabel(item) {
  return `${item.code} — ${item.name} (${yearRange(item)})`;
}

function yearRange(item) {
  return item.year_start === item.year_end
    ? String(item.year_start)
    : `${item.year_start}–${item.year_end}`;
}

function departmentName(code) {
  return state.departments.find((item) => item.code === code)?.name || code;
}

// ---------------------------------------------------------------------------
// Mode halaman
// ---------------------------------------------------------------------------

function showMode(mode) {
  if (!elements.sections[mode]) mode = "values";
  elements.mode.value = mode;
  for (const [key, section] of Object.entries(elements.sections)) section.hidden = key !== mode;
  if (window.location.hash !== `#${mode}`) history.replaceState(null, "", `#${mode}`);
}

// ---------------------------------------------------------------------------
// Pilihan bersama
// ---------------------------------------------------------------------------

async function loadOptions() {
  const options = await fetchJson("/api/admin/development-indicators/options");
  state.units = options.units;
  state.departments = options.departments;
  state.programs = options.programs;
  const departmentItems = state.departments.map((item) => [item.code, item.name, item.code]);
  fillSelect(elements.indicatorUnit, state.units.map((item) => [item.id, item.name]), "Pilih satuan");
  fillSelect(elements.indicatorDepartment, departmentItems, "Tidak ada");
  fillSelect(elements.typeDepartment, departmentItems, "Tidak ada");
  fillSelect(elements.filterDepartment, departmentItems, "Semua perangkat daerah");
  fillSelect(
    elements.indicatorProgram,
    state.programs.map((item) => [item.code, `${item.code} — ${item.name}`]),
    "Pilih program",
  );
  if (state.units.length === 0) {
    setStatus("Katalog satuan masih kosong. Tambahkan satuan di menu Pengaturan → Indikator Kinerja dan Satuan.", "error");
  }
}

async function loadTypes() {
  const result = await fetchJson("/api/admin/indicator-tagging-types");
  state.types = result.items;
  renderTypes();
  renderTypeSelects();
}

function renderTypeSelects() {
  const items = state.types.map((item) => [item.id, typeLabel(item)]);
  const valuesSelected = elements.valuesType.value;
  fillSelect(elements.valuesType, items, state.types.length ? null : "Belum ada dokumen");
  elements.valuesType.value = typeById(valuesSelected)
    ? valuesSelected
    : String(state.types[0]?.id ?? "");
  const filterSelected = elements.filterType.value;
  fillSelect(elements.filterType, items, "Semua dokumen", typeById(filterSelected) ? filterSelected : "");
  const importSelected = elements.importType.value;
  fillSelect(elements.importType, items, state.types.length ? null : "Belum ada dokumen");
  elements.importType.value = typeById(importSelected)
    ? importSelected
    : String(state.types[0]?.id ?? "");
  syncImportLinks();
  renderReferenceOptions();
  renderTaggingChecklist(state.editingIndicator);
}

// ---------------------------------------------------------------------------
// Jenis tagging
// ---------------------------------------------------------------------------

function renderTypes() {
  if (state.types.length === 0) {
    messageRow(elements.typeBody, 7, "Belum ada dokumen. Mulai dengan menambahkan RPJMD.");
    return;
  }
  const fragment = document.createDocumentFragment();
  for (const item of state.types) {
    const row = element("tr");
    const reference = typeById(item.reference_tagging_type_id);
    const name = element("td");
    name.append(element("span", "", item.name));
    if (item.department_code) {
      name.append(element("small", "indicator-subtext", departmentName(item.department_code)));
    }
    row.append(
      element("td", "", item.code),
      name,
      element("td", "", CATEGORY_LABELS[item.category] || item.category),
      element("td", "", yearRange(item)),
      element("td", "", reference ? reference.code : "—"),
      element("td", "", String(item.indicator_count ?? 0)),
    );
    const actions = element("div", "indicator-actions");
    actions.append(
      button("Edit", "button-secondary", () => editType(item), `Edit ${item.code}`),
      button("Hapus", "button-danger", (event) => void deleteType(item, event.currentTarget), `Hapus ${item.code}`),
    );
    const actionCell = element("td");
    actionCell.append(actions);
    row.append(actionCell);
    fragment.append(row);
  }
  elements.typeBody.replaceChildren(fragment);
}

function renderReferenceOptions() {
  const selected = elements.typeReference.value;
  const items = state.types
    .filter((item) => item.id !== state.editingTypeId)
    .map((item) => [item.id, typeLabel(item)]);
  fillSelect(elements.typeReference, items, "Tanpa acuan", typeById(selected) ? selected : "");
}

function syncTypeForm() {
  const category = elements.typeCategory.value;
  const isRkpd = category === "rkpd";
  elements.typeYearEnd.disabled = isRkpd;
  if (isRkpd) elements.typeYearEnd.value = elements.typeYearStart.value;
  const needsDepartment = category === "renstra";
  elements.typeDepartment.required = needsDepartment;
  elements.typeDepartmentHint.textContent = needsDepartment ? "(wajib untuk Renstra)" : "(opsional)";
  // RKPD baru: pilih otomatis RPJMD yang mencakup tahunnya sebagai acuan.
  const year = Number(elements.typeYearStart.value);
  if (isRkpd && !elements.typeReference.value && year) {
    const rpjmd = state.types.find((item) => item.category === "rpjmd"
      && item.year_start <= year && item.year_end >= year && item.id !== state.editingTypeId);
    if (rpjmd) elements.typeReference.value = String(rpjmd.id);
  }
}

function resetTypeForm() {
  state.editingTypeId = null;
  elements.typeForm.reset();
  elements.typeSubmit.textContent = "Tambah dokumen";
  elements.typeCancel.hidden = true;
  renderReferenceOptions();
  syncTypeForm();
}

function editType(item) {
  state.editingTypeId = item.id;
  renderReferenceOptions();
  elements.typeCategory.value = item.category;
  elements.typeCode.value = item.code;
  elements.typeName.value = item.name;
  elements.typeYearStart.value = item.year_start;
  elements.typeYearEnd.value = item.year_end;
  elements.typeDepartment.value = item.department_code || "";
  elements.typeReference.value = item.reference_tagging_type_id ? String(item.reference_tagging_type_id) : "";
  elements.typeDescription.value = item.description || "";
  elements.typeSubmit.textContent = "Simpan perubahan";
  elements.typeCancel.hidden = false;
  syncTypeForm();
  elements.typeForm.scrollIntoView({ behavior: "smooth", block: "start" });
  elements.typeName.focus({ preventScroll: true });
}

async function saveType(event) {
  event.preventDefault();
  syncTypeForm();
  const body = {
    category: elements.typeCategory.value,
    code: elements.typeCode.value.trim(),
    name: elements.typeName.value.trim(),
    year_start: Number(elements.typeYearStart.value),
    year_end: Number(elements.typeYearEnd.value),
    department_code: elements.typeDepartment.value || null,
    reference_tagging_type_id: elements.typeReference.value ? Number(elements.typeReference.value) : null,
    description: elements.typeDescription.value.trim() || null,
  };
  const editing = state.editingTypeId;
  elements.typeSubmit.disabled = true;
  setStatus("Menyimpan dokumen...");
  try {
    await fetchJson(
      editing ? `/api/admin/indicator-tagging-types/${editing}` : "/api/admin/indicator-tagging-types",
      { method: editing ? "PUT" : "POST", body: JSON.stringify(body) },
    );
    resetTypeForm();
    await loadTypes();
    setStatus(editing ? "Dokumen diperbarui." : `Dokumen ${body.code} ditambahkan.`, "success");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.typeSubmit.disabled = false;
  }
}

async function deleteType(item, control) {
  if (!window.confirm(`Hapus dokumen "${item.code}"?`)) return;
  control.disabled = true;
  setStatus("Menghapus dokumen...");
  try {
    await fetchJson(`/api/admin/indicator-tagging-types/${item.id}`, { method: "DELETE" });
    if (state.editingTypeId === item.id) resetTypeForm();
    await loadTypes();
    setStatus("Dokumen dihapus.", "success");
  } catch (error) {
    setStatus(error.message, "error");
    control.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Indikator
// ---------------------------------------------------------------------------

function renderTaggingChecklist(indicator) {
  const current = new Map((indicator?.taggings || []).map((row) => [row.tagging_type_id, row]));
  const fragment = document.createDocumentFragment();
  if (state.types.length === 0) {
    fragment.append(element("p", "helper-text", "Belum ada dokumen. Tambahkan dulu di bagian Jenis tagging."));
  }
  for (const item of state.types) {
    const tagging = current.get(item.id);
    const row = element("div", "indicator-tagging-row");
    row.dataset.typeId = String(item.id);
    const label = element("label", "indicator-tagging-check");
    const checkbox = element("input");
    checkbox.type = "checkbox";
    checkbox.checked = Boolean(tagging);
    label.append(checkbox, element("span", "", typeLabel(item)));
    const group = element("input", "text-control");
    group.placeholder = "Kelompok (mis. Misi 1 / Sasaran 1.2)";
    group.maxLength = 500;
    group.value = tagging?.group_label || "";
    group.setAttribute("aria-label", `Kelompok pada ${item.code}`);
    const order = element("input", "text-control indicator-order");
    order.type = "number";
    order.step = "1";
    order.value = String(tagging?.sort_order ?? 0);
    order.setAttribute("aria-label", `Urutan pada ${item.code}`);
    order.title = "Urutan tampil";
    const sync = () => { group.disabled = !checkbox.checked; order.disabled = !checkbox.checked; };
    checkbox.addEventListener("change", sync);
    sync();
    row.append(label, group, order);
    fragment.append(row);
  }
  elements.indicatorTaggings.replaceChildren(fragment);
}

function syncIndicatorForm() {
  const level = elements.indicatorLevel.value;
  elements.indicatorDepartment.required = level === "perangkat_daerah";
  elements.indicatorDepartmentHint.textContent = level === "perangkat_daerah" ? "(wajib)" : "(opsional)";
  elements.indicatorProgramField.hidden = level !== "program";
  elements.indicatorProgram.required = level === "program";
}

function openIndicatorForm(indicator = null) {
  state.editingIndicator = indicator;
  elements.indicatorForm.reset();
  elements.indicatorFormTitle.textContent = indicator ? `Edit indikator ${indicator.code}` : "Tambah indikator";
  if (indicator) {
    elements.indicatorCode.value = indicator.code;
    elements.indicatorName.value = indicator.name;
    elements.indicatorUnit.value = String(indicator.unit_id);
    elements.indicatorLevel.value = indicator.level;
    elements.indicatorPolarity.value = indicator.polarity;
    elements.indicatorDepartment.value = indicator.department_code || "";
    elements.indicatorProgram.value = indicator.program_code || "";
    elements.indicatorSource.value = indicator.data_source || "";
    elements.indicatorDefinition.value = indicator.definition || "";
  }
  renderTaggingChecklist(indicator);
  syncIndicatorForm();
  elements.indicatorForm.hidden = false;
  elements.indicatorNew.hidden = true;
  elements.indicatorForm.scrollIntoView({ behavior: "smooth", block: "start" });
  elements.indicatorCode.focus({ preventScroll: true });
}

function closeIndicatorForm() {
  state.editingIndicator = null;
  elements.indicatorForm.hidden = true;
  elements.indicatorNew.hidden = false;
}

function collectTaggings() {
  return Array.from(elements.indicatorTaggings.querySelectorAll(".indicator-tagging-row"))
    .filter((row) => row.querySelector('input[type="checkbox"]').checked)
    .map((row) => {
      const [, group, order] = row.querySelectorAll("input");
      return {
        tagging_type_id: Number(row.dataset.typeId),
        group_label: group.value.trim() || null,
        sort_order: Number.parseInt(order.value, 10) || 0,
      };
    });
}

async function saveIndicator(event) {
  event.preventDefault();
  const taggings = collectTaggings();
  const editing = state.editingIndicator;
  if (editing) {
    const kept = new Set(taggings.map((row) => row.tagging_type_id));
    const removed = editing.taggings.filter((row) => !kept.has(row.tagging_type_id));
    if (removed.length && !window.confirm(
      `Melepas dokumen ${removed.map((row) => row.tagging_code).join(", ")} akan menghapus `
      + "target indikator ini pada dokumen tersebut. Lanjutkan?",
    )) return;
  }
  const level = elements.indicatorLevel.value;
  const body = {
    code: elements.indicatorCode.value.trim(),
    name: elements.indicatorName.value.trim(),
    unit_id: elements.indicatorUnit.value ? Number(elements.indicatorUnit.value) : null,
    level,
    polarity: elements.indicatorPolarity.value,
    department_code: elements.indicatorDepartment.value || null,
    program_code: level === "program" ? elements.indicatorProgram.value || null : null,
    data_source: elements.indicatorSource.value.trim() || null,
    definition: elements.indicatorDefinition.value.trim() || null,
    taggings,
  };
  elements.indicatorSubmit.disabled = true;
  setStatus("Menyimpan indikator...");
  try {
    await fetchJson(
      editing ? `/api/admin/development-indicators/${editing.id}` : "/api/admin/development-indicators",
      { method: editing ? "PUT" : "POST", body: JSON.stringify(body) },
    );
    closeIndicatorForm();
    await Promise.all([loadIndicators(), loadTypes()]);
    setStatus(editing ? "Indikator diperbarui." : `Indikator ${body.code} ditambahkan.`, "success");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.indicatorSubmit.disabled = false;
  }
}

async function deleteIndicator(item, control) {
  if (!window.confirm(`Hapus indikator "${item.code}" beserta seluruh target dan capaiannya?`)) return;
  control.disabled = true;
  setStatus("Menghapus indikator...");
  try {
    await fetchJson(`/api/admin/development-indicators/${item.id}`, { method: "DELETE" });
    if (state.editingIndicator?.id === item.id) closeIndicatorForm();
    if (state.indicators.length === 1 && state.indicatorOffset > 0) {
      state.indicatorOffset -= INDICATOR_PAGE_SIZE;
    }
    await Promise.all([loadIndicators(), loadTypes()]);
    setStatus("Indikator dihapus.", "success");
  } catch (error) {
    setStatus(error.message, "error");
    control.disabled = false;
  }
}

function indicatorQuery() {
  const params = new URLSearchParams({
    limit: String(INDICATOR_PAGE_SIZE),
    offset: String(state.indicatorOffset),
  });
  const q = elements.filterQ.value.trim();
  if (q) params.set("q", q);
  if (elements.filterType.value) params.set("tagging_type_id", elements.filterType.value);
  if (elements.filterLevel.value) params.set("level", elements.filterLevel.value);
  if (elements.filterDepartment.value) params.set("department_code", elements.filterDepartment.value);
  return params;
}

async function loadIndicators() {
  messageRow(elements.indicatorBody, 6, "Memuat data...");
  try {
    const result = await fetchJson(`/api/admin/development-indicators?${indicatorQuery()}`);
    state.indicators = result.items;
    state.indicatorTotal = result.total;
    renderIndicators();
  } catch (error) {
    setStatus(error.message, "error");
    messageRow(elements.indicatorBody, 6, "Daftar indikator tidak dapat dimuat.", true);
  }
}

function renderIndicators() {
  const { indicators, indicatorOffset: offset, indicatorTotal: total } = state;
  elements.indicatorPrev.disabled = offset === 0;
  elements.indicatorNext.disabled = offset + indicators.length >= total;
  indicatorPager.set(Math.floor(offset / INDICATOR_PAGE_SIZE), Math.ceil(total / INDICATOR_PAGE_SIZE));
  elements.indicatorPageInfo.textContent = total
    ? `${offset + 1}–${offset + indicators.length} dari ${total} indikator`
    : "";
  if (indicators.length === 0) {
    messageRow(elements.indicatorBody, 6, total === 0 && offset === 0
      ? "Belum ada indikator yang cocok."
      : "Tidak ada data di halaman ini.");
    return;
  }
  const fragment = document.createDocumentFragment();
  for (const item of indicators) {
    const row = element("tr");
    const name = element("td");
    name.append(element("span", "", item.name));
    const context = [
      item.polarity === "negatif" ? "Polaritas negatif" : item.polarity === "netral" ? "Polaritas netral" : "",
      item.department_code ? departmentName(item.department_code) : "",
      item.program_code || "",
    ].filter(Boolean).join(" · ");
    if (context) name.append(element("small", "indicator-subtext", context));
    const taggings = element("td");
    for (const tagging of item.taggings) {
      const chip = element("span", "indicator-chip", tagging.tagging_code);
      if (tagging.group_label) chip.title = tagging.group_label;
      taggings.append(chip);
    }
    if (item.taggings.length === 0) taggings.textContent = "—";
    const actions = element("div", "indicator-actions");
    actions.append(
      button("Edit", "button-secondary", () => openIndicatorForm(item), `Edit ${item.code}`),
      button("Hapus", "button-danger", (event) => void deleteIndicator(item, event.currentTarget), `Hapus ${item.code}`),
    );
    const actionCell = element("td");
    actionCell.append(actions);
    row.append(
      element("td", "", item.code),
      name,
      element("td", "", item.unit || ""),
      element("td", "", LEVEL_LABELS[item.level] || item.level),
      taggings,
      actionCell,
    );
    fragment.append(row);
  }
  elements.indicatorBody.replaceChildren(fragment);
}

// ---------------------------------------------------------------------------
// Target dan capaian
// ---------------------------------------------------------------------------

function selectedValuesType() {
  return typeById(elements.valuesType.value);
}

function documentYears(item) {
  const years = [];
  for (let year = item.year_start; year <= item.year_end; year += 1) years.push(year);
  return years;
}

function storedTarget(indicator, typeId, year) {
  return indicator.targets.find((row) => row.tagging_type_id === typeId && row.year === year) || null;
}

/** Target dari rantai dokumen acuan untuk ditampilkan samar di sel kosong. */
function inheritedTarget(indicator, type, year) {
  const seen = new Set([type.id]);
  let reference = typeById(type.reference_tagging_type_id);
  while (reference && !seen.has(reference.id)) {
    const target = storedTarget(indicator, reference.id, year);
    if (target && (target.value !== null || target.text_value)) {
      return { code: reference.code, text: target.value !== null ? formatNumber(target.value) : target.text_value };
    }
    seen.add(reference.id);
    reference = typeById(reference.reference_tagging_type_id);
  }
  return null;
}

function cellText(row) {
  if (!row) return "";
  return row.value !== null ? formatNumber(row.value) : row.text_value || "";
}

function valueInput(kind, year, value, label) {
  const input = element("input", `text-control indicator-value-input is-${kind}`);
  input.type = "text";
  input.inputMode = "decimal";
  input.maxLength = 500;
  input.value = value;
  input.dataset.kind = kind;
  input.dataset.year = String(year);
  input.setAttribute("aria-label", label);
  markValueInput(input);
  input.addEventListener("input", () => markValueInput(input));
  return input;
}

function cellKind(raw) {
  const text = raw.trim();
  if (!text) return "empty";
  if (NUMBER_PATTERN.test(text)) return "number";
  return NUMERIC_CHARS_PATTERN.test(text) ? "invalid" : "text";
}

function markValueInput(input) {
  const kind = cellKind(input.value);
  input.classList.toggle("is-text", kind === "text");
  input.classList.toggle("is-invalid", kind === "invalid");
  input.setAttribute("aria-invalid", kind === "invalid" ? "true" : "false");
}

function renderValuesHead(type) {
  const row = element("tr");
  row.append(element("th", "indicator-values-name", "Indikator"));
  const baseline = element("th", "indicator-values-year", `Baseline ${type.year_start - 1}`);
  baseline.title = "Capaian tahun sebelum dokumen berlaku";
  row.append(baseline);
  for (const year of documentYears(type)) {
    const cell = element("th", "indicator-values-year");
    cell.append(element("span", "", String(year)), element("small", "indicator-subtext", "Target / Capaian"));
    row.append(cell);
  }
  row.append(element("th", "indicator-action-column", "Simpan"));
  elements.valuesHead.replaceChildren(row);
}

function renderValueRow(indicator, type) {
  const row = element("tr");
  row.dataset.indicatorId = String(indicator.id);
  const name = element("th", "indicator-values-name");
  name.scope = "row";
  name.append(element("span", "indicator-values-code", indicator.code), element("span", "", indicator.name));
  const tagging = indicator.taggings.find((item) => item.tagging_type_id === type.id);
  const subtext = [indicator.unit, tagging?.group_label, indicator.polarity === "negatif" ? "polaritas negatif" : indicator.polarity === "netral" ? "polaritas netral" : ""]
    .filter(Boolean).join(" · ");
  name.append(element("small", "indicator-subtext", subtext));
  row.append(name);

  const achievements = new Map(indicator.achievements.map((item) => [item.year, item]));
  const baselineYear = type.year_start - 1;
  const baselineCell = element("td");
  baselineCell.append(valueInput(
    "achievement", baselineYear, cellText(achievements.get(baselineYear)),
    `Capaian ${indicator.code} tahun ${baselineYear}`,
  ));
  row.append(baselineCell);

  for (const year of documentYears(type)) {
    const cell = element("td", "indicator-values-cell");
    const target = valueInput("target", year, cellText(storedTarget(indicator, type.id, year)),
      `Target ${indicator.code} tahun ${year}`);
    const inherited = inheritedTarget(indicator, type, year);
    if (inherited) {
      target.placeholder = inherited.text;
      target.title = `Kosong: mengikuti ${inherited.code} (${inherited.text})`;
    }
    const achievement = valueInput("achievement", year, cellText(achievements.get(year)),
      `Capaian ${indicator.code} tahun ${year}`);
    cell.append(target, achievement);
    row.append(cell);
  }

  const actionCell = element("td");
  const save = button("Simpan", "button-primary", () => void saveValueRow(row, indicator.id),
    `Simpan nilai ${indicator.code}`);
  const status = element("small", "indicator-row-status");
  status.setAttribute("role", "status");
  actionCell.append(save, status);
  row.append(actionCell);
  row.addEventListener("input", () => { status.textContent = "Belum disimpan"; status.className = "indicator-row-status is-dirty"; });
  return row;
}

function parsedCell(raw) {
  const text = raw.trim();
  if (!text) return { value: null, text_value: null };
  if (NUMBER_PATTERN.test(text)) return { value: text, text_value: null };
  return { value: null, text_value: text };
}

async function saveValueRow(row, indicatorId) {
  const type = selectedValuesType();
  if (!type) return;
  const status = row.querySelector(".indicator-row-status");
  const control = row.querySelector("button");
  const targets = [];
  const achievements = [];
  const invalid = row.querySelector('.indicator-value-input[aria-invalid="true"]');
  if (invalid) {
    status.textContent = "Angka tidak valid: pakai koma desimal tanpa pemisah ribuan (mis. 1234,5).";
    status.className = "indicator-row-status is-error";
    invalid.focus();
    return;
  }
  for (const input of row.querySelectorAll(".indicator-value-input")) {
    const year = Number(input.dataset.year);
    if (input.dataset.kind === "target") {
      targets.push({ tagging_type_id: type.id, year, ...parsedCell(input.value) });
    } else {
      achievements.push({ year, ...parsedCell(input.value) });
    }
  }
  control.disabled = true;
  status.textContent = "Menyimpan...";
  status.className = "indicator-row-status";
  try {
    const result = await fetchJson(`/api/admin/development-indicators/${indicatorId}/values`, {
      method: "PUT",
      body: JSON.stringify({ targets, achievements }),
    });
    const index = state.valuesRows.findIndex((item) => item.id === indicatorId);
    if (index >= 0) state.valuesRows[index] = result.item;
    const fresh = renderValueRow(result.item, type);
    row.replaceWith(fresh);
    const freshStatus = fresh.querySelector(".indicator-row-status");
    freshStatus.textContent = "Tersimpan";
    freshStatus.className = "indicator-row-status is-success";
  } catch (error) {
    status.textContent = error.message;
    status.className = "indicator-row-status is-error";
    control.disabled = false;
  }
}

async function loadValues() {
  const type = selectedValuesType();
  const columns = type ? documentYears(type).length + 3 : 1;
  if (!type) {
    elements.valuesHead.replaceChildren();
    elements.valuesNote.textContent = "";
    messageRow(elements.valuesBody, 1, "Belum ada dokumen. Tambahkan di bagian Jenis tagging.");
    return;
  }
  renderValuesHead(type);
  const reference = typeById(type.reference_tagging_type_id);
  elements.valuesNote.textContent = [
    `${CATEGORY_LABELS[type.category]} ${yearRange(type)}`,
    reference ? `acuan target: ${reference.code}` : "tanpa dokumen acuan",
    "isi angka dengan koma desimal tanpa pemisah ribuan; teks seperti \"Meningkat\" juga boleh",
  ].join(" · ");
  messageRow(elements.valuesBody, columns, "Memuat data...");
  const params = new URLSearchParams({
    tagging_type_id: String(type.id), detail: "1", limit: String(VALUES_LIMIT),
  });
  const q = elements.valuesSearch.value.trim();
  if (q) params.set("q", q);
  try {
    const result = await fetchJson(`/api/admin/development-indicators?${params}`);
    state.valuesRows = result.items.sort((left, right) => {
      const order = (item) => item.taggings.find((row) => row.tagging_type_id === type.id)?.sort_order ?? 0;
      return order(left) - order(right) || left.code.localeCompare(right.code);
    });
    if (state.valuesRows.length === 0) {
      messageRow(elements.valuesBody, columns, q
        ? "Tidak ada indikator yang cocok."
        : "Belum ada indikator pada dokumen ini. Centang dokumen ini di form indikator.");
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const indicator of state.valuesRows) fragment.append(renderValueRow(indicator, type));
    elements.valuesBody.replaceChildren(fragment);
    if (result.total > result.items.length) {
      elements.valuesNote.textContent += ` · menampilkan ${result.items.length} dari ${result.total}; persempit dengan pencarian`;
    }
  } catch (error) {
    setStatus(error.message, "error");
    messageRow(elements.valuesBody, columns, "Data target tidak dapat dimuat.", true);
  }
}


// ---------------------------------------------------------------------------
// Impor Excel
// ---------------------------------------------------------------------------

const SUMMARY_LABELS = [
  ["rows", "baris dibaca"],
  ["indicators_created", "indikator baru"],
  ["indicators_updated", "indikator diperbarui"],
  ["taggings_added", "indikator masuk dokumen"],
  ["target_set", "target diisi/diubah"],
  ["target_cleared", "target dihapus"],
  ["achievement_set", "capaian diisi/diubah"],
  ["achievement_cleared", "capaian dihapus"],
];

function syncImportLinks() {
  const type = typeById(elements.importType.value);
  for (const [link, filled] of [[elements.importTemplateEmpty, false], [elements.importTemplateFilled, true]]) {
    if (type) {
      link.href = `/api/admin/indicator-tagging-types/${type.id}/template${filled ? "?isi=1" : ""}`;
      link.removeAttribute("aria-disabled");
    } else {
      link.removeAttribute("href");
      link.setAttribute("aria-disabled", "true");
    }
  }
  resetImportCheck();
}

function resetImportCheck() {
  state.checkedFile = null;
  elements.importApply.disabled = true;
}

function renderImportReport(report, kind) {
  const box = elements.importReport;
  box.hidden = false;
  box.className = `indicator-import-report is-${kind}`;
  const title = element("strong", "", kind === "error"
    ? report.error || "Impor gagal."
    : report.dry_run
      ? `Pemeriksaan ${report.document} lolos. Belum ada data yang diubah; klik Terapkan untuk menyimpan.`
      : `Impor ${report.document} diterapkan.`);
  const nodes = [title];
  if (report.summary && kind === "success") {
    const list = element("ul", "indicator-import-summary");
    for (const [key, label] of SUMMARY_LABELS) {
      if (report.summary[key] === undefined) continue;
      const item = element("li");
      item.append(element("b", "", String(report.summary[key])), document.createTextNode(` ${label}`));
      list.append(item);
    }
    nodes.push(list);
  }
  if (report.errors?.length) {
    const list = element("ol", "indicator-import-errors");
    for (const message of report.errors) list.append(element("li", "", message));
    nodes.push(list);
    if (report.error_count > report.errors.length) {
      nodes.push(element("p", "helper-text", `Ditampilkan ${report.errors.length} dari ${report.error_count} galat.`));
    }
  }
  box.replaceChildren(...nodes);
}

async function sendImport(dryRun) {
  const type = typeById(elements.importType.value);
  const file = elements.importFile.files[0];
  if (!type || !file) {
    renderImportReport({ error: "Pilih dokumen dan file Excel terlebih dahulu." }, "error");
    return;
  }
  const body = new FormData();
  body.append("file", file);
  body.append("dry_run", dryRun ? "1" : "0");
  const control = dryRun ? elements.importCheck : elements.importApply;
  elements.importCheck.disabled = true;
  elements.importApply.disabled = true;
  setStatus(dryRun ? "Memeriksa file..." : "Menerapkan impor...");
  try {
    const endBusy = window.PPM.beginBusy();
    let response;
    try {
      response = await fetch(`/api/admin/indicator-tagging-types/${type.id}/import`, {
        method: "POST",
        body,
        headers: { Accept: "application/json", "X-CSRF-Token": state.csrfToken },
      });
    } finally {
      endBusy();
    }
    let report = {};
    try { report = await response.json(); } catch { report = {}; }
    if (response.status === 401) { window.location.replace("/login"); return; }
    if (!response.ok) {
      renderImportReport({ error: report.error || `Permintaan gagal (${response.status}).`, ...report }, "error");
      setStatus("");
      resetImportCheck();
      return;
    }
    renderImportReport(report, "success");
    setStatus("");
    if (dryRun) {
      state.checkedFile = file;
      elements.importApply.disabled = false;
    } else {
      resetImportCheck();
      elements.importForm.reset();
      await Promise.all([loadTypes(), loadIndicators(), loadValues(), loadImportHistory()]);
    }
  } catch (error) {
    renderImportReport({ error: error.message }, "error");
    resetImportCheck();
  } finally {
    elements.importCheck.disabled = false;
    if (control === elements.importApply && state.checkedFile) elements.importApply.disabled = false;
  }
}

async function loadImportHistory() {
  try {
    const result = await fetchJson("/api/admin/uploads?kind=indikator_pembangunan&limit=10");
    if (!result.items.length) {
      elements.importHistory.replaceChildren(element("li", "helper-text", "Belum ada impor yang diterapkan."));
      return;
    }
    elements.importHistory.replaceChildren(...result.items.map((item) => {
      const row = element("li");
      const link = element("a", "", item.filename);
      link.href = item.download_url;
      row.append(link, element("span", "helper-text", ` · ${item.uploaded_at.slice(0, 16)}`));
      return row;
    }));
  } catch (error) {
    elements.importHistory.replaceChildren(element("li", "helper-text", "Riwayat tidak dapat dimuat."));
  }
}

// ---------------------------------------------------------------------------
// Inisialisasi
// ---------------------------------------------------------------------------

async function initialize() {
  try {
    const auth = await fetchJson("/api/auth/session");
    state.csrfToken = auth.csrf_token;
    if (!auth.authenticated) {
      window.location.replace("/login");
      return;
    }
    elements.identity.textContent = `Login sebagai ${auth.username}`;
    await Promise.all([loadOptions(), loadTypes()]);
    const hashMode = window.location.hash.slice(1);
    showMode(elements.sections[hashMode] ? hashMode : state.types.length ? "values" : "types");
    resetTypeForm();
    if (!elements.pageStatus.classList.contains("is-error")) setStatus("");
    await Promise.all([loadIndicators(), loadValues(), loadImportHistory()]);
  } catch (error) {
    setStatus(error.message, "error");
  }
}

elements.mode.addEventListener("change", () => showMode(elements.mode.value));
elements.typeForm.addEventListener("submit", (event) => void saveType(event));
elements.typeCancel.addEventListener("click", () => { resetTypeForm(); setStatus(""); });
elements.typeCategory.addEventListener("change", syncTypeForm);
elements.typeYearStart.addEventListener("input", syncTypeForm);

elements.indicatorNew.addEventListener("click", () => openIndicatorForm());
elements.indicatorCancel.addEventListener("click", closeIndicatorForm);
elements.indicatorForm.addEventListener("submit", (event) => void saveIndicator(event));
elements.indicatorLevel.addEventListener("change", syncIndicatorForm);
const reloadIndicators = () => { state.indicatorOffset = 0; void loadIndicators(); };
elements.filterQ.addEventListener("input", debounce(reloadIndicators));
for (const filter of [elements.filterType, elements.filterLevel, elements.filterDepartment]) {
  filter.addEventListener("change", reloadIndicators);
}
const indicatorPager = window.PPM.attachPager({
  previous: elements.indicatorPrev,
  next: elements.indicatorNext,
  goTo: (page) => {
    state.indicatorOffset = page * INDICATOR_PAGE_SIZE;
    void loadIndicators();
  },
});
elements.indicatorPrev.addEventListener("click", () => {
  state.indicatorOffset = Math.max(0, state.indicatorOffset - INDICATOR_PAGE_SIZE);
  void loadIndicators();
});
elements.indicatorNext.addEventListener("click", () => {
  state.indicatorOffset += INDICATOR_PAGE_SIZE;
  void loadIndicators();
});

elements.valuesType.addEventListener("change", () => void loadValues());
elements.valuesSearch.addEventListener("input", debounce(() => void loadValues()));
// Data lain bisa berubah di bagian lain; segarkan tabel nilai saat dibuka.
elements.mode.addEventListener("change", () => {
  if (elements.mode.value === "values") void loadValues();
});

elements.importType.addEventListener("change", syncImportLinks);
elements.importFile.addEventListener("change", resetImportCheck);
elements.importForm.addEventListener("submit", (event) => {
  event.preventDefault();
  void sendImport(true);
});
elements.importApply.addEventListener("click", () => {
  if (state.checkedFile && state.checkedFile === elements.importFile.files[0]) void sendImport(false);
});


void initialize();
})();
