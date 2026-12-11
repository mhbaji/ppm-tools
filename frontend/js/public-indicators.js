"use strict";

// Halaman publik Indikator Pembangunan: pilih dokumen → (sub unit untuk Renja) → tahun
// atau "Semua tahun" (series). Pilihan disimpan di URL agar bisa dibagikan.
(() => {
const $ = (selector) => document.querySelector(selector);
const SVG_NS = "http://www.w3.org/2000/svg";
const RENJA = "RENJA";
const PLANNING = ["rpjpd", "rpjmd", "rkpd", "renstra"];
const CATEGORY_LABELS = {
  rpjpd: "RPJPD", rpjmd: "RPJMD", rkpd: "RKPD", renstra: "Renstra", tematik: "Tematik", renja: "Renja",
};
const LEVEL_LABELS = { daerah: "Daerah", perangkat_daerah: "Perangkat daerah", program: "Program" };
// Warna dari token CSS (tokens.css) agar ikut mode gelap; dipasang lewat style, bukan atribut SVG.
const SERIES_COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];
const ACHIEVEMENT_COLOR = "var(--chart-achievement)";

const elements = {
  document: $("#indicator-document"),
  unitField: $("#indicator-unit-field"),
  unit: $("#indicator-unit"),
  year: $("#indicator-year"),
  documentNote: $("#indicator-document-note"),
  status: $("#indicator-status"),
  summary: $("#indicator-summary"),
  count: $("#indicator-count"),
  searchForm: $("#indicator-search-form"),
  search: $("#indicator-search"),
  clearSearch: $("#indicator-clear-search"),
  excel: $("#indicator-export-excel"),
  pdf: $("#indicator-export-pdf"),
  table: $("#indicator-table"),
  head: $("#indicator-head"),
  rows: $("#indicator-rows"),
  dialog: $("#indicator-dialog"),
  dialogCode: $("#indicator-dialog-code"),
  dialogTitle: $("#indicator-dialog-title"),
  dialogBody: $("#indicator-dialog-body"),
  dialogClose: $("#indicator-dialog-close"),
};

const state = {
  documents: [],
  renja: null,
  report: null,
  search: "",
  requestId: 0,
};

const numberFormat = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 4 });

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function setStatus(message, isError = false) {
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", isError);
}

function formatNumber(value) {
  return value === null || value === undefined ? "" : numberFormat.format(value);
}

function valueText(cell) {
  if (!cell) return "—";
  if (cell.value !== null && cell.value !== undefined) return formatNumber(cell.value);
  return cell.text || "—";
}

function percentText(value) {
  return value === null || value === undefined ? "—" : `${formatNumber(value)}%`;
}

function statusBadge(category, emptyLabel = "Belum dapat dinilai") {
  if (!category) {
    const badge = element("span", "indicator-status is-none", emptyLabel);
    badge.title = "Target atau capaian belum berupa angka";
    return badge;
  }
  return element("span", `indicator-status is-${category.code}`, category.label);
}

function currentDocument() {
  const code = elements.document.value;
  if (code === RENJA) return state.renja ? { code: RENJA, category: "renja", years: state.renja.years } : null;
  return state.documents.find((item) => item.code === code) || null;
}

function documentYears(item) {
  if (!item) return [];
  if (item.code === RENJA) return [...item.years].sort((a, b) => a - b);
  const years = [];
  for (let year = item.year_start; year <= item.year_end; year += 1) years.push(year);
  return years;
}

function defaultYear(years) {
  const now = new Date().getFullYear();
  return years.includes(now) ? now : years[years.length - 1];
}

// ---------------------------------------------------------------------------
// Pilihan
// ---------------------------------------------------------------------------

