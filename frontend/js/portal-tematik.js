"use strict";

// Kartu "Data Stunting" dan "Data Kemiskinan" di Dashboard (/): isi angka terbaru dari
// /api/stunting/summary dan /api/kemiskinan/summary. Bila data belum ada atau API gagal,
// kartu tetap tampil tanpa angka.
(() => {
  const decimal = (value) => new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
  const percent = (value) => `${decimal(value)}%`;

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

  function fill(boxId, url, build) {
    const box = document.getElementById(boxId);
    if (!box) return;
    fetch(url, { headers: { Accept: "application/json" } })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        const items = data ? build(data) : [];
        if (!items.length) return;
        box.replaceChildren(...items);
        box.hidden = false;
      })
      .catch(() => {});
  }

  fill("stunting-promo-stats", "/api/stunting/summary", (data) => {
    const latest = data.latest;
    if (!latest || !latest.total) return [];
    const derived = latest.total.derived;
    const items = [];
    if (derived.stunting.percent != null) {
      items.push(stat(percent(derived.stunting.percent), `stunting baduta, ${latest.report.period_label}`));
    }
    if (derived.coverage.percent != null) {
      items.push(stat(percent(derived.coverage.percent), "cakupan penimbangan"));
    }
    return items;
  });

  fill("poverty-promo-stats", "/api/kemiskinan/summary", (data) => {
    const cards = (data.annual && data.annual.cards) || [];
    const byCode = (code) => cards.find((card) => card.code === code && card.value != null);
    const items = [];
    const rate = byCode("KMS-01");
    if (rate) items.push(stat(percent(rate.value), `penduduk miskin, ${rate.year}`));
    const count = byCode("KMS-02");
    if (count) items.push(stat(`${decimal(count.value)} rb`, `jiwa penduduk miskin, ${count.year}`));
    return items;
  });
})();
