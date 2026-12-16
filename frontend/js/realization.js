"use strict";

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const MAX_UPLOAD_MESSAGE = "Ukuran file maksimal 5 MB.";

const elements = {
  identity: document.querySelector("#admin-identity"),
  uploadForm: document.querySelector("#realisasi-upload-form"),
  uploadYear: document.querySelector("#upload-year"),
  uploadPeriod: document.querySelector("#upload-period"),
  uploadFile: document.querySelector("#upload-file"),
  uploadSubmit: document.querySelector("#upload-submit"),
  uploadStatus: document.querySelector("#upload-status"),
  uploadResults: document.querySelector("#upload-results"),
  uploadsYear: document.querySelector("#uploads-year"),
  uploadsStatus: document.querySelector("#uploads-status"),
  uploadRows: document.querySelector("#upload-rows"),
  dataYear: document.querySelector("#data-year"),
  dataPeriod: document.querySelector("#data-period"),
  searchForm: document.querySelector("#data-search-form"),
  search: document.querySelector("#data-search"),
  export: document.querySelector("#data-export"),
  dataStatus: document.querySelector("#data-status"),
  dataCount: document.querySelector("#data-count"),
  dataRows: document.querySelector("#data-rows"),
  levelFilter: document.querySelector("#realisasi-level-filter"),
  toggleAll: document.querySelector("#realisasi-toggle-all"),
  deleteData: document.querySelector("#realisasi-delete-data"),
  pageSizeSelect: document.querySelector("#realisasi-page-size"),
  previous: document.querySelector("#previous-page"),
  next: document.querySelector("#next-page"),
  pageIndicator: document.querySelector("#page-indicator"),
  strategicStatus: document.querySelector("#strategic-status"),
  strategicUnits: document.querySelector("#strategic-units"),
};

const state = {
  csrfToken: "",
  page: 0,
  pageSize: 10,
  search: "",
  total: 0,
  requestId: 0,
  showDetails: true,
  currentRows: [],
};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, {
    ...options,
    csrfToken: state.csrfToken,
    loginRedirect: true,
  });
}

function setStatus(element, message, isError = false) {
  element.textContent = message;
  element.classList.toggle("is-error", isError);
  element.classList.toggle("is-success", Boolean(message) && !isError);
}

function fillSelect(select, items, placeholder, valueKey, labelKey) {
  select.replaceChildren(new Option(placeholder, ""));
  for (const item of items) {
    select.add(new Option(String(item[labelKey]), String(item[valueKey])));
  }
  select.disabled = items.length === 0;
}

async function selectLatestDataPeriod() {
  const year = elements.dataYear.value;
  if (!year) return;
  try {
    const result = await fetchJson(
      `/api/realisasi/periods?year=${encodeURIComponent(year)}`,
    );
    const latest = result.periods[result.periods.length - 1];
    // Hanya ganti bila tahun belum berganti lagi selama request berjalan.
    if (latest && elements.dataYear.value === year) {
      elements.dataPeriod.value = String(latest.id);
    }
  } catch (error) {
    // Tahun tanpa data realisasi: biarkan pilihan periode apa adanya.
    if (error.status !== 404) throw error;
  }
}

function selectedYear() {
  return Number(elements.dataYear.value);
}

function selectedPeriod() {
  return Number(elements.dataPeriod.value);
}

function displayNumber(value) {
  return value === null || value === undefined
    ? "—"
    : new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(value);
}

function appendTextCell(row, value, numeric = false) {
  const cell = document.createElement("td");
  if (numeric) cell.classList.add("numeric-cell");
  cell.textContent = value === null || value === undefined || value === ""
    ? "—"
    : String(value);
  row.append(cell);
}

function appendEvidenceCell(row, url) {
  const cell = document.createElement("td");
  if (typeof url === "string" && /^https?:\/\//i.test(url)) {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Buka";
    cell.append(link);
  } else {
    cell.textContent = "—";
  }
  row.append(cell);
}