function renderDocumentOptions(selected) {
  const fragment = document.createDocumentFragment();
  const groups = [
    ["Dokumen perencanaan", state.documents.filter((item) => PLANNING.includes(item.category))],
    ["Tematik", state.documents.filter((item) => item.category === "tematik")],
  ];
  for (const [label, items] of groups) {
    if (!items.length) continue;
    const group = element("optgroup");
    group.label = label;
    for (const item of items) {
      const years = item.year_start === item.year_end ? item.year_start : `${item.year_start}–${item.year_end}`;
      const option = new Option(`${item.name} (${years})`, item.code);
      option.title = `${item.code} · ${item.indicator_count} indikator`;
      group.append(option);
    }
    fragment.append(group);
  }
  if (state.renja) {
    const group = element("optgroup");
    group.label = "Renja (dari data Realisasi)";
    group.append(new Option("Renja — indikator program per perangkat daerah", RENJA));
    fragment.append(group);
  }
  elements.document.replaceChildren(fragment);
  // Bawaan: RPJMD yang mencakup tahun berjalan, lalu dokumen pertama yang berisi indikator.
  const now = new Date().getFullYear();
  const filled = state.documents.filter((item) => item.indicator_count > 0);
  const fallback = filled.find((item) => item.category === "rpjmd" && item.year_start <= now && now <= item.year_end)?.code
    || filled.find((item) => PLANNING.includes(item.category))?.code
    || filled[0]?.code
    || (state.renja ? RENJA : state.documents[0]?.code) || "";
  const wanted = [...elements.document.options].find(
    (option) => option.value.toLowerCase() === (selected || "").toLowerCase(),
  );
  elements.document.value = wanted ? wanted.value : fallback;
  elements.document.disabled = elements.document.options.length === 0;
}

function renderYearOptions(selected) {
  const item = currentDocument();
  const years = documentYears(item);
  const options = years.map((year) => new Option(String(year), String(year)));
  if (item && item.code !== RENJA && years.length > 1) {
    options.push(new Option("Semua tahun (series)", "all"));
  }
  elements.year.replaceChildren(...options);
  const wanted = options.find((option) => option.value === String(selected));
  elements.year.value = wanted ? wanted.value : String(defaultYear(years) ?? "");
  elements.year.disabled = options.length === 0;
}

function renderDocumentNote() {
  const item = currentDocument();
  if (!item) {
    elements.documentNote.textContent = "";
    return;
  }
  if (item.code === RENJA) {
    elements.documentNote.textContent = "Renja dibaca dari target dan capaian kinerja tingkat Program di data Realisasi. "
      + "Capaian tahunan memakai triwulan terakhir yang sudah terisi.";
    return;
  }
  const parts = [`${CATEGORY_LABELS[item.category] || item.category} · ${item.code}`];
  if (item.department_name) parts.push(item.department_name);
  if (item.reference_code) parts.push(`target kosong mengikuti ${item.reference_code}`);
  if (item.description) parts.push(item.description);
  elements.documentNote.textContent = parts.join(" · ");
}

async function loadUnits(selected) {
  const year = elements.year.value;
  elements.unit.replaceChildren();
  if (!year) return;
  const result = await window.PPM.fetchJson(`/api/indikator/renja-units?tahun=${encodeURIComponent(year)}`);
  elements.unit.replaceChildren(...result.units.map((unit) => {
    const option = new Option(unit.name, unit.code);
    option.title = unit.code;
    return option;
  }));
  const wanted = result.units.find((unit) => unit.code === selected);
  elements.unit.value = wanted ? wanted.code : result.units[0]?.code || "";
}

async function syncFilters({ year, unit } = {}) {
  renderYearOptions(year);
  renderDocumentNote();
  const isRenja = elements.document.value === RENJA;
  elements.unitField.hidden = !isRenja;
  if (isRenja) await loadUnits(unit);
}

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------

function reportParams() {
  const params = new URLSearchParams({ tagging: elements.document.value, tahun: elements.year.value });
  if (elements.document.value === RENJA && elements.unit.value) params.set("unit", elements.unit.value);
  if (state.search) params.set("q", state.search);
  return params;
}

function updateUrl(params) {
  const shown = new URLSearchParams(params);
  history.replaceState(null, "", `/indikator?${shown}`);
}

