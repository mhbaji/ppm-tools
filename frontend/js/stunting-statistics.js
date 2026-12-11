"use strict";

// Statistik stunting publik (/stunting/statistik): tab Bulanan, Semesteran, Tahunan. Pilihan disimpan di URL.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);

const state = { tab: "bulanan", options: null, monthly: null, semester: null, annualLoaded: false };
const SUMMARY_COLUMNS = [
  ["stunting", "Stunting"],
  ["underweight", "Underweight"],
  ["wasting", "Wasting"],
  ["severe_wasting", "Gizi buruk"],
];

function syncUrl() {
  const values = { tab: state.tab };
  if (state.tab === "bulanan") {
    Object.assign(values, {
      year: $("#monthly-year").value,
      month: $("#monthly-month").value,
      level: $("#monthly-level").value,
      sort: $("#monthly-sort").value === "name" ? "" : $("#monthly-sort").value,
      detail: $("#monthly-detail").checked ? "1" : "",
    });
  } else if (state.tab === "semester") {
    Object.assign(values, {
      period: $("#semester-period").value,
      source: $("#semester-source").value,
      district: $("#semester-district").value,
    });
  }
  S.setParams(values);
}

function showTab(tab, focus = false) {
  state.tab = ["bulanan", "semester", "tahunan"].includes(tab) ? tab : "bulanan";
  for (const button of document.querySelectorAll(".stunting-tab")) {
    const active = button.dataset.tab === state.tab;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    document.getElementById(`panel-${button.dataset.tab}`).hidden = !active;
    if (active && focus) button.focus();
  }
  if (state.tab === "tahunan" && !state.annualLoaded) void loadAnnual();
  syncUrl();
}

function setExport(link, url) {
  if (url) {
    link.href = url;
    link.removeAttribute("aria-disabled");
  } else {
    link.removeAttribute("href");
    link.setAttribute("aria-disabled", "true");
  }
}

// ---------------------------------------------------------------------------
// Bulanan
// ---------------------------------------------------------------------------
function fillMonths(yearValue, preferred) {
  const entry = state.options.monthly.years.find((item) => String(item.year) === String(yearValue));
  const months = entry ? entry.months : [];
  const select = $("#monthly-month");
  const chosen = months.includes(Number(preferred)) ? Number(preferred) : months[months.length - 1];
  select.replaceChildren(...months.map((month) => S.option(month, S.MONTHS[month - 1], month === chosen)));
}

function countCell(entry) {
  const cell = S.el("td", "num");
  cell.append(document.createTextNode(S.num(entry.count)), S.el("span", "pct", S.pct(entry.percent)));
  return cell;
}

function renderMonthly() {
  const data = state.monthly;
  const detail = $("#monthly-detail").checked;
  const level = data.level;
  let rows = [...data.rows];
  if ($("#monthly-sort").value === "stunting") {
    rows.sort((a, b) => (b.derived.stunting.percent ?? -1) - (a.derived.stunting.percent ?? -1));
  }
  const metrics = data.metrics.filter((metric) => metric.group);
  const table = S.el("table", "stunting-table");
  const head = S.el("thead");
  const top = S.el("tr");
  const nameHead = S.el("th", "sticky-col", data.level_label);
  nameHead.scope = "col";
  top.append(nameHead);
  if (level === "village") top.append(S.el("th", "", "Kecamatan"));
  top.append(S.el("th", "num", "Sasaran (S)"), S.el("th", "num", "Diukur (D)"), S.el("th", "num", "D/S"));
  for (const [, label] of SUMMARY_COLUMNS) top.append(S.el("th", "num", label));
  if (detail) for (const metric of metrics) top.append(S.el("th", "num", `${metric.group} ${metric.name.toLowerCase()}`));
  head.append(top);
  const body = S.el("tbody");
  const addRow = (row, total = false) => {
    const tr = S.el("tr", total ? "is-total" : "");
    const name = S.el(total ? "td" : "th", "sticky-col", row.name);
    if (!total) name.scope = "row";
    tr.append(name);
    if (level === "village") tr.append(S.el("td", "", total ? "" : row.parent || ""));
    tr.append(
      S.el("td", "num", S.num(row.counts.target_children)),
      S.el("td", "num", S.num(row.counts.measured)),
      S.el("td", "num", S.pct(row.derived.coverage.percent)),
    );
    for (const [code] of SUMMARY_COLUMNS) tr.append(countCell(row.derived[code]));
    if (detail) for (const metric of metrics) tr.append(S.el("td", "num", S.num(row.counts[metric.code])));
    return tr;
  };
  for (const row of rows) body.append(addRow(row));
  const foot = S.el("tfoot");
  if (data.total) foot.append(addRow({ ...data.total, name: "Kota Tegal" }, true));
  table.append(head, body, foot);
  $("#monthly-table").replaceChildren(table);
}