function renderRows(rows) {
  const fragment = document.createDocumentFragment();
  if (rows.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 13;
    cell.textContent = "Tidak ada data untuk filter ini.";
    row.append(cell);
    fragment.append(row);
  }
  const groupedRows = new Map();
  for (const item of rows) {
    const key = item.subunit_code || item.subunit_name;
    if (!groupedRows.has(key)) groupedRows.set(key, []);
    groupedRows.get(key).push(item);
  }
  const selectedLevel = elements.levelFilter.value;
  for (const [key, items] of groupedRows) {
    const unitRow = document.createElement("tr");
    unitRow.className = "realisasi-unit-row";
    const unitCell = document.createElement("td");
    unitCell.colSpan = 13;
    unitCell.textContent = `${items[0].subunit_code || "—"} — ${items[0].subunit_name || "—"}`;
    unitRow.append(unitCell);
    fragment.append(unitRow);
    if (!state.showDetails || selectedLevel === "skpd") continue;
    for (const item of items) {
      const normalizedLevel = String(item.level || "").toLocaleLowerCase("id-ID").replace(/[_-]/g, " ");
      const matchesLevel = selectedLevel === "program"
        ? normalizedLevel === "program"
        : selectedLevel === "kegiatan"
          ? normalizedLevel === "kegiatan"
          : selectedLevel === "sub_kegiatan"
            ? normalizedLevel === "sub kegiatan"
            : true;
      if (!matchesLevel) continue;
      const row = document.createElement("tr");
      row.className = "realisasi-detail-row";
      appendTextCell(row, item.work_code || item.subunit_code);
      row.classList.add(`realization-depth-${item.depth ?? 0}`);
      appendTextCell(row, `[${item.level || ""}] ${item.work_name || "—"}`);
      row.lastElementChild.classList.add("realization-name-cell");
      appendTextCell(row, item.indicator);
      appendTextCell(row, item.unit);
      appendTextCell(row, displayNumber(item.target), true);
      appendTextCell(row, displayNumber(item.target_period), true);
      appendTextCell(row, displayNumber(item.achievement), true);
      appendTextCell(row, displayNumber(item.achievement_percentage), true);
      appendTextCell(row, displayNumber(item.budget), true);
      appendTextCell(row, displayNumber(item.realization), true);
      appendTextCell(row, item.realization_percentage === null || item.realization_percentage === undefined ? "—" : `${displayNumber(item.realization_percentage)}%`, true);
      appendTextCell(row, item.note);
      appendEvidenceCell(row, item.evidence_url);
      fragment.append(row);
    }
  }
  elements.dataRows.replaceChildren(fragment);
  elements.toggleAll.textContent = state.showDetails
    ? "Tutup semua rincian"
    : "Buka semua rincian";
}

function strategicTable(indicators) {
  const table = document.createElement("table");
  table.className = "realisasi-table";
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of [
    "Kode", "Tujuan / Sasaran", "Indikator", "Satuan", "IKU",
    "Target Tahun", "Target Triwulan", "Capaian", "Persentase",
  ]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = label;
    headRow.append(th);
  }
  head.append(headRow);
  const body = document.createElement("tbody");
  for (const item of indicators) {
    const row = document.createElement("tr");
    appendTextCell(row, item.code);
    appendTextCell(row, `${item.level === "tujuan" ? "Tujuan" : "Sasaran"}: ${item.goal_name}`);
    appendTextCell(row, item.indicator);
    appendTextCell(row, item.unit);
    appendTextCell(row, item.iku);
    appendTextCell(row, displayNumber(item.target), true);
    appendTextCell(row, displayNumber(item.target_period), true);
    appendTextCell(row, displayNumber(item.achievement), true);
    appendTextCell(row, displayNumber(item.achievement_percentage), true);
    body.append(row);
  }
  table.append(head, body);
  return table;
}

