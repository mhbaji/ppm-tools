"use strict";

// Dashboard stunting publik (/stunting): ringkasan bulan terakhir, tren, kelurahan tertinggi,
// anggaran, data semesteran, dan dokumen terbaru.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);

function card(label, value, notes = [], primary = false) {
  const node = S.el("article", `stunting-card${primary ? " is-primary" : ""}`);
  node.append(S.el("span", "stunting-card-label", label), S.el("strong", "stunting-card-value", value));
  for (const note of notes.filter(Boolean)) {
    const line = S.el("span", "stunting-card-note");
    line.append(typeof note === "string" ? document.createTextNode(note) : note);
    node.append(line);
  }
  return node;
}

function targetValue(entry, unit) {
  if (!entry) return "–";
  if (entry.value != null) return `${S.num(entry.value)}${unit === "%" || unit === "persen" ? "%" : unit ? ` ${unit}` : ""}`;
  return entry.text || "–";
}

// Kartu target tahunan dari dokumen tematik "Stunting" (Indikator Pembangunan). Sumbernya survei, bukan e-PPGBM.
function targetCard(info) {
  if (!info || !info.target) return null;
  const node = card(`Target ${info.year}: ${info.indicator}`, targetValue(info.target, info.unit), [
    info.achievement ? `Capaian ${info.achievement.year}: ${targetValue(info.achievement, info.unit)}${info.achievement.note ? ` (${info.achievement.note})` : ""}` : "Capaian belum diisi",
  ]);
  node.classList.add("is-target");
  const link = S.el("a", "stunting-card-note", `${info.document.name} →`);
  link.href = `/indikator?tagging=${encodeURIComponent(info.document.code)}&tahun=all`;
  node.append(link);
  return node;
}

function renderLatest(latest, target = null) {
  const status = $("#stunting-status");
  if (!latest) {
    status.textContent = "Belum ada data status gizi bulanan yang dipublikasikan.";
    $("#stunting-cards").replaceChildren(
      S.el("p", "stunting-empty-box", "Data bulanan akan tampil setelah diunggah admin."),
      ...[targetCard(target)].filter(Boolean),
    );
    return;
  }
  const report = latest.report;
  status.replaceChildren(
    S.el("span", "", `Data s.d. ${report.period_label}`),
    ...(report.data_pulled_at ? [S.el("span", "", `ditarik ${report.data_pulled_at.replace(" ", " pukul ")}`)] : []),
    S.statusBadge(report.status),
  );
  const derived = latest.total.derived;
  const previous = latest.previous?.derived;
  const lastYear = latest.last_year?.derived;
  const stunting = derived.stunting;
  $("#stunting-cards").replaceChildren(
    card("Prevalensi stunting baduta", S.pct(stunting.percent), [
      previous && S.delta(stunting.percent, previous.stunting.percent, latest.previous.label),
      lastYear && S.delta(stunting.percent, lastYear.stunting.percent, latest.last_year.label),
    ], true),
    card("Baduta stunting", S.num(stunting.count), [`dari ${S.num(stunting.denominator)} baduta diukur`]),
    card("Cakupan penimbangan (D/S)", S.pct(derived.coverage.percent), [`${S.num(derived.coverage.count)} dari ${S.num(derived.coverage.denominator)} sasaran`]),
    card("Underweight", S.pct(derived.underweight.percent), [`${S.num(derived.underweight.count)} baduta`,
      previous && S.delta(derived.underweight.percent, previous.underweight.percent, latest.previous.label)]),
    card("Wasting", S.pct(derived.wasting.percent), [`${S.num(derived.wasting.count)} baduta`,
      previous && S.delta(derived.wasting.percent, previous.wasting.percent, latest.previous.label)]),
    card("Gizi buruk (BB/TB)", S.pct(derived.severe_wasting.percent), [`${S.num(derived.severe_wasting.count)} baduta`]),
    ...[targetCard(target)].filter(Boolean),
  );
  const top = latest.top_villages;
  $("#top-villages").replaceChildren(
    top.length
      ? S.bars(top.map((row) => ({
        name: row.name,
        sub: row.district ? `Kec. ${row.district}` : "",
        value: row.derived.stunting.percent,
        display: `${S.pct(row.derived.stunting.percent)} (${S.num(row.derived.stunting.count)})`,
      })))
      : S.el("p", "helper-text", "Belum ada data kelurahan."),
  );
  $("#top-link").href = `/stunting/statistik?tab=bulanan&year=${report.year}&month=${report.period}&level=village&sort=stunting`;
}

function renderTrend(points) {
  const box = $("#trend-chart");
  if (!points.length) {
    box.replaceChildren(S.el("p", "helper-text", "Belum ada data bulanan."));
    return;
  }
  box.replaceChildren(S.lineChart(
    points.map((point) => ({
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
    { title: "Tren prevalensi stunting, underweight, dan wasting baduta per bulan" },
  ));
  $("#trend-source").textContent = S.SOURCE_NOTE;
}

function renderBudget(budget) {
  const box = $("#budget-summary");
  if (!budget) {
    box.replaceChildren(S.el("p", "stunting-empty-box",
      "Belum ada sub kegiatan yang ditandai Stunting. Angka anggaran tampil setelah tagging sub kegiatan diisi."));
    return;
  }
  const cards = S.el("div", "stunting-cards");
  cards.append(
    card(`Pagu stunting ${budget.year}`, S.rupiah(budget.total, true), [budget.stage]),
    card("Sub kegiatan", S.num(budget.subactivity_count), ["bertanda stunting"]),
  );
  box.replaceChildren(cards);
}

function renderSemester(semester, thematic) {
  const box = $("#semester-summary");
  const nodes = [];
  if (semester) {
    const text = S.el("p", "");
    text.append(
      S.el("strong", "", `Semester ${semester.semester} ${semester.year}`),
      document.createTextNode(` · ${semester.sources.length} dari 3 form Aksi Konvergensi tersedia (sasaran, pendukung, capaian layanan).`),
    );
    const link = S.el("a", "", "Lihat capaian layanan →");
    link.href = `/stunting/statistik?tab=semester&period=${semester.year}-${semester.semester}&source=bangda_services`;
    nodes.push(text, link);
  } else {
    nodes.push(S.el("p", "helper-text", "Belum ada data semesteran."));
  }
  if (thematic) {
    const line = S.el("p", "stunting-stack");
    const link = S.el("a", "", `Indikator tematik: ${thematic.name} (${thematic.year_start}–${thematic.year_end}) →`);
    link.href = `/indikator?tagging=${encodeURIComponent(thematic.code)}&tahun=all`;
    line.append(link);
    nodes.push(line);
  }
  box.replaceChildren(...nodes);
}

function renderFiles(files) {
  const list = $("#latest-files");
  list.replaceChildren(...(files.length ? files.map(S.fileItem) : [S.el("li", "helper-text", "Belum ada dokumen.")]));
}

async function initialize() {
  try {
    const data = await S.getJson("/api/stunting/summary");
    renderLatest(data.latest, data.thematic_target);
    renderTrend(data.trend);
    renderBudget(data.budget);
    renderSemester(data.semester, data.thematic);
    renderFiles(data.files);
  } catch (error) {
    $("#stunting-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

void initialize();
})();
