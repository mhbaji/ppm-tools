"use strict";

// Tab Triwulanan statistik kemiskinan (rekap DTSEN): rangkuman, komposisi desil, tren jumlah dan
// tiap desil, perbandingan wilayah, dan tabel rinci. Wilayah: kota, kecamatan, atau kelurahan.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const UNITS = { households: "keluarga", persons: "individu" };
const state = { data: null, loading: false };
const percent = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 1 });

const value = (values, code, unit) => values?.[`dtsen_${code}_${unit}`] || 0;
const lowest = (values, unit) => [1, 2, 3, 4].reduce((sum, n) => sum + value(values, `d${n}`, unit), 0);
const share = (part, total) => (total ? (part / total) * 100 : 0);
const pctText = (part, total) => `${percent.format(share(part, total))}%`;
const unit = () => $("#quarterly-unit").value;
const shortLabel = (label) => label.replace("Triwulan", "TW");

/** Angka satu wilayah ("kota", "kec:Nama", "kel:Nama") pada satu periode; null bila tidak ada. */
function areaValues(period, key) {
  if (key === "kota") return period.total;
  const [kind, name] = [key.slice(0, 3), key.slice(4)];
  if (kind === "kec") return period.districts.find((item) => item.name === name)?.values || null;
  for (const district of period.districts) {
    const village = district.villages.find((item) => item.name === name);
    if (village) return village.values;
  }
  return null;
}

function areaName(key) {
  if (key === "kota") return "Kota Tegal";
  return `${key.startsWith("kec") ? "Kecamatan" : "Kelurahan"} ${key.slice(4)}`;
}

/** Posisi periode terpilih pada tren, dan periode berdata sebelumnya (bila ada). */
function periods() {
  const data = state.data;
  const index = data.trend.findIndex((item) => item.year === data.year && item.quarter === data.quarter);
  return { current: data.trend[index], previous: data.trend[index - 1] || null };
}

/** "naik 120 (1,5%)" — netral: perubahan data DTSEN belum tentu berarti membaik/memburuk. */
function changeText(now, before) {
  const diff = now - before;
  if (!diff) return "tetap";
  return `${diff > 0 ? "naik" : "turun"} ${S.num(Math.abs(diff))}${before ? ` (${pctText(Math.abs(diff), before)})` : ""}`;
}

function card(label, count, note, change, primary = false) {
  const node = S.el("article", `stunting-card${primary ? " is-primary" : ""}`);
  node.append(S.el("span", "stunting-card-label", label), S.el("strong", "stunting-card-value", S.num(count)),
    S.el("span", "stunting-card-note", note));
  if (change) node.append(S.el("span", "stunting-card-note", change));
  return node;
}

function renderSummary(key) {
  const { current, previous } = periods();
  const now = areaValues(current, key);
  const before = previous ? areaValues(previous, key) : null;
  const u = unit();
  const word = UNITS[u];
  const total = value(now, "total", u);
  const since = (read) => (before ? `${changeText(read(now), read(before))} dari ${shortLabel(previous.label)}` : "");
  const d1 = value(now, "d1", u);
  const low = lowest(now, u);

  const cards = S.el("div", "stunting-cards");
  cards.append(
    card("Jumlah keluarga", value(now, "total", "households"), "terdata di DTSEN", since((v) => value(v, "total", "households"))),
    card("Jumlah individu", value(now, "total", "persons"),
      `rata-rata ${percent.format(value(now, "total", "households") ? value(now, "total", "persons") / value(now, "total", "households") : 0)} orang per keluarga`,
      since((v) => value(v, "total", "persons"))),
    card(`Desil 1 (${word})`, d1, `${pctText(d1, total)} dari yang terdata`, since((v) => value(v, "d1", u)), true),
    card(`Desil 1–4 (${word})`, low, `${pctText(low, total)} dari yang terdata`, since((v) => lowest(v, u))),
  );

  const points = S.el("ul", "stunting-summary-list");
  const add = (text) => points.append(S.el("li", "", text));
  add(`Di ${areaName(key)}, sekitar ${Math.round(share(low, total) / 10)} dari 10 ${word} berada pada Desil 1–4 (40% kesejahteraan terbawah secara nasional).`);
  add(`Desil 6–10 mencakup ${pctText(value(now, "d6_10", u), total)}, dan ${pctText(value(now, "unranked", u), total)} belum diperingkat.`);
  const children = key === "kota"
    ? current.districts.flatMap((district) => district.villages)
    : key.startsWith("kec") ? current.districts.find((item) => item.name === key.slice(4))?.villages || [] : [];
  if (children.length) {
    const most = [...children].sort((a, b) => value(b.values, "d1", u) - value(a.values, "d1", u))[0];
    const ratio = (item) => share(lowest(item.values, u), value(item.values, "total", u));
    const densest = [...children].sort((a, b) => ratio(b) - ratio(a))[0];
    add(`Desil 1 terbanyak ada di Kelurahan ${most.name} (${S.num(value(most.values, "d1", u))} ${word}).`);
    add(`Porsi Desil 1–4 tertinggi ada di Kelurahan ${densest.name} (${percent.format(ratio(densest))}% dari ${word} terdata di sana).`);
  }
  add(before
    ? `Dibanding ${previous.label}, jumlah ${word} Desil 1 ${changeText(d1, value(before, "d1", u))} dan Desil 1–4 ${changeText(low, lowest(before, u))}.`
    : "Perbandingan antar triwulan tampil setelah ada data triwulan berikutnya.");
  $("#quarterly-summary-box").replaceChildren(cards, points);
}

