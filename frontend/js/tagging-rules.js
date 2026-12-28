"use strict";

// Tagging dari daftar aturan (sub kegiatan + rekening): Periksa, pilih baris meragukan, Terapkan.
(() => {
const $ = (id) => document.querySelector(`#rules-${id}`);
const elements = {
  form: $("form"), year: $("year"), type: $("type"), file: $("file"),
  check: $("check"), apply: $("apply"), status: $("status"), report: $("report"),
};
const state = { csrfToken: "", report: null, request: 0 };

const fetchJson = (url, options = {}) => window.PPM.fetchJson(url, {
  ...options, csrfToken: state.csrfToken, loginRedirect: true,
});
const number = (value) => PPM.formatNumber(value, { empty: "0" });

function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function setStatus(message, kind = "") {
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", kind === "error");
  elements.status.classList.toggle("is-success", kind === "success");
}

// Pilihan atau file berubah: hasil pemeriksaan lama tidak berlaku lagi.
function reset() {
  state.request += 1;
  state.report = null;
  elements.apply.disabled = true;
  elements.report.hidden = true;
  elements.report.replaceChildren();
  setStatus("");
}

const accepted = () => Array.from(elements.report.querySelectorAll("input:checked"), (box) => box.value);

function confirmationList(items) {
  const list = element("div", "", "rules-confirmations");
  for (const item of items) {
    const label = element("label", "", "rules-confirmation");
    const box = element("input");
    box.type = "checkbox";
    box.value = item.key;
    box.checked = item.accepted;
    // Pilihan berubah: angka harus dihitung ulang sebelum diterapkan.
    box.addEventListener("change", () => {
      elements.apply.disabled = true;
      setStatus("Pilihan berubah. Klik Periksa lagi untuk menghitung ulang.");
    });
    const text = element("span");
    text.append(
      element("strong", `${item.code} ${item.name}`),
      element("span", ` — di file: ${item.file_code} ${item.file_name} (${item.reason}${item.group ? `; ${item.group}` : ""})`),
    );
    label.append(box, text);
    list.append(label);
  }
  return list;
}

function render(report) {
  const done = !report.dry_run;
  const nodes = [element("strong", done ? "Penandaan tersimpan." : "Hasil pemeriksaan. Belum ada data yang diubah.")];
  const list = element("ul");
  const lines = [
    `${number(report.subactivities_matched)} sub kegiatan cocok dari ${number(report.subactivity_rows)} baris (${number(report.subactivities_missing)} tidak ada di anggaran tahun ini).`,
    report.account_rows
      ? `${number(report.account_rows)} baris rekening; ${number(report.accounts_missing)} tidak ada di anggaran tahun ini.`
      : "Lembar Rekening kosong: sub kegiatan ditandai utuh.",
    `${number(report.pairs)} sub kegiatan per sub unit tertandai; ${number(report.pairs_without_account)} dilewati karena tidak punya rekening di daftar.`,
    `${number(report.replaced)} penandaan lama ${done ? "diganti" : "akan diganti"} dengan ${number(report.taggings)} penandaan baru.`,
  ];
  if (report.strategies.length) lines.push(`Sub tagging dari strategi: ${report.strategies.join("; ")}.`);
  for (const stage of report.stages) lines.push(`Pagu tertandai — ${stage.name}: Rp ${number(stage.budget)}`);
  list.append(...lines.map((line) => element("li", line)));
  nodes.push(list);
  if (report.basic_units.length) {
    const details = element("details");
    details.append(element("summary", `Rekening Layanan Dasar berlaku pada ${report.basic_units.length} sub unit`),
      element("p", report.basic_units.join(", ")));
    nodes.push(details);
  }
  if (report.confirmations.length && !done) {
    nodes.push(
      element("p", `${report.confirmations.length} baris tidak cocok penuh antara kode dan nama. Centang yang ingin ditandai, lalu Periksa lagi.`, "is-warning"),
      confirmationList(report.confirmations),
    );
  }
  elements.report.className = `stunting-report ${report.taggings ? "is-success" : "is-error"}`;
  elements.report.replaceChildren(...nodes);
  elements.report.hidden = false;
}

async function send(dryRun) {
  const file = elements.file.files[0];
  if (!file || !elements.year.value || !elements.type.value) {
    setStatus("Pilih tahun, jenis tagging, dan file Excel terlebih dahulu.", "error");
    return;
  }
  if (!dryRun && !window.confirm(
    `Ganti ${state.report.replaced} penandaan "${elements.type.selectedOptions[0].textContent}" tahun ${elements.year.value} `
    + `dengan ${state.report.taggings} penandaan dari file ini?\n\nPenandaan manual pada jenis tagging ini ikut terganti.`,
  )) return;
  const chosen = accepted();
  const request = ++state.request;
  const data = new FormData();
  data.append("file", file);
  data.append("year", elements.year.value);
  data.append("tagging_code", elements.type.value);
  data.append("dry_run", dryRun ? "1" : "0");
  data.append("accepted", JSON.stringify(chosen));
  elements.check.disabled = true;
  elements.apply.disabled = true;
  setStatus(dryRun ? "Memeriksa file..." : "Menyimpan penandaan...");
  try {
    const report = await fetchJson("/api/admin/tagging-rules/import", { method: "POST", body: data });
    if (request !== state.request) return;
    state.report = report;
    setStatus("");
    render(report);
    elements.apply.disabled = !dryRun || report.taggings === 0;
    if (!dryRun) {
      elements.file.value = "";
      document.dispatchEvent(new CustomEvent("tagging:changed", { detail: "rules" }));
    }
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.check.disabled = false;
  }
}

async function loadTypes() {
  reset();
  const year = elements.year.value;
  elements.type.replaceChildren(new Option("Pilih jenis tagging", ""));
  elements.type.disabled = true;
  if (!year) return;
  try {
    const result = await fetchJson(`/api/admin/tagging-types?year=${encodeURIComponent(year)}`);
    if (year !== elements.year.value) return;
    for (const item of result.tagging_types) elements.type.add(new Option(item.name, String(item.code)));
    elements.type.disabled = result.tagging_types.length === 0;
    if (!result.tagging_types.length) {
      setStatus(`Belum ada jenis tagging tahun ${year}. Buat dulu di menu Tahapan dan Jenis Tagging.`, "error");
    }
  } catch (error) {
    setStatus(error.message, "error");
  }
}

async function initialize() {
  try {
    const auth = await fetchJson("/api/auth/session");
    if (!auth.authenticated) return;
    state.csrfToken = auth.csrf_token;
    const years = (await fetchJson("/api/years")).years;
    const current = new Date().getFullYear();
    elements.year.replaceChildren(...years.map((year) => new Option(String(year), String(year))));
    elements.year.value = String(years.includes(current) ? current : years[0] ?? "");
    elements.year.disabled = years.length === 0;
    await loadTypes();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

elements.year.addEventListener("change", () => void loadTypes());
elements.type.addEventListener("change", reset);
elements.file.addEventListener("change", reset);
elements.form.addEventListener("submit", (event) => {
  event.preventDefault();
  void send(true);
});
elements.apply.addEventListener("click", () => void send(false));
void initialize();
})();
