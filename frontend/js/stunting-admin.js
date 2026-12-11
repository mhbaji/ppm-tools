"use strict";

// Halaman admin Data Stunting: kelengkapan, unggah data/PDF/dokumen, arsip file, wilayah & alias, pengaturan anggaran.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const SECTIONS = ["overview", "upload", "pdf", "document", "files", "regions", "budget"];
const FILE_PAGE_SIZE = 25;

const state = { csrfToken: "", overview: null, checkedFile: null, fileOffset: 0, fileTotal: 0, districts: [], sources: [], villages: [] };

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
  const mode = SECTIONS.includes(name) ? name : "overview";
  $("#stunting-mode").value = mode;
  for (const section of SECTIONS) $(`#section-${section}`).hidden = section !== mode;
  window.history.replaceState(null, "", `#${mode}`);
  if (mode === "files") void loadFiles();
  if (mode === "regions") void loadRegions();
  if (mode === "budget") void loadBudget();
  if (mode === "overview") void loadOverview();
}

async function postForm(url, body) {
  body.append("_", "");
  const response = await fetch(url, {
    method: "POST",
    body,
    headers: { Accept: "application/json", "X-CSRF-Token": state.csrfToken },
  });
  if (response.status === 401) {
    window.location.replace("/login");
    return { response, data: {} };
  }
  let data = {};
  try { data = await response.json(); } catch { data = {}; }
  return { response, data };
}

// ---------------------------------------------------------------------------
// Form periode (dipakai bagian Unggah data dan PDF)
// ---------------------------------------------------------------------------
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
    const period = $(`#${prefix}-period`);
    const previous = period.value;
    $(`#${prefix}-period-label`).firstChild.textContent = monthly ? "Bulan" : "Semester";
    period.replaceChildren(...(monthly
      ? S.MONTHS.map((name, index) => S.option(index + 1, name))
      : [S.option(1, "Semester 1"), S.option(2, "Semester 2")]));
    if ([...period.options].some((item) => item.value === previous)) period.value = previous;
    $(`#${prefix}-district-label`).hidden = monthly;
    if (monthly) $(`#${prefix}-district`).value = "";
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

function periodFields(prefix, body) {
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
  no_budget: (item) => `Belum ada data APBD tahun ${item.year}, jadi halaman Anggaran stunting masih kosong.`,
  no_tagging_type: (item) => `Belum ada jenis tagging Stunting tahun ${item.year}. Buat jenis tagging yang namanya memuat "stunting" atau pilih di bagian Pengaturan anggaran.`,
  no_tagged_subactivity: (item) => `Jenis tagging "${item.tagging.name}" sudah ada, tetapi belum ada sub kegiatan yang ditandai pada ${item.stage}. Isi di Tagging Sub Kegiatan agar halaman Anggaran berisi.`,
  ok: (item) => `Anggaran stunting ${item.year}: ${S.num(item.subactivity_count)} sub kegiatan, ${S.rupiah(item.total, true)} (${item.stage}, tagging "${item.tagging.name}").`,
};

