"use strict";

// Helper bersama semua halaman. Diekspos lewat window.PPM agar tidak bentrok
// dengan nama lokal di skrip halaman. Muat sebelum skrip halaman (defer, urutan dokumen).
(function () {
  const ppm = window.PPM || {};


  /**
   * Efek loading. Tombol yang baru ditekan (atau pengirim form) diberi kelas
   * is-busy + aria-busy selama permintaannya berjalan, dan klik ulang
   * diabaikan; bilah tipis di atas layar tampil bila ada permintaan yang
   * berjalan lebih dari 300 ms. Dipasang di fetchJson sehingga semua halaman
   * mendapatkannya tanpa kode tambahan.
   */
  let pending = 0;
  let lastTrigger = { element: null, at: 0 };
  let barTimer = null;

  function busyBar() {
    let bar = document.querySelector("#ppm-busy-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "ppm-busy-bar";
      bar.className = "ppm-busy-bar";
      bar.setAttribute("aria-hidden", "true");
      document.body.append(bar);
    }
    return bar;
  }

  function beginBusy(track) {
    pending += 1;
    window.clearTimeout(barTimer);
    barTimer = window.setTimeout(() => {
      if (pending > 0) busyBar().classList.add("is-active");
    }, 300);
    let button = null;
    if (track && lastTrigger.element && Date.now() - lastTrigger.at < 1500) {
      button = lastTrigger.element;
      button.dataset.busyCount = String(Number(button.dataset.busyCount || 0) + 1);
      button.classList.add("is-busy");
      button.setAttribute("aria-busy", "true");
    }
    let finished = false;
    return () => {
      if (finished) return;
      finished = true;
      pending = Math.max(0, pending - 1);
      if (pending === 0) {
        window.clearTimeout(barTimer);
        const bar = document.querySelector("#ppm-busy-bar");
        if (bar) bar.classList.remove("is-active");
      }
      if (button) {
        const left = Math.max(0, Number(button.dataset.busyCount || 1) - 1);
        button.dataset.busyCount = String(left);
        if (left === 0) {
          button.classList.remove("is-busy");
          button.removeAttribute("aria-busy");
        }
      }
    };
  }

  function rememberTrigger(event) {
    const target = event.target instanceof Element ? event.target.closest("button, input[type=submit]") : null;
    if (target && !target.disabled) lastTrigger = { element: target, at: Date.now() };
  }
  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target.closest("button.is-busy") : null;
    if (target) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    rememberTrigger(event);
  }, true);
  document.addEventListener("submit", (event) => {
    if (event.submitter) lastTrigger = { element: event.submitter, at: Date.now() };
  }, true);

  /**
   * fetch + parse JSON dengan penanganan error seragam.
   * Opsi = opsi fetch biasa, ditambah:
   *  - csrfToken: dikirim sebagai header X-CSRF-Token untuk metode selain GET.
   *  - loginRedirect: true → arahkan ke /login bila server membalas 401.
   *  - busy: false → jangan tampilkan efek loading (permintaan latar belakang).
   * Body selain FormData diberi Content-Type JSON (FormData dibiarkan agar
   * browser mengatur boundary multipart). Error yang dilempar membawa .status.
   */
  async function fetchJson(url, options = {}) {
    const { csrfToken, loginRedirect = false, busy = true, ...fetchOptions } = options;
    const headers = { Accept: "application/json" };
    if (fetchOptions.body && !(fetchOptions.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    Object.assign(headers, fetchOptions.headers || {});
    const method = (fetchOptions.method || "GET").toUpperCase();
    if (method !== "GET" && csrfToken != null) headers["X-CSRF-Token"] = csrfToken;

    const endBusy = beginBusy(busy);
    let response;
    try {
      response = await fetch(url, { ...fetchOptions, headers });
    } catch (networkError) {
      endBusy();
      throw networkError;
    }
    let result = {};
    try {
      result = await response.json();
    } catch {
      if (response.ok) {
        endBusy();
        throw new Error("Respons server tidak valid.");
      }
    }
    endBusy();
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


  /** Pesan singkat di pojok layar (role=status), hilang sendiri. kind: "error" | "success" | "". */
  function notify(message, kind = "") {
    let host = document.querySelector("#ppm-toast-host");
    if (!host) {
      host = document.createElement("div");
      host.id = "ppm-toast-host";
      host.className = "ppm-toast-host";
      host.setAttribute("role", "status");
      host.setAttribute("aria-live", "polite");
      document.body.append(host);
    }
    const toast = document.createElement("div");
    toast.className = `ppm-toast${kind ? ` is-${kind}` : ""}`;
    toast.textContent = message;
    host.append(toast);
    window.setTimeout(() => toast.remove(), kind === "error" ? 8000 : 4000);
  }

  /**
   * Keluar dari sesi admin. Token CSRF diambil sendiri dari /api/auth/session,
   * jadi tidak bergantung pada state halaman mana pun. Sesi yang sudah habis
   * (401) juga diperlakukan sebagai keluar berhasil.
   */
  async function logoutAdmin() {
    const session = await fetchJson("/api/auth/session");
    try {
      await fetchJson("/api/auth/logout", { method: "POST", csrfToken: session.csrf_token });
    } catch (error) {
      if (error.status !== 401) throw error;
    }
    window.location.replace("/login");
  }


  /**
   * Batas tidak aktif sesi admin. Server memutus sesi setelah idle_seconds;
   * di sini aktivitas pengguna memperpanjang sesi (maks. sekali per 2 menit),
   * 60 detik sebelum habis muncul peringatan dengan hitung mundur, dan saat
   * habis halaman diarahkan ke /login.
   */
  const WARNING_SECONDS = 60;
  const KEEPALIVE_MIN_GAP_MS = 120000;

  function startIdleGuard() {
    if (!document.querySelector("#logout-button")) return;
    let deadline = null;
    let lastPing = Date.now();
    let dialog = null;
    let countdown = null;
    let ticking = false;

    const remaining = () => Math.ceil((deadline - Date.now()) / 1000);

    function setDeadline(session) {
      if (!session || !session.authenticated || session.expires_in == null) return false;
      deadline = Date.now() + session.expires_in * 1000;
      lastPing = Date.now();
      return true;
    }

    async function ping() {
      try {
        const session = await fetchJson("/api/auth/session", { busy: false });
        const alive = await fetchJson("/api/auth/keepalive", {
          method: "POST",
          csrfToken: session.csrf_token,
          busy: false,
        });
        setDeadline(alive);
        closeDialog();
      } catch (error) {
        if (error.status === 401) expire();
      }
    }

    function closeDialog() {
      if (dialog) dialog.remove();
      dialog = null;
      countdown = null;
    }

    function expire() {
      window.location.replace("/login?expired=1");
    }

    function showDialog() {
      if (dialog) return;
      dialog = document.createElement("div");
      dialog.className = "idle-warning";
      dialog.setAttribute("role", "alertdialog");
      dialog.setAttribute("aria-labelledby", "idle-warning-text");
      const text = document.createElement("p");
      text.id = "idle-warning-text";
      countdown = document.createElement("strong");
      text.append("Sesi admin berakhir dalam ", countdown, " detik karena tidak ada aktivitas.");
      const stay = document.createElement("button");
      stay.type = "button";
      stay.className = "button";
      stay.textContent = "Tetap masuk";
      stay.addEventListener("click", () => void ping());
      dialog.append(text, stay);
      document.body.append(dialog);
      stay.focus();
    }

    function tick() {
      if (deadline === null) return;
      const left = remaining();
      if (left <= 0) {
        expire();
      } else if (left <= WARNING_SECONDS) {
        showDialog();
        countdown.textContent = String(left);
      }
    }

    function onActivity() {
      if (deadline === null || dialog) return;
      if (Date.now() - lastPing >= KEEPALIVE_MIN_GAP_MS && !ticking) {
        ticking = true;
        void ping().finally(() => {
          ticking = false;
        });
      }
    }

    fetchJson("/api/auth/session", { busy: false })
      .then((session) => {
        if (!session.authenticated) return expire();
        setDeadline(session);
        window.setInterval(tick, 1000);
        for (const name of ["pointerdown", "keydown", "scroll", "touchstart"]) {
          document.addEventListener(name, onActivity, { passive: true, capture: true });
        }
        return undefined;
      })
      .catch(() => {});
  }

  function bindLogoutButton() {
    const button = document.querySelector("#logout-button");
    if (!button || button.dataset.logoutBound) return;
    button.dataset.logoutBound = "1";
    button.addEventListener("click", async () => {
      if (button.disabled) return;
      button.disabled = true;
      const label = button.textContent;
      button.textContent = "Keluar...";
      try {
        await logoutAdmin();
      } catch (error) {
        button.disabled = false;
        button.textContent = label;
        notify(error.message || "Gagal keluar dari sesi admin.", "error");
      }
    });
  }


  /**
   * Lengkapi pasangan tombol Sebelumnya/Berikutnya yang sudah ada dengan
   * tombol Awal, Akhir, dan kotak "Ke halaman". Halaman tetap memegang state
   * dan pemuatan datanya: ia memberi goTo(indeksHalamanMulaiDariNol) dan
   * memanggil set(indeksHalaman, jumlahHalaman) setelah data dirender.
   */
  function attachPager({ previous, next, goTo }) {
    if (!previous || !next || previous.dataset.pagerReady) return { set() {} };
    previous.dataset.pagerReady = "1";
    const first = document.createElement("button");
    first.type = "button";
    first.className = previous.className;
    first.textContent = "« Awal";
    first.setAttribute("aria-label", "Halaman pertama");
    const last = document.createElement("button");
    last.type = "button";
    last.className = next.className;
    last.textContent = "Akhir »";
    last.setAttribute("aria-label", "Halaman terakhir");
    const form = document.createElement("form");
    form.className = "pager-goto";
    const input = document.createElement("input");
    input.type = "number";
    input.min = "1";
    input.step = "1";
    input.className = "text-control";
    input.setAttribute("aria-label", "Ke halaman nomor");
    input.placeholder = "Ke hal.";
    const go = document.createElement("button");
    go.type = "submit";
    go.className = previous.className;
    go.textContent = "Buka";
    form.append(input, go);
    first.disabled = true;
    last.disabled = true;
    input.disabled = true;
    go.disabled = true;
    previous.before(first);
    next.after(last);
    last.after(form);

    let current = 0;
    let total = 0;
    first.addEventListener("click", () => {
      if (total > 0 && current > 0) goTo(0);
    });
    last.addEventListener("click", () => {
      if (total > 0 && current < total - 1) goTo(total - 1);
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!total || input.value.trim() === "") return;
      const wanted = Math.trunc(Number(input.value));
      if (!Number.isFinite(wanted)) return;
      const page = Math.min(Math.max(wanted, 1), total) - 1;
      input.value = "";
      if (page !== current) goTo(page);
    });
    return {
      set(page, pages) {
        current = page;
        total = pages;
        first.disabled = pages < 1 || page <= 0;
        last.disabled = pages < 1 || page + 1 >= pages;
        input.disabled = pages <= 1;
        go.disabled = pages <= 1;
        input.max = String(Math.max(pages, 1));
        input.placeholder = pages > 1 ? `1-${pages}` : "Ke hal.";
      },
    };
  }

  ppm.fetchJson = fetchJson;
  ppm.formatNumber = formatNumber;
  ppm.enhanceMultiSelect = enhanceMultiSelect;
  ppm.notify = notify;
  ppm.attachPager = attachPager;
  ppm.beginBusy = () => beginBusy(true);
  ppm.logoutAdmin = logoutAdmin;
  window.PPM = ppm;

  // Skrip dimuat dengan defer, jadi DOM sudah terurai saat baris ini berjalan.
  bindLogoutButton();
  startIdleGuard();
  for (const select of document.querySelectorAll("select[multiple][data-multi-picker]")) {
    enhanceMultiSelect(select);
  }
})();
