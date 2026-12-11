"use strict";

// Kartu "Data Stunting" di Dashboard (/): isi angka terbaru dari /api/stunting/summary.
// Bila data belum ada atau API gagal, kartu tetap tampil tanpa angka.
(() => {
  const box = document.getElementById("stunting-promo-stats");
  if (!box) return;
  const percent = (value) => `${new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)}%`;

  function stat(value, label) {
    const node = document.createElement("span");
    node.className = "stunting-promo-stat";
    const strong = document.createElement("strong");
    strong.textContent = value;
    const text = document.createElement("span");
    text.textContent = label;
    node.append(strong, text);
    return node;
  }

  fetch("/api/stunting/summary", { headers: { Accept: "application/json" } })
    .then((response) => (response.ok ? response.json() : null))
    .then((data) => {
      const latest = data && data.latest;
      if (!latest || !latest.total) return;
      const derived = latest.total.derived;
      const items = [];
      if (derived.stunting.percent != null) {
        items.push(stat(percent(derived.stunting.percent), `stunting baduta, ${latest.report.period_label}`));
      }
      if (derived.coverage.percent != null) {
        items.push(stat(percent(derived.coverage.percent), "cakupan penimbangan"));
      }
      if (!items.length) return;
      box.replaceChildren(...items);
      box.hidden = false;
    })
    .catch(() => {});
})();
