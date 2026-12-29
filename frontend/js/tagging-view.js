"use strict";

// Komponen bersama daftar tagging: rangkuman, pohon Sub Unit > Sub Kegiatan > Paket, cari,
// pagination, unduh Excel/PDF. Dipakai halaman Tagging dan halaman Anggaran Stunting/Kemiskinan.
// Elemen dicari lewat id yang sama (tagging-*); jenis tagging, tahun, dan tahapan diatur
// pemanggil lewat setContext().
(() => {
function createTaggingView(options = {}) {
const exportName = options.exportName || "tagging";
const exportTitle = options.exportTitle || "Tagging";
const $ = (id) => document.querySelector(`#${id}`);
const elements = {
  status: options.status || $("tagging-status"),
  summary: $("tagging-summary"),
  count: $("tagging-count"),
  searchForm: $("tagging-search-form"),
  searchInput: $("tagging-search"),
  searchButton: $("tagging-search-button"),
  clearSearch: $("tagging-clear-search"),
  toggleAll: $("tagging-toggle-all"),
  levelFilter: $("tagging-level-filter"),
  rows: $("tagging-rows"),
  pageIndicator: $("tagging-page-indicator"),
  previous: $("tagging-previous"),
  next: $("tagging-next"),
  excel: $("tagging-export-excel"),
  pdf: $("tagging-export-pdf"),
  exportSubunits: $("tagging-export-subunits"),
};

const state = {
  year: null,
  stageId: null,
  typeCode: "",
  subtaggingId: "",
  search: "",
  pageSize: 10,
  offset: 0,
  total: 0,
  requestId: 0,
  periods: [],
  summary: null,
  items: [],
  rawItems: [],
  expandedRows: new Set(),
  subUnits: [],
};

// Halaman yang punya kolom "Sub Tagging" menaruh lencananya di kolom itu.
const subtaggingColumn = Boolean($("tagging-subtagging-head"));

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, options);
}

function setStatus(message, isError = false) {
  if (!elements.status) return;
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", isError);
}

function formatNumber(value) {
  return PPM.formatNumber(value, { fraction: 2, empty: "0" });
}

function formatCurrency(value) {
  if (value === null || value === undefined) return "—";
  return `Rp ${formatNumber(value)}`;
}

function makeCell(value, numeric = false) {
  const cell = document.createElement("td");
  if (numeric) cell.classList.add("numeric-cell");
  cell.textContent = value === null || value === undefined || value === ""
    ? "—"
    : String(value);
  return cell;
}

function renderSummary(summary, periods) {
  const fragment = document.createDocumentFragment();
  const rowOf = (name) => {
    const row = document.createElement("div");
    row.className = `tagging-summary-row tagging-summary-${name}`;
    return row;
  };
  const countRow = rowOf("counts");
  const totalsRow = rowOf("totals");
  const periodRow = rowOf("periods");
  const addCard = (container, label, value, note = "") => {
    const card = document.createElement("article");
    card.className = "tagging-summary-card";
    const title = document.createElement("span");
    title.textContent = label;
    const amount = document.createElement("strong");
    amount.textContent = typeof value === "number" ? formatNumber(value) : String(value);
    card.append(title, amount);
    if (note) {
      const small = document.createElement("small");
      small.className = "tagging-period-percentage";
      small.textContent = note;
      card.append(small);
    }
    container.append(card);
  };
  addCard(countRow, "Jumlah Perangkat Daerah", summary.department_count ?? 0);
  addCard(countRow, "Jumlah Program", summary.program_count ?? 0);
  addCard(countRow, "Jumlah Kegiatan", summary.kegiatan_count ?? 0);
  addCard(countRow, "Jumlah Sub Kegiatan", summary.subactivity_count);
  addCard(totalsRow, "Anggaran", formatCurrency(summary.budget));
  addCard(
    totalsRow,
    "Porsi dari total APBD",
    summary.share_percent === null || summary.share_percent === undefined ? "—" : `${formatNumber(summary.share_percent)}%`,
    summary.total_apbd ? `dari ${formatCurrency(summary.total_apbd)}` : "",
  );
  addCard(totalsRow, "Realisasi Total", formatCurrency(summary.realization_total));
  addCard(totalsRow, "Persentase Realisasi Total", `${formatNumber(summary.realization_percentage)}%`);
  for (const period of periods) {
    const value = Number(summary.realization_by_period[period.name] || 0);
    addCard(
      periodRow,
      period.label || `Triwulan ${period.name}`,
      formatCurrency(value),
      `${formatNumber(summary.budget ? (value / summary.budget) * 100 : 0)}% dari anggaran`,
    );
  }
  fragment.append(countRow, totalsRow, periodRow);
  const subtypePanel = buildSubtypePanel(summary.by_subtagging);
  if (subtypePanel) fragment.append(subtypePanel);
  elements.summary.replaceChildren(fragment);
}

// Panel anggaran per sub tagging: anggaran penuh tiap sub tagging; total jenis tagging tanpa duplikat.
function buildSubtypePanel(data) {
  if (!data || !data.has_subtypes) return null;
  const panel = document.createElement("section");
  panel.className = "tagging-subtypes";
  const heading = document.createElement("h3");
  heading.textContent = "Anggaran per sub tagging";
  panel.append(heading);
  const total = data.total || { budget: 0, subactivity_count: 0 };
  const note = document.createElement("p");
  note.className = "helper-text";
  note.textContent = data.overlap_count > 0
    ? `${formatNumber(data.overlap_count)} sub kegiatan masuk lebih dari satu sub tagging dan dihitung penuh di tiap sub tagging, `
      + "sehingga jumlah baris dapat melebihi total jenis tagging (yang menghitung tiap sub kegiatan sekali)."
    : "Tiap sub tagging menampilkan anggaran penuh sub kegiatan di dalamnya.";
  panel.append(note);
  const wrap = document.createElement("div");
  wrap.className = "tagging-subtypes-table-wrap";
  const table = document.createElement("table");
  table.className = "tagging-subtypes-table";
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of ["Sub tagging", "Sub kegiatan", "Anggaran", "% dari total jenis tagging", "Realisasi", ""]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = label;
    if (label && label !== "Sub tagging") th.classList.add("numeric-cell");
    headRow.append(th);
  }
  head.append(headRow);
  const body = document.createElement("tbody");
  const share = (budget) => (total.budget ? `${formatNumber((budget / total.budget) * 100)}%` : "—");
  for (const item of data.items) {
    if (item.id === null && item.subactivity_count === 0) continue;
    const row = document.createElement("tr");
    const key = item.id === null ? "none" : String(item.id);
    const active = state.subtaggingId === key;
    row.classList.toggle("is-active", active);
    row.append(makeCell(item.name));
    row.append(makeCell(formatNumber(item.subactivity_count), true));
    row.append(makeCell(formatCurrency(item.budget), true));
    row.append(makeCell(share(item.budget), true));
    row.append(makeCell(item.realization === null ? "—" : formatCurrency(item.realization), true));
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button button-secondary";
    button.textContent = active ? "Tampilkan semua" : "Lihat daftar";
    button.setAttribute("aria-pressed", String(active));
    button.addEventListener("click", () => {
      state.subtaggingId = active ? "" : key;
      state.offset = 0;
      void loadTagging();
    });
    action.append(button);
    row.append(action);
    body.append(row);
  }
  const foot = document.createElement("tr");
  foot.className = "tagging-subtypes-total";
  foot.append(makeCell("Total jenis tagging (tanpa duplikat)"));
  foot.append(makeCell(formatNumber(total.subactivity_count), true));
  foot.append(makeCell(formatCurrency(total.budget), true));
  foot.append(makeCell("100%", true));
  foot.append(makeCell(total.realization === null ? "—" : formatCurrency(total.realization), true));
  foot.append(document.createElement("td"));
  body.append(foot);
  table.append(head, body);
  wrap.append(table);
  panel.append(wrap);
  return panel;
}

