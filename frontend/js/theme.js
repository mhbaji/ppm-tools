// Tema terang/gelap. Dimuat tanpa defer di <head> (disisipkan pages.py) agar tidak berkedip.
// Bawaan mengikuti sistem; pilihan lewat tombol [data-theme-toggle] disimpan di localStorage.
(() => {
  const KEY = "ppm-theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  let stored = null;
  try { stored = localStorage.getItem(KEY); } catch { stored = null; }
  if (stored !== "light" && stored !== "dark") stored = null;

  const current = () => stored || (media && media.matches ? "dark" : "light");

  function syncButtons() {
    const dark = root.dataset.theme === "dark";
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.setAttribute("aria-pressed", String(dark));
      const label = dark ? "Mode terang" : "Mode gelap";
      button.setAttribute("title", label);
      const text = button.querySelector(".theme-label");
      if (text) text.textContent = label;
    }
  }

  function apply(theme) {
    root.dataset.theme = theme;
    syncButtons();
  }

  apply(current());
  media?.addEventListener?.("change", () => { if (!stored) apply(current()); });

  // Cetak/PDF selalu terang.
  window.addEventListener("beforeprint", () => { root.dataset.theme = "light"; });
  window.addEventListener("afterprint", () => apply(current()));

  document.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-theme-toggle]");
    if (!button) return;
    stored = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem(KEY, stored); } catch { /* mode privat: pilihan berlaku sampai halaman ditutup */ }
    apply(stored);
  });
  document.addEventListener("DOMContentLoaded", syncButtons);
})();
