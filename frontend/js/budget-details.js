"use strict";

// Halaman publik Rincian Program: tabel hierarki anggaran, pencarian, ekspor.

const elements = {
  yearSelect: document.querySelector("#year-select"),
  tahapanSelect: document.querySelector("#tahapan-select"),
  yearStatus: document.querySelector("#year-status"),
  dataContent: document.querySelector("#data-content"),
  searchForm: document.querySelector("#search-form"),
  searchLevel: document.querySelector("#search-level"),
  searchInput: document.querySelector("#search-input"),
  searchInputLabel: document.querySelector("#search-input-label"),
  levelSearchWrap: document.querySelector("#level-search-wrap"),
  levelSearchInput: document.querySelector("#level-search-input"),
  searchButton: document.querySelector("#search-button"),
  clearSearch: document.querySelector("#clear-search"),
  exportExcel: document.querySelector("#export-excel"),
  exportPdf: document.querySelector("#export-pdf"),
  exportSubunits: document.querySelector("#export-subunits"),
  resultCount: document.querySelector("#result-count"),
  toggleDetails: document.querySelector("#toggle-details"),
  levelFilter: document.querySelector("#hierarchy-level-filter"),
  tableStatus: document.querySelector("#table-status"),
  tableScroll: document.querySelector("#table-scroll"),
  rows: document.querySelector("#data-rows"),
  pagination: document.querySelector("#pagination"),
  pageSize: document.querySelector("#page-size"),
  pageIndicator: document.querySelector("#page-indicator"),
  previousPage: document.querySelector("#previous-page"),
  nextPage: document.querySelector("#next-page"),
};

const state = {
  year: null,
  tahapanId: null,
  page: 0,
  pageSize: Number(elements.pageSize.value),
  search: "",
  levelSearch: "",
  searchLevel: "skpd",
  requestId: 0,
  selectionId: 0,
  rootRows: [],
  detailRows: new Map(),
  expandedRows: new Set(),
  loadingRoots: new Set(),
  displayLevel: "skpd",
};

const hierarchyLevels = {
  skpd: 0,
  sub_unit: 0,
  program: 1,
  kegiatan: 2,
  sub_kegiatan: 3,
  paket: 4,
  kelompok: 4,
  rekening: 5,
};

function hasActiveSearch() {
  return Boolean(state.search || state.levelSearch);
}

function setTableStatus(message, isError = false) {
  elements.tableStatus.textContent = message;
  elements.tableStatus.classList.toggle("is-error", isError);
  elements.tableStatus.hidden = !message;
  elements.tableScroll.hidden = Boolean(message);
}

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, options);
}

function formatNumber(value) {
  return PPM.formatNumber(value, { empty: "—" });
}

function appendCell(row, value, options = {}) {
  const cell = document.createElement("td");
  if (options.numeric) cell.classList.add("numeric-cell");
  if (options.exportType) cell.dataset.exportType = options.exportType;
  if (options.exportValue !== undefined) {
    cell.dataset.exportValue = String(options.exportValue);
  }

  if (options.tags) {
    const tagList = document.createElement("div");
    tagList.className = "tag-list";
    if (Array.isArray(value) && value.length > 0) {
      for (const tag of value) {
        const chip = document.createElement("span");
        chip.className = "tag-chip";
        chip.textContent = String(tag);
        tagList.append(chip);
      }
    } else {
      tagList.textContent = "—";
    }
    cell.append(tagList);
  } else {
    cell.textContent = value === null || value === undefined || value === ""
      ? "—"
      : String(value);
  }
  row.append(cell);
}

function visibleRows() {
  const visible = [];
  const childrenByParent = new Map();
  for (const records of state.detailRows.values()) {
    for (const record of records) {
      const siblings = childrenByParent.get(record.parent_key) || [];
      siblings.push(record);
      childrenByParent.set(record.parent_key, siblings);
    }
  }

  function appendVisible(record) {
    visible.push(record);
    if ((hierarchyLevels[record.level] ?? 0) >= hierarchyLevels[state.displayLevel]) return;
    if (!state.expandedRows.has(record.row_key)) return;
    for (const child of childrenByParent.get(record.row_key) || []) {
      // Rekening belanja hanya tampil bila dipilih di "Tampilkan hingga".
      if (child.level === "rekening" && state.displayLevel !== "rekening") continue;
      appendVisible(child);
    }
  }

  for (const root of state.rootRows) {
    appendVisible(root);
  }
  return visible;
}

