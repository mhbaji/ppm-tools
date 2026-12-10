"use strict";

// Dashboard publik: ringkasan umum dan ringkasan tagging per tahun/tahapan.
// Tabel rincian anggaran ada di halaman /rincian-program (budget-details.js).
const elements = {
  yearSelect: document.querySelector("#year-select"),
  tahapanSelect: document.querySelector("#tahapan-select"),
  yearStatus: document.querySelector("#year-status"),
  summaryPanel: document.querySelector("#summary-panel"),
  taggingSummaryPanel: document.querySelector("#tagging-summary-panel"),
  summary: document.querySelector("#tagging-summary"),
  summaryDetails: document.querySelector("#tagging-summary-details"),
  summaryYear: document.querySelector("#summary-year"),
};

const state = {
  year: null,
  tahapanId: null,
  selectionId: 0,
};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, options);
}

function formatNumber(value) {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("id-ID").format(value);
}

function renderSummary(summary) {
  const metrics = summary.metrics;
  const formatCurrency = (value) => `Rp ${formatNumber(value)}`;
  const formatPercentage = (value) =>
    `${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(value ?? 0)}%`;
  const countCards = [
    { name: "Sub Unit", value: metrics.sub_units },
    { name: "Urusan", value: metrics.urusan },
    { name: "Bidang Urusan", value: metrics.bidang_urusan },
    { name: "Program", value: metrics.program },
    { name: "Kegiatan", value: metrics.kegiatan },
    { name: "Sub Kegiatan", value: metrics.subactivities },
  ];
  const fragment = document.createDocumentFragment();
  const appendCard = (container, labelText, valueText, className = "") => {
    const card = document.createElement("div");
    card.className = `summary-card${className ? ` ${className}` : ""}`;
    const label = document.createElement("span");
    label.className = "summary-card-label";
    label.textContent = labelText;
    const value = document.createElement("strong");
    value.className = "summary-card-value";
    value.textContent = String(valueText);
    card.append(label, value);
    container.append(card);
  };
  const countRow = document.createElement("div");
  countRow.className = "summary-count-row";
  for (const item of countCards) {
    appendCard(
      countRow,
      item.name,
      typeof item.value === "number" ? formatNumber(item.value) : item.value,
    );
  }
  fragment.append(countRow);

  const totalRow = document.createElement("div");
  totalRow.className = "summary-total-row";
  appendCard(totalRow, "Total Anggaran", formatCurrency(metrics.total_budget));
  appendCard(totalRow, "Realisasi Total", formatCurrency(metrics.realization_total));
  appendCard(totalRow, "Persentase Total", formatPercentage(metrics.percentage_total));
  fragment.append(totalRow);

  const periodRow = document.createElement("div");
  periodRow.className = "summary-period-row";
  for (const period of Object.values(metrics.period_metrics)) {
    const card = document.createElement("article");
    card.className = "summary-card summary-period-card";
    const label = document.createElement("span");
    label.className = "summary-card-label";
    label.textContent = period.label;
    const realization = document.createElement("strong");
    realization.className = "summary-card-value";
    realization.textContent = formatCurrency(period.realization);
    const percentage = document.createElement("span");
    percentage.className = "summary-period-percentage";
    percentage.textContent = formatPercentage(period.percentage);
    card.append(label, realization, percentage);
    periodRow.append(card);
  }
  fragment.append(periodRow);
  elements.summary.replaceChildren(fragment);
  elements.summaryPanel.hidden = false;

  const details = document.createDocumentFragment();
  const taggingTypes = summary.tagging_types;
  if (taggingTypes.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.textContent = "Belum ada jenis tagging untuk tahun ini.";
    row.append(cell);
    details.append(row);
  }
  for (const type of taggingTypes) {
    const row = document.createElement("tr");
    for (const value of [
      type.name,
      formatNumber(type.sub_unit_count),
      formatNumber(type.subactivity_count),
      formatNumber(type.package_count),
      formatCurrency(type.budget),
    ]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    for (const cell of row.querySelectorAll("td:nth-child(n + 2)")) {
      cell.classList.add("numeric-cell");
    }
    details.append(row);
  }
  elements.summaryDetails.replaceChildren(details);
  elements.taggingSummaryPanel.hidden = false;
}

async function loadTahapan(tahapanId) {
  if (state.year === null) return;

  const selectionId = ++state.selectionId;
  state.tahapanId = tahapanId;
  elements.summaryPanel.hidden = true;
  elements.taggingSummaryPanel.hidden = true;
  if (tahapanId === null) {
    elements.yearStatus.textContent = "Pilih tahapan untuk menampilkan data.";
    return;
  }
  const selectedTahapan = elements.tahapanSelect.selectedOptions[0]?.textContent;
  elements.yearStatus.textContent = `Memuat data tahapan ${selectedTahapan}...`;
  elements.summaryYear.textContent = `${state.year} · ${selectedTahapan}`;
  try {
    const summary = await fetchJson(
      `/api/tagging-summary?year=${encodeURIComponent(state.year)}&tahapan_id=${encodeURIComponent(tahapanId)}`,
    );
    if (selectionId !== state.selectionId) return;
    renderSummary(summary);
    elements.yearStatus.textContent = `Data tahun ${state.year}, tahapan ${selectedTahapan} siap ditampilkan.`;
  } catch (error) {
    if (selectionId !== state.selectionId) return;
    elements.yearStatus.textContent = `Ringkasan tidak dapat dimuat: ${error.message}`;
    elements.yearStatus.setAttribute("aria-live", "assertive");
  }
}

async function loadYear(year) {
  const selectionId = ++state.selectionId;
  state.year = year;
  state.tahapanId = null;
  elements.summaryPanel.hidden = true;
  elements.taggingSummaryPanel.hidden = true;
  elements.tahapanSelect.replaceChildren(new Option("Memuat tahapan...", ""));
  elements.tahapanSelect.disabled = true;
  if (year === null) {
    elements.yearStatus.textContent = "Pilih tahun untuk menampilkan data.";
    return;
  }

  elements.yearStatus.textContent = `Memuat tahapan tahun ${year}...`;
  try {
    const result = await fetchJson(`/api/tahapan?year=${encodeURIComponent(year)}`);
    if (selectionId !== state.selectionId) return;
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

void loadYears();
