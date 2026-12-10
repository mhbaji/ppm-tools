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

  ppm.fetchJson = fetchJson;
  window.PPM = ppm;
})();
