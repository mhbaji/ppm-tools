"use strict";

// Dashboard kemiskinan publik (/kemiskinan): kartu indikator tahunan (BPS), rekap triwulanan,
// anggaran, dan dokumen terbaru. Semua dari /api/kemiskinan/summary.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const HEADLINE = "KMS-01";

function deltaNode(card) {
  if (card.delta == null) return null;
  const diff = card.delta;
  const arrow = diff < 0 ? "▼" : diff > 0 ? "▲" : "■";
  const cls = card.trend === "better" ? " is-better" : card.trend === "worse" ? " is-worse" : "";
  return S.el("span", `stunting-delta${cls}`, `${arrow} ${S.valueFmt(Math.abs(diff), card.unit)} vs ${card.previous_year}`);
}

function indicatorCard(card) {
  const node = S.el("article", `stunting-card${card.code === HEADLINE ? " is-primary" : ""}`);
  node.append(S.el("span", "stunting-card-label", card.name));
  if (card.value == null) {
    node.append(S.el("strong", "stunting-card-value", "–"), S.el("span", "stunting-card-note", "Belum ada data"));
    return node;
  }
  node.append(S.el("strong", "stunting-card-value", S.valueFmt(card.value, card.unit)),
    S.el("span", "stunting-card-note", `Tahun ${card.year}`));
  const delta = deltaNode(card);
  if (delta) {
    const line = S.el("span", "stunting-card-note");
    line.append(delta);
    node.append(line);
  }
  if (card.target != null) node.append(S.el("span", "stunting-card-note", `Target ${card.year}: ${S.valueFmt(card.target, card.unit)}`));
  return node;
}

function renderAnnual(annual) {
  const status = $("#poverty-status");
  const cards = annual.cards || [];
  const filled = cards.filter((card) => card.value != null);
  if (!annual.ready || !filled.length) {
    status.textContent = "Belum ada data indikator kemiskinan yang dipublikasikan.";
    $("#poverty-cards").replaceChildren(S.el("p", "stunting-empty-box",
      "Indikator kemiskinan tahunan (BPS) akan tampil setelah admin mengisi capaiannya di Indikator Pembangunan."));
    return;
  }
  const latestYear = Math.max(...filled.map((card) => card.year));
  status.textContent = `Data tahunan s.d. ${latestYear}`;
  const headline = cards.filter((card) => card.code === HEADLINE);
  const rest = cards.filter((card) => card.code !== HEADLINE);
  $("#poverty-cards").replaceChildren(...[...headline, ...rest].map(indicatorCard));
  const source = S.el("span", "", "Sumber: BPS (Survei Sosial Ekonomi Nasional). ");
  const link = S.el("a", "", annual.document ? `Indikator tematik: ${annual.document.name} →` : "");
  if (annual.document) link.href = `/indikator?tagging=${encodeURIComponent(annual.document.code)}&tahun=all`;
  $("#poverty-source").replaceChildren(source, ...(annual.document ? [link] : []));
}

function renderBudget(budget) {
  const box = $("#budget-summary");
  if (!budget) {
    box.replaceChildren(S.el("p", "stunting-empty-box",
      "Belum ada sub kegiatan yang ditandai Kemiskinan. Angka anggaran tampil setelah tagging sub kegiatan diisi."));
    return;
  }
  const cards = S.el("div", "stunting-cards");
  const total = S.el("article", "stunting-card is-primary");
  total.append(S.el("span", "stunting-card-label", `Pagu kemiskinan ${budget.year}`),
    S.el("strong", "stunting-card-value", S.rupiah(budget.total, true)), S.el("span", "stunting-card-note", budget.stage));
  const count = S.el("article", "stunting-card");
  count.append(S.el("span", "stunting-card-label", "Sub kegiatan"),
    S.el("strong", "stunting-card-value", S.num(budget.subactivity_count)),
    S.el("span", "stunting-card-note", "bertanda kemiskinan"));
  cards.append(total, count);
  box.replaceChildren(cards);
}

function quarterCard(label, households, persons, primary = false) {
  const node = S.el("article", `stunting-card${primary ? " is-primary" : ""}`);
  node.append(S.el("span", "stunting-card-label", label),
    S.el("strong", "stunting-card-value", S.num(households)),
    S.el("span", "stunting-card-note", `keluarga · ${S.num(persons)} individu`));
  return node;
}

function renderQuarterly(quarterly) {
  const box = $("#quarterly-summary");
  if (!quarterly || !quarterly.ready) {
    box.replaceChildren(S.el("p", "stunting-empty-box",
      "Rekap triwulanan per kelurahan belum tersedia. Data akan tampil setelah rekap diunggah admin."));
    return;
  }
  const total = quarterly.total;
  const sum = (unit) => [1, 2, 3, 4].reduce((all, n) => all + (total[`dtsen_d${n}_${unit}`] || 0), 0);
  const cards = S.el("div", "stunting-cards");
  cards.append(
    quarterCard("Terdata di DTSEN", total.dtsen_total_households, total.dtsen_total_persons),
    quarterCard("Desil 1", total.dtsen_d1_households, total.dtsen_d1_persons, true),
    quarterCard("Desil 1–4", sum("households"), sum("persons")),
  );
  const top = quarterly.districts
    .flatMap((district) => district.villages.map((village) => ({
      name: village.name, sub: `Kec. ${district.name}`, value: village.values.dtsen_d1_households,
      display: S.num(village.values.dtsen_d1_households),
    })))
    .sort((a, b) => b.value - a.value)
    .slice(0, 5);
  box.replaceChildren(S.el("p", "helper-text", `Posisi ${quarterly.period_label}`), cards,
    S.el("h3", "", "5 kelurahan dengan keluarga Desil 1 terbanyak"), S.bars(top),
    S.el("p", "stunting-source", "Sumber: DTSEN. Desil adalah peringkat kesejahteraan, bukan angka kemiskinan resmi BPS."));
}

function renderFiles(files) {
  $("#latest-files").replaceChildren(...(files.length ? files.map(S.fileItem) : [S.el("li", "helper-text", "Belum ada dokumen.")]));
}

async function initialize() {
  try {
    const data = await S.getJson("/api/kemiskinan/summary");
    renderAnnual(data.annual);
    renderQuarterly(data.quarterly);
    renderBudget(data.budget);
    renderFiles(data.files);
  } catch (error) {
    $("#poverty-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

void initialize();
})();
