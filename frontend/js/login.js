"use strict";

const form = document.querySelector("#login-form");
const statusMessage = document.querySelector("#login-status");
const submitButton = document.querySelector("#login-button");
let csrfToken = "";

function showStatus(message, isError = false) {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("is-error", isError);
}

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, options);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  submitButton.disabled = true;
  showStatus("");
  try {
    const formData = new FormData(form);
    const result = await fetchJson("/api/auth/login", {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        username: formData.get("username"),
        password: formData.get("password"),
      }),
    });
    csrfToken = result.csrf_token;
    window.location.assign("/admin/dashboard");
  } catch (error) {
    showStatus(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

async function initializeLogin() {
  if (new URLSearchParams(window.location.search).get("expired")) {
    showStatus("Sesi admin berakhir karena tidak aktif. Silakan login kembali.", true);
  }
  try {
    const result = await fetchJson("/api/auth/session");
    csrfToken = result.csrf_token;
    if (result.authenticated) {
      window.location.replace("/admin/dashboard");
      return;
    }
    submitButton.disabled = false;
  } catch (error) {
    showStatus(error.message, true);
    submitButton.disabled = true;
  }
}

void initializeLogin();
