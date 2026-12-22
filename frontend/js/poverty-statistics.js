"use strict";

// Statistik kemiskinan publik (/kemiskinan/statistik): tab Tahunan (8 indikator BPS: tabel + grafik per
// indikator) dan Triwulanan (rekap DTSEN per kelurahan). Tab disimpan di URL.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const TABS = ["tahunan", "triwulanan"];
const state = { tab: "tahunan", annualLoaded: false, quarter: null };

function showTab(tab, focus = false) {
  state.tab = TABS.includes(tab) ? tab : "tahunan";
  for (const button of document.querySelectorAll(".stunting-tab")) {
    const active = button.dataset.tab === state.tab;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    document.getElementById(`panel-${button.dataset.tab}`).hidden = !active;
    if (active && focus) button.focus();
  }
  S.setParams({ tab: state.tab === "tahunan" ? "" : state.tab });
  if (state.tab === "tahunan" && !state.annualLoaded) void loadAnnual();
  if (state.tab === "triwulanan") void loadQuarterly();
}

function table(data) {
  // Hanya tahun yang punya capaian; tahun yang baru bertarget tidak membuat kolom kosong.
  const years = data.years.filter((year) => data.indicators.some((item) => item.points.some((point) => point.year === year && (point.value != null || point.text))));
  const wrap = S.el("table", "stunting-table");
  const head = S.el("tr");
  head.append(S.el("th", "sticky-col", "Indikator"), S.el("th", "", "Satuan"),
    ...years.map((year) => S.el("th", "num", String(year))));
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  for (const indicator of data.indicators) {
    const byYear = new Map(indicator.points.map((point) => [point.year, point]));
    const row = S.el("tr");
    const name = S.el("td", "sticky-col");
    name.append(S.el("span", "pct", indicator.code), document.createTextNode(indicator.name));
    row.append(name, S.el("td", "", indicator.unit),
      ...years.map((year) => {
        const point = byYear.get(year);
        const text = point && point.value != null ? S.valueFmt(point.value, indicator.unit) : point && point.text ? point.text : "–";
        return S.el("td", "num", text);
      }));
    body.append(row);
  }
  wrap.append(thead, body);
  return wrap;
}

function chart(indicator) {
  const section = S.el("section", "panel");
  section.append(S.el("h3", "", indicator.name));
  const hint = indicator.polarity === "negatif" ? "Makin rendah makin baik." : "";
  const description = [indicator.definition, hint].filter(Boolean).join(" ");
  if (description) section.append(S.el("p", "helper-text", description));
  const points = indicator.points.filter((point) => point.value != null || point.target != null);
  if (!points.length) {
    section.append(S.el("p", "stunting-empty-box", "Belum ada data."));
    return section;
  }
  const hasTarget = points.some((point) => point.target != null);
  const series = [{ key: "value", label: "Capaian", cls: "stunting" }];
  if (hasTarget) series.push({ key: "target", label: "Target", cls: "target" });
  const money = String(indicator.unit).toLowerCase().startsWith("rp");
  const percent = ["%", "persen", "persentase"].includes(String(indicator.unit).toLowerCase());
  const plain = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 });
  section.append(S.lineChart(
    points.map((point) => ({ label: String(point.year), note: point.note || "", values: { value: point.value, target: point.target } })),
    series,
    {
      title: `${indicator.name} per tahun`,
      height: 200,
      floorMax: 0,
      minWidth: 280,
      step: 44,
      compact: true,
      right: money ? 82 : 62,
      left: money ? 52 : 46,
      format: (value) => S.valueFmt(value, indicator.unit),
      axisFormat: (value) => (money ? `${Math.round(value / 1000)} rb` : `${plain.format(Math.round(value * 100) / 100)}${percent ? "%" : ""}`),
    },
  ));
  return section;
}