function expandableKeys() {
  const keys = new Set();
  for (const row of Array.from(state.detailRows.values()).flat()) {
    if (row.level !== "rekening" || state.displayLevel === "rekening") keys.add(row.parent_key);
  }
  return keys;
}

function detailExpandableRows() {
  const keys = expandableKeys();
  return [...state.rootRows, ...Array.from(state.detailRows.values()).flat()].filter(
    (row) => row.has_children && (!state.detailRows.has(row.root_code) || keys.has(row.row_key)),
  );
}

function updateDetailsButton() {
  const expandableRows = detailExpandableRows();
  const allExpanded = expandableRows.length > 0
    && expandableRows.every((row) => state.expandedRows.has(row.row_key));
  elements.toggleDetails.textContent = allExpanded
    ? "Tutup semua rincian"
    : "Buka semua rincian";
  elements.toggleDetails.disabled = expandableRows.length === 0 || state.loadingRoots.size > 0;
  elements.toggleDetails.hidden = hasActiveSearch();
}

function renderRows() {
  const records = visibleRows();
  const expandable = expandableKeys();
  const levelLabels = {
    skpd: "SKPD",
    program: "PROGRAM",
    kegiatan: "KEGIATAN",
    sub_kegiatan: "SUBKEGIATAN",
    paket: "PAKET/KELOMPOK",
    rekening: "REKENING BELANJA",
  };
  const fragment = document.createDocumentFragment();
  for (const source of records) {
    const record = source.level === "skpd" || state.displayLevel === "rekening" || !source.has_children
      || !state.detailRows.has(source.root_code)
      ? source
      : { ...source, has_children: expandable.has(source.row_key) };
    const row = document.createElement("tr");
    row.className = `hierarchy-row hierarchy-${record.level}${record.has_children ? " has-children" : ""}`;
    if (record.has_children) {
      row.tabIndex = 0;
      row.setAttribute("aria-expanded", String(state.expandedRows.has(record.row_key)));
      row.setAttribute("aria-label", `${state.expandedRows.has(record.row_key) ? "Tutup" : "Buka"} rincian ${record.name}`);
      row.addEventListener("click", (event) => {
        if (event.target.closest(".hierarchy-toggle")) return;
        void toggleRow(record);
      });
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          void toggleRow(record);
        }
      });
    }
    appendCell(row, record.code);
    const hierarchyCell = document.createElement("td");
    hierarchyCell.className = "hierarchy-name";
    hierarchyCell.dataset.exportValue = record.name;
    if (record.has_children) {
      const toggle = document.createElement("button");
      toggle.className = "hierarchy-toggle";
      toggle.type = "button";
      toggle.disabled = state.loadingRoots.has(record.root_code);
      toggle.textContent = state.expandedRows.has(record.row_key) ? "−" : "+";
      toggle.setAttribute("aria-label", `${state.expandedRows.has(record.row_key) ? "Tutup" : "Buka"} rincian ${record.name}`);
      toggle.addEventListener("click", () => void toggleRow(record));
      hierarchyCell.append(toggle);
    }
    const levelLabel = document.createElement("span");
    levelLabel.className = "hierarchy-level-label";
    levelLabel.textContent = levelLabels[record.level] || record.level;
    const name = document.createElement("span");
    name.textContent = record.name;
    hierarchyCell.append(levelLabel, name);
    row.append(hierarchyCell);
    appendCell(row, record.pagu === null ? null : formatNumber(record.pagu), {
      numeric: true,
      exportType: record.pagu === null ? undefined : "number",
      exportValue: record.pagu === null ? undefined : record.pagu,
    });
    appendCell(row, record.sumber_dana);
    fragment.append(row);
  }
  elements.rows.replaceChildren(fragment);
  const hasRows = records.length > 0;
  elements.exportExcel.disabled = !hasRows;
  elements.exportPdf.disabled = !hasRows;
  updateDetailsButton();
}

