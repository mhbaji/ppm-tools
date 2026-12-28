"use strict";

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const MAX_UPLOAD_MESSAGE = "Ukuran file maksimal 5 MB.";

const elements = {
  identity: document.querySelector("#admin-identity"),
  year: document.querySelector("#admin-year"),
  taggingTypeFilter: document.querySelector("#admin-tagging-type"),
  deleteAll: document.querySelector("#admin-delete-all-tagging"),
  scope: document.querySelector("#admin-tagging-scope"),
  pageSize: document.querySelector("#admin-page-size"),
  importForm: document.querySelector("#tagging-import-form"),
  importYear: document.querySelector("#tagging-import-year"),
  importType: document.querySelector("#tagging-import-type"),
  importFile: document.querySelector("#tagging-import-file"),
  importSubmit: document.querySelector("#tagging-import-submit"),
  importStatus: document.querySelector("#tagging-import-status"),
  importApply: document.querySelector("#tagging-import-apply"),
  importReport: document.querySelector("#tagging-import-report"),
  templateEmpty: document.querySelector("#tagging-template-empty"),
  templateFilled: document.querySelector("#tagging-template-filled"),
  searchForm: document.querySelector("#admin-search-form"),
  search: document.querySelector("#admin-search"),
  status: document.querySelector("#admin-status"),
  list: document.querySelector("#tagging-list"),
  previous: document.querySelector("#previous-page"),
  next: document.querySelector("#next-page"),
  pageIndicator: document.querySelector("#page-indicator"),
  exportExcel: document.querySelector("#export-tagging-excel"),
  exportPdf: document.querySelector("#export-tagging-pdf"),
};

const state = {
  csrfToken: "",
  year: null,
  stageId: null,
  offset: 0,
  total: 0,
  pageSize: Number(elements.pageSize.value),
  search: "",
  taggingTypeCode: "",
  scope: elements.scope.value,
  taggingTypes: [],
};
let reloadUploadedFiles = async () => {};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, {
    ...options,
    csrfToken: state.csrfToken,
    loginRedirect: true,
  });
}

function setStatus(message, kind = "") {
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", kind === "error");
  elements.status.classList.toggle("is-success", kind === "success");
}

// Hapus semua penandaan pada tahun terpilih (atau hanya jenis tagging yang dipilih).
async function deleteAllTagging() {
  const typeCode = elements.taggingTypeFilter.value;
  const typeName = typeCode ? elements.taggingTypeFilter.selectedOptions[0].textContent : "";
  const scopeText = typeCode ? `jenis tagging "${typeName}"` : "SEMUA jenis tagging";
  elements.deleteAll.disabled = true;
  try {
    const body = { year: state.year, tagging_code: typeCode || null };
    const preview = await fetchJson("/api/admin/tagging-sub-kegiatan/delete-all", {
      method: "POST",
      body: JSON.stringify({ ...body, dry_run: true }),
    });
    if (preview.count === 0) {
      setStatus(`Tidak ada penandaan ${scopeText} pada tahun ${state.year}.`);
      return;
    }
    const confirmed = window.confirm(
      `Hapus ${preview.count} penandaan ${scopeText} pada tahun ${state.year}?\n\n`
      + "Jenis tagging dan sub tagging tetap ada; hanya penandaan sub kegiatan/paket yang dihapus. "
      + "Tindakan ini tidak dapat dibatalkan.",
    );
    if (!confirmed) return;
    const result = await fetchJson("/api/admin/tagging-sub-kegiatan/delete-all", {
      method: "POST",
      body: JSON.stringify(body),
    });
    setStatus(`${result.deleted} penandaan ${scopeText} dihapus.`, "success");
    document.dispatchEvent(new CustomEvent("tagging:changed", { detail: "list" }));
    await Promise.all([loadTagging(), reloadUploadedFiles()]);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.deleteAll.disabled = false;
  }
}