function periodForQuarter(quarter) {
  const roman = ["I", "II", "III", "IV"][quarter - 1];
  return state.periods.find((period) => {
    const label = String(period.label || period.name).toLocaleUpperCase("id-ID");
    const token = label.trim().split(/\s+/).pop();
    return token === roman || token === String(quarter);
  });
}

// Tingkat terdalam untuk "Buka semua": Paket/Kelompok, atau Rekening Belanja bila dipilih.
function deepestLevel() {
  return elements.levelFilter.value === "rekening" ? "rekening" : "paket";
}

function expandableNodes() {
  const nodes = [];
  const maxLevel = levelIndex[deepestLevel()];
  walkTree(state.items, (node) => {
    if (node.children.some((child) => levelIndex[child.level] <= maxLevel)) nodes.push(node);
  });
  return nodes;
}

function updateToggleAll() {
  const expandable = expandableNodes();
  const allExpanded = expandable.length > 0
    && expandable.every((node) => state.expandedRows.has(node.id));
  elements.toggleAll.hidden = state.items.length === 0;
  elements.toggleAll.disabled = state.items.length === 0;
  elements.toggleAll.textContent = allExpanded
    ? "Tutup semua rincian"
    : "Buka semua rincian";
}

const LEVELS = ["sub_unit", "program", "kegiatan", "sub_kegiatan", "paket", "rekening"];
const levelIndex = Object.fromEntries(LEVELS.map((name, index) => [name, index]));
const codeCollator = new Intl.Collator("id", { numeric: true });