async function loadDetailsForSkpd(skpdCodes) {
  const missingCodes = skpdCodes.filter((code) => !state.detailRows.has(code));
  if (missingCodes.length === 0) return;

  const requestId = state.requestId;
  const selectionId = state.selectionId;
  for (const code of missingCodes) state.loadingRoots.add(code);
  renderRows();

  try {
    const parameters = new URLSearchParams({
      year: String(state.year),
      tahapan_id: String(state.tahapanId),
    });
    for (const code of missingCodes) parameters.append("skpd_code", code);
    const result = await fetchJson(`/api/anggaran?${parameters.toString()}`);
    if (requestId !== state.requestId || selectionId !== state.selectionId) return;

    const rowsByRoot = new Map(missingCodes.map((code) => [code, []]));
    for (const row of result.rows) {
      if (row.level !== "skpd") rowsByRoot.get(row.root_code)?.push(row);
    }
    for (const [code, rows] of rowsByRoot) state.detailRows.set(code, rows);
    const loadedRoots = new Set(missingCodes);
    state.rootRows = state.rootRows.map((root) => (
      loadedRoots.has(root.root_code)
        ? {
          ...root,
          has_children: result.rows.some((row) => row.parent_key === root.row_key),
        }
        : root
    ));
  } finally {
    for (const code of missingCodes) state.loadingRoots.delete(code);
    if (requestId === state.requestId && selectionId === state.selectionId) renderRows();
  }
}

async function toggleRow(record) {
  if (state.expandedRows.has(record.row_key)) {
    state.expandedRows.delete(record.row_key);
    renderRows();
    return;
  }
  if (hasActiveSearch()) {
    state.expandedRows.add(record.row_key);
    renderRows();
    return;
  }

  try {
    await loadDetailsForSkpd([record.root_code]);
    if (state.detailRows.has(record.root_code)) {
      state.expandedRows.add(record.row_key);
      renderRows();
    }
  } catch (error) {
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.setAttribute("aria-live", "assertive");
  }
}

async function toggleAllDetails() {
  const expandableRows = detailExpandableRows();
  const allExpanded = expandableRows.length > 0
    && expandableRows.every((row) => state.expandedRows.has(row.row_key));
  if (allExpanded) {
    state.expandedRows.clear();
    state.displayLevel = "skpd";
    elements.levelFilter.value = "skpd";
    renderRows();
    return;
  }

  try {
    await loadDetailsForSkpd(state.rootRows.map((row) => row.root_code));
    // "Buka semua" sampai Paket/Kelompok, atau sampai rekening bila itu yang sedang dipilih.
    state.displayLevel = state.displayLevel === "rekening" ? "rekening" : "kelompok";
    elements.levelFilter.value = state.displayLevel;
    for (const row of detailExpandableRows()) state.expandedRows.add(row.row_key);
    renderRows();
  } catch (error) {
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.setAttribute("aria-live", "assertive");
  }
}

// Unduhan mengikuti tingkat tabel; tingkat SKPD di tabel ini adalah Sub Unit.
function defaultExportLevel() {
  if (state.displayLevel === "skpd") return "sub_unit";
  return state.displayLevel === "kelompok" ? "paket" : state.displayLevel;
}