function renderComposition(key) {
  const { current } = periods();
  const now = areaValues(current, key);
  const u = unit();
  const total = value(now, "total", u);
  const groups = state.data.groups.filter((group) => group.code !== "inactive");
  $("#quarterly-composition").replaceChildren(
    S.bars(groups.map((group) => ({
      name: group.name,
      value: value(now, group.code, u),
      display: `${S.num(value(now, group.code, u))} · ${pctText(value(now, group.code, u), total)}`,
    }))),
    S.el("p", "helper-text", `Total ${S.num(total)} ${UNITS[u]}. Di luar itu ada ${S.num(value(now, "inactive", u))} ${UNITS[u]} berstatus nonaktif.`),
  );
}

function trendChart(title, key, read, width = 370) {
  const section = S.el("section", "stunting-trend-item");
  const points = state.data.trend.map((item) => {
    const values = areaValues(item, key);
    return { label: shortLabel(item.label), values: { value: values ? read(values) : null } };
  });
  section.append(S.el("h4", "", title), S.lineChart(points, [{ key: "value", label: title, cls: "stunting" }], {
    title: `${title} ${areaName(key)} per triwulan`,
    format: S.num,
    axisFormat: (n) => (n >= 10000 ? `${S.num(Math.round(n / 1000))} rb` : S.num(Math.round(n))),
    height: 180, minWidth: width, step: 80, left: 52, right: 58, compact: true,
  }));
  return section;
}

function renderTrend(key) {
  const u = unit();
  $("#quarterly-trend-note").textContent = state.data.trend.length < 2
    ? "Baru ada satu triwulan, jadi grafik berupa satu titik. Garis tren terbentuk setelah triwulan berikutnya diunggah."
    : "Perubahan antar triwulan juga bisa berasal dari pemutakhiran dan pemeringkatan ulang data, bukan hanya perubahan kesejahteraan.";
  $("#quarterly-trend-total").replaceChildren(
    trendChart("Jumlah keluarga", key, (v) => value(v, "total", "households"), 560),
    trendChart("Jumlah individu", key, (v) => value(v, "total", "persons"), 560),
  );
  $("#quarterly-trend-desil").replaceChildren(
    ...state.data.groups.map((group) => trendChart(group.name, key, (v) => value(v, group.code, u))));
  const columns = [{ code: "total", name: "Jumlah" }, ...state.data.groups];
  $("#quarterly-trend-table").replaceChildren(table(
    "Periode",
    columns,
    state.data.trend.map((item) => ({ name: item.label, values: areaValues(item, key) })),
    u,
  ));
}

function table(first, columns, rows, u) {
  const node = S.el("table", "stunting-table");
  const head = S.el("tr");
  head.append(S.el("th", "sticky-col", first), ...columns.map((column) => S.el("th", "num", column.name)));
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  for (const row of rows) {
    const line = S.el("tr", row.heading ? "is-subtotal" : "");
    line.append(S.el("td", "sticky-col", row.name),
      ...columns.map((column) => S.el("td", "num", row.values ? S.num(value(row.values, column.code, u)) : "–")));
    body.append(line);
  }
  node.append(thead, body);
  return node;
}