function treeNode(level, id, code, name, extra = {}) {
  return {
    id, code: code || "", name, level, children: [], map: new Map(),
    budget: 0, realization_total: 0, realization_by_period: {}, subtags: new Map(), ...extra,
  };
}

function childNode(parent, key, create) {
  if (!parent.map.has(key)) parent.map.set(key, create());
  return parent.map.get(key);
}

function addPeriods(target, source) {
  for (const [name, value] of Object.entries(source || {})) {
    target[name] = (target[name] || 0) + Number(value || 0);
  }
}

function addSubtaggings(node, subtaggings) {
  for (const entry of subtaggings || []) node.subtags.set(entry.id, entry.name);
}

function addAccounts(parent, accounts) {
  let last = null;
  for (const account of accounts || []) {
    last = childNode(parent, `rekening:${account.code}:${account.name}`, () => treeNode(
      "rekening", `${parent.id}:rekening:${account.code}:${account.name}`, account.code, account.name,
      { budget: Number(account.budget || 0), realization_total: null, sumber_dana: account.sumber_dana || "" },
    ));
  }
  return last;
}

function packageChild(activity, activityKey, id, name) {
  return childNode(activity, String(id), () => treeNode(
    "paket", `package:${activityKey}:${id}`, "", name, { fullBudget: null, realization_total: null },
  ));
}

// Susun item datar menjadi pohon: Sub Unit → Program → Kegiatan → Sub Kegiatan → Paket → Rekening.
function buildTree(items) {
  const roots = { map: new Map() };
  for (const item of items) {
    const unit = childNode(roots, String(item.sub_unit_id), () => treeNode(
      "sub_unit", `sub_unit:${item.sub_unit_id}`, item.sub_unit_code,
      item.sub_unit_name || item.opd_name, { sub_unit_id: item.sub_unit_id },
    ));
    const program = childNode(unit, String(item.program_id), () => treeNode(
      "program", `program:${item.sub_unit_id}:${item.program_id}`,
      item.program_code, item.program_name || "Program tidak diketahui",
    ));
    const kegiatan = childNode(program, String(item.kegiatan_id), () => treeNode(
      "kegiatan", `kegiatan:${item.sub_unit_id}:${item.kegiatan_id}`,
      item.kegiatan_code, item.kegiatan_name || "Kegiatan tidak diketahui",
    ));
    const activityKey = `${item.sub_unit_id}:${item.sub_kegiatan_id}`;
    const activity = childNode(kegiatan, activityKey, () => treeNode(
      "sub_kegiatan", `sub_kegiatan:${activityKey}`, item.sub_kegiatan_code,
      item.sub_kegiatan_name, {
        parentBudget: null,
        realization_total: Number(item.realization_total || 0),
        realization_by_period: item.realization_by_period || {},
      },
    ));
    const hasPackage = item.paket_kelompok_id !== null && item.paket_kelompok_id !== undefined;
    const packageNode = hasPackage
      ? packageChild(activity, activityKey, item.paket_kelompok_id, item.paket_kelompok_name)
      : null;
    if (item.rekening_id !== null && item.rekening_id !== undefined) {
      // Tagging sampai rekening belanja: hanya rekening itu yang muncul.
      const account = addAccounts(packageNode || activity, item.accounts);
      if (account) addSubtaggings(account, item.subtaggings);
    } else if (packageNode) {
      packageNode.fullBudget = Number(item.budget || 0);
      addSubtaggings(packageNode, item.subtaggings);
      addAccounts(packageNode, item.accounts);
    } else {
      activity.parentBudget = Number(item.budget || 0);
      addSubtaggings(activity, item.subtaggings);
      for (const child of item.children || []) {
        const node = packageChild(activity, activityKey, child.paket_kelompok_id, child.paket_kelompok_name);
        node.fullBudget = Number(child.budget || 0);
        addAccounts(node, child.accounts);
      }
      addAccounts(activity, item.accounts);
    }
  }

  const sumBudget = (nodes) => nodes.reduce((total, child) => total + child.budget, 0);

  function finish(node) {
    node.children = Array.from(node.map.values());
    delete node.map;
    if (node.level === "rekening") return node;
    if (node.level === "paket") {
      node.children.forEach(finish);
      // Paket yang ditag utuh memakai anggaran paket; selain itu jumlah rekening yang ditag.
      node.budget = node.fullBudget ?? sumBudget(node.children);
      return node;
    }
    if (node.level !== "sub_kegiatan") {
      node.children.sort((a, b) => codeCollator.compare(a.code, b.code));
    }
    if (node.level === "sub_kegiatan") {
      node.children.forEach(finish);
      node.budget = node.parentBudget ?? sumBudget(node.children);
      // Baris sub kegiatan menampilkan gabungan sub tagging paket/rekening di dalamnya.
      walkTree(node.children, (child) => {
        for (const [id, name] of child.subtags) node.subtags.set(id, name);
      });
      return node;
    }
    for (const child of node.children) {
      finish(child);
      node.budget += child.budget;
      node.realization_total += Number(child.realization_total || 0);
      addPeriods(node.realization_by_period, child.realization_by_period);
    }
    return node;
  }
  return Array.from(roots.map.values()).map(finish);
}

