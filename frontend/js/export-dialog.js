"use strict";

(() => {
// Tingkat rincian unduhan, dari yang paling ringkas ke yang paling rinci.
const LEVELS = [
  ["perangkat_daerah", "SKPD (Perangkat Daerah)"],
  ["sub_unit", "Sub Unit"],
  ["program", "Program"],
  ["kegiatan", "Kegiatan"],
  ["sub_kegiatan", "Sub Kegiatan"],
  ["paket", "Paket/Kelompok"],
  ["rekening", "Rekening Belanja"],
];

// Selesai dengan {sheetMode, level}, atau null bila dibatalkan.
function openDialog({ format, level, extra }) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "export-choice-dialog";
    dialog.setAttribute("aria-labelledby", "export-choice-title");

    const heading = document.createElement("h2");
    heading.id = "export-choice-title";
    heading.textContent = format === "pdf" ? "Cetak laporan PDF" : "Unduh laporan Excel";
    const description = document.createElement("p");
    description.textContent = level ? "Pilih rincian dan susunan laporan." : "Pilih bagaimana laporan disusun.";

    let select = null;
    let field = null;
    if (level) {
      field = document.createElement("label");
      field.className = "export-choice-level";
      field.textContent = "Sampai tingkat ";
      select = document.createElement("select");
      select.className = "select-control";
      for (const [value, label] of LEVELS) select.add(new Option(label, value));
      select.value = level;
      field.append(select);
    }

    const actions = document.createElement("div");
    actions.className = "export-choice-actions";
    const addAction = (label, mode, className) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = className;
      button.textContent = label;
      button.addEventListener("click", () => dialog.close(mode));
      actions.append(button);
      return button;
    };
    if (format === "pdf") {
      addAction("Cetak / PDF", "single", "button button-primary");
    } else {
      addAction("Satu sheet", "single", "button button-secondary");
      const perUnit = addAction("Sheet per Sub Unit", "sub_unit", "button button-primary");
      // Di tingkat SKPD/Sub Unit tiap sheet hanya akan berisi satu baris.
      const update = () => {
        perUnit.hidden = Boolean(select) && ["perangkat_daerah", "sub_unit"].includes(select.value);
      };
      select?.addEventListener("change", update);
      update();
      // Laporan dengan susunan tetap (tidak terpengaruh pilihan tingkat).
      if (extra) addAction(extra, "extra", "button button-secondary export-choice-extra");
    }

    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "export-choice-cancel";
    cancel.textContent = "Batal";
    cancel.addEventListener("click", () => dialog.close(""));

    dialog.append(heading, description, ...(field ? [field] : []), actions, cancel);
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      const sheetMode = dialog.returnValue || null;
      const chosen = select?.value || null;
      dialog.remove();
      resolve(sheetMode ? { sheetMode, level: chosen } : null);
    }, { once: true });
    dialog.showModal();
  });
}

window.chooseExportOptions = openDialog;
window.chooseExportSheetMode = async () => (await openDialog({ format: "excel" }))?.sheetMode || null;
window.exportLevelRank = (level) => LEVELS.findIndex(([value]) => value === level);
})();