function renderComparison() {
  const { current, previous } = periods();
  const u = unit();
  const measure = $("#compare-measure").value;
  const level = $("#compare-level").value;
  const read = (values) => (measure === "low" ? lowest(values, u) : value(values, measure, u));
  const items = level === "kec" ? current.districts : current.districts.flatMap((district) => district.villages);
  const bars = items.map((item) => {
    const count = read(item.values);
    const ratio = share(count, value(item.values, "total", u));
    const before = previous ? areaValues(previous, `${level}:${item.name}`) : null;
    return {
      name: item.name,
      sub: before ? changeText(count, read(before)) : "",
      value: measure === "total" ? count : ratio,
      display: measure === "total" ? S.num(count) : `${percent.format(ratio)}% · ${S.num(count)}`,
    };
  }).sort((a, b) => b.value - a.value);
  $("#quarterly-compare").replaceChildren(S.bars(bars));
}

function renderDetail() {
  const { current } = periods();
  const columns = [{ code: "total", name: "Jumlah" }, ...state.data.groups];
  const rows = [];
  for (const district of current.districts) {
    rows.push({ name: `Kec. ${district.name}`, values: district.values, heading: true },
      ...district.villages.map((village) => ({ name: village.name, values: village.values })));
  }
  rows.push({ name: "Kota Tegal", values: current.total, heading: true });
  $("#quarterly-table").replaceChildren(table("Wilayah", columns, rows, unit()));
  $("#quarterly-excel").href = `/api/kemiskinan/quarterly?year=${state.data.year}&quarter=${state.data.quarter}&format=excel`;
}

function fillAreas() {
  const select = $("#quarterly-area");
  const chosen = select.value || S.params().get("wilayah") || "kota";
  const { current } = periods();
  const group = (label, options) => {
    const node = S.el("optgroup");
    node.label = label;
    node.append(...options);
    return node;
  };
  select.replaceChildren(
    S.option("kota", "Seluruh Kota Tegal"),
    group("Kecamatan", current.districts.map((item) => S.option(`kec:${item.name}`, item.name))),
    group("Kelurahan", current.districts.flatMap((district) =>
      district.villages.map((item) => S.option(`kel:${item.name}`, item.name)))),
  );
  select.value = chosen;
  if (!select.value) select.value = "kota";
}

function render() {
  const key = $("#quarterly-area").value;
  for (const node of document.querySelectorAll("[data-area-name]")) node.textContent = areaName(key);
  S.setParams({ tab: "triwulanan", wilayah: key === "kota" ? "" : key });
  renderSummary(key);
  renderComposition(key);
  renderTrend(key);
  renderComparison();
  renderDetail();
}

function showMessage(text) {
  const status = $("#quarterly-status");
  status.hidden = !text;
  status.textContent = text;
  $("#quarterly-content").hidden = Boolean(text);
}

async function load(query = "") {
  if (state.loading) return;
  state.loading = true;
  try {
    if (!query) {
      const options = await S.getJson("/api/kemiskinan/options");
      if (!options.quarterly.ready) {
        showMessage("Rekap triwulanan per kelurahan belum tersedia. Data akan tampil setelah rekap diunggah admin.");
        return;
      }
    }
    state.data = await S.getJson(`/api/kemiskinan/quarterly${query}`);
    $("#quarterly-period").replaceChildren(...state.data.periods.map((item) => S.option(
      `?year=${item.year}&quarter=${item.quarter}`, item.label,
      item.year === state.data.year && item.quarter === state.data.quarter)));
    fillAreas();
    showMessage("");
    render();
  } catch (error) {
    showMessage(`Data tidak dapat dimuat: ${error.message}`);
  } finally {
    state.loading = false;
  }
}

$("#quarterly-period").addEventListener("change", (event) => void load(event.target.value));
$("#quarterly-unit").addEventListener("change", render);
$("#quarterly-area").addEventListener("change", render);
$("#compare-measure").addEventListener("change", renderComparison);
$("#compare-level").addEventListener("change", renderComparison);

window.PovertyQuarterly = { show: () => { if (!state.data) void load(); } };
})();