function walkTree(nodes, visit) {
  for (const node of nodes) {
    visit(node);
    walkTree(node.children, visit);
  }
}

function renderItems(items, resetExpanded = true) {
  if (resetExpanded) state.expandedRows.clear();
  const fragment = document.createDocumentFragment();
  if (items.length === 0) {
    const row = document.createElement("tr");
    const cell = makeCell("Tidak ada tagging untuk filter ini.");
    cell.colSpan = subtaggingColumn ? 9 : 8;
    row.append(cell);
    fragment.append(row);
  }

  state.items = buildTree(items);
  const filterLevel = elements.levelFilter.value || "sub_unit";
  const maxLevel = levelIndex[filterLevel] ?? LEVELS.length - 1;

  function appendItem(item, container = fragment, isChild = false) {
    const row = document.createElement("tr");
    row.className = `tagging-hierarchy-row tagging-${item.level}`;
    const rowId = String(item.id);
    const children = item.children.filter((child) => levelIndex[child.level] <= maxLevel);
    const hasChildren = children.length > 0;
    const isExpanded = state.expandedRows.has(rowId);
    if (hasChildren && levelIndex[item.level] < maxLevel) {
      row.tabIndex = 0;
      row.setAttribute("aria-expanded", String(isExpanded));
      row.addEventListener("click", (event) => {
        if (event.target.closest("button")) return;
        toggleRow(item);
      });
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggleRow(item);
        }
      });
    }

    row.append(makeCell(item.code));
    const badges = Array.from(item.subtags.values(), (name) => {
      const badge = document.createElement("span");
      badge.className = "subtagging-badge";
      badge.textContent = name;
      return badge;
    });
    if (subtaggingColumn) {
      const cell = document.createElement("td");
      cell.className = "tagging-subtagging-cell";
      if (badges.length) cell.append(...badges);
      else cell.textContent = "—";
      row.append(cell);
    }
    const hierarchy = document.createElement("td");
    hierarchy.className = "tagging-hierarchy-cell";
    const details = document.createElement("div");
    details.className = `tagging-hierarchy-content tagging-level-${item.level}`;
    if (hasChildren && levelIndex[item.level] < maxLevel) {
      const toggle = document.createElement("button");
      toggle.className = "tagging-hierarchy-toggle";
      toggle.type = "button";
      toggle.textContent = isExpanded ? "−" : "+";
      toggle.setAttribute(
        "aria-label",
        `${isExpanded ? "Tutup" : "Buka"} rincian ${item.name}`,
      );
      toggle.addEventListener("click", () => toggleRow(item));
      details.append(toggle);
    }
    const text = document.createElement("span");
    text.textContent = item.name || "—";
    details.append(text);
    if (!subtaggingColumn) details.append(...badges);
    hierarchy.append(details);
    row.append(hierarchy);
    row.append(makeCell(formatCurrency(item.budget), true));
    row.append(makeCell(formatCurrency(item.realization_total), true));
    for (const quarter of [1, 2, 3, 4]) {
      const period = periodForQuarter(quarter);
      row.append(makeCell(
        period && item.level !== "paket" && item.level !== "rekening"
          ? formatCurrency(item.realization_by_period?.[period.name])
          : null,
        true,
      ));
    }
    container.append(row);
    if (hasChildren && isExpanded && levelIndex[item.level] < maxLevel) {
      for (const child of children) appendItem(child, container, true);
    }
  }

  function toggleRow(item) {
    const rowId = String(item.id);
    if (state.expandedRows.has(rowId)) {
      state.expandedRows.delete(rowId);
    } else {
      state.expandedRows.add(rowId);
    }
    renderItems(state.rawItems, false);
  }

  for (const item of state.items) {
    appendItem(item);
  }
  elements.rows.replaceChildren(fragment);
  updateToggleAll();
}