async function exportExcel() {
  const choice = await window.chooseExportOptions({ format: "excel", level: defaultExportLevel() });
  if (!choice) return;
  const { sheetMode, level } = choice;
  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.tahapanId),
    format: "excel",
    sheet_mode: sheetMode,
    level,
  });
  if (state.search) parameters.set("q", state.search);
  if (state.levelSearch) parameters.set("level_q", state.levelSearch);
  parameters.set("search_level", state.searchLevel);
  for (const option of elements.exportSubunits.selectedOptions) {
    parameters.append("skpd_code", option.value);
  }
  elements.exportExcel.disabled = true;
  elements.yearStatus.textContent = "Menyiapkan file Excel...";
  elements.yearStatus.classList.remove("is-error");
  try {
    const response = await fetch(`/api/anggaran?${parameters}`, {
      headers: {
        Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      },
    });
    if (!response.ok) {
      let detail = `Unduhan gagal (${response.status}).`;
      try {
        const body = await response.json();
        if (body.error) detail = body.error;
      } catch {
        // Keep the HTTP status as the actionable error if the response is not JSON.
      }
      throw new Error(detail);
    }

    const blob = await response.blob();
    if (blob.size === 0) throw new Error("File Excel yang diterima kosong.");
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `anggaran-apbd-${state.year}.xlsx`;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    elements.yearStatus.textContent = "File Excel berhasil diunduh.";
  } catch (error) {
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.classList.add("is-error");
  } finally {
    elements.exportExcel.disabled = false;
  }
}

async function exportPdf() {
  if (state.year === null || state.tahapanId === null) return;
  const choice = await window.chooseExportOptions({ format: "pdf", level: defaultExportLevel() });
  if (!choice) return;
  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.tahapanId),
    level: choice.level,
    format: "all",
    search_level: state.searchLevel,
  });
  if (state.search) parameters.set("q", state.search);
  if (state.levelSearch) parameters.set("level_q", state.levelSearch);
  for (const option of elements.exportSubunits.selectedOptions) {
    parameters.append("skpd_code", option.value);
  }
  elements.exportPdf.disabled = true;
  const previousDisplayLevel = state.displayLevel;
  elements.yearStatus.textContent = "Menyiapkan data PDF...";
  try {
    const result = await fetchJson(`/api/anggaran?${parameters}`);
    state.rootRows = result.rows;
    state.detailRows.clear();
    state.expandedRows.clear();
    state.displayLevel = { perangkat_daerah: "skpd", sub_unit: "skpd", paket: "kelompok" }[choice.level]
      || choice.level;
    elements.levelFilter.value = state.displayLevel;
    renderRows();
    window.print();
  } catch (error) {
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.classList.add("is-error");
  } finally {
    state.displayLevel = previousDisplayLevel;
    elements.levelFilter.value = previousDisplayLevel;
    elements.exportPdf.disabled = false;
    void loadData();
  }
}

function updatePagination(total) {
  const pageCount = Math.max(1, Math.ceil(total / state.pageSize));
  elements.pagination.hidden = hasActiveSearch() || total === 0;
  elements.pageIndicator.textContent = `Halaman ${state.page + 1} dari ${pageCount}`;
  elements.previousPage.disabled = state.page === 0;
  elements.nextPage.disabled = state.page + 1 >= pageCount;
  pager.set(state.page, pageCount);
}

async function loadData() {
  if (state.year === null || state.tahapanId === null) return;

  const requestId = ++state.requestId;
  setTableStatus("Memuat data anggaran...");
  elements.resultCount.textContent = "Memuat data...";
  elements.searchButton.disabled = true;
  elements.exportExcel.disabled = true;
  elements.exportPdf.disabled = true;
  elements.clearSearch.hidden = !hasActiveSearch();

  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.tahapanId),
  });
  if (state.search) parameters.set("q", state.search);
  if (state.levelSearch) parameters.set("level_q", state.levelSearch);
  parameters.set("search_level", state.searchLevel);
  if (!hasActiveSearch()) {
    parameters.set("limit", String(state.pageSize));
    parameters.set("offset", String(state.page * state.pageSize));
  }

  try {
    const result = await fetchJson(`/api/anggaran?${parameters.toString()}`);
    if (requestId !== state.requestId) return;
    state.rootRows = result.rows;
    state.detailRows.clear();
    state.expandedRows.clear();
    state.loadingRoots.clear();
    if (hasActiveSearch()) {
      for (const row of state.rootRows) {
        if (row.has_children) state.expandedRows.add(row.row_key);
      }
    }
    renderRows();
    setTableStatus(result.rows.length === 0 ? "Tidak ada data yang cocok." : "");
    elements.resultCount.textContent = hasActiveSearch()
      ? `${formatNumber(result.total)} rincian cocok untuk pencarian.`
      : `${formatNumber(result.total)} SKPD.`;
    updatePagination(result.total);
  } catch (error) {
    if (requestId !== state.requestId) return;
    elements.rows.replaceChildren();
    setTableStatus(error.message, true);
    elements.resultCount.textContent = "Data tidak dapat dimuat.";
    elements.pagination.hidden = true;
  } finally {
    if (requestId === state.requestId) elements.searchButton.disabled = false;
  }
}

