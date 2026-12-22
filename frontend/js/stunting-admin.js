"use strict";

// Halaman admin Data Stunting: kelengkapan, unggah data & PDF (satu form, jenis dari ekstensi/isi file),
// dokumen pendukung (form + daftar), wilayah (tabel baca saja), pengaturan anggaran.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const SECTIONS = ["overview", "upload", "document", "regions", "budget"];
// Hash lama tetap dikenali setelah bagian digabung.
const SECTION_ALIASES = { pdf: "upload", files: "upload" };
const DATA_EXTENSIONS = ["xlsx", "mhtml", "mht", "html", "htm"];
const MAX_PDF_MB = 20;
const FILE_PAGE_SIZE = 25;

// Modul dari path: /admin/tematik/kemiskinan → poverty; /admin/stunting, /admin/tematik(/stunting) → stunting.
const MODULE_INFO = {
  stunting: { label: "Stunting", path: "/admin/tematik/stunting", publicPath: "/stunting", keyword: "stunting" },
  poverty: { label: "Kemiskinan", path: "/admin/tematik/kemiskinan", publicPath: "/kemiskinan", keyword: "miskin" },
};
const MODULE = window.location.pathname.replace(/\/+$/, "") === MODULE_INFO.poverty.path ? "poverty" : "stunting";
const INFO = MODULE_INFO[MODULE];
const LABEL = INFO.label.toLowerCase();

function sectionAvailable(name) {
  const section = $(`#section-${name}`);
  return Boolean(section) && (!section.dataset.modules || section.dataset.modules.split(" ").includes(MODULE));
}

const state = {
  csrfToken: "", overview: null, checkedFile: null, districts: [], sources: [], villages: [],
  uploadMode: "data", preset: null, detectToken: 0, dtsen: null,
};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, { ...options, csrfToken: state.csrfToken, loginRedirect: true });
}

function setStatus(message, kind = "") {
  const node = $("#page-status");
  node.textContent = message;
  node.classList.toggle("is-error", kind === "error");
  node.classList.toggle("is-success", kind === "success");
}

function linkButton(label, onClick, danger = false) {
  const node = S.el("button", `stunting-link-button${danger ? " is-danger" : ""}`, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function showSection(name) {
  const wanted = SECTION_ALIASES[name] || name;
  const mode = SECTIONS.includes(wanted) && sectionAvailable(wanted) ? wanted : "overview";
  for (const tab of document.querySelectorAll("#stunting-tabs [data-section]")) {
    const active = tab.dataset.section === mode;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
  }
  for (const section of SECTIONS) $(`#section-${section}`).hidden = section !== mode;
  window.history.replaceState(null, "", `#${mode}`);
  if (mode === "upload") void fileLists.reports.load();
  if (mode === "document") void fileLists.documents.load();
  if (mode === "regions") void loadRegions();
  if (mode === "budget") void loadBudget();
  if (mode === "overview") void loadOverview();
}

async function postForm(url, body) {
  body.append("_", "");
  const endBusy = window.PPM.beginBusy();
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      body,
      headers: { Accept: "application/json", "X-CSRF-Token": state.csrfToken },
    });
  } finally {
    endBusy();
  }
  if (response.status === 401) {
    window.location.replace("/login");
    return { response, data: {} };
  }
  let data = {};
  try { data = await response.json(); } catch { data = {}; }
  return { response, data };
}

// ---------------------------------------------------------------------------
// Form periode unggah
// ---------------------------------------------------------------------------
const QUARTERS = ["Triwulan I", "Triwulan II", "Triwulan III", "Triwulan IV"];

function setupPeriodForm(prefix) {
  const source = $(`#${prefix}-source`);
  source.replaceChildren(...state.sources.map((item) => S.option(item.code, item.name)));
  $(`#${prefix}-year`).value = String(new Date().getFullYear());
  $(`#${prefix}-year`).max = String(new Date().getFullYear());
  $(`#${prefix}-district`).replaceChildren(
    S.option("", "Seluruh kota"),
    ...state.districts.map((item) => S.option(item.code, `Kec. ${item.name}`)),
  );
  const sync = () => {
    const monthly = source.value === "nutrition_monthly";
    const quarterly = source.value === "poverty_bnba";
    const period = $(`#${prefix}-period`);
    const previous = period.value;
    $(`#${prefix}-period-label`).firstChild.textContent = monthly ? "Bulan" : quarterly ? "Triwulan" : "Semester";
    const names = monthly ? S.MONTHS : quarterly ? QUARTERS : ["Semester 1", "Semester 2"];
    period.replaceChildren(...names.map((name, index) => S.option(index + 1, name)));
    if ([...period.options].some((item) => item.value === previous)) period.value = previous;
    $(`#${prefix}-district-label`).hidden = monthly || quarterly;
    if (monthly || quarterly) $(`#${prefix}-district`).value = "";
  };
  source.addEventListener("change", sync);
  sync();
}