const rekeningLabel = (item) => [item.rekening_kode, item.rekening_nama].filter(Boolean).join(" ");
const SCOPE_LABELS = { sub_kegiatan: "Sub Kegiatan", paket_kelompok: "Paket/Kelompok", rekening: "Rekening Belanja" };

// Kolom tambahan unduhan menurut cakupan daftar.
function scopeColumns() {
  if (state.scope === "paket_kelompok") return [["Paket/Kelompok", (item) => item.paket_kelompok_name]];
  if (state.scope === "rekening") {
    return [
      ["Paket/Kelompok", (item) => item.paket_kelompok_name || ""],
      ["Kode Rekening", (item) => item.rekening_kode],
      ["Rekening Belanja", (item) => item.rekening_nama],
    ];
  }
  return [];
}

function makeTaggingItem(subactivity) {
  const item = document.createElement("article");
  item.className = "tagging-item";
  item.dataset.subUnitId = String(subactivity.sub_unit_id);
  item.dataset.subActivityId = String(subactivity.sub_kegiatan_id);
  item.dataset.packageId = subactivity.paket_kelompok_id === null
    ? ""
    : String(subactivity.paket_kelompok_id);
  item.dataset.accountId = subactivity.rekening_id == null ? "" : String(subactivity.rekening_id);

  const description = document.createElement("div");
  const skpd = document.createElement("span");
  skpd.className = "tagging-item-skpd";
  skpd.textContent = subactivity.sub_unit_name;
  const name = document.createElement("h3");
  name.className = "tagging-item-name";
  name.textContent = `${subactivity.sub_kegiatan_code} — ${subactivity.sub_kegiatan_name}`;
  description.append(skpd, name);
  const details = [];
  if (state.scope === "paket_kelompok") details.push(subactivity.paket_kelompok_name);
  if (state.scope === "rekening") {
    details.push(subactivity.paket_kelompok_name || "Tanpa paket/kelompok", rekeningLabel(subactivity));
  }
  for (const detail of details) {
    const line = document.createElement("span");
    line.className = "tagging-item-package";
    line.textContent = detail;
    description.append(line);
  }

  const options = document.createElement("div");
  options.className = "tagging-options";
  for (const taggingType of state.taggingTypes) {
    const label = document.createElement("label");
    label.className = "tagging-option";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = taggingType.code;
    checkbox.checked = subactivity.tagging_codes.includes(String(taggingType.code));
    const text = document.createElement("span");
    text.textContent = taggingType.name;
    label.append(checkbox, text);
    options.append(label);
    const subtypes = taggingType.subtypes || [];
    if (subtypes.length > 0) {
      // Sub tagging: boleh lebih dari satu; hanya tampil bila jenis tagging dicentang.
      const group = document.createElement("div");
      group.className = "subtagging-options";
      group.dataset.typeCode = String(taggingType.code);
      group.hidden = !checkbox.checked;
      const selected = new Set((subactivity.subtagging_ids || {})[String(taggingType.code)] || []);
      for (const subtype of subtypes) {
        const subLabel = document.createElement("label");
        subLabel.className = "tagging-option subtagging-option";
        const subBox = document.createElement("input");
        subBox.type = "checkbox";
        subBox.value = String(subtype.id);
        subBox.checked = selected.has(subtype.id);
        const subText = document.createElement("span");
        subText.textContent = subtype.name;
        subLabel.append(subBox, subText);
        group.append(subLabel);
      }
      checkbox.addEventListener("change", () => {
        group.hidden = !checkbox.checked;
      });
      options.append(group);
    }
  }

  const saveButton = document.createElement("button");
  saveButton.type = "button";
  saveButton.className = "button button-primary tagging-save";
  saveButton.textContent = "Simpan";
  saveButton.addEventListener("click", () => void saveTagging(item, saveButton));

  const itemStatus = document.createElement("p");
  itemStatus.className = "item-status";
  itemStatus.setAttribute("role", "status");
  item.append(description, options, saveButton, itemStatus);
  return item;
}