async function loadTahapan(tahapanId) {
  if (state.year === null) return;

  const selectionId = ++state.selectionId;
  state.tahapanId = tahapanId;
  state.page = 0;
  state.search = "";
  state.levelSearch = "";
  elements.levelSearchInput.value = "";
  elements.searchInput.value = "";
  elements.dataContent.hidden = true;
  if (tahapanId === null) {
    elements.yearStatus.textContent = "Pilih tahapan untuk menampilkan data.";
    return;
  }
  const selectedTahapan = elements.tahapanSelect.selectedOptions[0]?.textContent;
  elements.yearStatus.textContent = `Memuat data tahapan ${selectedTahapan}...`;
  elements.dataContent.hidden = false;
  await loadData();
  if (selectionId === state.selectionId) {
    elements.yearStatus.textContent = `Data tahun ${state.year}, tahapan ${selectedTahapan} siap ditampilkan.`;
  }
}

async function loadYear(year) {
  const selectionId = ++state.selectionId;
  state.year = year;
  state.tahapanId = null;
  state.page = 0;
  state.search = "";
  state.levelSearch = "";
  elements.levelSearchInput.value = "";
  elements.searchInput.value = "";
  elements.dataContent.hidden = true;
  elements.tahapanSelect.replaceChildren(new Option("Memuat tahapan...", ""));
  elements.tahapanSelect.disabled = true;
  elements.exportSubunits.replaceChildren();
  elements.exportSubunits.disabled = true;
  if (year === null) {
    elements.yearStatus.textContent = "Pilih tahun untuk menampilkan data.";
    return;
  }

  elements.yearStatus.textContent = `Memuat tahapan tahun ${year}...`;
  try {
    const [result, subUnitResult] = await Promise.all([
      fetchJson(`/api/tahapan?year=${encodeURIComponent(year)}`),
      fetchJson(`/api/sub-units?year=${encodeURIComponent(year)}`),
    ]);
    if (selectionId !== state.selectionId) return;
    for (const subUnit of subUnitResult.sub_units) {
      elements.exportSubunits.add(new Option(`${subUnit.name} (${subUnit.code})`, subUnit.code));
    }
    elements.exportSubunits.disabled = subUnitResult.sub_units.length === 0;
    elements.tahapanSelect.replaceChildren(new Option("Pilih tahapan", ""));
    for (const tahapan of result.tahapan) {
      elements.tahapanSelect.add(new Option(tahapan.name, String(tahapan.id)));
    }
    elements.tahapanSelect.disabled = result.tahapan.length === 0;
    if (result.default_tahapan_id !== null) {
      elements.tahapanSelect.value = String(result.default_tahapan_id);
      await loadTahapan(result.default_tahapan_id);
    } else {
      elements.yearStatus.textContent = `Belum ada tahapan untuk tahun ${year}.`;
    }
  } catch (error) {
    if (selectionId !== state.selectionId) return;
    elements.tahapanSelect.replaceChildren(new Option("Tahapan tidak dapat dimuat", ""));
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.setAttribute("aria-live", "assertive");
  }
}