function filters(includeExportSubunits = false) {
  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.stageId),
  });
  if (state.typeCode) parameters.set("tagging_code", state.typeCode);
  if (state.typeCode && state.subtaggingId) parameters.set("subtagging_id", state.subtaggingId);
  if (state.search) parameters.set("q", state.search);
  if (includeExportSubunits) {
    for (const option of elements.exportSubunits.selectedOptions) {
      parameters.append("skpd_code", option.value);
    }
  }
  return parameters;
}

async function loadTagging() {
  if (state.year === null || state.stageId === null) return;
  const requestId = ++state.requestId;
  const parameters = filters();
  parameters.set("limit", String(state.pageSize));
  parameters.set("offset", String(state.offset));
  setStatus("Memuat daftar tagging...");
  elements.rows.replaceChildren();
  elements.searchButton.disabled = true;
  elements.clearSearch.hidden = !state.search;
  state.expandedRows.clear();
  state.items = [];
  state.rawItems = [];
  updateToggleAll();
  elements.excel.disabled = true;
  elements.pdf.disabled = true;
  try {
    const result = await fetchJson(`/api/tagging?${parameters}`);
    if (requestId !== state.requestId) return;
    state.total = result.total;
    state.periods = result.periods;
    state.summary = result.summary;
    renderSummary(result.summary, result.periods);
    state.rawItems = result.items;
    renderItems(result.items);
    elements.count.textContent = `${formatNumber(result.total)} data`;
    const pageCount = Math.ceil(result.total / state.pageSize);
    elements.pageIndicator.textContent = pageCount
      ? `Halaman ${Math.floor(state.offset / state.pageSize) + 1} dari ${pageCount}`
      : "";
    elements.previous.disabled = state.offset === 0;
    elements.next.disabled = state.offset + state.pageSize >= state.total;
    pager.set(Math.floor(state.offset / state.pageSize), pageCount);
    elements.excel.disabled = result.total === 0;
    elements.pdf.disabled = result.total === 0;
    setStatus(
      result.total
        ? `Daftar tagging tahun ${state.year}${state.search ? ` untuk “${state.search}”` : ""}.`
        : "Tidak ada data tagging.",
    );
  } catch (error) {
    if (requestId !== state.requestId) return;
    setStatus(error.message, true);
    elements.rows.replaceChildren();
    elements.previous.disabled = true;
    elements.next.disabled = true;
  } finally {
    if (requestId === state.requestId) elements.searchButton.disabled = false;
  }
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

const rankOf = window.exportLevelRank;
const NODE_LEVELS = { paket: "paket", rekening: "rekening" };
const rupiahColumns = new Set(["Anggaran", "Realisasi Total"]);

// Susun baris unduhan sampai tingkat yang dipilih. Anggaran yang tidak terurai ke
// tingkat lebih dalam (mis. rincian tanpa paket) tetap muncul agar total tidak berubah.
function exportTable(items, level) {
  const target = rankOf(level);
  const departments = new Map(items.map((item) => [String(item.sub_unit_id), item.perangkat_daerah_name]));
  const rows = [];
  const depthOf = (node) => rankOf(NODE_LEVELS[node.level] || node.level);
  const visit = (node, path) => {
    const here = { ...path, [node.level]: node };
    const children = node.children.filter((child) => depthOf(child) <= target);
    if (depthOf(node) >= target || children.length === 0) {
      rows.push({ path: here, node });
      return;
    }
    for (const child of children) visit(child, here);
    const rest = node.budget - children.reduce((total, child) => total + child.budget, 0);
    if (rest > 0.5) rows.push({ path: here, node: { ...node, budget: rest, realization_total: null, realization_by_period: {} } });
  };
  for (const unit of buildTree(items)) {
    visit(unit, { department: departments.get(String(unit.sub_unit_id)) || unit.name });
  }

  if (level === "perangkat_daerah") {
    const grouped = new Map();
    for (const { path, node } of rows) {
      const target = grouped.get(path.department) || {
        path: { department: path.department },
        node: { budget: 0, realization_total: 0, realization_by_period: {}, subtags: new Map() },
      };
      target.node.budget += node.budget;
      target.node.realization_total += Number(node.realization_total || 0);
      addPeriods(target.node.realization_by_period, node.realization_by_period);
      grouped.set(path.department, target);
    }
    rows.length = 0;
    rows.push(...grouped.values());
  }

  const named = (node) => [node?.code, node?.name].filter(Boolean).join(" ");
  const columns = [
    ["Perangkat Daerah", (row) => row.path.department],
    ["Sub Unit", (row) => row.path.sub_unit?.name, "sub_unit"],
    ["Program", (row) => named(row.path.program), "program"],
    ["Kegiatan", (row) => named(row.path.kegiatan), "kegiatan"],
    ["Kode Sub Kegiatan", (row) => row.path.sub_kegiatan?.code, "sub_kegiatan"],
    ["Sub Kegiatan", (row) => row.path.sub_kegiatan?.name, "sub_kegiatan"],
    ["Paket/Kelompok", (row) => row.path.paket?.name, "paket"],
    ["Rekening Belanja", (row) => named(row.path.rekening), "rekening"],
    ["Sumber Dana", (row) => row.path.rekening?.sumber_dana, "rekening"],
    ["Sub Tagging", (row) => Array.from(row.node.subtags.values()).join("; "), "sub_kegiatan"],
    ["Anggaran", (row) => row.node.budget],
    // Realisasi hanya tercatat sampai tingkat sub kegiatan.
    ...(target <= rankOf("sub_kegiatan") ? [
      ["Realisasi Total", (row) => row.node.realization_total ?? ""],
      ...state.periods.map((period) => [period.label, (row) => (
        row.node.realization_total === null ? "" : row.node.realization_by_period[period.name] ?? 0
      )]),
    ] : []),
  ].filter(([, , from]) => !from || rankOf(from) <= target);

  return {
    headers: ["No", ...columns.map(([label]) => label)],
    rows: rows.map((row, index) => [index + 1, ...columns.map(([, value]) => value(row) ?? "")]),
    unitNames: rows.map((row) => row.path.sub_unit?.name || row.path.department),
  };
}

const defaultExportLevel = () => (elements.levelFilter.value === "rekening" ? "rekening" : "paket");

// Jenis tagging kemiskinan juga bisa diunduh dalam format laporan OPPKPKE.
const offersOppkpke = () => Boolean(state.typeCode)
  && /kemiskinan/i.test(options.typeLabel ? options.typeLabel() : "");

async function downloadOppkpke() {
  const parameters = filters(true);
  parameters.set("format", "oppkpke");
  elements.excel.disabled = true;
  try {
    const response = await fetch(`/api/tagging?${parameters}`);
    if (!response.ok) throw new Error(`Unduhan gagal (${response.status}).`);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `oppkpke-${state.year}.xlsx`;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    elements.excel.disabled = state.total === 0;
  }
}

async function exportExcel() {
  const choice = await window.chooseExportOptions({
    format: "excel", level: defaultExportLevel(), extra: offersOppkpke() ? "Format OPPKPKE" : "",
  });
  if (!choice) return;
  const { sheetMode, level } = choice;
  if (sheetMode === "extra") {
    await downloadOppkpke();
    return;
  }
  elements.excel.disabled = true;
  try {
    const exportFilters = filters(true);
    const summaryParameters = new URLSearchParams(exportFilters);
    summaryParameters.set("limit", "1");
    summaryParameters.set("offset", "0");
    const summaryResult = await fetchJson(`/api/tagging?${summaryParameters}`);
    const filteredTotal = summaryResult.total;
    const items = [];
    for (let offset = 0; offset < filteredTotal; offset += 200) {
      const parameters = new URLSearchParams(exportFilters);
      parameters.set("limit", "200");
      parameters.set("offset", String(offset));
      const result = await fetchJson(`/api/tagging?${parameters}`);
      items.push(...result.items);
    }
    const { headers, rows: detailRows, unitNames } = exportTable(items, level);
    const summaryRows = [
      ["Ringkasan Tagging", state.year],
      ["Jumlah Perangkat Daerah", summaryResult.summary.department_count],
      ["Jumlah Program", summaryResult.summary.program_count],
      ["Jumlah Sub Kegiatan", summaryResult.summary.subactivity_count],
      ["Jumlah Sub Unit", summaryResult.summary.sub_unit_count],
      ["Jumlah paket pekerjaan", summaryResult.summary.package_count],
      ...((summaryResult.summary.by_subtagging?.items || [])
        .filter((entry) => entry.id !== null || entry.subactivity_count > 0)
        .map((entry) => [`Sub tagging: ${entry.name}`, entry.budget])),
      ["Anggaran", summaryResult.summary.budget],
      ["Porsi dari total APBD (%)", summaryResult.summary.share_percent],
      ["Realisasi total", summaryResult.summary.realization_total],
      ["Persentase Realisasi Total", summaryResult.summary.realization_percentage],
      ...state.periods.map((period) => [
        period.label,
        summaryResult.summary.realization_by_period[period.name] ?? 0,
      ]),
    ];
    const sheets = [];
    if (sheetMode === "single") {
      sheets.push({
        name: "Daftar Tagging",
        rows: [...summaryRows, [], headers, ...detailRows],
      });
    } else {
      sheets.push({ name: "Ringkasan", rows: summaryRows });
      const groupedRows = new Map();
      unitNames.forEach((name, index) => {
        const unitName = name || "Tanpa Sub Unit";
        if (!groupedRows.has(unitName)) groupedRows.set(unitName, []);
        groupedRows.get(unitName).push(detailRows[index]);
      });
      for (const [unitName, unitRows] of groupedRows) {
        sheets.push({ name: unitName, rows: [headers, ...unitRows] });
      }
    }
    window.downloadXlsx(`${exportName}-${state.year}.xlsx`, sheets);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    elements.excel.disabled = state.total === 0;
  }
}

async function exportPdf() {
  const choice = await window.chooseExportOptions({ format: "pdf", level: defaultExportLevel() });
  if (!choice) return;
  const printWindow = window.open("", "_blank");
  if (!printWindow) {
    setStatus("Izinkan pop-up untuk mencetak daftar tagging.", true);
    return;
  }
  elements.pdf.disabled = true;
  try {
    const exportFilters = filters(true);
    const summaryParameters = new URLSearchParams(exportFilters);
    summaryParameters.set("limit", "1");
    summaryParameters.set("offset", "0");
    const filteredSummary = await fetchJson(`/api/tagging?${summaryParameters}`);
    const filteredTotal = filteredSummary.total;
    const items = [];
    for (let offset = 0; offset < filteredTotal; offset += 200) {
      const parameters = new URLSearchParams(exportFilters);
      parameters.set("limit", "200");
      parameters.set("offset", String(offset));
      const result = await fetchJson(`/api/tagging?${parameters}`);
      items.push(...result.items);
    }
    const table = exportTable(items, choice.level);
    const money = new Set(table.headers.flatMap((label, index) => (
      rupiahColumns.has(label) || state.periods.some((period) => period.label === label) ? [index] : []
    )));
    const headings = table.headers.map((label) => `<th>${escapeHtml(label)}</th>`).join("");
    const rows = table.rows.map((row) => `<tr>${row.map((value, index) => (
      `<td>${escapeHtml(value === "" ? "—" : money.has(index) ? formatCurrency(value) : value)}</td>`
    )).join("")}</tr>`).join("");
    const summaryRows = [
      ["Jumlah Perangkat Daerah", filteredSummary.summary.department_count],
      ["Jumlah Program", filteredSummary.summary.program_count],
      ["Jumlah Sub Kegiatan", filteredSummary.summary.subactivity_count],
      ["Jumlah Sub Unit", filteredSummary.summary.sub_unit_count],
      ["Jumlah paket pekerjaan", filteredSummary.summary.package_count],
    ].map(([label, value]) => [label, formatNumber(value)]);
    summaryRows.push(
      ["Anggaran", formatCurrency(filteredSummary.summary.budget)],
      ["Porsi dari total APBD", filteredSummary.summary.share_percent == null ? "—" : `${formatNumber(filteredSummary.summary.share_percent)}%`],
      ["Realisasi total", formatCurrency(filteredSummary.summary.realization_total)],
      ["Persentase Realisasi Total", `${formatNumber(filteredSummary.summary.realization_percentage)}%`],
      ...state.periods.map((period) => [
        period.label || `Triwulan ${period.name}`,
        `${formatCurrency(filteredSummary.summary.realization_by_period[period.name] ?? 0)} (${formatNumber(
          filteredSummary.summary.budget
            ? ((filteredSummary.summary.realization_by_period[period.name] ?? 0) / filteredSummary.summary.budget) * 100
            : 0,
        )}%)`,
      ]),
    );
    const summaryTableRows = summaryRows.map(([label, value]) =>
      `<tr><th>${escapeHtml(label)}</th><td>${escapeHtml(value)}</td></tr>`,
    ).join("");
    const selectedType = (options.typeLabel ? options.typeLabel() : "")
      || "Semua Jenis";
    const title = `${exportTitle} '${selectedType}' - '${state.year}'`;
    printWindow.document.open();
    printWindow.document.write(
      `<!doctype html><html lang="id"><head><meta charset="utf-8"><title>${escapeHtml(title)}</title><style>body{font:12px Arial,sans-serif;color:#172b4d}h1{font-size:20px}table{width:100%;border-collapse:collapse;margin-bottom:18px}th,td{border:1px solid #bbb;padding:6px;text-align:left}th{background:#edf6ff}.summary{width:auto;min-width:320px}.summary th{text-align:left}@media print{body{margin:12mm}}</style></head><body><h1>${escapeHtml(title)}</h1><h2>Ringkasan Tagging</h2><table class="summary"><tbody>${summaryTableRows}</tbody></table><p>${table.rows.length} data</p><table><thead><tr>${headings}</tr></thead><tbody>${rows}</tbody></table></body></html>`,
    );
    printWindow.document.close();
    printWindow.focus();
    printWindow.print();
  } catch (error) {
    printWindow.close();
    setStatus(error.message, true);
  } finally {
    elements.pdf.disabled = state.total === 0;
  }
}

elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.search = elements.searchInput.value.trim();
  state.offset = 0;
  void loadTagging();
});
elements.clearSearch.addEventListener("click", () => {
  elements.searchInput.value = "";
  state.search = "";
  state.offset = 0;
  void loadTagging();
});
elements.toggleAll.addEventListener("click", () => {
  const expandable = expandableNodes();
  const allExpanded = expandable.length > 0
    && expandable.every((node) => state.expandedRows.has(node.id));
  state.expandedRows.clear();
  if (!allExpanded) {
    for (const node of expandable) state.expandedRows.add(node.id);
    elements.levelFilter.value = deepestLevel();
  } else {
    elements.levelFilter.value = "sub_unit";
  }
  renderItems(state.rawItems, false);
});
elements.levelFilter.addEventListener("change", () => {
  state.expandedRows.clear();
  const maxLevel = levelIndex[elements.levelFilter.value] ?? 0;
  walkTree(state.items, (node) => {
    if (node.children.length > 0 && levelIndex[node.level] < maxLevel) {
      state.expandedRows.add(node.id);
    }
  });
  renderItems(state.rawItems, false);
});
const pager = window.PPM.attachPager({
  previous: elements.previous,
  next: elements.next,
  goTo: (page) => {
    state.offset = page * state.pageSize;
    void loadTagging();
  },
});
elements.previous.addEventListener("click", () => {
  if (state.offset > 0) {
    state.offset = Math.max(0, state.offset - state.pageSize);
    void loadTagging();
  }
});
elements.next.addEventListener("click", () => {
  if (state.offset + state.pageSize < state.total) {
    state.offset += state.pageSize;
    void loadTagging();
  }
});
elements.excel.addEventListener("click", exportExcel);
elements.pdf.addEventListener("click", () => void exportPdf());