function renderMonthlyHeader() {
  const data = state.monthly;
  const report = data.report;
  const status = $("#monthly-status");
  status.replaceChildren(
    S.el("span", "", `${report.period_label}`),
    ...(report.data_pulled_at ? [S.el("span", "", `ditarik ${report.data_pulled_at}`)] : []),
    S.statusBadge(report.status),
  );
  const derived = data.total.derived;
  const card = (label, entry, primary = false) => {
    const node = S.el("article", `stunting-card${primary ? " is-primary" : ""}`);
    node.append(
      S.el("span", "stunting-card-label", label),
      S.el("strong", "stunting-card-value", S.pct(entry.percent)),
      S.el("span", "stunting-card-note", `${S.num(entry.count)} dari ${S.num(entry.denominator)}`),
    );
    return node;
  };
  $("#monthly-cards").replaceChildren(
    card("Stunting", derived.stunting, true),
    card("Cakupan penimbangan (D/S)", derived.coverage),
    card("Underweight", derived.underweight),
    card("Wasting", derived.wasting),
    card("Gizi buruk", derived.severe_wasting),
  );
  const year = $("#monthly-year").value;
  const month = $("#monthly-month").value;
  setExport($("#monthly-excel"), `/api/stunting/monthly?year=${year}&month=${month}&level=${data.level}&format=excel`);
  const pdf = data.files.find((file) => file.role === "official_pdf");
  $("#monthly-pdf").hidden = !pdf;
  if (pdf) $("#monthly-pdf").href = pdf.download_url;
  $("#monthly-source").textContent = S.SOURCE_NOTE;
}

async function loadMonthly() {
  const year = $("#monthly-year").value;
  const month = $("#monthly-month").value;
  const level = $("#monthly-level").value;
  syncUrl();
  if (!year || !month) {
    $("#monthly-status").textContent = "Belum ada data status gizi bulanan yang dipublikasikan.";
    $("#monthly-table").replaceChildren();
    return;
  }
  $("#monthly-status").textContent = "Memuat data...";
  try {
    state.monthly = await S.getJson(`/api/stunting/monthly?year=${year}&month=${month}&level=${level}`);
    renderMonthlyHeader();
    renderMonthly();
  } catch (error) {
    $("#monthly-status").textContent = error.message;
    $("#monthly-table").replaceChildren();
    $("#monthly-cards").replaceChildren();
  }
  try {
    const trend = await S.getJson(`/api/stunting/monthly-trend?year=${year}`);
    $("#monthly-trend-title").textContent = `Tren bulanan ${year} (Kota Tegal)`;
    $("#monthly-trend").replaceChildren(trend.points.length
      ? S.lineChart(
        trend.points.map((point) => ({
          label: point.label,
          note: point.status === "draft" ? "sementara" : "",
          values: {
            stunting: point.derived.stunting.percent,
            underweight: point.derived.underweight.percent,
            wasting: point.derived.wasting.percent,
          },
        })),
        [
          { key: "stunting", label: "Stunting", cls: "stunting" },
          { key: "underweight", label: "Underweight", cls: "underweight" },
          { key: "wasting", label: "Wasting", cls: "wasting" },
        ],
        { title: `Tren status gizi baduta ${year}` },
      )
      : S.el("p", "helper-text", "Belum ada data."));
  } catch {
    $("#monthly-trend").replaceChildren(S.el("p", "helper-text", "Tren tidak dapat dimuat."));
  }
}