async function loadYears() {
  try {
    const result = await fetchJson("/api/years");
    elements.yearSelect.replaceChildren(new Option("Pilih tahun", ""));
    for (const year of result.years) {
      elements.yearSelect.add(new Option(String(year), String(year)));
    }
    elements.yearSelect.disabled = result.years.length === 0;
    if (result.years.length > 0) {
      const currentYear = new Date().getFullYear();
      const defaultYear = result.years.includes(currentYear)
        ? currentYear
        : result.years[0];
      elements.yearSelect.value = String(defaultYear);
      await loadYear(defaultYear);
    } else {
      elements.yearStatus.textContent = "Belum ada data tahun yang tersedia.";
    }
  } catch (error) {
    elements.yearSelect.replaceChildren(new Option("Tahun tidak dapat dimuat", ""));
    elements.yearSelect.disabled = true;
    elements.yearStatus.textContent = error.message;
    elements.yearStatus.setAttribute("aria-live", "assertive");
  }
}

elements.yearSelect.addEventListener("change", () => {
  const value = elements.yearSelect.value;
  void loadYear(value === "" ? null : Number(value));
});

elements.tahapanSelect.addEventListener("change", () => {
  const value = elements.tahapanSelect.value;
  void loadTahapan(value === "" ? null : Number(value));
});

elements.toggleDetails.addEventListener("click", () => {
  void toggleAllDetails();
});
elements.levelFilter.addEventListener("change", async () => {
  state.displayLevel = elements.levelFilter.value;
  state.expandedRows.clear();
  if (hierarchyLevels[state.displayLevel] > 0) {
    try {
      await loadDetailsForSkpd(state.rootRows.map((row) => row.root_code));
      const expandableRows = [
        ...state.rootRows,
        ...Array.from(state.detailRows.values()).flat(),
      ];
      for (const row of expandableRows) {
        if (
          row.has_children
          && (hierarchyLevels[row.level] ?? 0) < hierarchyLevels[state.displayLevel]
        ) {
          state.expandedRows.add(row.row_key);
        }
      }
    } catch (error) {
      elements.yearStatus.textContent = error.message;
      elements.yearStatus.setAttribute("aria-live", "assertive");
    }
  }
  renderRows();
});

elements.exportExcel.addEventListener("click", exportExcel);
elements.exportPdf.addEventListener("click", exportPdf);

elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.searchLevel = elements.searchLevel.value;
  // Kotak utama selalu mencari nama/kode pada tingkat terpilih (level_q);
  // kata kunci tambahan (q, semua kolom) hanya untuk tingkat di bawah SKPD.
  state.levelSearch = elements.searchInput.value.trim();
  state.search = state.searchLevel === "skpd"
    ? ""
    : elements.levelSearchInput.value.trim();
  state.page = 0;
  void loadData();
});

elements.clearSearch.addEventListener("click", () => {
  elements.searchInput.value = "";
  elements.levelSearchInput.value = "";
  state.search = "";
  state.levelSearch = "";
  state.page = 0;
  void loadData();
});

elements.searchLevel.addEventListener("change", () => {
  // Hanya menyesuaikan label; pencarian diterapkan saat tombol Cari ditekan.
  const levelName = elements.searchLevel.selectedOptions[0].textContent;
  elements.searchInputLabel.textContent = `Nama atau kode ${levelName}`;
  elements.searchInput.placeholder = elements.searchLevel.value === "skpd"
    ? "Contoh: Dinas Kesehatan atau 1.02"
    : `Ketik nama atau kode ${levelName.toLowerCase()}`;
  elements.levelSearchWrap.hidden = elements.searchLevel.value === "skpd";
});

elements.pageSize.addEventListener("change", () => {
  state.pageSize = Number(elements.pageSize.value);
  state.page = 0;
  void loadData();
});

const pager = window.PPM.attachPager({
  previous: elements.previousPage,
  next: elements.nextPage,
  goTo: (page) => {
    state.page = page;
    void loadData();
  },
});
elements.previousPage.addEventListener("click", () => {
  if (state.page === 0) return;
  state.page -= 1;
  void loadData();
});

elements.nextPage.addEventListener("click", () => {
  state.page += 1;
  void loadData();
});

void loadYears();
