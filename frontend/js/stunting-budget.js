"use strict";

// Anggaran tematik publik (/stunting/anggaran, /kemiskinan/anggaran): sub kegiatan bertanda modul
// pada tahapan Penetapan APBD (tahun dipilih server). Rangkuman dan daftar memakai komponen
// bersama tagging-view.js, sama dengan halaman Tagging.
(() => {
const S = window.Stunting;
const $ = (selector) => document.querySelector(selector);
const NAME = S.module.label;

const EMPTY = {
  no_budget: () => "Belum ada data anggaran APBD.",
  no_penetapan: () => `Belum ada tahapan "Penetapan APBD" pada data anggaran, jadi anggaran ${NAME} belum dapat ditampilkan.`,
  no_tagging_type: (data) => `Belum ada jenis tagging ${NAME} untuk tahun ${data.year}.`,
  no_tagged_subactivity: (data) => `Belum ada sub kegiatan yang ditandai "${data.tagging?.name}" pada ${data.stage} ${data.year}.`,
};

function showEmpty(data) {
  const reason = (EMPTY[data.reason] || EMPTY.no_penetapan)(data);
  $("#budget-status").textContent = reason;
  $("#budget-empty").textContent = `${reason} Angka tampil setelah admin mengisi tagging sub kegiatan.`;
  $("#budget-empty").hidden = false;
  $("#budget-content").hidden = true;
}

async function initialize() {
  try {
    const data = await S.getJson(`${S.module.api}/budget`);
    if (data.reason !== "ok") {
      showEmpty(data);
      return;
    }
    $("#budget-empty").hidden = true;
    $("#budget-content").hidden = false;
    $("#budget-status").replaceChildren(
      S.el("span", "", `${data.stage} ${data.year}`),
      S.el("span", "", `Jenis tagging: ${data.tagging.name}`),
    );
    $("#budget-departments").replaceChildren(S.bars(data.departments.map((item) => ({
      name: item.name,
      sub: `${item.subactivity_count} sub kegiatan`,
      value: item.total,
      display: S.rupiah(item.total, true),
    })), { cls: "is-budget" }));

    const view = window.PPM.createTaggingView({
      typeLabel: () => data.tagging.name,
      exportName: `anggaran-${NAME.toLowerCase()}`,
      exportTitle: `Anggaran ${NAME}`,
    });
    view.setContext({ year: data.year, stageId: data.stage_id, typeCode: String(data.tagging.code) });
    const subUnits = await window.PPM.fetchJson(`/api/sub-units?year=${encodeURIComponent(data.year)}`);
    view.setSubUnits(subUnits.sub_units);
    await view.load();
  } catch (error) {
    $("#budget-status").textContent = `Data tidak dapat dimuat: ${error.message}`;
  }
}

void initialize();
})();