// ---------------------------------------------------------------------------
// Semesteran
// ---------------------------------------------------------------------------
async function loadSemester() {
  const [year, semester] = ($("#semester-period").value || "").split("-");
  const source = $("#semester-source").value;
  const district = $("#semester-district").value;
  syncUrl();
  if (!year) {
    $("#semester-status").textContent = "Belum ada data semesteran yang dipublikasikan.";
    $("#semester-table").replaceChildren();
    return;
  }
  $("#semester-status").textContent = "Memuat data...";
  const query = `year=${year}&semester=${semester}&source=${source}${district ? `&district=${district}` : ""}`;
  try {
    const data = await S.getJson(`/api/stunting/semester?${query}`);
    setExport($("#semester-excel"), data.rows.length ? `/api/stunting/semester?${query}&format=excel` : "");
    const notes = [S.el("span", "", `${data.source_label} · Semester ${semester} ${year}`)];
    const drafts = data.reports.filter((report) => report.status !== "final").length;
    if (data.reports.length) notes.push(S.statusBadge(drafts ? "draft" : "final"));
    if (!district && data.districts_missing.length) {
      notes.push(S.el("span", "", `Belum ada data kecamatan: ${data.districts_missing.join(", ")}`));
    }
    $("#semester-status").replaceChildren(...notes);
    if (!data.rows.length) {
      $("#semester-table").replaceChildren(S.el("p", "stunting-empty", "Belum ada data untuk pilihan ini."));
      return;
    }
    const table = S.el("table", "stunting-table");
    const head = S.el("tr");
    head.append(S.el("th", "sticky-col", "Indikator"));
    for (const row of data.rows) {
      const th = S.el("th", "num", row.name);
      th.title = row.district ? `Kec. ${row.district}` : "";
      head.append(th);
    }
    head.append(S.el("th", "num", "Total"), S.el("th", "num", `Semester ${3 - Number(semester)}`));
    const thead = S.el("thead");
    thead.append(head);
    const body = S.el("tbody");
    let group = null;
    for (const metric of data.metrics) {
      if (metric.group && metric.group !== group) {
        group = metric.group;
        const groupRow = S.el("tr", "group-row");
        const cell = S.el("th", "", group);
        cell.colSpan = data.rows.length + 3;
        groupRow.append(cell);
        body.append(groupRow);
      }
      const tr = S.el("tr");
      const name = S.el("th", "sticky-col", `${metric.number ? `${metric.number}. ` : ""}${metric.name}`);
      name.scope = "row";
      tr.append(name);
      for (const row of data.rows) tr.append(S.el("td", "num", S.num(row.values[metric.code])));
      tr.append(
        S.el("td", "num", S.num(data.totals[metric.code])),
        S.el("td", "num", data.other_semester_totals ? S.num(data.other_semester_totals[metric.code]) : "–"),
      );
      body.append(tr);
    }
    table.append(thead, body);
    $("#semester-table").replaceChildren(table);
  } catch (error) {
    $("#semester-status").textContent = error.message;
    $("#semester-table").replaceChildren();
  }
}

// ---------------------------------------------------------------------------
// Tahunan
// ---------------------------------------------------------------------------
function valueText(value) {
  if (!value) return "–";
  if (value.value != null) return S.num(value.value);
  return value.text || "–";
}

async function loadAnnual() {
  state.annualLoaded = true;
  try {
    const data = await S.getJson("/api/stunting/annual");
    if (!data.recap.length) {
      $("#annual-table").replaceChildren(S.el("p", "stunting-empty", "Belum ada data bulanan."));
    } else {
      const table = S.el("table", "stunting-table");
      const head = S.el("tr");
      for (const label of ["Tahun", "Bulan berdata", "Stunting Februari", "Stunting Agustus",
        "Bulan terakhir", "Stunting", "Underweight", "Wasting"]) {
        head.append(S.el("th", label === "Tahun" || label === "Bulan terakhir" ? "" : "num", label));
      }
      const thead = S.el("thead");
      thead.append(head);
      const body = S.el("tbody");
      for (const row of data.recap) {
        const tr = S.el("tr");
        const latest = row.latest;
        tr.append(
          S.el("th", "", String(row.year)),
          S.el("td", "num", `${row.month_count} bulan`),
          S.el("td", "num", row.february ? S.pct(row.february.derived.stunting.percent) : "–"),
          S.el("td", "num", row.august ? S.pct(row.august.derived.stunting.percent) : "–"),
          S.el("td", "", latest ? latest.label : "–"),
          S.el("td", "num", latest ? S.pct(latest.derived.stunting.percent) : "–"),
          S.el("td", "num", latest ? S.pct(latest.derived.underweight.percent) : "–"),
          S.el("td", "num", latest ? S.pct(latest.derived.wasting.percent) : "–"),
        );
        body.append(tr);
      }
      table.append(thead, body);
      $("#annual-table").replaceChildren(table);
    }
    await renderThematic(data.thematic);
  } catch (error) {
    $("#annual-table").replaceChildren(S.el("p", "stunting-empty", error.message));
  }
}