function renderStrategic(units) {
  const fragment = document.createDocumentFragment();
  if (units.length === 0) {
    const empty = document.createElement("p");
    empty.className = "helper-text";
    empty.textContent = "Belum ada laporan e-Monev untuk tahun dan periode ini.";
    fragment.append(empty);
  }
  for (const unit of units) {
    const details = document.createElement("details");
    details.className = "realisasi-strategic-unit";
    const summary = document.createElement("summary");
    summary.textContent = `${unit.subunit_code || "—"} — ${unit.subunit_name || "—"}`;
    details.append(summary);
    const info = unit.summary;
    if (info) {
      const list = document.createElement("p");
      list.className = "helper-text";
      list.textContent = [
        `Tujuan ${displayNumber(info.goal)}%`,
        `Sasaran ${displayNumber(info.objective)}%`,
        `Program ${displayNumber(info.program)}%`,
        `Sub kegiatan ${displayNumber(info.subactivity)}%`,
        `Serapan anggaran ${displayNumber(info.absorption)}%`,
        `Pagu ${displayNumber(info.total_budget)}`,
        `Realisasi ${displayNumber(info.total_realization)}`,
      ].join(" · ");
      details.append(list);
    }
    const wrap = document.createElement("div");
    wrap.className = "realisasi-table-wrap";
    wrap.append(strategicTable(unit.indicators));
    details.append(wrap);
    const notes = unit.notes;
    if (notes) {
      for (const [label, value] of [
        ["Faktor pendorong keberhasilan", notes.driving_factors],
        ["Faktor penghambat", notes.inhibiting_factors],
        ["Tindak lanjut triwulan berikutnya", notes.follow_up],
        ["Tindak lanjut Renja berikutnya", notes.follow_up_renja],
      ]) {
        const paragraph = document.createElement("p");
        paragraph.className = "helper-text";
        paragraph.textContent = `${label}: ${value || "—"}`;
        details.append(paragraph);
      }
    }
    const signer = unit.signer;
    if (signer && (signer.name || signer.place_date)) {
      const paragraph = document.createElement("p");
      paragraph.className = "helper-text";
      paragraph.textContent = [signer.place_date, signer.name, signer.id].filter(Boolean).join(" · ");
      details.append(paragraph);
    }
    fragment.append(details);
  }
  elements.strategicUnits.replaceChildren(fragment);
}

async function loadStrategic(force = false) {
  const year = elements.dataYear.value;
  const period = elements.dataPeriod.value;
  if (!year || !period) return;
  const key = `${year}:${period}`;
  if (state.strategicKey === key && !force) return;
  state.strategicKey = key;
  const parameters = new URLSearchParams({ year, period_id: period });
  try {
    const result = await fetchJson(`/api/admin/realisasi/strategic?${parameters}`);
    renderStrategic(result.units);
    setStatus(elements.strategicStatus, "");
  } catch (error) {
    renderStrategic([]);
    setStatus(elements.strategicStatus, error.message, true);
  }
}

async function deleteUpload(item, button) {
  const confirmed = window.confirm(
    `Hapus file "${item.filename}" (${item.period}) dari riwayat?\n\n`
    + "Hanya file dan riwayatnya yang dihapus; data realisasi yang sudah masuk tetap ada. "
    + "Untuk menghapus datanya, pakai tombol \"Hapus data periode ini\".",
  );
  if (!confirmed) return;
  button.disabled = true;
  try {
    await fetchJson(`/api/admin/realisasi/uploads/${item.id}`, { method: "DELETE" });
    setStatus(elements.uploadsStatus, `File "${item.filename}" dihapus.`);
    await loadUploads();
  } catch (error) {
    button.disabled = false;
    setStatus(elements.uploadsStatus, error.message, true);
  }
}