async function loadReport() {
  const requestId = ++state.requestId;
  if (!elements.document.value || !elements.year.value) {
    setStatus("Belum ada data indikator yang dipublikasikan.");
    elements.rows.replaceChildren();
    elements.head.replaceChildren();
    elements.summary.replaceChildren();
    return;
  }
  const params = reportParams();
  updateUrl(params);
  elements.excel.setAttribute("aria-disabled", "true");
  elements.excel.removeAttribute("href");
  elements.pdf.disabled = true;
  setStatus("Memuat data...");
  try {
    const report = await window.PPM.fetchJson(`/api/indikator?${params}`);
    if (requestId !== state.requestId) return;
    state.report = report;
    renderSummary(report);
    renderTable(report);
    const total = report.rows.length;
    elements.count.textContent = state.search
      ? `${total} indikator cocok dengan "${state.search}"`
      : `${total} indikator`;
    setStatus(total ? "" : "Belum ada indikator untuk pilihan ini.");
    if (total) {
      const excelParams = new URLSearchParams(params);
      excelParams.set("format", "excel");
      elements.excel.href = `/api/indikator?${excelParams}`;
      elements.excel.removeAttribute("aria-disabled");
      elements.pdf.disabled = false;
    }
  } catch (error) {
    if (requestId !== state.requestId) return;
    setStatus(error.message, true);
    elements.rows.replaceChildren();
    elements.summary.replaceChildren();
  }
}

// ---------------------------------------------------------------------------
// Ringkasan dan tabel
// ---------------------------------------------------------------------------

function summaryCard(label, value, detail = "", modifier = "") {
  const card = element("article", `summary-card ${modifier}`.trim());
  card.append(element("span", "summary-card-label", label), element("strong", "summary-card-value", String(value)));
  if (detail) card.append(element("small", "indicator-summary-detail", detail));
  return card;
}

function renderSummary(report) {
  const { summary } = report;
  const scope = report.mode === "series" ? "berdasarkan tahun terakhir yang ada datanya" : `tahun ${report.year}`;
  elements.summary.replaceChildren(
    summaryCard("Jumlah indikator", summary.total, scope),
    summaryCard("Baik (≥ 76%)", summary.good,
      `${summary.categories.sangat_tinggi} sangat tinggi · ${summary.categories.tinggi} tinggi`, "is-good"),
    summaryCard("Perlu perhatian (< 76%)", summary.attention,
      `${summary.categories.sedang} sedang · ${summary.categories.rendah} rendah · ${summary.categories.sangat_rendah} sangat rendah`,
      "is-attention"),
    summaryCard("Belum dapat dinilai", summary.no_data, "target/capaian kosong atau berupa teks", "is-muted"),
  );
}

function headCell(text, className = "", sub = "") {
  const cell = element("th", className, text);
  cell.scope = "col";
  if (sub) cell.append(element("small", "indicator-head-sub", sub));
  return cell;
}

function indicatorCell(row) {
  const cell = element("td", "indicator-name-cell");
  if (row.code) {
    const open = element("button", "indicator-name-button", row.name);
    open.type = "button";
    open.addEventListener("click", () => void openDetail(row.code));
    cell.append(open);
  } else {
    cell.append(element("span", "indicator-name-text", row.name));
  }
  // Renja sudah dikelompokkan per program, jadi nama program tidak diulang.
  const context = row.code && row.level !== "daerah"
    ? row.department_name || (row.program_code ? `Program ${row.program_code}` : "") || LEVEL_LABELS[row.level]
    : "";
  const meta = [row.code, row.polarity === "negatif" ? "makin rendah makin baik" : row.polarity === "netral" ? "tidak dinilai" : "", context].filter(Boolean);
  if (meta.length) cell.append(element("small", "indicator-meta", meta.join(" · ")));
  if (row.documents?.length) {
    const docs = element("small", "indicator-meta");
    docs.textContent = `Juga di: ${row.documents.join(", ")}`;
    cell.append(docs);
  }
  return cell;
}

function valueCell(cell, extra = "") {
  const td = element("td", "numeric-cell");
  const text = valueText(cell);
  td.append(element("span", cell?.value === null && cell?.text ? "indicator-text-value" : "", text));
  if (extra) td.append(element("small", "indicator-meta", extra));
  return td;
}