function renderBudgetNotice(item) {
  const box = $("#overview-budget");
  if (!item) {
    box.replaceChildren();
    return;
  }
  const notice = S.el("p", `stunting-notice${item.state === "ok" ? " is-ok" : ""}`, BUDGET_NOTICES[item.state](item));
  if (item.state !== "ok" && item.state !== "no_budget") {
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

function renderOverview() {
  const data = state.overview;
  const year = data.year;
  renderBudgetNotice(data.budget);
  $("#overview-months").replaceChildren(...data.months.map((item) => {
    const report = item.report;
    const cell = S.el("div", `stunting-month${report?.has_data ? "" : " is-empty"}`);
    cell.append(S.el("strong", "", item.label));
    if (report?.data_pulled_at) cell.append(S.el("span", "", `ditarik ${report.data_pulled_at}`));
    cell.append(...reportCell(
      report,
      () => { presetForm("upload", "nutrition_monthly", year, item.month); showSection("upload"); },
      () => { presetForm("pdf", "nutrition_monthly", year, item.month); showSection("pdf"); },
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
          () => { presetForm("upload", source, year, semester.semester, scope.district); showSection("upload"); },
          () => { presetForm("pdf", source, year, semester.semester, scope.district); showSection("pdf"); },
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
    state.overview = await fetchJson(`/api/admin/stunting/overview?year=${year}`);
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
    if (report.preview?.total) {
      const derived = report.preview.total.derived;
      list.append(S.el("li", "", `Kota: stunting ${S.pct(derived.stunting.percent)} (${S.num(derived.stunting.count)}), `
        + `underweight ${S.pct(derived.underweight.percent)}, wasting ${S.pct(derived.wasting.percent)}, D/S ${S.pct(derived.coverage.percent)}.`));
      for (const district of report.preview.districts) {
        list.append(S.el("li", "", `Kec. ${district.name}: stunting ${S.pct(district.derived.stunting.percent)}`));
      }
    }
    nodes.push(list);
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
      resetUploadCheck();
      $("#upload-file").value = "";
      setStatus("Data tersimpan. Lihat kelengkapan untuk mengunggah PDF resmi.", "success");
    }
  } catch (error) {
    renderUploadReport({ error: error.message }, false);
    resetUploadCheck();
  } finally {
    $("#upload-check").disabled = false;
  }
}

// ---------------------------------------------------------------------------
// PDF resmi & dokumen
// ---------------------------------------------------------------------------
async function sendFile(form, body, label) {
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  setStatus(`Mengunggah ${label}...`);
  try {
    const { response, data } = await postForm("/api/admin/stunting/files", body);
    if (!response.ok) {
      setStatus(data.error || `Unggahan gagal (${response.status}).`, "error");
      return;
    }
    form.reset();
    setStatus(`${data.title} tersimpan.`, "success");
    if (form.id === "pdf-form") $("#pdf-year").value = String(new Date().getFullYear());
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Arsip file
// ---------------------------------------------------------------------------
async function loadFiles() {
  const query = new URLSearchParams({ limit: String(FILE_PAGE_SIZE), offset: String(state.fileOffset) });
  if ($("#files-role").value) query.set("role", $("#files-role").value);
  if ($("#files-current").checked) query.set("current", "1");
  if ($("#files-search").value.trim()) query.set("q", $("#files-search").value.trim());
  const body = $("#files-body");
  try {
    const data = await fetchJson(`/api/admin/stunting/files?${query}`);
    state.fileTotal = data.total;
    if (!data.items.length) {
      const row = S.el("tr");
      const cell = S.el("td", "stunting-empty", "Belum ada file.");
      cell.colSpan = 6;
      row.append(cell);
      body.replaceChildren(row);
    } else {
      body.replaceChildren(...data.items.map((item) => {
        const row = S.el("tr");
        const title = S.el("td");
        title.append(S.el("strong", "", item.title), S.el("span", "pct", `${item.filename} · ${S.fileSize(item.size_bytes)}${item.is_current ? "" : " · versi lama"}${item.missing ? " · FILE HILANG dari storage" : ""}`));
        const publicCell = S.el("td");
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
        const actions = S.el("td");
        const download = S.el("a", "stunting-link-button", "Unduh");
        download.href = item.download_url;
        actions.append(download, document.createTextNode(" "), linkButton("Hapus", async () => {
          if (!window.confirm(`Hapus file "${item.title}" secara permanen?`)) return;
          try {
            await fetchJson(`/api/admin/stunting/files/${item.id}`, { method: "DELETE" });
            setStatus("File dihapus.", "success");
            await loadFiles();
          } catch (error) {
            setStatus(error.message, "error");
          }
        }, true));
        row.append(title, S.el("td", "", item.category_label || item.role_label), S.el("td", "", item.year ? String(item.year) : "–"),
          S.el("td", "", item.uploaded_at), publicCell, actions);
        return row;
      }));
    }
    const page = Math.floor(state.fileOffset / FILE_PAGE_SIZE) + 1;
    const pages = Math.max(1, Math.ceil(state.fileTotal / FILE_PAGE_SIZE));
    $("#files-page").textContent = `Halaman ${page} dari ${pages} (${state.fileTotal} file)`;
    $("#files-prev").disabled = state.fileOffset === 0;
    $("#files-next").disabled = state.fileOffset + FILE_PAGE_SIZE >= state.fileTotal;
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Wilayah & alias
// ---------------------------------------------------------------------------
async function loadRegions() {
  try {
    const data = await fetchJson("/api/admin/stunting/regions");
    state.villages = data.villages;
    const all = [...data.districts, ...data.villages];
    const linked = all.filter((item) => item.unit_code).length;
    $("#regions-sync-status").textContent = linked === all.length
      ? `Semua ${all.length} wilayah (${data.districts.length} kecamatan, ${data.villages.length} kelurahan) terhubung ke Perangkat Daerah.`
      : `${all.length - linked} dari ${all.length} wilayah belum terhubung ke Perangkat Daerah. Klik Cocokkan untuk melihat usulan perubahan.`;
    const districts = new Map(data.districts.map((item) => [item.id, item.name]));
    $("#regions-body").replaceChildren(...data.villages.map((village) => {
      const row = S.el("tr");
      const name = S.el("input", "text-control");
      name.value = village.name;
      name.setAttribute("aria-label", `Nama kelurahan ${village.name}`);
      const healthCenter = S.el("input", "text-control");
      healthCenter.value = village.health_center || "";
      healthCenter.setAttribute("aria-label", `Puskesmas ${village.name}`);
      const aliases = S.el("div", "stunting-alias-list");
      for (const alias of village.aliases) {
        const chip = S.el("span", "stunting-alias", alias.alias);
        const remove = S.el("button", "", "×");
        remove.type = "button";
        remove.setAttribute("aria-label", `Hapus alias ${alias.alias}`);
        remove.addEventListener("click", async () => {
          try {
            await fetchJson(`/api/admin/stunting/aliases/${alias.id}`, { method: "DELETE" });
            await loadRegions();
          } catch (error) {
            setStatus(error.message, "error");
          }
        });
        chip.append(remove);
        aliases.append(chip);
      }
      const aliasForm = S.el("form", "stunting-inline-form");
      const aliasInput = S.el("input", "text-control");
      aliasInput.placeholder = "Alias baru";
      aliasInput.setAttribute("aria-label", `Alias baru untuk ${village.name}`);
      const aliasButton = S.el("button", "button button-secondary", "Tambah");
      aliasButton.type = "submit";
      aliasForm.append(aliasInput, aliasButton);
      aliasForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!aliasInput.value.trim()) return;
        try {
          await fetchJson(`/api/admin/stunting/regions/${village.id}/aliases`, { method: "POST", body: JSON.stringify({ alias: aliasInput.value }) });
          setStatus("Alias ditambahkan.", "success");
          await loadRegions();
        } catch (error) {
          setStatus(error.message, "error");
        }
      });
      const aliasCell = S.el("td");
      aliasCell.append(aliases, aliasForm);
      const save = S.el("td");
      save.append(linkButton("Simpan", async () => {
        try {
          await fetchJson(`/api/admin/stunting/regions/${village.id}`, {
            method: "PUT",
            body: JSON.stringify({ name: name.value, health_center: healthCenter.value }),
          });
          setStatus(`${name.value} disimpan.`, "success");
          await loadRegions();
        } catch (error) {
          setStatus(error.message, "error");
        }
      }));
      const nameCell = S.el("td");
      nameCell.append(name);
      const healthCell = S.el("td");
      healthCell.append(healthCenter);
      const unitCell = S.el("td");
      unitCell.append(village.unit_code
        ? S.el("span", "stunting-check is-ok", `✓ ${village.unit_code}`)
        : S.el("span", "stunting-check", "belum terhubung"));
      row.append(nameCell, S.el("td", "", districts.get(village.parent_id) || "–"), unitCell, healthCell, aliasCell, save);
      return row;
    }));
  } catch (error) {
    setStatus(error.message, "error");
  }
}

async function syncRegions(apply) {
  const box = $("#regions-sync-report");
  const button = $("#regions-sync");
  button.disabled = true;
  try {
    const data = await fetchJson("/api/admin/stunting/regions/sync", { method: "POST", body: JSON.stringify({ dry_run: !apply }) });
    const pending = data.changes.length + data.created.length;
    box.hidden = false;
    box.className = `stunting-report ${data.missing.length ? "is-error" : "is-success"}`;
    const title = apply
      ? `Selesai: ${data.changes.length} perubahan dan ${data.created.length} kelurahan baru diterapkan dari Perangkat Daerah ${data.year}.`
      : pending
        ? `Usulan dari Perangkat Daerah ${data.year}: ${data.changes.length} perubahan, ${data.created.length} kelurahan baru. Belum ada yang diubah.`
        : `Master wilayah sudah sama dengan Perangkat Daerah ${data.year}.`;
    const nodes = [S.el("strong", "", title)];
    if (data.changes.length) {
      // Pengisian kode sub unit pertama kali diringkas; perubahan nama/kecamatan/kode ditampilkan satu per satu.
      const firstLinks = data.changes.filter((item) => item.field === "kode sub unit" && item.old == null);
      const others = data.changes.filter((item) => !firstLinks.includes(item));
      const list = S.el("ul");
      if (firstLinks.length) {
        list.append(S.el("li", "", `${firstLinks.length} wilayah ${apply ? "dihubungkan" : "akan dihubungkan"} ke kode sub unit Perangkat Daerah.`));
      }
      for (const item of others) {
        list.append(S.el("li", "", `${item.region}: ${item.field} ${item.old ?? "(kosong)"} → ${item.new}`));
      }
      nodes.push(list);
    }
    if (data.created.length) {
      const list = S.el("ul");
      for (const item of data.created) list.append(S.el("li", "", `Kelurahan baru: ${item.name} (${item.unit}${item.district ? `, Kec. ${item.district}` : ""})`));
      nodes.push(list);
    }
    if (data.missing.length) {
      const list = S.el("ul");
      for (const item of data.missing) list.append(S.el("li", "is-warning", `${item.unit}: ${item.reason}`));
      nodes.push(list);
    }
    if (!apply && pending) {
      const confirm = S.el("button", "button button-primary", "Terapkan");
      confirm.type = "button";
      confirm.addEventListener("click", () => void syncRegions(true));
      nodes.push(confirm);
    }
    box.replaceChildren(...nodes);
    if (apply) await loadRegions();
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Pengaturan anggaran
// ---------------------------------------------------------------------------
async function loadBudget() {
  try {
    const data = await fetchJson("/api/admin/stunting/budget-tagging");
    $("#budget-body").replaceChildren(...data.years.map((item) => {
      const row = S.el("tr");
      const select = S.el("select", "select-control");
      select.setAttribute("aria-label", `Jenis tagging stunting tahun ${item.year}`);
      select.append(S.option("", "Otomatis (nama memuat \"stunting\")", item.selected_id == null),
        ...item.tagging_types.map((type) => S.option(type.id, type.name, type.id === item.selected_id)));
      select.addEventListener("change", async () => {
        try {
          await fetchJson("/api/admin/stunting/budget-tagging", {
            method: "PUT",
            body: JSON.stringify({ year: item.year, tagging_type_id: select.value || null }),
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
    state.overview = await fetchJson(`/api/admin/stunting/overview?year=${new Date().getFullYear()}`);
    state.districts = state.overview.districts;
    state.villages = (await fetchJson("/api/admin/stunting/regions")).villages;
    state.sources = state.overview.sources;
    $("#overview-year").replaceChildren(...state.overview.years.map((item) => S.option(item, item, item === state.overview.year)));
    setupPeriodForm("upload");
    setupPeriodForm("pdf");
    setStatus("");
    showSection(window.location.hash.slice(1));
  } catch (error) {
    setStatus(error.message, "error");
  }
}

$("#stunting-mode").addEventListener("change", () => showSection($("#stunting-mode").value));
$("#overview-year").addEventListener("change", () => void loadOverview());
$("#upload-form").addEventListener("submit", (event) => { event.preventDefault(); void sendUpload(true); });
$("#upload-apply").addEventListener("click", () => {
  if (state.checkedFile && state.checkedFile === $("#upload-file").files[0]) void sendUpload(false);
});
for (const id of ["#upload-file", "#upload-source", "#upload-year", "#upload-period", "#upload-district"]) {
  $(id).addEventListener("change", resetUploadCheck);
}
$("#pdf-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = new FormData();
  body.append("file", $("#pdf-file").files[0]);
  body.append("role", "official_pdf");
  periodFields("pdf", body);
  void sendFile($("#pdf-form"), body, "PDF");
});
$("#document-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const body = new FormData();
  body.append("file", $("#document-file").files[0]);
  body.append("role", "document");
  body.append("title", $("#document-title-input").value);
  body.append("category", $("#document-category").value);
  body.append("year", $("#document-year").value);
  body.append("is_public", $("#document-public").checked ? "1" : "0");
  void sendFile($("#document-form"), body, "dokumen");
});
$("#regions-sync").addEventListener("click", () => void syncRegions(false));
$("#files-role").addEventListener("change", () => { state.fileOffset = 0; void loadFiles(); });
$("#files-current").addEventListener("change", () => { state.fileOffset = 0; void loadFiles(); });
let searchTimer = 0;
$("#files-search").addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => { state.fileOffset = 0; void loadFiles(); }, 300);
});
$("#files-prev").addEventListener("click", () => { state.fileOffset = Math.max(0, state.fileOffset - FILE_PAGE_SIZE); void loadFiles(); });
$("#files-next").addEventListener("click", () => { state.fileOffset += FILE_PAGE_SIZE; void loadFiles(); });
$("#logout-button").addEventListener("click", async () => {
  try {
    await fetchJson("/api/auth/logout", { method: "POST" });
    window.location.replace("/login");
  } catch (error) {
    setStatus(error.message, "error");
  }
});

void initialize();
})();
