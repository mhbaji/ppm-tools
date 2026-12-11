"use strict";

// Anggaran tematik publik (/stunting/anggaran, /kemiskinan/anggaran): ringkasan dari tagging sub kegiatan.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const NAME = S.module.label;
const LOWER = NAME.toLowerCase();

function card(label, value, note = "", primary = false) {
  const node = S.el("article", `stunting-card${primary ? " is-primary" : ""}`);
  node.append(S.el("span", "stunting-card-label", label), S.el("strong", "stunting-card-value", value));
  if (note) node.append(S.el("span", "stunting-card-note", note));
  return node;
}

function renderTable(data) {
  if (!data.rows.length) {
    $("#budget-table").replaceChildren();
    return;
  }
  const table = S.el("table", "stunting-table");
  const head = S.el("tr");
  for (const [label, cls] of [["Program / Sub kegiatan", "sticky-col"], ["Perangkat daerah / sub unit", ""], ["Pagu", "num"]]) {
    head.append(S.el("th", cls, label));
  }
  const thead = S.el("thead");
  thead.append(head);
  const body = S.el("tbody");
  const programs = new Map(data.programs.map((program) => [program.code, program]));
  let current = null;
  for (const row of [...data.rows].sort((a, b) => a.program_code.localeCompare(b.program_code) || a.subactivity_code.localeCompare(b.subactivity_code))) {
    if (row.program_code !== current) {
      current = row.program_code;
      const group = S.el("tr", "group-row");
      const name = S.el("th", "", `${row.program_code} ${row.program}`);
      name.colSpan = 2;
      group.append(name, S.el("th", "num", S.rupiah(programs.get(current)?.total)));
      body.append(group);
    }
    const tr = S.el("tr");
    const name = S.el("td", "sticky-col");
    name.append(S.el("span", "pct", row.subactivity_code), document.createTextNode(row.subactivity));
    tr.append(name, S.el("td", "", row.unit === row.department ? row.department : `${row.department} – ${row.unit}`), S.el("td", "num", S.rupiah(row.budget)));
    body.append(tr);
  }
  const foot = S.el("tfoot");
  const total = S.el("tr");
  const label = S.el("td", "", "Total");
  label.colSpan = 2;
  total.append(label, S.el("td", "num", S.rupiah(data.total)));
  foot.append(total);
  table.append(thead, body, foot);
  $("#budget-table").replaceChildren(table);
}

async function load(stageId = "") {
  const year = $("#budget-year").value;
  $("#budget-status").textContent = "Memuat data...";
  try {
    const data = await S.getJson(`${S.module.api}/budget?year=${year}${stageId ? `&stage_id=${stageId}` : ""}`);
    $("#budget-stage").replaceChildren(...data.stages.map((stage) => S.option(stage.id, stage.name, stage.id === data.stage_id)));
    $("#budget-stage").disabled = !data.stages.length;
    S.setParams({ year, stage: stageId });
    const stageName = data.stages.find((stage) => stage.id === data.stage_id)?.name || "";
    if (!data.tagging || !data.rows.length) {
      const reason = !data.stages.length
        ? `Belum ada data anggaran untuk tahun ${year}.`
        : !data.tagging
          ? `Belum ada jenis tagging ${NAME} untuk tahun ${year}.`
          : `Belum ada sub kegiatan yang ditandai "${data.tagging.name}" pada ${stageName}.`;
      $("#budget-status").textContent = reason;
      $("#budget-cards").replaceChildren(S.el("p", "stunting-empty-box", `${reason} Angka tampil setelah admin mengisi tagging sub kegiatan.`));
      $("#budget-departments").replaceChildren();
      $("#budget-table").replaceChildren();
      $("#budget-excel").setAttribute("aria-disabled", "true");
      $("#budget-excel").removeAttribute("href");
    } else {
      $("#budget-status").replaceChildren(
        S.el("span", "", `${stageName} ${year}`),
        S.el("span", "", `Jenis tagging: ${data.tagging.name}`),
      );
      $("#budget-cards").replaceChildren(
        card(`Total pagu ${LOWER}`, S.rupiah(data.total, true), S.rupiah(data.total), true),
        card("Porsi dari total APBD", S.pct(data.share_percent), `dari ${S.rupiah(data.total_budget_all, true)}`),
        card("Sub kegiatan", S.num(data.subactivity_count)),
        card("Perangkat daerah", S.num(data.departments.length)),
        card("Program", S.num(data.programs.length)),
      );
      $("#budget-departments").replaceChildren(S.bars(data.departments.map((item) => ({
        name: item.name,
        sub: `${item.subactivity_count} sub kegiatan`,
        value: item.total,
        display: S.rupiah(item.total, true),
      })), { cls: "is-budget" }));
      $("#budget-excel").href = `${S.module.api}/budget?year=${year}&stage_id=${data.stage_id}&format=excel`;
      $("#budget-excel").removeAttribute("aria-disabled");
      renderTable(data);
    }
    $("#budget-tagging-link").href = `/tagging?year=${year}`;
    $("#budget-series").replaceChildren(data.series.length
      ? S.bars(data.series.map((item) => ({
        name: String(item.year),
        sub: item.stage,
        value: item.total,
        display: S.rupiah(item.total, true),
      })), { cls: "is-budget" })
      : S.el("p", "helper-text", "Belum ada data antar tahun."));
  } catch (error) {
    $("#budget-status").textContent = error.message;
  }
}

async function initialize() {
  try {
    const data = await S.getJson(`${S.module.api}/budget`);
    const params = S.params();
    const years = data.years || [];
    if (!years.length) {
      $("#budget-status").textContent = "Belum ada data anggaran.";
      return;
    }
    const year = years.map(String).includes(params.get("year")) ? params.get("year") : String(data.year);
    $("#budget-year").replaceChildren(...years.map((item) => S.option(item, item, String(item) === year)));
    $("#budget-year").addEventListener("change", () => void load());
    $("#budget-stage").addEventListener("change", () => void load($("#budget-stage").value));
    $("#budget-filters").addEventListener("submit", (event) => event.preventDefault());
    await load(params.get("stage") || "");
  } catch (error) {
    $("#budget-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

void initialize();
})();