function presetForm(prefix, source, year, period, district = "") {
  $(`#${prefix}-source`).value = source;
  $(`#${prefix}-source`).dispatchEvent(new Event("change"));
  $(`#${prefix}-year`).value = String(year);
  $(`#${prefix}-period`).value = String(period);
  $(`#${prefix}-district`).value = district;
}

// Dari sel Kelengkapan: isi periode, buka bagian unggah, dan ingat bahwa periode dipilih admin
// (tebakan dari file tidak menimpanya, hanya memberi peringatan bila berbeda).
function openUpload(source, year, period, district, expect) {
  presetForm("upload", source, year, period, district);
  state.preset = { source, year: String(year), period: String(period) };
  resetUploadFile();
  showSection("upload");
  showDetected(expect === "pdf"
    ? "Pilih file PDF bertanda tangan untuk periode ini."
    : "Pilih file data (Excel/.mhtml) untuk periode ini.");
  $("#upload-file").focus();
}

function periodFields(prefix, body) {
  body.append("module", MODULE);
  body.append("source", $(`#${prefix}-source`).value);
  body.append("year", $(`#${prefix}-year`).value);
  body.append("period", $(`#${prefix}-period`).value);
  body.append("district", $(`#${prefix}-district-label`).hidden ? "" : $(`#${prefix}-district`).value);
}

// ---------------------------------------------------------------------------
// Kelengkapan
// ---------------------------------------------------------------------------
function check(label, ok) {
  return S.el("span", `stunting-check${ok ? " is-ok" : ""}`, `${ok ? "✓" : "✕"} ${label}`);
}

