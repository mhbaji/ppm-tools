"use strict";

// Statistik kemiskinan publik (/kemiskinan/statistik): tab Tahunan (8 indikator BPS: tabel + grafik per
// indikator) dan Triwulanan (rekap BNBA per kelurahan, menunggu format rekap). Tab disimpan di URL.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const TABS = ["tahunan", "triwulanan"];
const state = { tab: "tahunan", annualLoaded: false };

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

async function loadQuarterly() {
  try {
    const options = await S.getJson("/api/kemiskinan/options");
    $("#quarterly-status").textContent = options.quarterly.ready
      ? "Data triwulanan tersedia."
      : "Rekap triwulanan per kelurahan belum tersedia. Data akan tampil setelah rekap diunggah admin.";
  } catch (error) {
    $("#quarterly-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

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