function groupRow(label, columns) {
  const row = element("tr", "indicator-group-row");
  const cell = element("th", "", label || "Tanpa kelompok");
  cell.colSpan = columns;
  cell.scope = "colgroup";
  row.append(cell);
  return row;
}

function renderTable(report) {
  const isRenja = report.document.category === "renja";
  const yearMode = report.mode === "year";
  const headRow = element("tr");
  if (yearMode) {
    headRow.append(
      headCell("Indikator", "indicator-name-head"), headCell("Satuan"),
      headCell("Target", "numeric-cell"), headCell("Capaian", "numeric-cell"),
      headCell("% Capaian", "numeric-cell"), headCell("Status"),
    );
    if (!isRenja) headRow.append(headCell(`Capaian ${report.year - 1}`, "numeric-cell"));
  } else {
    headRow.append(headCell("Indikator", "indicator-name-head"), headCell("Satuan"),
      headCell(`Baseline ${report.years[0] - 1}`, "numeric-cell"));
    for (const year of report.years) headRow.append(headCell(String(year), "numeric-cell", "Target / Capaian"));
    headRow.append(headCell("Tren capaian"), headCell("Status terakhir"));
  }
  elements.head.replaceChildren(headRow);
  const columns = headRow.children.length;

  if (!report.rows.length) {
    const row = element("tr");
    const cell = element("td", "indicator-empty-cell", state.search
      ? "Tidak ada indikator yang cocok dengan pencarian."
      : "Belum ada indikator untuk pilihan ini.");
    cell.colSpan = columns;
    row.append(cell);
    elements.rows.replaceChildren(row);
    return;
  }

  const fragment = document.createDocumentFragment();
  const hasGroups = report.rows.some((row) => row.group);
  let currentGroup;
  for (const row of report.rows) {
    if (hasGroups && row.group !== currentGroup) {
      currentGroup = row.group;
      fragment.append(groupRow(row.group, columns));
    }
    const tr = element("tr");
    tr.append(indicatorCell(row), element("td", "", row.unit || ""));
    if (yearMode) {
      const inherited = row.target?.inherited_from ? `mengacu ${row.target.inherited_from}` : "";
      const note = row.achievement?.period || row.achievement?.note || "";
      const status = element("td");
      status.append(statusBadge(row.category));
      tr.append(
        valueCell(row.target, inherited),
        valueCell(row.achievement, note),
        element("td", "numeric-cell", percentText(row.percentage)),
        status,
      );
      if (!isRenja) tr.append(valueCell(row.previous_achievement));
    } else {
      tr.append(valueCell(row.baseline));
      for (const cell of row.years) tr.append(seriesCell(cell));
      const trend = element("td");
      trend.append(sparkline(row));
      const status = element("td");
      status.append(statusBadge(row.latest?.category));
      if (row.latest) status.append(element("small", "indicator-meta", `${row.latest.year} · ${percentText(row.latest.percentage)}`));
      tr.append(trend, status);
    }
    fragment.append(tr);
  }
  elements.rows.replaceChildren(fragment);
}

function seriesCell(cell) {
  const td = element("td", "numeric-cell indicator-series-cell");
  const target = element("span", "indicator-series-target", valueText(cell.target));
  target.title = cell.target?.inherited_from ? `Target mengacu ${cell.target.inherited_from}` : "Target";
  const achievement = element("span", `indicator-series-achievement${cell.category ? ` is-${cell.category.code}` : ""}`,
    valueText(cell.achievement));
  achievement.title = cell.category
    ? `Capaian ${percentText(cell.percentage)} · ${cell.category.label}`
    : "Capaian";
  td.append(target, achievement);
  return td;
}

function svg(tag, attributes = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  return node;
}