async function loadAnnual() {
  const status = $("#annual-status");
  try {
    const data = await S.getJson("/api/kemiskinan/annual");
    state.annualLoaded = true;
    const hasData = data.ready && data.indicators.some((item) => item.points.length);
    if (!hasData) {
      status.textContent = "Belum ada data indikator kemiskinan yang dipublikasikan.";
      $("#annual-table").replaceChildren();
      $("#annual-charts").replaceChildren();
      $("#annual-excel").hidden = true;
      return;
    }
    status.textContent = `${data.indicators.length} indikator`;
    $("#annual-table").replaceChildren(table(data));
    $("#annual-note").textContent = "Sumber: BPS (Susenas), melalui Indikator Pembangunan Kota Tegal. Garis kemiskinan hanya informasi karena naik mengikuti inflasi.";
    $("#annual-charts").replaceChildren(...data.indicators.map(chart));
  } catch (error) {
    status.textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

function quarterlyTable() {
  const data = state.quarter;
  const unit = $("#quarterly-unit").value;
  const codes = ["total", ...data.groups.map((group) => group.code)];
  const node = S.el("table", "stunting-table");
  const head = S.el("tr");
  head.append(S.el("th", "sticky-col", "Wilayah"), S.el("th", "num", "Jumlah"),
    ...data.groups.map((group) => S.el("th", "num", group.name)));
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  const row = (name, values, heading) => {
    const line = S.el("tr");
    line.append(S.el(heading ? "th" : "td", "sticky-col", name),
      ...codes.map((code) => S.el(heading ? "th" : "td", "num", S.num(values[`dtsen_${code}_${unit}`]))));
    return line;
  };
  for (const district of data.districts) {
    body.append(row(`Kec. ${district.name}`, district.values, true),
      ...district.villages.map((village) => row(village.name, village.values, false)));
  }
  body.append(row("Kota Tegal", data.total, true));
  node.append(thead, body);
  return node;
}

function renderQuarterly() {
  const data = state.quarter;
  const unit = $("#quarterly-unit").value;
  $("#quarterly-table").replaceChildren(quarterlyTable());
  $("#quarterly-excel").href = `/api/kemiskinan/quarterly?year=${data.year}&quarter=${data.quarter}&format=excel`;
  const trend = $("#quarterly-trend");
  if (data.trend.length < 2) {
    trend.replaceChildren(S.el("p", "helper-text", "Grafik tren tampil setelah ada data minimal dua triwulan."));
    return;
  }
  const value = (total) => total[`dtsen_d1_${unit}`];
  trend.replaceChildren(S.el("h3", "", `Tren ${unit === "households" ? "keluarga" : "individu"} Desil 1`),
    S.lineChart(
      data.trend.map((item) => ({ label: item.label.replace("Triwulan", "TW"), values: { value: value(item.total) } })),
      [{ key: "value", label: "Desil 1", cls: "stunting" }],
      { title: "Tren Desil 1 per triwulan", format: S.num, axisFormat: (n) => S.num(Math.round(n)), right: 70, left: 60, step: 90 },
    ));
}

async function loadQuarterly(query = "") {
  const status = $("#quarterly-status");
  try {
    if (!query) {
      const options = await S.getJson("/api/kemiskinan/options");
      if (!options.quarterly.ready) {
        status.hidden = false;
        status.textContent = "Rekap triwulanan per kelurahan belum tersedia. Data akan tampil setelah rekap diunggah admin.";
        $("#quarterly-content").hidden = true;
        return;
      }
    }
    state.quarter = await S.getJson(`/api/kemiskinan/quarterly${query}`);
    $("#quarterly-period").replaceChildren(...state.quarter.periods.map((item) => S.option(
      `?year=${item.year}&quarter=${item.quarter}`, item.label,
      item.year === state.quarter.year && item.quarter === state.quarter.quarter)));
    renderQuarterly();
    status.hidden = true;
    $("#quarterly-content").hidden = false;
  } catch (error) {
    status.hidden = false;
    status.textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

$("#quarterly-period").addEventListener("change", (event) => void loadQuarterly(event.target.value));
$("#quarterly-unit").addEventListener("change", renderQuarterly);
for (const button of document.querySelectorAll(".stunting-tab")) {
  button.addEventListener("click", () => showTab(button.dataset.tab));
  button.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const tabs = [...document.querySelectorAll(".stunting-tab")];
    const index = tabs.indexOf(button) + (event.key === "ArrowRight" ? 1 : -1);
    showTab(tabs[(index + tabs.length) % tabs.length].dataset.tab, true);
  });
}
showTab(S.params().get("tab") || "tahunan");
})();