async function deleteReport(report) {
  const label = `${report.source_label} ${report.period_label} – ${report.scope_label}`;
  if (!window.confirm(`Hapus ${label}? Angka dan semua file (Excel, PDF, riwayat) akan dihapus permanen.`)) return;
  try {
    await fetchJson(`/api/admin/stunting/reports/${report.id}`, { method: "DELETE" });
    setStatus(`${label} dihapus.`, "success");
    await loadOverview();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

function reportCell(report, onUpload, onPdf) {
  const box = S.el("div", "stunting-checks");
  box.append(check("Data", report?.has_data), check("PDF", report?.pdf_file));
  const actions = S.el("div", "stunting-cell-actions");
  actions.append(linkButton(report?.has_data ? "Ganti data" : "Unggah data", onUpload), linkButton(report?.pdf_file ? "Ganti PDF" : "Unggah PDF", onPdf));
  if (report?.source_file) {
    const link = S.el("a", "stunting-link-button", "Excel");
    link.href = report.source_file.download_url;
    actions.append(link);
  }
  if (report?.pdf_file) {
    const link = S.el("a", "stunting-link-button", "PDF");
    link.href = report.pdf_file.download_url;
    actions.append(link);
  }
  if (report) actions.append(linkButton("Hapus", () => void deleteReport(report), true));
  return [box, actions];
}

const BUDGET_NOTICES = {
  no_budget: (item) => `Belum ada data APBD tahun ${item.year}, jadi halaman Anggaran ${LABEL} masih kosong.`,
  no_penetapan: (item) => `Tahun ${item.year} belum punya tahapan "Penetapan APBD", jadi halaman Anggaran ${LABEL} masih kosong. Perubahan dan pergeseran tidak dipakai.`,
  no_tagging_type: (item) => `Belum ada jenis tagging ${INFO.label} tahun ${item.year}. Buat jenis tagging yang namanya memuat "${INFO.keyword}" atau pilih di bagian Pengaturan anggaran.`,
  no_tagged_subactivity: (item) => `Jenis tagging "${item.tagging.name}" sudah ada, tetapi belum ada sub kegiatan yang ditandai pada ${item.stage}. Isi di Tagging Sub Kegiatan agar halaman Anggaran berisi.`,
  ok: (item) => `Anggaran ${LABEL} ${item.year}: ${S.num(item.subactivity_count)} sub kegiatan, ${S.rupiah(item.total, true)} (${item.stage}, tagging "${item.tagging.name}").`,
};

function renderBudgetNotice(item) {
  const box = $("#overview-budget");
  if (!item) {
    box.replaceChildren();
    return;
  }
  const notice = S.el("p", `stunting-notice${item.state === "ok" ? " is-ok" : ""}`, BUDGET_NOTICES[item.state](item));
  if (item.state !== "ok" && item.state !== "no_budget" && item.state !== "no_penetapan") {
    const link = S.el("a", "", item.state === "no_tagging_type" ? " Buka Pengaturan anggaran →" : " Buka Tagging Sub Kegiatan →");
    if (item.state === "no_tagging_type") {
      link.href = "#budget";
      link.addEventListener("click", (event) => { event.preventDefault(); showSection("budget"); });
    } else {
      link.href = "/admin/tagging-sub-kegiatan";
    }
    notice.append(link);
  }
  box.replaceChildren(notice);
}

const POLARITY_LABELS = { negatif: "Turun = baik", positif: "Naik = baik", netral: "Tidak dinilai" };

async function setupPovertyIndicators(button) {
  button.disabled = true;
  try {
    const result = await fetchJson("/api/admin/stunting/poverty-indicators", { method: "POST", body: JSON.stringify({}) });
    setStatus(result.created.length
      ? `${result.created.length} indikator kemiskinan dibuat di dokumen "${result.document.name}".`
      : "Indikator kemiskinan sudah lengkap.", "success");
    await loadOverview();
  } catch (error) {
    setStatus(error.message, "error");
    button.disabled = false;
  }
}

function renderPovertyOverview(data) {
  const thematic = data.thematic;
  const annual = data.annual;
  const note = $("#overview-thematic");
  note.replaceChildren(thematic
    ? `Capaian tahunan (sumber BPS) diisi di Indikator Pembangunan, dokumen "${thematic.name}" (${thematic.year_start}–${thematic.year_end}). `
    : "Indikator tahunan kemiskinan belum disiapkan. Klik tombol di bawah untuk membuat dokumen dan 8 indikator standarnya. ");
  const link = S.el("a", "", "Buka Indikator Pembangunan →");
  link.href = "/admin/indikator-pembangunan";
  note.append(link);
  const box = $("#overview-annual");
  if (!annual.ready) {
    const button = S.el("button", "button button-primary", "Siapkan indikator kemiskinan");
    button.type = "button";
    button.addEventListener("click", () => void setupPovertyIndicators(button));
    box.replaceChildren(button);
  } else {
    const table = S.el("table", "stunting-table table-fit");
    const thead = S.el("thead");
    const head = S.el("tr");
    head.append(S.el("th", "col-code", "Kode"), S.el("th", "col-name", "Indikator"), S.el("th", "col-status", "Satuan"),
      S.el("th", "col-status", "Penilaian"), S.el("th", "col-status", `Data ${data.year}`));
    thead.append(head);
    const body = S.el("tbody");
    for (const item of annual.items) {
      const row = S.el("tr");
      const status = item.has_value ? "Terisi" : item.latest_year ? `Belum (terakhir ${item.latest_year})` : "Belum ada";
      row.append(S.el("td", "col-code", item.code), S.el("td", "col-name", item.name), S.el("td", "col-status", item.unit),
        S.el("td", "col-status", POLARITY_LABELS[item.polarity] || item.polarity), S.el("td", "col-status", status));
      body.append(row);
    }
    table.append(thead, body);
    box.replaceChildren(table);
    if (annual.items.length < annual.standard_total) {
      const button = S.el("button", "button button-secondary", "Lengkapi indikator standar");
      button.type = "button";
      button.addEventListener("click", () => void setupPovertyIndicators(button));
      box.append(button);
    }
  }
  $("#overview-quarters").replaceChildren(...data.quarters.map((item) => {
    const report = item.report;
    const cell = S.el("div", `stunting-month${report?.has_data ? "" : " is-empty"}`);
    cell.append(S.el("strong", "", item.label), check("Data", report?.has_data));
    if (report?.has_data) {
      cell.append(S.el("span", "", `${S.num(report.total.dtsen_total_households)} keluarga`),
        S.el("span", "", `${S.num(report.total.dtsen_total_persons)} individu`));
    }
    const actions = S.el("div", "stunting-cell-actions");
    actions.append(linkButton(report?.has_data ? "Ganti data" : "Unggah data",
      () => openUpload("poverty_bnba", data.year, item.quarter, "", "data")));
    if (report?.has_data) actions.append(linkButton("Rincian", () => void loadDtsen(report.id)));
    if (report?.source_file) {
      const link = S.el("a", "stunting-link-button", "Excel");
      link.href = report.source_file.download_url;
      actions.append(link);
    }
    if (report) actions.append(linkButton("Hapus", () => void deleteReport(report), true));
    cell.append(actions);
    return cell;
  }));
  const latest = data.quarters.filter((item) => item.report?.has_data).pop();
  if (latest) void loadDtsen(latest.report.id);
  else $("#overview-dtsen").hidden = true;
}

// Tabel desil: baris kecamatan (tebal), kelurahan di bawahnya (bila diminta), lalu total kota.
function dtsenTable(data, unit, withVillages) {
  const codes = ["total", ...data.groups.map((group) => group.code)];
  const table = S.el("table", "stunting-table");
  const head = S.el("tr");
  head.append(S.el("th", "col-name", "Wilayah"), S.el("th", "col-num", "Jumlah"),
    ...data.groups.map((group) => S.el("th", "col-num", group.name)));
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  const row = (name, values, heading) => {
    const node = S.el("tr");
    node.append(S.el(heading ? "th" : "td", "col-name", name),
      ...codes.map((code) => S.el(heading ? "th" : "td", "col-num", S.num(values[`dtsen_${code}_${unit}`]))));
    return node;
  };
  for (const district of data.districts) {
    body.append(row(`Kec. ${district.name}`, district.values, true));
    if (withVillages) body.append(...district.villages.map((village) => row(village.name, village.values, false)));
  }
  body.append(row("Kota Tegal", data.total, true));
  table.append(thead, body);
  return table;
}

function renderDtsen() {
  if (!state.dtsen) return;
  $("#dtsen-title").textContent = `Rincian DTSEN ${state.dtsen.period_label}`;
  $("#dtsen-table").replaceChildren(dtsenTable(state.dtsen, $("#dtsen-unit").value, true));
  $("#overview-dtsen").hidden = false;
}

async function loadDtsen(reportId) {
  try {
    state.dtsen = await fetchJson(`/api/admin/stunting/reports/${reportId}/dtsen`);
    renderDtsen();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

function renderOverview() {
  const data = state.overview;
  const year = data.year;
  renderBudgetNotice(data.budget);
  if (MODULE !== "stunting") {
    renderPovertyOverview(data);
    return;
  }
  $("#overview-months").replaceChildren(...data.months.map((item) => {
    const report = item.report;
    const cell = S.el("div", `stunting-month${report?.has_data ? "" : " is-empty"}`);
    cell.append(S.el("strong", "", item.label));
    if (report?.data_pulled_at) cell.append(S.el("span", "", `ditarik ${report.data_pulled_at}`));
    cell.append(...reportCell(
      report,
      () => openUpload("nutrition_monthly", year, item.month, "", "data"),
      () => openUpload("nutrition_monthly", year, item.month, "", "pdf"),
    ));
    return cell;
  }));
  const blocks = data.semesters.map((semester) => {
    const wrap = S.el("div", "stunting-table-scroll stunting-stack");
    const table = S.el("table", "stunting-table");
    const head = S.el("tr");
    head.append(S.el("th", "", `Semester ${semester.semester} ${year}`));
    for (const source of data.sources.filter((item) => item.code !== "nutrition_monthly")) head.append(S.el("th", "", source.name.replace(" (Bangda)", "")));
    const thead = S.el("thead");
    thead.append(head);
    const body = S.el("tbody");
    for (const scope of semester.scopes) {
      const row = S.el("tr");
      row.append(S.el("th", "", scope.district ? `Kec. ${scope.name}` : scope.name));
      for (const [source, report] of Object.entries(scope.forms)) {
        const cell = S.el("td");
        cell.append(...reportCell(
          report,
          () => openUpload(source, year, semester.semester, scope.district, "data"),
          () => openUpload(source, year, semester.semester, scope.district, "pdf"),
        ));
        row.append(cell);
      }
      body.append(row);
    }
    table.append(thead, body);
    wrap.append(table);
    return wrap;
  });
  $("#overview-semesters").replaceChildren(...blocks);
}

async function loadOverview() {
  const year = $("#overview-year").value || new Date().getFullYear();
  try {
    state.overview = await fetchJson(`/api/admin/stunting/overview?year=${year}&module=${MODULE}`);
    const select = $("#overview-year");
    select.replaceChildren(...state.overview.years.map((item) => S.option(item, item, item === state.overview.year)));
    renderOverview();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Unggah data (Periksa → Terapkan)
// ---------------------------------------------------------------------------
function renderUploadReport(report, ok) {
  const box = $("#upload-report");
  box.hidden = false;
  box.className = `stunting-report ${ok ? "is-success" : "is-error"}`;
  const nodes = [];
  const title = ok
    ? report.dry_run
      ? `Pemeriksaan ${report.period_label} (${report.scope_label}) lolos. Belum ada data yang diubah; klik Terapkan untuk menyimpan.`
      : `Data ${report.period_label} (${report.scope_label}) tersimpan.`
    : report.error || "Unggahan gagal.";
  nodes.push(S.el("strong", "", title));
  if (report.summary) {
    const list = S.el("ul");
    const summary = report.summary;
    list.append(S.el("li", "", `${summary.villages} kelurahan cocok dari ${summary.rows} baris; ${summary.values} angka.`));
    if (summary.title) list.append(S.el("li", "", `Judul file: ${summary.title}`));
    if (summary.pulled_at) list.append(S.el("li", "", `Tanggal tarikan: ${summary.pulled_at}`));
    if (summary.replaces_existing) list.append(S.el("li", "is-warning", "Periode ini sudah berisi data; angka lama akan diganti."));
    if (report.preview?.total?.derived) {
      const derived = report.preview.total.derived;
      list.append(S.el("li", "", `Kota: stunting ${S.pct(derived.stunting.percent)} (${S.num(derived.stunting.count)}), `
        + `underweight ${S.pct(derived.underweight.percent)}, wasting ${S.pct(derived.wasting.percent)}, D/S ${S.pct(derived.coverage.percent)}.`));
      for (const district of report.preview.districts) {
        list.append(S.el("li", "", `Kec. ${district.name}: stunting ${S.pct(district.derived.stunting.percent)}`));
      }
    }
    nodes.push(list);
    if (report.source === "poverty_bnba" && report.preview) {
      for (const [unit, label] of [["households", "Keluarga"], ["persons", "Individu"]]) {
        const wrap = S.el("div", "stunting-table-scroll stunting-stack");
        wrap.append(dtsenTable(report.preview, unit, false));
        nodes.push(S.el("p", "stunting-stack", label), wrap);
      }
    }
  }
  if (report.unknown_names?.length && state.villages.length) {
    const box = S.el("div", "stunting-stack");
    box.append(S.el("strong", "", "Nama kelurahan tidak dikenal: pilih kelurahan yang dimaksud lalu jadikan alias, kemudian klik Periksa lagi."));
    for (const item of report.unknown_names) {
      const row = S.el("div", "stunting-unknown");
      const select = S.el("select", "select-control");
      select.setAttribute("aria-label", `Kelurahan untuk nama "${item.name}"`);
      select.append(S.option("", "Pilih kelurahan..."), ...state.villages.map((village) => S.option(village.id, village.name)));
      const button = S.el("button", "button button-secondary", "Jadikan alias");
      button.type = "button";
      button.addEventListener("click", async () => {
        if (!select.value) {
          select.focus();
          return;
        }
        button.disabled = true;
        try {
          await fetchJson(`/api/admin/stunting/regions/${select.value}/aliases`, { method: "POST", body: JSON.stringify({ alias: item.name }) });
          row.replaceChildren(S.el("span", "", `✓ "${item.name}" sekarang alias ${select.selectedOptions[0].textContent}.`));
        } catch (error) {
          button.disabled = false;
          row.append(S.el("span", "is-warning", error.message));
        }
      });
      row.append(S.el("span", "", `Baris ${item.line}: "${item.name}" →`), select, button);
      box.append(row);
    }
    nodes.push(box);
  }
  if (report.warnings?.length) {
    const list = S.el("ul");
    for (const message of report.warnings) list.append(S.el("li", "is-warning", `Peringatan: ${message}`));
    nodes.push(list);
  }
  if (report.errors?.length) {
    const list = S.el("ol");
    for (const message of report.errors) list.append(S.el("li", "", message));
    nodes.push(list);
    if (report.error_count > report.errors.length) {
      nodes.push(S.el("p", "helper-text", `Ditampilkan ${report.errors.length} dari ${report.error_count} galat.`));
    }
  }
  box.replaceChildren(...nodes);
}

function resetUploadCheck() {
  state.checkedFile = null;
  $("#upload-apply").disabled = true;
}

async function sendUpload(dryRun) {
  const file = $("#upload-file").files[0];
  if (!file) {
    renderUploadReport({ error: "Pilih file terlebih dahulu." }, false);
    return;
  }
  const body = new FormData();
  body.append("file", file);
  periodFields("upload", body);
  body.append("dry_run", dryRun ? "1" : "0");
  $("#upload-check").disabled = true;
  $("#upload-apply").disabled = true;
  setStatus(dryRun ? "Memeriksa file..." : "Menyimpan data...");
  try {
    const { response, data } = await postForm("/api/admin/stunting/import", body);
    setStatus("");
    renderUploadReport(data, response.ok);
    if (!response.ok) {
      resetUploadCheck();
    } else if (dryRun) {
      state.checkedFile = file;
      $("#upload-apply").disabled = false;
    } else {
      resetUploadFile();
      setStatus(MODULE === "poverty" ? "Rekap DTSEN tersimpan." : "Data tersimpan. Unggah PDF resmi periode ini dengan form yang sama.", "success");
      void fileLists.reports.load();
    }
  } catch (error) {
    renderUploadReport({ error: error.message }, false);
    resetUploadCheck();
  } finally {
    $("#upload-check").disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Satu form unggah: jenis ditentukan dari ekstensi, lalu ditebak dari isi file
// ---------------------------------------------------------------------------
function showDetected(message, kind = "") {
  const node = $("#upload-detected");
  node.hidden = !message;
  node.textContent = message || "";
  node.className = `stunting-detected is-wide${kind ? ` is-${kind}` : ""}`;
}

function setUploadMode(mode) {
  state.uploadMode = mode;
  $("#upload-check").hidden = mode !== "data";
  $("#upload-apply").hidden = mode !== "data";
  $("#upload-pdf").hidden = mode !== "pdf";
}

function resetUploadFile() {
  $("#upload-file").value = "";
  resetUploadCheck();
  setUploadMode("data");
  showDetected("");
  $("#upload-report").hidden = true;
}

function periodText() {
  const option = $("#upload-period").selectedOptions[0];
  const district = $("#upload-district-label").hidden ? "" : $("#upload-district").selectedOptions[0]?.textContent;
  return `${$("#upload-source").selectedOptions[0]?.textContent} ${option?.textContent} ${$("#upload-year").value}${district ? ` (${district})` : ""}`;
}

async function onFileChosen() {
  resetUploadCheck();
  $("#upload-report").hidden = true;
  const file = $("#upload-file").files[0];
  const token = ++state.detectToken;
  if (!file) {
    setUploadMode("data");
    showDetected("");
    return;
  }
  const extension = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
  if (extension === "pdf" && MODULE === "stunting") {
    setUploadMode("pdf");
    showDetected(file.size > MAX_PDF_MB * 1024 * 1024
      ? `PDF lebih dari ${MAX_PDF_MB} MB dan akan ditolak. Kecilkan dulu (mis. simpan ulang dengan kompresi).`
      : `PDF resmi untuk ${periodText()}. Pastikan periode di bawah sudah benar, lalu klik Unggah PDF resmi.`,
    file.size > MAX_PDF_MB * 1024 * 1024 ? "error" : "");
    return;
  }
  setUploadMode("data");
  const extensions = MODULE === "poverty" ? ["xlsx", "xls"] : DATA_EXTENSIONS;
  if (!extensions.includes(extension)) {
    showDetected(MODULE === "poverty" ? "Jenis file tidak didukung. Gunakan rekap DTSEN berformat Excel." : extension === "xls"
      ? "File .xls lama tidak didukung. Buka di Excel/WPS lalu simpan ulang sebagai .xlsx."
      : "Jenis file tidak didukung. Gunakan .xlsx, .mhtml/.html, atau .pdf.", "error");
    return;
  }
  showDetected("Mengenali isi file...");
  const body = new FormData();
  body.append("file", file);
  body.append("module", MODULE);
  try {
    const { response, data } = await postForm("/api/admin/stunting/detect", body);
    if (token !== state.detectToken) return;
    if (!response.ok) {
      showDetected(MODULE === "poverty" ? data.error || "File tidak dikenali."
        : `${data.error || "File tidak dikenali."} Pilih jenis data dan periode secara manual.`, "warning");
      return;
    }
    const guessed = {
      source: data.source,
      year: data.year ? String(data.year) : null,
      period: data.month || data.quarter ? String(data.month || data.quarter) : null,
    };
    const preset = state.preset;
    const differs = preset && (preset.source !== guessed.source
      || (guessed.year && preset.year !== guessed.year)
      || (guessed.period && preset.period !== guessed.period));
    const periodName = data.month ? `, ${S.MONTHS[data.month - 1]} ${data.year}`
      : data.quarter ? `, ${QUARTERS[data.quarter - 1]} ${data.year}` : "";
    const label = `${data.source_label}${periodName}`;
    if (preset && differs) {
      showDetected(`File tampaknya berisi ${label}, berbeda dengan periode yang dipilih (${periodText()}). Periksa lagi sebelum melanjutkan.`, "warning");
      return;
    }
    if (!preset) {
      $("#upload-source").value = guessed.source;
      $("#upload-source").dispatchEvent(new Event("change"));
      if (guessed.year) $("#upload-year").value = guessed.year;
      if (guessed.period) $("#upload-period").value = guessed.period;
    }
    if (MODULE === "poverty") {
      showDetected(data.quarter
        ? `Terdeteksi: ${label} (diusulkan dari tanggal ${data.data_date} di nama file). Pastikan triwulannya benar, lalu klik Periksa.`
        : `Terdeteksi: ${label}. Pilih tahun dan triwulan, lalu klik Periksa.`, "ok");
      return;
    }
    const needsDistrict = guessed.source !== "nutrition_monthly";
    showDetected(`Terdeteksi: ${label}${data.month ? " (dari judul file)" : ""}.`
      + (needsDistrict ? " Pilih semester dan kecamatan sesuai akun e-Monev." : "")
      + " Klik Periksa.", "ok");
  } catch (error) {
    if (token === state.detectToken) showDetected(`${error.message} Pilih jenis data dan periode secara manual.`, "warning");
  }
}

async function sendPdf() {
  const file = $("#upload-file").files[0];
  if (!file) return;
  const body = new FormData();
  body.append("file", file);
  body.append("role", "official_pdf");
  periodFields("upload", body);
  const button = $("#upload-pdf");
  button.disabled = true;
  setStatus("Mengunggah PDF...");
  try {
    const { response, data } = await postForm("/api/admin/stunting/files", body);
    if (!response.ok) {
      setStatus(data.error || `Unggahan gagal (${response.status}).`, "error");
      return;
    }
    resetUploadFile();
    setStatus(`${data.title} tersimpan.`, "success");
    void fileLists.reports.load();
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function sendDocument(form) {
  const body = new FormData();
  body.append("file", $("#document-file").files[0]);
  body.append("role", "document");
  body.append("module", MODULE);
  body.append("title", $("#document-title-input").value);
  body.append("category", $("#document-category").value);
  body.append("year", $("#document-year").value);
  body.append("is_public", $("#document-public").checked ? "1" : "0");
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  setStatus("Mengunggah dokumen...");
  try {
    const { response, data } = await postForm("/api/admin/stunting/files", body);
    if (!response.ok) {
      setStatus(data.error || `Unggahan gagal (${response.status}).`, "error");
      return;
    }
    form.reset();
    setStatus(`${data.title} tersimpan.`, "success");
    void fileLists.documents.load();
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Daftar file (di bawah form unggah dan form dokumen)
// ---------------------------------------------------------------------------
function createFileList(prefix, role, emptyText) {
  const list = { offset: 0, total: 0 };
  const node = (name) => $(`#${prefix}-${name}`);

  function fileRow(item) {
    const row = S.el("tr");
    const title = S.el("td", "col-name");
    title.append(S.el("strong", "", item.title), S.el("span", "pct", `${item.filename} · ${S.fileSize(item.size_bytes)}${item.is_current ? "" : " · versi lama"}${item.missing ? " · FILE HILANG dari storage" : ""}`));
    const publicCell = S.el("td", "col-status");
    const toggle = S.el("input");
    toggle.type = "checkbox";
    toggle.checked = item.is_public;
    toggle.disabled = !item.is_current;
    toggle.setAttribute("aria-label", `Tampilkan ${item.title} di halaman publik`);
    toggle.addEventListener("change", async () => {
      try {
        await fetchJson(`/api/admin/stunting/files/${item.id}`, { method: "PATCH", body: JSON.stringify({ is_public: toggle.checked }) });
        setStatus(toggle.checked ? "File ditampilkan di publik." : "File disembunyikan dari publik.", "success");
      } catch (error) {
        toggle.checked = !toggle.checked;
        setStatus(error.message, "error");
      }
    });
    publicCell.append(toggle);
    const actions = S.el("td", "col-action");
    const download = S.el("a", "stunting-link-button", "Unduh");
    download.href = item.download_url;
    actions.append(download, document.createTextNode(" "), linkButton("Hapus", async () => {
      if (!window.confirm(`Hapus file "${item.title}" secara permanen?`)) return;
      try {
        await fetchJson(`/api/admin/stunting/files/${item.id}`, { method: "DELETE" });
        setStatus("File dihapus.", "success");
        await list.load();
        if (role !== "document") void loadOverview();
      } catch (error) {
        setStatus(error.message, "error");
      }
    }, true));
    row.append(title, S.el("td", "col-status", item.category_label || item.role_label),
      S.el("td", "col-num", item.year ? String(item.year) : "–"), S.el("td", "col-status", item.uploaded_at), publicCell, actions);
    return row;
  }

  list.load = async () => {
    const query = new URLSearchParams({ module: MODULE, role, limit: String(FILE_PAGE_SIZE), offset: String(list.offset) });
    if (node("current").checked) query.set("current", "1");
    if (node("search").value.trim()) query.set("q", node("search").value.trim());
    try {
      const data = await fetchJson(`/api/admin/stunting/files?${query}`);
      list.total = data.total;
      if (!data.items.length) {
        const row = S.el("tr");
        const cell = S.el("td", "stunting-empty", emptyText);
        cell.colSpan = 6;
        row.append(cell);
        node("body").replaceChildren(row);
      } else {
        node("body").replaceChildren(...data.items.map(fileRow));
      }
      const page = Math.floor(list.offset / FILE_PAGE_SIZE) + 1;
      const pages = Math.max(1, Math.ceil(list.total / FILE_PAGE_SIZE));
      node("page").textContent = `Halaman ${page} dari ${pages} (${list.total} file)`;
      node("prev").disabled = list.offset === 0;
      node("next").disabled = list.offset + FILE_PAGE_SIZE >= list.total;
      pager.set(page - 1, pages);
    } catch (error) {
      setStatus(error.message, "error");
    }
  };

  node("current").addEventListener("change", () => { list.offset = 0; void list.load(); });
  let timer = 0;
  node("search").addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => { list.offset = 0; void list.load(); }, 300);
  });
  const pager = window.PPM.attachPager({
    previous: node("prev"),
    next: node("next"),
    goTo: (page) => { list.offset = page * FILE_PAGE_SIZE; void list.load(); },
  });
  node("prev").addEventListener("click", () => { list.offset = Math.max(0, list.offset - FILE_PAGE_SIZE); void list.load(); });
  node("next").addEventListener("click", () => { list.offset += FILE_PAGE_SIZE; void list.load(); });
  return list;
}

const fileLists = {
  reports: createFileList("reportfiles", "source_data,official_pdf", "Belum ada file data atau PDF."),
  documents: createFileList("documents", "document", "Belum ada dokumen pendukung."),
};

// ---------------------------------------------------------------------------
// Wilayah (baca saja; nama mengikuti sub unit Perangkat Daerah)
// ---------------------------------------------------------------------------
function compactName(value) {
  return String(value).toUpperCase().replace(/[^A-Z0-9]/g, "");
}

async function loadRegions() {
  try {
    const data = await fetchJson("/api/admin/stunting/regions");
    state.villages = data.villages;
    const districts = new Map(data.districts.map((item) => [item.id, item.name]));
    const rows = data.villages.map((village, index) => {
      const row = S.el("tr");
      const name = S.el("td");
      name.append(document.createTextNode(village.name));
      // Alias otomatis (nama tanpa spasi/huruf besar) tidak perlu ditampilkan.
      const extra = village.aliases.filter((item) => compactName(item.alias) !== compactName(village.name));
      if (extra.length) {
        const badge = S.el("span", "stunting-alias-count", `${extra.length} alias`);
        badge.title = extra.map((item) => item.alias).join(", ");
        name.append(" ", badge);
      }
      row.append(S.el("td", "col-no", String(index + 1)), S.el("td", "", village.health_center || "–"), name,
        S.el("td", "", districts.get(village.parent_id) || "–"));
      return row;
    });
    $("#regions-body").replaceChildren(...rows);
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Pengaturan anggaran
// ---------------------------------------------------------------------------
async function loadBudget() {
  try {
    const data = await fetchJson(`/api/admin/stunting/budget-tagging?module=${MODULE}`);
    $("#budget-help").textContent = `Halaman publik Anggaran ${LABEL} memakai jenis tagging sub kegiatan ini per tahun. Bila "Otomatis", dipakai jenis tagging yang namanya memuat kata "${data.keyword}".`;
    $("#budget-body").replaceChildren(...data.years.map((item) => {
      const row = S.el("tr");
      const select = S.el("select", "select-control");
      select.setAttribute("aria-label", `Jenis tagging ${LABEL} tahun ${item.year}`);
      select.append(S.option("", `Otomatis (nama memuat "${data.keyword}")`, item.selected_id == null),
        ...item.tagging_types.map((type) => S.option(type.id, type.name, type.id === item.selected_id)));
      select.addEventListener("change", async () => {
        try {
          await fetchJson("/api/admin/stunting/budget-tagging", {
            method: "PUT",
            body: JSON.stringify({ module: MODULE, year: item.year, tagging_type_id: select.value || null }),
          });
          setStatus(`Pengaturan anggaran ${item.year} disimpan.`, "success");
          await loadBudget();
        } catch (error) {
          setStatus(error.message, "error");
        }
      });
      const cell = S.el("td");
      cell.append(select);
      row.append(S.el("th", "", String(item.year)), cell,
        S.el("td", "", item.effective ? item.effective.name : "Tidak ada (halaman Anggaran kosong)"));
      return row;
    }));
  } catch (error) {
    setStatus(error.message, "error");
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
    $("#admin-identity").textContent = `Login sebagai ${auth.username}`;
    state.overview = await fetchJson(`/api/admin/stunting/overview?year=${new Date().getFullYear()}&module=${MODULE}`);
    $("#overview-year").replaceChildren(...state.overview.years.map((item) => S.option(item, item, item === state.overview.year)));
    state.districts = state.overview.districts || [];
    state.villages = (await fetchJson("/api/admin/stunting/regions")).villages;
    state.sources = state.overview.sources;
    setupPeriodForm("upload");
    setStatus("");
    showSection(window.location.hash.slice(1));
  } catch (error) {
    setStatus(error.message, "error");
  }
}

function applyModule() {
  document.title = `Data ${INFO.label} | PPM Tools`;
  $("#module-heading").textContent = `Data ${INFO.label}`;
  $("#module-select").value = MODULE;
  const publicLink = $("#public-link");
  publicLink.hidden = !INFO.publicPath;
  if (INFO.publicPath) publicLink.href = INFO.publicPath;
  for (const node of document.querySelectorAll("[data-modules]")) {
    node.hidden = !node.dataset.modules.split(" ").includes(MODULE);
  }
  if (MODULE === "poverty") $("#upload-file").accept = ".xlsx,.xls";
  $("#overview-stunting").hidden = MODULE !== "stunting";
  $("#overview-poverty").hidden = MODULE === "stunting";
}

applyModule();
$("#module-select").addEventListener("change", () => {
  const target = MODULE_INFO[$("#module-select").value];
  // Halaman dimuat ulang agar menu samping menandai modul yang benar; bagian yang sama dipertahankan.
  if (target) window.location.assign(`${target.path}${window.location.hash}`);
});
for (const tab of document.querySelectorAll("#stunting-tabs [data-section]")) {
  tab.addEventListener("click", () => showSection(tab.dataset.section));
  tab.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    const tabs = [...document.querySelectorAll("#stunting-tabs [data-section]")].filter((item) => !item.hidden);
    const index = tabs.indexOf(tab);
    const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
      : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
    event.preventDefault();
    showSection(tabs[next].dataset.section);
    tabs[next].focus();
  });
}
$("#dtsen-unit").addEventListener("change", renderDtsen);
$("#overview-year").addEventListener("change", () => void loadOverview());
$("#upload-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (state.uploadMode === "pdf") void sendPdf();
  else void sendUpload(true);
});
$("#upload-apply").addEventListener("click", () => {
  if (state.checkedFile && state.checkedFile === $("#upload-file").files[0]) void sendUpload(false);
});
$("#upload-pdf").addEventListener("click", () => void sendPdf());
$("#upload-file").addEventListener("change", () => void onFileChosen());
for (const id of ["#upload-source", "#upload-year", "#upload-period", "#upload-district"]) {
  $(id).addEventListener("change", (event) => {
    resetUploadCheck();
    // Perubahan manual oleh admin: periode tidak lagi dianggap dari Kelengkapan.
    if (event.isTrusted) state.preset = null;
  });
}
$("#document-form").addEventListener("submit", (event) => {
  event.preventDefault();
  void sendDocument(event.currentTarget);
});

void initialize();
})();