async function saveTagging(item, button) {
  const itemStatus = item.querySelector(".item-status");
  const taggingCodes = Array.from(
    item.querySelectorAll(".tagging-option input:checked"),
    (checkbox) => checkbox.value,
  );
  // Sub tagging per jenis tagging yang dicentang dan punya sub tagging.
  const subtaggingIds = {};
  for (const group of item.querySelectorAll(".subtagging-options")) {
    if (!taggingCodes.includes(group.dataset.typeCode)) continue;
    subtaggingIds[group.dataset.typeCode] = Array.from(
      group.querySelectorAll("input:checked"),
      (checkbox) => Number(checkbox.value),
    );
  }
  button.disabled = true;
  itemStatus.textContent = "Menyimpan...";
  itemStatus.classList.remove("is-error", "is-success");
  try {
    await fetchJson("/api/admin/tagging-sub-kegiatan", {
      method: "PUT",
      body: JSON.stringify({
        year: state.year,
        scope: state.scope,
        sub_unit_id: Number(item.dataset.subUnitId),
        sub_kegiatan_id: Number(item.dataset.subActivityId),
        paket_kelompok_id: item.dataset.packageId
          ? Number(item.dataset.packageId)
          : null,
        rekening_id: item.dataset.accountId ? Number(item.dataset.accountId) : null,
        tagging_codes: taggingCodes,
        subtagging_ids: subtaggingIds,
      }),
    });
    itemStatus.textContent = "Perubahan tersimpan.";
    itemStatus.classList.add("is-success");
    document.dispatchEvent(new CustomEvent("tagging:changed", { detail: "list" }));
  } catch (error) {
    itemStatus.textContent = error.message;
    itemStatus.classList.add("is-error");
  } finally {
    button.disabled = false;
  }
  if (state.taggingTypeCode) await loadTagging();
}

async function loadTagging() {
  if (state.year === null || state.stageId === null) return;
  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.stageId),
    scope: state.scope,
    limit: String(state.pageSize),
    offset: String(state.offset),
  });
  if (state.search) parameters.set("q", state.search);
  if (state.taggingTypeCode) parameters.set("tagging_code", state.taggingTypeCode);
  elements.list.replaceChildren();
  elements.previous.disabled = true;
  elements.next.disabled = true;
  elements.exportExcel.disabled = true;
  elements.exportPdf.disabled = true;
  setStatus("Memuat data tagging...");

  try {
    const result = await fetchJson(`/api/admin/tagging-sub-kegiatan?${parameters.toString()}`);
    state.total = result.total;
    state.taggingTypes = result.tagging_types;
    const availableCodes = new Set(
      result.tagging_types.map((taggingType) => String(taggingType.code)),
    );
    if (state.taggingTypeCode && !availableCodes.has(state.taggingTypeCode)) {
      state.taggingTypeCode = "";
    }
    elements.taggingTypeFilter.replaceChildren(new Option("Semua jenis tagging", ""));
    for (const taggingType of result.tagging_types) {
      elements.taggingTypeFilter.add(
        new Option(taggingType.name, String(taggingType.code)),
      );
    }
    elements.taggingTypeFilter.disabled = result.tagging_types.length === 0;
    elements.deleteAll.disabled = state.year === null;
    elements.taggingTypeFilter.value = state.taggingTypeCode;
    const fragment = document.createDocumentFragment();
    for (const subactivity of result.items) {
      fragment.append(makeTaggingItem(subactivity));
    }
    elements.list.replaceChildren(fragment);

    if (state.total === 0) {
      setStatus("Tidak ada subkegiatan yang cocok.");
    } else {
      const firstItem = state.offset + 1;
      const lastItem = Math.min(state.offset + result.items.length, state.total);
      const itemLabel = SCOPE_LABELS[state.scope];
      setStatus(`${state.total} ${itemLabel}. Menampilkan ${firstItem}–${lastItem}.`);
    }
    elements.pageIndicator.textContent = state.total === 0
      ? ""
      : `Halaman ${Math.floor(state.offset / state.pageSize) + 1} dari ${Math.ceil(state.total / state.pageSize)}`;
    elements.previous.disabled = state.offset === 0;
    elements.next.disabled = state.offset + state.pageSize >= state.total;
    pager.set(Math.floor(state.offset / state.pageSize), Math.ceil(state.total / state.pageSize));
    elements.exportExcel.disabled = state.total === 0;
    elements.exportPdf.disabled = state.total === 0;
  } catch (error) {
    setStatus(error.message, "error");
    elements.pageIndicator.textContent = "";
  }
}