// Hapus semua data realisasi (capaian, laporan e-Monev, Tujuan/Sasaran) pada tahun dan periode terpilih.
async function deleteRealizationData() {
  const year = elements.dataYear.value;
  const period = elements.dataPeriod.value;
  if (!year || !period) return;
  const periodName = elements.dataPeriod.selectedOptions[0]?.textContent || period;
  elements.deleteData.disabled = true;
  try {
    const body = { year: Number(year), period_id: Number(period) };
    const preview = await fetchJson("/api/admin/realisasi/delete", {
      method: "POST",
      body: JSON.stringify({ ...body, dry_run: true }),
    });
    if (preview.results + preview.reports + preview.strategic_results === 0) {
      setStatus(elements.dataStatus, `Tidak ada data realisasi ${periodName} tahun ${year}.`);
      return;
    }
    const confirmed = window.confirm(
      `Hapus data realisasi ${periodName} tahun ${year}?\n\n`
      + `${preview.results} capaian kinerja, ${preview.reports} laporan e-Monev, `
      + `${preview.strategic_results} capaian Tujuan/Sasaran.\n`
      + "Data APBD, master sub unit, dan file unggahan tidak ikut terhapus. "
      + "Tindakan ini tidak dapat dibatalkan.",
    );
    if (!confirmed) return;
    const result = await fetchJson("/api/admin/realisasi/delete", {
      method: "POST",
      body: JSON.stringify(body),
    });
    state.page = 0;
    await Promise.all([loadRows(), loadStrategic(true)]);
    setStatus(
      elements.dataStatus,
      `Data ${periodName} tahun ${year} dihapus: ${result.results} capaian, ${result.reports} laporan.`,
    );
  } catch (error) {
    setStatus(elements.dataStatus, error.message, true);
  } finally {
    elements.deleteData.disabled = !(elements.dataYear.value && elements.dataPeriod.value);
  }
}

async function loadUploads() {
  const year = elements.uploadsYear.value;
  if (!year) return;
  elements.uploadRows.replaceChildren();
  setStatus(elements.uploadsStatus, "Memuat riwayat...");
  try {
    const result = await fetchJson(
      `/api/admin/realisasi/uploads?year=${encodeURIComponent(year)}`,
    );
    const fragment = document.createDocumentFragment();
    if (result.uploads.length === 0) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 6;
      cell.textContent = "Belum ada file yang diunggah untuk tahun ini.";
      row.append(cell);
      fragment.append(row);
    }
    for (const item of result.uploads) {
      const row = document.createElement("tr");
      appendTextCell(row, item.filename);
      appendTextCell(row, item.uploaded_at);
      appendTextCell(row, item.year);
      appendTextCell(row, item.period);
      appendTextCell(row, item.imported_rows);
      const actionCell = document.createElement("td");
      const link = document.createElement("a");
      link.className = "button button-secondary";
      link.href = item.download_url;
      link.textContent = "Unduh";
      const deleteButton = document.createElement("button");
      deleteButton.type = "button";
      deleteButton.className = "button button-danger";
      deleteButton.textContent = "Hapus";
      deleteButton.addEventListener("click", () => void deleteUpload(item, deleteButton));
      actionCell.append(link, " ", deleteButton);
      row.append(actionCell);
      fragment.append(row);
    }
    elements.uploadRows.replaceChildren(fragment);
    setStatus(elements.uploadsStatus, "");
  } catch (error) {
    setStatus(elements.uploadsStatus, error.message, true);
  }
}

async function loadRows() {
  const year = elements.dataYear.value;
  const period = elements.dataPeriod.value;
  elements.deleteData.disabled = !year || !period;
  if (!year || !period) return;
  const requestId = ++state.requestId;
  const parameters = new URLSearchParams({
    year,
    period_id: period,
    q: state.search,
    limit: String(state.pageSize),
    offset: String(state.page * state.pageSize),
  });
  setStatus(elements.dataStatus, "Memuat data...");
  try {
    const result = await fetchJson(`/api/admin/realisasi?${parameters}`);
    if (requestId !== state.requestId) return;
    state.total = result.total;
    state.currentRows = result.rows;
    renderRows(result.rows);
    elements.dataCount.textContent = `${result.total.toLocaleString("id-ID")} baris data`;
    const pages = Math.ceil(result.total / state.pageSize);
    elements.pageIndicator.textContent = pages
      ? `Halaman ${state.page + 1} dari ${pages}`
      : "";
    elements.previous.disabled = state.page === 0;
    elements.next.disabled = state.page + 1 >= pages;
    pager.set(state.page, pages);
    setStatus(elements.dataStatus, "");
    void loadStrategic();
  } catch (error) {
    if (requestId !== state.requestId) return;
    setStatus(elements.dataStatus, error.message, true);
    state.currentRows = [];
    renderRows([]);
  }
}

