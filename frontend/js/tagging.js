"use strict";

// Halaman Tagging (/tagging): pilih tahun, jenis tagging, dan tahapan. Rangkuman, daftar,
// pencarian, dan unduhan ada di komponen bersama tagging-view.js.
const elements = {
  year: document.querySelector("#tagging-year"),
  type: document.querySelector("#tagging-name"),
  stage: document.querySelector("#tagging-stage"),
};

const view = window.PPM.createTaggingView({
  typeLabel: () => elements.type.selectedOptions[0]?.textContent || "",
});
const fetchJson = (url) => window.PPM.fetchJson(url);

function select(stageId, typeCode = elements.type.value) {
  view.setContext({
    year: elements.year.value ? Number(elements.year.value) : null,
    stageId,
    typeCode,
  });
}

async function loadYear(year) {
  view.reset();
  elements.stage.replaceChildren(new Option("Memuat tahapan...", ""));
  elements.type.replaceChildren(new Option("Semua jenis tagging", ""));
  elements.stage.disabled = true;
  elements.type.disabled = true;
  if (!year) {
    select(null, "");
    view.setStatus("Pilih tahun untuk menampilkan daftar.");
    return;
  }
  const requestId = view.state.requestId;
  try {
    const [stageResult, typeResult, subUnitResult] = await Promise.all([
      fetchJson(`/api/tahapan?year=${encodeURIComponent(year)}`),
      fetchJson(`/api/tagging-types?year=${encodeURIComponent(year)}`),
      fetchJson(`/api/sub-units?year=${encodeURIComponent(year)}`),
    ]);
    if (requestId !== view.state.requestId) return;
    elements.stage.replaceChildren(new Option("Pilih tahapan", ""));
    for (const stage of stageResult.tahapan) {
      elements.stage.add(new Option(stage.name, String(stage.id)));
    }
    for (const type of typeResult.tagging_types) {
      elements.type.add(new Option(type.name, String(type.code)));
    }
    elements.stage.disabled = stageResult.tahapan.length === 0;
    elements.type.disabled = typeResult.tagging_types.length === 0;
    view.setSubUnits(subUnitResult.sub_units);
    if (stageResult.default_tahapan_id !== null) {
      elements.stage.value = String(stageResult.default_tahapan_id);
      select(stageResult.default_tahapan_id, "");
      await view.load();
    } else {
      select(null, "");
      view.setStatus("Belum ada tahapan untuk tahun tersebut.", true);
    }
  } catch (error) {
    if (requestId !== view.state.requestId) return;
    view.setStatus(error.message, true);
  }
}

async function initialize() {
  try {
    const result = await fetchJson("/api/years");
    elements.year.replaceChildren(new Option("Pilih tahun", ""));
    for (const year of result.years) {
      elements.year.add(new Option(String(year), String(year)));
    }
    elements.year.disabled = result.years.length === 0;
    const currentYear = new Date().getFullYear();
    const initialYear = result.years.includes(currentYear) ? currentYear : result.years[0];
    if (initialYear !== undefined) {
      elements.year.value = String(initialYear);
      await loadYear(String(initialYear));
    } else {
      view.setStatus("Belum ada data tahun yang tersedia.", true);
    }
  } catch (error) {
    view.setStatus(error.message, true);
  }
}

elements.year.addEventListener("change", () => void loadYear(elements.year.value));
elements.type.addEventListener("change", () => {
  select(elements.stage.value ? Number(elements.stage.value) : null);
  void view.load();
});
elements.stage.addEventListener("change", () => {
  const stageId = elements.stage.value ? Number(elements.stage.value) : null;
  select(stageId);
  if (stageId === null) {
    view.reset();
    view.setStatus("Pilih tahapan untuk menampilkan daftar.");
  } else {
    void view.load();
  }
});

void initialize();
