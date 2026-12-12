"use strict";

// Helper bersama semua halaman. Diekspos lewat window.PPM agar tidak bentrok
// dengan nama lokal di skrip halaman. Muat sebelum skrip halaman (defer, urutan dokumen).
(function () {
  const ppm = window.PPM || {};

  /**
   * fetch + parse JSON dengan penanganan error seragam.
   * Opsi = opsi fetch biasa, ditambah:
   *  - csrfToken: dikirim sebagai header X-CSRF-Token untuk metode selain GET.
   *  - loginRedirect: true → arahkan ke /login bila server membalas 401.
   * Body selain FormData diberi Content-Type JSON (FormData dibiarkan agar
   * browser mengatur boundary multipart). Error yang dilempar membawa .status.
   */
  async function fetchJson(url, options = {}) {
    const { csrfToken, loginRedirect = false, ...fetchOptions } = options;
    const headers = { Accept: "application/json" };
    if (fetchOptions.body && !(fetchOptions.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    Object.assign(headers, fetchOptions.headers || {});
    const method = (fetchOptions.method || "GET").toUpperCase();
    if (method !== "GET" && csrfToken != null) headers["X-CSRF-Token"] = csrfToken;

    const response = await fetch(url, { ...fetchOptions, headers });
    let result = {};
    try {
      result = await response.json();
    } catch {
      if (response.ok) throw new Error("Respons server tidak valid.");
    }
    if (!response.ok) {
      if (response.status === 401 && loginRedirect) window.location.replace("/login");
      const error = new Error(result.error || `Permintaan gagal (${response.status}).`);
      error.status = response.status;
      throw error;
    }
    return result;
  }

  /**
   * Ganti tampilan <select multiple> dengan pemilih berkotak centang: tombol
   * ringkas, panel dengan pencarian, Pilih semua/Kosongkan, dan chip terpilih.
   * <select> asli tetap menjadi sumber nilai (disembunyikan): skrip halaman
   * tetap mengisi opsinya dan membaca selectedOptions seperti biasa. Perubahan
   * opsi/disabled diikuti lewat MutationObserver; pilihan pengguna dikirim
   * sebagai event "change" pada <select>. Label diambil dari aria-labelledby.
   * Atribut data-multi-picker="subunit" dipakai sebagai kata benda pada teks.
   */
  function enhanceMultiSelect(select) {
    if (select.dataset.multiPickerReady) return;
    select.dataset.multiPickerReady = "1";
    const noun = select.dataset.multiPicker || "item";
    const baseId = select.id || `multi-picker-${Math.random().toString(36).slice(2)}`;
    const labelId = select.getAttribute("aria-labelledby") || "";

    const root = document.createElement("div");
    root.className = "multi-picker";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.id = `${baseId}-toggle`;
    toggle.className = "select-control multi-picker-toggle";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", `${baseId}-panel`);
    toggle.setAttribute("aria-labelledby", `${labelId} ${toggle.id}`.trim());
    const toggleText = document.createElement("span");
    toggle.append(toggleText);

    const panel = document.createElement("div");
    panel.id = `${baseId}-panel`;
    panel.className = "multi-picker-panel";
    panel.hidden = true;
    panel.setAttribute("role", "group");
    if (labelId) panel.setAttribute("aria-labelledby", labelId);
    const search = document.createElement("input");
    search.type = "search";
    search.className = "text-control multi-picker-search";
    search.placeholder = `Cari ${noun}...`;
    search.setAttribute("aria-label", `Cari ${noun}`);
    search.autocomplete = "off";
    const actions = document.createElement("div");
    actions.className = "multi-picker-actions";
    const selectAll = document.createElement("button");
    selectAll.type = "button";
    selectAll.className = "button button-secondary";
    selectAll.textContent = "Pilih semua";
    const clear = document.createElement("button");
    clear.type = "button";
    clear.className = "button button-secondary";
    clear.textContent = "Kosongkan";
    const counter = document.createElement("span");
    counter.className = "helper-text multi-picker-counter";
    counter.setAttribute("aria-live", "polite");
    actions.append(selectAll, clear, counter);
    const list = document.createElement("ul");
    list.className = "multi-picker-list";
    const empty = document.createElement("p");
    empty.className = "helper-text multi-picker-empty";
    empty.hidden = true;
    empty.textContent = `Tidak ada ${noun} yang cocok.`;
    panel.append(search, actions, list, empty);

    const chips = document.createElement("div");
    chips.className = "multi-picker-chips";
    root.append(toggle, panel, chips);
    select.hidden = true;
    select.after(root);

    const optionText = (option) => option.textContent.trim();
    const notify = () => select.dispatchEvent(new Event("change", { bubbles: true }));

    function renderSummary() {
      const options = Array.from(select.options);
      const chosen = options.filter((option) => option.selected);
      toggleText.textContent = chosen.length === 0
        ? `Semua ${noun} (${options.length})`
        : chosen.length === 1
          ? optionText(chosen[0])
          : `${chosen.length} ${noun} dipilih`;
      counter.textContent = `${chosen.length} dari ${options.length} dipilih`;
      chips.replaceChildren();
      const shown = chosen.slice(0, 5);
      for (const option of shown) {
        const chip = document.createElement("span");
        chip.className = "tag-chip multi-picker-chip";
        const text = document.createElement("span");
        text.textContent = optionText(option);
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "multi-picker-chip-remove";
        remove.textContent = "×";
        remove.setAttribute("aria-label", `Hapus ${optionText(option)}`);
        remove.disabled = select.disabled;
        remove.addEventListener("click", () => {
          option.selected = false;
          syncCheckboxes();
          renderSummary();
          notify();
        });
        chip.append(text, remove);
        chips.append(chip);
      }
      if (chosen.length > shown.length) {
        const more = document.createElement("span");
        more.className = "helper-text";
        more.textContent = `+${chosen.length - shown.length} lainnya`;
        chips.append(more);
      }
    }

    function syncCheckboxes() {
      for (const item of list.children) {
        item.querySelector("input").checked = select.options[Number(item.dataset.index)].selected;
      }
    }

    function applyFilter() {
      const query = search.value.trim().toLowerCase();
      let visible = 0;
      for (const item of list.children) {
        const match = !query || item.dataset.search.includes(query);
        item.hidden = !match;
        if (match) visible += 1;
      }
      empty.hidden = visible > 0 || list.children.length === 0;
    }

    function rebuild() {
      list.replaceChildren();
      Array.from(select.options).forEach((option, index) => {
        const item = document.createElement("li");
        item.dataset.index = String(index);
        item.dataset.search = optionText(option).toLowerCase();
        const label = document.createElement("label");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = option.selected;
        checkbox.addEventListener("change", () => {
          option.selected = checkbox.checked;
          renderSummary();
          notify();
        });
        const text = document.createElement("span");
        text.textContent = optionText(option);
        label.append(checkbox, text);
        item.append(label);
        list.append(item);
      });
      toggle.disabled = select.disabled;
      if (select.disabled) close(false);
      applyFilter();
      renderSummary();
    }

    function open() {
      panel.hidden = false;
      toggle.setAttribute("aria-expanded", "true");
      search.focus();
    }

    function close(returnFocus = true) {
      if (panel.hidden) return;
      panel.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
      if (returnFocus) toggle.focus();
    }

    function setVisible(selected) {
      let changed = false;
      for (const item of list.children) {
        if (item.hidden) continue;
        const option = select.options[Number(item.dataset.index)];
        if (option.selected !== selected) {
          option.selected = selected;
          changed = true;
        }
      }
      if (!changed) return;
      syncCheckboxes();
      renderSummary();
      notify();
    }

    toggle.addEventListener("click", () => (panel.hidden ? open() : close()));
    search.addEventListener("input", applyFilter);
    selectAll.addEventListener("click", () => setVisible(true));
    clear.addEventListener("click", () => {
      search.value = "";
      applyFilter();
      setVisible(false);
    });
    root.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !panel.hidden) {
        event.preventDefault();
        close();
      }
    });
    document.addEventListener("click", (event) => {
      if (!root.contains(event.target)) close(false);
    });
    new MutationObserver(rebuild).observe(select, {
      childList: true,
      attributes: true,
      attributeFilter: ["disabled"],
    });
    rebuild();
  }

  /**
   * Angka berformat Indonesia (titik ribuan, koma desimal).
   *  - fraction: batas angka desimal (bawaan: bawaan Intl, 3).
   *  - empty: nilai pengganti untuk null/undefined (bila tidak diisi, null ikut diformat Intl).
   */
  const numberFormats = new Map();
  function formatNumber(value, { fraction = null, empty } = {}) {
    if ((value === null || value === undefined) && empty !== undefined) return empty;
    if (!numberFormats.has(fraction)) {
      numberFormats.set(
        fraction,
        new Intl.NumberFormat("id-ID", fraction === null ? {} : { maximumFractionDigits: fraction }),
      );
    }
    return numberFormats.get(fraction).format(value);
  }

  ppm.fetchJson = fetchJson;
  ppm.formatNumber = formatNumber;
  ppm.enhanceMultiSelect = enhanceMultiSelect;
  window.PPM = ppm;

  // Skrip dimuat dengan defer, jadi DOM sudah terurai saat baris ini berjalan.
  for (const select of document.querySelectorAll("select[multiple][data-multi-picker]")) {
    enhanceMultiSelect(select);
  }
})();