// Kosongkan tampilan (dipanggil saat tahun/tahapan berganti atau belum ada data).
function reset() {
  state.requestId += 1;
  state.search = "";
  state.offset = 0;
  state.total = 0;
  state.items = [];
  state.rawItems = [];
  elements.rows.replaceChildren();
  elements.summary.replaceChildren();
  elements.searchInput.value = "";
  elements.clearSearch.hidden = true;
  elements.toggleAll.hidden = true;
  elements.count.textContent = "";
  elements.pageIndicator.textContent = "";
  elements.previous.disabled = true;
  elements.next.disabled = true;
  elements.excel.disabled = true;
  elements.pdf.disabled = true;
}

function setSubUnits(subUnits) {
  state.subUnits = subUnits;
  elements.exportSubunits.replaceChildren();
  for (const subUnit of subUnits) {
    elements.exportSubunits.add(new Option(`${subUnit.name} (${subUnit.code})`, subUnit.code));
  }
  elements.exportSubunits.disabled = subUnits.length === 0;
}

function setContext({ year, stageId, typeCode = "" }) {
  state.year = year;
  state.stageId = stageId;
  if (state.typeCode !== typeCode) state.subtaggingId = "";
  state.typeCode = typeCode;
  state.offset = 0;
}

return { state, elements, load: loadTagging, reset, setSubUnits, setContext, setStatus };
}

window.PPM = window.PPM || {};
window.PPM.createTaggingView = createTaggingView;
})();