async function exportExcel() {
  const year = elements.dataYear.value;
  const period = elements.dataPeriod.value;
  if (!year || !period) {
    setStatus(elements.dataStatus, "Pilih tahun dan periode sebelum mengekspor.", true);
    return;
  }
  const sheetMode = await window.chooseExportSheetMode();
  if (!sheetMode) return;
  elements.export.disabled = true;
  try {
    const rows = [];
    for (let offset = 0; offset < state.total; offset += 1000) {
      const parameters = new URLSearchParams({
        year,
        period_id: period,
        q: state.search,
        limit: "1000",
        offset: String(offset),
      });
      const result = await fetchJson(`/api/admin/realisasi?${parameters}`);
      rows.push(...result.rows);
    }
    const headers = [
      "Kode",
      "Program / Kegiatan / Sub Kegiatan",
      "Indikator",
      "Satuan",
      "Target Tahun",
      "Target Triwulan",
      "Capaian",
      "Persentase Capaian",
      "Pagu",
      "Realisasi Anggaran",
      "% Realisasi",
      "Keterangan",
      "Bukti",
    ];
    const detailRows = rows.map((item) => [
      item.work_code || item.subunit_code,
      `[${item.level || ""}] ${item.work_name || "—"}`,
      item.indicator,
      item.unit,
      item.target,
      item.target_period,
      item.achievement,
      item.achievement_percentage,
      item.budget,
      item.realization,
      item.realization_percentage,
      item.note,
      item.evidence_url,
    ]);
    const sheets = [];
    if (sheetMode === "single") {
      sheets.push({ name: "Realisasi", rows: [headers, ...detailRows] });
    } else {
      const groupedRows = new Map();
      rows.forEach((item, index) => {
        const unitName = item.subunit_name || "Tanpa Sub Unit";
        if (!groupedRows.has(unitName)) groupedRows.set(unitName, []);
        groupedRows.get(unitName).push(detailRows[index]);
      });
      for (const [unitName, unitRows] of groupedRows) {
        sheets.push({ name: unitName, rows: [headers, ...unitRows] });
      }
      if (sheets.length === 0) sheets.push({ name: "Realisasi", rows: [headers] });
    }
    window.downloadXlsx(`realization-${year}-period-${period}.xlsx`, sheets);
  } catch (error) {
    setStatus(elements.dataStatus, error.message, true);
  } finally {
    elements.export.disabled = state.total === 0;
  }
}

async function uploadFile(event) {
  event.preventDefault();
  const files = Array.from(elements.uploadFile.files);
  if (!files.length) return;
  const oversized = files.find((file) => file.size > MAX_UPLOAD_BYTES);
  if (oversized) {
    setStatus(elements.uploadStatus, `${oversized.name}: ${MAX_UPLOAD_MESSAGE}`, true);
    return;
  }
  elements.uploadSubmit.disabled = true;
  elements.uploadResults.replaceChildren();
  let succeeded = 0;
  let lastResult = null;
  for (const [index, file] of files.entries()) {
    setStatus(elements.uploadStatus, `Mengimpor file ${index + 1} dari ${files.length}: ${file.name}...`);
    const item = document.createElement("li");
    const formData = new FormData();
    formData.append("file", file);
    formData.append("year", elements.uploadYear.value);
    formData.append("period_id", elements.uploadPeriod.value);
    try {
      const result = await fetchJson("/api/admin/realisasi/import", {
        method: "POST",
        body: formData,
      });
      succeeded += 1;
      lastResult = result;
      const units = result.units > 1 ? `${result.units} sub unit, ` : "";
      const warningText = result.warnings.length
        ? ` ${result.warnings.length} peringatan: ${result.warnings.slice(0, 3).join(" ")}`
        : "";
      item.textContent = `${file.name}: ${units}${result.imported_rows} baris diproses${
        result.format === "e-Monev" ? `, ${result.strategic_rows} indikator Tujuan/Sasaran` : ""
      }.${warningText}`;
      item.className = result.warnings.length ? "is-warning" : "is-success";
    } catch (error) {
      item.textContent = `${file.name}: gagal. ${error.message}`;
      item.className = "is-error";
    }
    elements.uploadResults.append(item);
  }
  setStatus(
    elements.uploadStatus,
    `${succeeded} dari ${files.length} file berhasil diimpor.`,
    succeeded !== files.length,
  );
  elements.uploadSubmit.disabled = false;
  if (lastResult) {
    elements.uploadFile.value = "";
    elements.uploadsYear.value = String(lastResult.year);
    elements.dataYear.value = String(lastResult.year);
    elements.dataPeriod.value = String(lastResult.period_id);
    state.page = 0;
    try {
      await Promise.all([loadUploads(), loadRows(), loadStrategic(true)]);
    } catch (error) {
      setStatus(elements.uploadStatus, error.message, true);
    }
  }
}