function sparkline(row) {
  const points = [row.baseline?.value ?? null, ...row.years.map((cell) => cell.achievement?.value ?? null)];
  const targets = [null, ...row.years.map((cell) => cell.target?.value ?? null)];
  const numbers = [...points, ...targets].filter((value) => typeof value === "number");
  const width = 96;
  const height = 28;
  const chart = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, class: "indicator-sparkline", role: "img" });
  if (numbers.length < 2) {
    chart.setAttribute("aria-label", "Data belum cukup untuk tren");
    return chart;
  }
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const span = max - min || 1;
  const x = (index) => 3 + (index * (width - 6)) / (points.length - 1);
  const y = (value) => height - 3 - ((value - min) * (height - 6)) / span;
  const path = (values) => values
    .map((value, index) => (typeof value === "number" ? [x(index), y(value)] : null))
    .filter(Boolean)
    .map(([px, py], index) => `${index ? "L" : "M"}${px.toFixed(1)} ${py.toFixed(1)}`)
    .join(" ");
  const targetPath = path(targets);
  if (targetPath.includes("L")) chart.append(svg("path", { d: targetPath, class: "is-target" }));
  const achievementPath = path(points);
  if (achievementPath) chart.append(svg("path", { d: achievementPath, class: "is-achievement" }));
  points.forEach((value, index) => {
    if (typeof value === "number") chart.append(svg("circle", { cx: x(index), cy: y(value), r: 2 }));
  });
  chart.setAttribute("aria-label", `Capaian: ${points.map((value) => (value === null ? "kosong" : formatNumber(value))).join(", ")}`);
  return chart;
}

// ---------------------------------------------------------------------------
// Detail indikator
// ---------------------------------------------------------------------------

function detailChart(detail) {
  const years = detail.achievements.map((item) => item.year);
  const series = detail.documents.map((doc, index) => ({
    label: `Target ${doc.code}`,
    color: SERIES_COLORS[index % SERIES_COLORS.length],
    values: new Map(doc.years.map((cell) => [cell.year, cell.target?.value ?? null])),
  }));
  const achievement = new Map(detail.achievements.map((item) => [item.year, item.value]));
  const numbers = [...achievement.values(), ...series.flatMap((item) => [...item.values.values()])]
    .filter((value) => typeof value === "number");
  const wrap = element("figure", "indicator-chart");
  if (years.length < 2 || numbers.length < 2) {
    wrap.append(element("p", "helper-text", "Grafik muncul bila sudah ada minimal dua nilai angka."));
    return wrap;
  }
  const width = 640;
  const height = 240;
  const pad = { left: 52, right: 16, top: 14, bottom: 30 };
  let min = Math.min(...numbers);
  let max = Math.max(...numbers);
  if (min === max) { min -= 1; max += 1; }
  const margin = (max - min) * 0.1;
  min -= margin; max += margin;
  const x = (year) => pad.left + ((year - years[0]) * (width - pad.left - pad.right)) / (years[years.length - 1] - years[0] || 1);
  const y = (value) => pad.top + ((max - value) * (height - pad.top - pad.bottom)) / (max - min);
  const chart = svg("svg", { viewBox: `0 0 ${width} ${height}`, class: "indicator-detail-chart", role: "img" });
  chart.setAttribute("aria-label", `Grafik target dan capaian ${detail.name}`);
  for (let step = 0; step <= 4; step += 1) {
    const value = min + ((max - min) * step) / 4;
    chart.append(svg("line", { x1: pad.left, x2: width - pad.right, y1: y(value), y2: y(value), class: "grid" }));
    const label = svg("text", { x: pad.left - 6, y: y(value) + 4, class: "axis", "text-anchor": "end" });
    label.textContent = formatNumber(Math.round(value * 100) / 100);
    chart.append(label);
  }
  for (const year of years) {
    const label = svg("text", { x: x(year), y: height - 10, class: "axis", "text-anchor": "middle" });
    label.textContent = String(year);
    chart.append(label);
  }
  const draw = (values, { stroke, ...attributes }) => {
    const coords = years
      .filter((year) => typeof values.get(year) === "number")
      .map((year) => [x(year), y(values.get(year))]);
    if (!coords.length) return;
    if (coords.length > 1) {
      const path = svg("path", {
        d: coords.map(([px, py], index) => `${index ? "L" : "M"}${px.toFixed(1)} ${py.toFixed(1)}`).join(" "),
        fill: "none", ...attributes,
      });
      path.style.stroke = stroke;
      chart.append(path);
    }
    for (const [px, py] of coords) {
      const dot = svg("circle", { cx: px, cy: py, r: 3.5 });
      dot.style.fill = stroke;
      chart.append(dot);
    }
  };
  for (const item of series) draw(item.values, { stroke: item.color, "stroke-width": 2, "stroke-dasharray": "6 4" });
  draw(achievement, { stroke: ACHIEVEMENT_COLOR, "stroke-width": 2.5 });
  wrap.append(chart);
  const legend = element("figcaption", "indicator-chart-legend");
  const swatch = (label, color, dashed) => {
    const item = element("span");
    const mark = element("span", `indicator-legend-mark${dashed ? " is-dashed" : ""}`);
    mark.style.setProperty("--mark-color", color);
    item.append(mark, document.createTextNode(label));
    return item;
  };
  legend.append(swatch("Capaian", ACHIEVEMENT_COLOR, false), ...series.map((item) => swatch(item.label, item.color, true)));
  wrap.append(legend);
  return wrap;
}