function taggingExportParameters() {
  const parameters = new URLSearchParams({
    year: String(state.year),
    tahapan_id: String(state.stageId),
    scope: state.scope,
  });
  if (state.search) parameters.set("q", state.search);
  if (state.taggingTypeCode) parameters.set("tagging_code", state.taggingTypeCode);
  return parameters;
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

async function printTagging() {
  const printWindow = window.open("", "_blank");
  if (!printWindow) {
    setStatus("Izinkan pop-up untuk mencetak daftar tagging.", "error");
    return;
  }
  elements.exportPdf.disabled = true;
  try {
    const items = [];
    for (let offset = 0; offset < state.total; offset += 200) {
      const parameters = taggingExportParameters();
      parameters.set("limit", "200");
      parameters.set("offset", String(offset));
      const result = await fetchJson(`/api/admin/tagging-sub-kegiatan?${parameters}`);
      items.push(...result.items);
    }
    const columns = scopeColumns();
    const packageColumn = columns.map(([label]) => `<th>${label}</th>`).join("");
    const rows = items.map((item, index) => {
      const taggingNames = state.taggingTypes
        .filter((type) => item.tagging_codes.includes(String(type.code)))
        .map((type) => type.name)
        .join(", ");
      return `<tr><td>${index + 1}</td><td>${escapeHtml(item.sub_unit_name)}</td><td>${escapeHtml(item.sub_kegiatan_code)}</td><td>${escapeHtml(item.sub_kegiatan_name)}</td>${columns.map(([, value]) => `<td>${escapeHtml(value(item))}</td>`).join("")}<td>${escapeHtml(taggingNames || "—")}</td></tr>`;
    }).join("");
    printWindow.document.open();
    printWindow.document.write(
      `<!doctype html><html lang="id"><head><meta charset="utf-8"><title>Tagging ${state.year}</title><style>body{font:12px Arial,sans-serif;color:#172b4d}h1{font-size:20px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #bbb;padding:6px;text-align:left}th{background:#edf6ff}@media print{body{margin:12mm}}</style></head><body><h1>Tagging Sub Kegiatan — ${state.year}</h1><p>${items.length} data</p><table><thead><tr><th>No</th><th>Perangkat Daerah</th><th>Kode Sub Kegiatan</th><th>Sub Kegiatan</th>${packageColumn}<th>Jenis Tagging</th></tr></thead><tbody>${rows}</tbody></table></body></html>`,
    );
    printWindow.document.close();
    printWindow.focus();
    printWindow.print();
  } catch (error) {
    printWindow.close();
    setStatus(error.message, "error");
  } finally {
    elements.exportPdf.disabled = state.total === 0;
  }
}

async function downloadTaggingExcel() {
  const sheetMode = await window.chooseExportSheetMode();
  if (!sheetMode) return;
  elements.exportExcel.disabled = true;
  try {
    const items = [];
    for (let offset = 0; offset < state.total; offset += 500) {
      const parameters = taggingExportParameters();
      parameters.set("limit", "500");
      parameters.set("offset", String(offset));
      const result = await fetchJson(
        `/api/admin/tagging-sub-kegiatan?${parameters.toString()}`,
      );
      items.push(...result.items);
    }
    const headers = [
      "No",
      "Kode Sub Unit",
      "Perangkat Daerah",
      "Kode Sub Kegiatan",
      "Sub Kegiatan",
    ];
    const columns = scopeColumns();
    headers.push(...columns.map(([label]) => label));
    headers.push("Jenis Tagging");
    const rows = items.map((item, index) => {
      const row = [
        index + 1,
        item.sub_unit_code,
        item.skpd_name || item.sub_unit_name,
        item.sub_kegiatan_code,
        item.sub_kegiatan_name,
      ];
      row.push(...columns.map(([, value]) => value(item)));
      row.push(
        state.taggingTypes
          .filter((type) => item.tagging_codes.includes(String(type.code)))
          .map((type) => type.name)
          .join(", "),
      );
      return row;
    });
    const sheets = [];
    if (sheetMode === "single") {
      sheets.push({
        name: "Tagging",
        rows: [headers, ...rows],
      });
    } else {
      const groupedRows = new Map();
      for (const [index, item] of items.entries()) {
        const name = item.sub_unit_name || item.sub_unit_code || "Tanpa Sub Unit";
        const row = rows[index];
        if (!groupedRows.has(name)) groupedRows.set(name, []);
        groupedRows.get(name).push(row);
      }
      for (const [name, unitRows] of groupedRows) {
        sheets.push({ name, rows: [headers, ...unitRows] });
      }
      if (sheets.length === 0) sheets.push({ name: "Tagging", rows: [headers] });
    }
    window.downloadXlsx(`tagging-${state.scope}-${state.year}.xlsx`, sheets);
    setStatus("File Excel berhasil diunduh.", "success");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.exportExcel.disabled = state.total === 0;
  }
}

async function loadDefaultTahapan(year) {
  state.year = year === "" ? null : Number(year);
  state.stageId = null;
  state.taggingTypeCode = "";
  state.offset = 0;
  elements.taggingTypeFilter.replaceChildren(new Option("Semua jenis tagging", ""));
  elements.taggingTypeFilter.disabled = true;
  elements.deleteAll.disabled = true;
  if (state.year === null) {
    elements.list.replaceChildren();
    setStatus("Pilih tahun untuk mengelola tagging.");
    return;
  }
  try {
    const result = await fetchJson(`/api/tahapan?year=${encodeURIComponent(state.year)}`);
    if (result.default_tahapan_id !== null) {
      state.stageId = result.default_tahapan_id;
      await loadTagging();
    } else {
      setStatus("Belum ada tahapan untuk tahun tersebut.");
    }
  } catch (error) {
    setStatus(error.message, "error");
  }
}

async function initializeAdmin() {
  try {
    const auth = await fetchJson("/api/auth/session");
    state.csrfToken = auth.csrf_token;
    if (!auth.authenticated) {
      window.location.replace("/login");
      return;
    }
    elements.identity.textContent = `Login sebagai ${auth.username}`;
    reloadUploadedFiles = window.initAdminUploadList({
      kind: "tagging_sub_kegiatan",
      csrfToken: () => state.csrfToken,
      search: "#uploaded-tagging-files-search",
      pageSize: "#uploaded-tagging-files-page-size",
      rows: "#uploaded-tagging-files-rows",
      status: "#uploaded-tagging-files-status",
      previous: "#uploaded-tagging-files-previous",
      next: "#uploaded-tagging-files-next",
      pageIndicator: "#uploaded-tagging-files-page-indicator",
    });

    const years = await fetchJson("/api/years");
    elements.year.replaceChildren(new Option("Pilih tahun", ""));
    elements.importYear.replaceChildren(new Option("Pilih tahun", ""));
    for (const year of years.years) {
      elements.year.add(new Option(String(year), String(year)));
      elements.importYear.add(new Option(String(year), String(year)));
    }
    elements.importYear.disabled = years.years.length === 0;
    elements.year.disabled = years.years.length === 0;
    if (years.years.length > 0) {
      const currentYear = new Date().getFullYear();
      if (years.years.includes(currentYear)) {
        elements.year.value = String(currentYear);
        elements.importYear.value = String(currentYear);
        void loadImportTypes();
        await loadDefaultTahapan(String(currentYear));
      } else {
        setStatus("Pilih tahun untuk mengelola tagging.");
      }
    } else {
      setStatus("Belum ada data tahun yang tersedia.");
    }
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// Jenis tagging di form unggah mengikuti tahun yang dipilih di form itu, bukan filter daftar.
let importTypesRequest = 0;
async function loadImportTypes() {
  const year = elements.importYear.value;
  const request = ++importTypesRequest;
  resetImportCheck();
  elements.importType.replaceChildren(new Option("Pilih jenis tagging", ""));
  elements.importType.disabled = true;
  updateTemplateLinks();
  if (!year) return;
  try {
    const result = await fetchJson(`/api/admin/tagging-types?year=${encodeURIComponent(year)}`);
    if (request !== importTypesRequest) return;
    for (const item of result.tagging_types) elements.importType.add(new Option(item.name, String(item.code)));
    elements.importType.disabled = result.tagging_types.length === 0;
    if (!result.tagging_types.length) {
      setImportStatus(`Belum ada jenis tagging tahun ${year}. Buat dulu di menu Tahapan dan Jenis Tagging.`, "error");
    }
  } catch (error) {
    if (request === importTypesRequest) setImportStatus(error.message, "error");
  }
}

function setImportStatus(message, kind = "") {
  elements.importStatus.textContent = message;
  elements.importStatus.classList.toggle("is-error", kind === "error");
  elements.importStatus.classList.toggle("is-success", kind === "success");
}

// Pilihan atau file berubah: hasil pemeriksaan lama tidak berlaku lagi.
let importCheck = 0;
function resetImportCheck() {
  importCheck += 1;
  elements.importApply.disabled = true;
  elements.importReport.hidden = true;
  setImportStatus("");
}

function renderImportReport(result) {
  const box = elements.importReport;
  const line = (tag, text, className = "") => {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
  };
  const changes = result.imported + result.subtagging_links;
  let title = "Penandaan tersimpan.";
  if (result.dry_run) {
    title = !changes
      ? (result.ignored ? "Format sesuai, tetapi semua penandaan sudah ada. Tidak ada yang perlu diterapkan."
        : "Format kolom terbaca, tetapi tidak ada baris yang cocok dengan data anggaran. Perbaiki file lalu periksa lagi.")
      : result.warning_count
        ? "Format sesuai, tetapi ada baris bermasalah yang akan dilewati. Belum ada data yang diubah."
        : "Format sesuai. Belum ada data yang diubah; klik Terapkan untuk menyimpan.";
  }
  const summary = document.createElement("ul");
  summary.append(
    line("li", `${result.rows} baris dibaca dari file.`),
    line("li", `${result.imported} penandaan ${result.dry_run ? "akan " : ""}ditambahkan/diperbarui, ${result.ignored} sudah ada (diabaikan).`),
  );
  if (result.subtagging_links) summary.append(line("li", `${result.subtagging_links} tautan sub tagging.`));
  const nodes = [line("strong", title), summary];
  if (result.warning_count) {
    const list = document.createElement("ul");
    for (const message of result.warnings) list.append(line("li", message, "is-warning"));
    nodes.push(line("p", `${result.warning_count} peringatan${result.warning_count > result.warnings.length ? ` (ditampilkan ${result.warnings.length})` : ""}:`), list);
  }
  box.className = `stunting-report ${!changes && !result.ignored ? "is-error" : "is-success"}`;
  box.replaceChildren(...nodes);
  box.hidden = false;
}

async function importTaggingWorkbook(dryRun) {
  const file = elements.importFile.files[0];
  if (!file || !elements.importYear.value || !elements.importType.value) {
    setImportStatus("Pilih tahun, jenis tagging, dan file Excel terlebih dahulu.", "error");
    return;
  }
  resetImportCheck();
  if (file.size > MAX_UPLOAD_BYTES) {
    setImportStatus(MAX_UPLOAD_MESSAGE, "error");
    return;
  }
  const check = importCheck;
  const formData = new FormData();
  formData.append("file", file);
  formData.append("year", elements.importYear.value);
  formData.append("tagging_code", elements.importType.value);
  formData.append("scope", "both");
  formData.append("dry_run", dryRun ? "1" : "0");
  elements.importSubmit.disabled = true;
  setImportStatus(dryRun ? "Memeriksa file..." : "Menyimpan penandaan...");
  try {
    const result = await fetchJson("/api/admin/tagging-sub-kegiatan/import", { method: "POST", body: formData });
    // Admin mengganti pilihan saat menunggu: hasil pemeriksaan sudah basi.
    if (dryRun && check !== importCheck) return;
    setImportStatus("");
    renderImportReport(result);
    if (dryRun) {
      elements.importApply.disabled = result.imported + result.subtagging_links === 0;
    } else {
      elements.importFile.value = "";
      document.dispatchEvent(new CustomEvent("tagging:changed", { detail: "list" }));
      await Promise.all([loadTagging(), reloadUploadedFiles()]);
    }
  } catch (error) {
    setImportStatus(error.message, "error");
  } finally {
    elements.importSubmit.disabled = false;
  }
}

elements.year.addEventListener("change", () => {
  elements.importYear.value = elements.year.value;
  void loadImportTypes();
  void loadDefaultTahapan(elements.year.value);
});

elements.taggingTypeFilter.addEventListener("change", () => {
  state.taggingTypeCode = elements.taggingTypeFilter.value;
  state.offset = 0;
  void loadTagging();
});

elements.scope.addEventListener("change", () => {
  state.scope = elements.scope.value;
  state.offset = 0;
  void loadTagging();
});

elements.pageSize.addEventListener("change", () => {
  state.pageSize = Number(elements.pageSize.value);
  state.offset = 0;
  void loadTagging();
});

elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.search = elements.search.value.trim();
  state.offset = 0;
  void loadTagging();
});

function updateTemplateLinks() {
  const year = elements.importYear.value;
  const code = elements.importType.value;
  for (const [link, filled] of [[elements.templateEmpty, false], [elements.templateFilled, true]]) {
    if (year && code) {
      link.href = `/api/admin/tagging-sub-kegiatan/template?year=${encodeURIComponent(year)}&tagging_code=${encodeURIComponent(code)}${filled ? "&isi=1" : ""}`;
      link.removeAttribute("aria-disabled");
    } else {
      link.href = "#";
      link.setAttribute("aria-disabled", "true");
    }
  }
}
elements.importYear.addEventListener("change", () => void loadImportTypes());
elements.importType.addEventListener("change", () => { resetImportCheck(); updateTemplateLinks(); });
elements.importFile.addEventListener("change", resetImportCheck);
for (const link of [elements.templateEmpty, elements.templateFilled]) {
  link.addEventListener("click", (event) => {
    if (link.getAttribute("aria-disabled") === "true") event.preventDefault();
  });
}

elements.deleteAll.addEventListener("click", () => void deleteAllTagging());

elements.importForm.addEventListener("submit", (event) => {
  event.preventDefault();
  void importTaggingWorkbook(true);
});
elements.importApply.addEventListener("click", () => void importTaggingWorkbook(false));

const pager = window.PPM.attachPager({
  previous: elements.previous,
  next: elements.next,
  goTo: (page) => {
    state.offset = page * state.pageSize;
    void loadTagging();
  },
});
elements.previous.addEventListener("click", () => {
  if (state.offset === 0) return;
  state.offset = Math.max(0, state.offset - state.pageSize);
  void loadTagging();
});

elements.next.addEventListener("click", () => {
  if (state.offset + state.pageSize >= state.total) return;
  state.offset += state.pageSize;
  void loadTagging();
});
elements.exportExcel.addEventListener("click", downloadTaggingExcel);
elements.exportPdf.addEventListener("click", () => void printTagging());


void initializeAdmin();

// Simpan dari panel tagging manual: segarkan daftar di bawahnya.
document.addEventListener("tagging:changed", (event) => {
  if (event.detail === "manual" || event.detail === "rules") void loadTagging();
});
