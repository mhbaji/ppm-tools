"use strict";

// Data dukung tematik publik (/stunting/data-dukung, /kemiskinan/data-dukung): daftar file publik, bisa diunduh.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
let timer = 0;

async function load(firstLoad = false) {
  const year = $("#files-year").value;
  const group = $("#files-group").value;
  const search = $("#files-search").value.trim();
  S.setParams({ year, jenis: group, q: search });
  const query = new URLSearchParams();
  if (year) query.set("year", year);
  if (group) query.set("group", group);
  if (search) query.set("q", search);
  $("#files-status").textContent = "Memuat data...";
  try {
    const data = await S.getJson(`${S.module.api}/files?${query}`);
    if (firstLoad) {
      const selected = S.params().get("year") || "";
      $("#files-year").replaceChildren(
        S.option("", "Semua tahun"),
        ...data.years.map((item) => S.option(item, item, String(item) === selected)),
      );
    }
    $("#files-status").textContent = data.total ? `${data.total} file` : "Tidak ada file untuk pilihan ini.";
    $("#files-groups").replaceChildren(...data.groups.filter((item) => item.items.length).map((item) => {
      const section = S.el("section", "stunting-file-group");
      const heading = S.el("h2", "", `${item.name} (${item.items.length})`);
      const list = S.el("ul", "stunting-file-list");
      list.append(...item.items.map(S.fileItem));
      section.append(heading, list);
      return section;
    }));
  } catch (error) {
    $("#files-status").textContent = error.message;
  }
}

function initialize() {
  const params = S.params();
  $("#files-group").value = ["monthly", "semester", "document"].includes(params.get("jenis")) ? params.get("jenis") : "";
  $("#files-search").value = params.get("q") || "";
  $("#files-year").addEventListener("change", () => void load());
  $("#files-group").addEventListener("change", () => void load());
  $("#files-search").addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => void load(), 300);
  });
  $("#files-filters").addEventListener("submit", (event) => { event.preventDefault(); void load(); });
  void load(true);
}

initialize();
})();