async function initialize() {
  try {
    const auth = await fetchJson("/api/auth/session");
    state.csrfToken = auth.csrf_token;
    if (!auth.authenticated) {
      window.location.replace("/login");
      return;
    }
    elements.identity.textContent = `Login sebagai ${auth.username}`;
    const [yearResult, periodResult] = await Promise.all([
      fetchJson("/api/admin/years"),
      fetchJson("/api/admin/catalog/periode"),
    ]);
    fillSelect(elements.uploadYear, yearResult.years, "Pilih tahun", "year", "year");
    fillSelect(elements.uploadsYear, yearResult.years, "Pilih tahun", "year", "year");
    fillSelect(elements.dataYear, yearResult.years, "Pilih tahun", "year", "year");
    const periods = periodResult.items.map((item) => ({
      id: item.id,
      name: item.name,
    }));
    fillSelect(elements.uploadPeriod, periods, "Pilih periode", "id", "name");
    fillSelect(elements.dataPeriod, periods, "Pilih periode", "id", "name");
    if (yearResult.years.length > 0) {
      const currentYear = new Date().getFullYear();
      const currentYearOption = yearResult.years.find(
        (item) => item.year === currentYear,
      );
      const year = currentYearOption?.year ?? yearResult.years[0].year;
      elements.uploadYear.value = String(year);
      elements.uploadsYear.value = String(year);
      elements.dataYear.value = String(year);
      if (periods.length > 0) {
        elements.uploadPeriod.value = String(periods[0].id);
        elements.dataPeriod.value = String(periods[0].id);
      }
      await selectLatestDataPeriod();
      await Promise.all([loadUploads(), loadRows()]);
    }
  } catch (error) {
    setStatus(elements.uploadStatus, error.message, true);
  }
}

elements.uploadForm.addEventListener("submit", (event) => void uploadFile(event));
elements.uploadsYear.addEventListener("change", () => void loadUploads());
elements.dataYear.addEventListener("change", async () => {
  state.page = 0;
  try {
    await selectLatestDataPeriod();
  } catch (error) {
    setStatus(elements.uploadStatus, error.message, true);
  }
  void loadRows();
});
elements.dataPeriod.addEventListener("change", () => {
  state.page = 0;
  void loadRows();
});
elements.levelFilter.addEventListener("change", () => {
  state.showDetails = true;
  renderRows(state.currentRows || []);
});
elements.deleteData.addEventListener("click", () => void deleteRealizationData());
elements.toggleAll.addEventListener("click", () => {
  state.showDetails = !state.showDetails;
  renderRows(state.currentRows || []);
});
elements.pageSizeSelect.addEventListener("change", () => {
  state.pageSize = Number(elements.pageSizeSelect.value);
  state.page = 0;
  void loadRows();
});
elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.search = elements.search.value.trim();
  state.page = 0;
  void loadRows();
});
elements.export.addEventListener("click", exportExcel);
const pager = window.PPM.attachPager({
  previous: elements.previous,
  next: elements.next,
  goTo: (page) => {
    state.page = page;
    void loadRows();
  },
});
elements.previous.addEventListener("click", () => {
  if (state.page > 0) {
    state.page -= 1;
    void loadRows();
  }
});
elements.next.addEventListener("click", () => {
  if ((state.page + 1) * state.pageSize < state.total) {
    state.page += 1;
    void loadRows();
  }
});

void initialize();