async function renderThematic(thematic) {
  const box = $("#annual-thematic");
  if (!thematic) {
    box.replaceChildren(S.el("p", "stunting-empty-box",
      "Belum ada dokumen tematik bernama \"Stunting\" di Indikator Pembangunan. Setelah admin menambahkannya "
      + "(beserta target dan capaian tahunan, mis. prevalensi stunting hasil survei SSGI/SKI), series-nya tampil di sini."));
    return;
  }
  const data = await S.getJson(`/api/indikator?tagging=${encodeURIComponent(thematic.code)}&tahun=all`);
  const link = S.el("a", "", `Buka ${thematic.name} di halaman Indikator →`);
  link.href = `/indikator?tagging=${encodeURIComponent(thematic.code)}&tahun=all`;
  if (!data.rows.length) {
    box.replaceChildren(S.el("p", "helper-text", "Dokumen tematik belum berisi indikator."), link);
    return;
  }
  const table = S.el("table", "stunting-table");
  const head = S.el("tr");
  head.append(S.el("th", "sticky-col", "Indikator"), S.el("th", "", "Satuan"), S.el("th", "num", "Baseline"));
  for (const year of data.years) head.append(S.el("th", "num", `${year} (target / capaian)`));
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  for (const row of data.rows) {
    const tr = S.el("tr");
    const name = S.el("th", "sticky-col", row.name);
    name.scope = "row";
    tr.append(name, S.el("td", "", row.unit || ""), S.el("td", "num", valueText(row.baseline)));
    for (const cell of row.years) {
      tr.append(S.el("td", "num", `${valueText(cell.target)} / ${valueText(cell.achievement)}`));
    }
    body.append(tr);
  }
  table.append(thead, body);
  const scroll = S.el("div", "stunting-table-scroll");
  scroll.append(table);
  box.replaceChildren(scroll, S.el("p", "stunting-source", "Sumber: Indikator Pembangunan (dokumen tematik). Capaian tahunan dapat berasal dari survei (SSGI/SKI), berbeda dengan data penimbangan bulanan."), link);
}

// ---------------------------------------------------------------------------
// Inisialisasi
// ---------------------------------------------------------------------------
async function initialize() {
  const params = S.params();
  try {
    state.options = await S.getJson("/api/stunting/options");
  } catch (error) {
    $("#monthly-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
    return;
  }
  const options = state.options;
  // Bulanan
  const years = options.monthly.years;
  const latest = options.monthly.latest;
  const yearParam = params.get("year");
  const year = years.some((item) => String(item.year) === yearParam) ? yearParam : latest?.year;
  $("#monthly-year").replaceChildren(...years.map((item) => S.option(item.year, item.year, String(item.year) === String(year))));
  fillMonths(year, params.get("month") || (latest && String(latest.year) === String(year) ? latest.month : null));
  if (["district", "health_center", "village"].includes(params.get("level"))) $("#monthly-level").value = params.get("level");
  if (params.get("sort") === "stunting") $("#monthly-sort").value = "stunting";
  $("#monthly-detail").checked = params.get("detail") === "1";
  // Semesteran
  const periods = options.semester.periods;
  $("#semester-period").replaceChildren(...periods.map((item) => S.option(
    `${item.year}-${item.semester}`, `Semester ${item.semester} ${item.year}`, `${item.year}-${item.semester}` === params.get("period"),
  )));
  $("#semester-source").replaceChildren(...options.semester.sources.map((item) => S.option(
    item.code, item.name.replace(" (Bangda)", ""), item.code === (params.get("source") || "bangda_services"),
  )));
  $("#semester-district").replaceChildren(
    S.option("", "Seluruh kota"),
    ...options.districts.map((item) => S.option(item.code, `Kec. ${item.name}`, item.code === params.get("district"))),
  );

  for (const button of document.querySelectorAll(".stunting-tab")) {
    button.addEventListener("click", () => showTab(button.dataset.tab));
    button.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      const tabs = [...document.querySelectorAll(".stunting-tab")];
      const index = tabs.indexOf(button) + (event.key === "ArrowRight" ? 1 : -1);
      showTab(tabs[(index + tabs.length) % tabs.length].dataset.tab, true);
    });
  }
  $("#monthly-year").addEventListener("change", () => { fillMonths($("#monthly-year").value, null); void loadMonthly(); });
  $("#monthly-month").addEventListener("change", () => void loadMonthly());
  $("#monthly-level").addEventListener("change", () => void loadMonthly());
  $("#monthly-sort").addEventListener("change", () => { syncUrl(); if (state.monthly) renderMonthly(); });
  $("#monthly-detail").addEventListener("change", () => { syncUrl(); if (state.monthly) renderMonthly(); });
  for (const id of ["#semester-period", "#semester-source", "#semester-district"]) {
    $(id).addEventListener("change", () => void loadSemester());
  }
  // Cetak tabel bulanan; pilih "Simpan sebagai PDF" di dialog cetak browser. Aturan @media print menyembunyikan navigasi & filter.
  $("#monthly-print").addEventListener("click", () => window.print());
  for (const form of [$("#monthly-filters"), $("#semester-filters")]) {
    form.addEventListener("submit", (event) => event.preventDefault());
  }

  showTab(params.get("tab") || "bulanan");
  await Promise.all([loadMonthly(), loadSemester()]);
  syncUrl();
}

void initialize();
})();