function detailTable(detail) {
  const table = element("table", "indicator-detail-table");
  const head = element("tr");
  head.append(headCell("Tahun"), headCell("Capaian", "numeric-cell"));
  for (const doc of detail.documents) head.append(headCell(`Target ${doc.code}`, "numeric-cell", "% · status"));
  const thead = element("thead");
  thead.append(head);
  const tbody = element("tbody");
  for (const item of detail.achievements) {
    const row = element("tr");
    const year = element("th", "", String(item.year));
    year.scope = "row";
    row.append(year, valueCell(item, item.note || ""));
    for (const doc of detail.documents) {
      const cell = doc.years.find((entry) => entry.year === item.year);
      if (!cell) {
        row.append(element("td", "numeric-cell indicator-meta", ""));
        continue;
      }
      const extra = [cell.target?.inherited_from ? `mengacu ${cell.target.inherited_from}` : "",
        cell.percentage !== null ? `${percentText(cell.percentage)} · ${cell.category.label}` : ""]
        .filter(Boolean).join(" · ");
      row.append(valueCell(cell.target, extra));
    }
    tbody.append(row);
  }
  table.append(thead, tbody);
  const wrap = element("div", "table-scroll indicator-detail-scroll");
  wrap.append(table);
  return wrap;
}

async function openDetail(code) {
  elements.dialogCode.textContent = code;
  elements.dialogTitle.textContent = "Detail indikator";
  elements.dialogBody.replaceChildren(element("p", "helper-text", "Memuat..."));
  if (!elements.dialog.open) elements.dialog.showModal();
  try {
    const detail = await window.PPM.fetchJson(`/api/indikator/detail/${encodeURIComponent(code)}`);
    elements.dialogTitle.textContent = detail.name;
    const facts = element("dl", "indicator-facts");
    const add = (label, value) => {
      if (!value) return;
      facts.append(element("dt", "", label), element("dd", "", value));
    };
    add("Satuan", detail.unit);
    add("Tingkat", LEVEL_LABELS[detail.level]);
    add("Polaritas", { negatif: "Negatif (makin rendah makin baik)", netral: "Netral (informasi, tidak dinilai)" }[detail.polarity] || "Positif (makin tinggi makin baik)");
    add("Perangkat daerah", detail.department_name || detail.department_code);
    add("Program", detail.program_code ? `${detail.program_code} ${detail.program_name || ""}` : "");
    add("Sumber data", detail.data_source);
    add("Dokumen", detail.documents.map((doc) => `${doc.code}${doc.group ? ` (${doc.group})` : ""}`).join(", "));
    const nodes = [facts];
    if (detail.definition) {
      nodes.push(element("h3", "indicator-dialog-subtitle", "Definisi operasional"),
        element("p", "indicator-definition", detail.definition));
    }
    nodes.push(detailChart(detail), detailTable(detail));
    elements.dialogBody.replaceChildren(...nodes);
  } catch (error) {
    elements.dialogBody.replaceChildren(element("p", "helper-text is-error", error.message));
  }
}

// ---------------------------------------------------------------------------
// PDF (jendela cetak)
// ---------------------------------------------------------------------------

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]
  ));
}

function exportPdf() {
  const report = state.report;
  if (!report) return;
  const printWindow = window.open("", "_blank");
  if (!printWindow) {
    setStatus("Jendela cetak diblokir browser. Izinkan pop-up untuk mengunduh PDF.", true);
    return;
  }
  const table = elements.table.cloneNode(true);
  for (const button of table.querySelectorAll("button")) button.replaceWith(button.textContent);
  const scope = report.mode === "year" ? `Tahun ${report.year}` : `Series ${report.years[0]}–${report.years[report.years.length - 1]}`;
  const summary = [...elements.summary.querySelectorAll(".summary-card")]
    .map((card) => `<li>${escapeHtml(card.querySelector(".summary-card-label").textContent)}: <b>${escapeHtml(card.querySelector(".summary-card-value").textContent)}</b></li>`)
    .join("");
  printWindow.document.open();
  printWindow.document.write(
    `<!doctype html><html lang="id"><head><meta charset="utf-8"><title>${escapeHtml(report.document.code)} ${escapeHtml(scope)}</title>`
    + "<style>body{font:11px Arial,sans-serif;color:#172b4d}h1{font-size:16px;margin:0 0 4px}ul{display:flex;gap:16px;padding:0;list-style:none}"
    + "table{width:100%;border-collapse:collapse}th,td{border:1px solid #bbb;padding:4px;text-align:left;vertical-align:top}"
    + "th{background:#edf6ff}.numeric-cell{text-align:right}small{display:block;color:#5b6b82}"
    + ".indicator-group-row th{background:#f4f7fb}.indicator-series-target{display:block;color:#5b6b82}"
    + ".indicator-series-achievement{display:block;font-weight:bold}svg path{fill:none;stroke:#125387;stroke-width:1.5}"
    + "svg path.is-target{stroke:#c2410c;stroke-dasharray:3 2}svg circle{fill:#125387}@media print{body{margin:10mm}}</style></head><body>"
    + `<h1>${escapeHtml(report.document.code)} — ${escapeHtml(report.document.name)}</h1><p>${escapeHtml(scope)}${state.search ? ` · pencarian "${escapeHtml(state.search)}"` : ""}</p>`
    + `<ul>${summary}</ul>${table.outerHTML}</body></html>`,
  );
  printWindow.document.close();
  printWindow.focus();
  printWindow.print();
}

// ---------------------------------------------------------------------------
// Inisialisasi
// ---------------------------------------------------------------------------

async function initialize() {
  const params = new URLSearchParams(window.location.search);
  state.search = (params.get("q") || "").trim();
  elements.search.value = state.search;
  elements.clearSearch.hidden = !state.search;
  try {
    const options = await window.PPM.fetchJson("/api/indikator/options");
    state.documents = options.documents;
    state.renja = options.renja;
    if (!state.documents.length && !state.renja) {
      setStatus("Belum ada data indikator yang dipublikasikan.");
      elements.rows.replaceChildren();
      return;
    }
    renderDocumentOptions(params.get("tagging"));
    await syncFilters({ year: params.get("tahun"), unit: params.get("unit") });
    await loadReport();
  } catch (error) {
    setStatus(error.message, true);
  }
}

elements.document.addEventListener("change", async () => {
  await syncFilters({ year: elements.year.value });
  await loadReport();
});
elements.year.addEventListener("change", async () => {
  if (elements.document.value === RENJA) await loadUnits(elements.unit.value);
  await loadReport();
});
elements.unit.addEventListener("change", () => void loadReport());
elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.search = elements.search.value.trim();
  elements.clearSearch.hidden = !state.search;
  void loadReport();
});
elements.clearSearch.addEventListener("click", () => {
  elements.search.value = "";
  state.search = "";
  elements.clearSearch.hidden = true;
  void loadReport();
});
elements.pdf.addEventListener("click", exportPdf);
elements.dialogClose.addEventListener("click", () => elements.dialog.close());
elements.dialog.addEventListener("click", (event) => {
  if (event.target === elements.dialog) elements.dialog.close();
});

void initialize();
})();
