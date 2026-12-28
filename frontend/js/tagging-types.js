"use strict";

(() => {
const elements = {
  identity: document.querySelector("#admin-identity"),
  form: document.querySelector("#tagging-type-form"),
  name: document.querySelector("#tagging-type-name"),
  year: document.querySelector("#tagging-type-year"),
  submit: document.querySelector("#tagging-type-submit"),
  cancel: document.querySelector("#tagging-type-cancel"),
  status: document.querySelector("#tagging-type-status"),
  tableBody: document.querySelector("#tagging-type-table-body"),
  subtypeForm: document.querySelector("#subtype-form"),
  subtypeType: document.querySelector("#subtype-type"),
  subtypeName: document.querySelector("#subtype-name"),
  subtypeOrder: document.querySelector("#subtype-order"),
  subtypeSubmit: document.querySelector("#subtype-submit"),
  subtypeCancel: document.querySelector("#subtype-cancel"),
  subtypeStatus: document.querySelector("#subtype-status"),
  subtypeBody: document.querySelector("#subtype-table-body"),
};

const state = {
  csrfToken: "",
  editingCode: null,
  duplicatingCode: null,
  editingSubtypeId: null,
};

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, {
    ...options,
    csrfToken: state.csrfToken,
    loginRedirect: true,
  });
}

function setStatus(message, kind = "") {
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", kind === "error");
  elements.status.classList.toggle("is-success", kind === "success");
}

function showTableMessage(message, isError = false) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.className = `tagging-type-empty${isError ? " is-error" : ""}`;
  cell.colSpan = 4;
  cell.textContent = message;
  row.append(cell);
  elements.tableBody.replaceChildren(row);
}

function renderTaggingTypes(taggingTypes) {
  const fragment = document.createDocumentFragment();
  if (taggingTypes.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.className = "tagging-type-empty";
    cell.colSpan = 4;
    cell.textContent = "Belum ada jenis tagging untuk tahun ini.";
    row.append(cell);
    fragment.append(row);
  }

  for (const taggingType of taggingTypes) {
    const row = document.createElement("tr");
    for (const value of [taggingType.code, taggingType.name, String(taggingType.year)]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }

    const actionCell = document.createElement("td");
    const actions = document.createElement("div");
    actions.className = "tagging-type-actions";
    const editButton = document.createElement("button");
    editButton.type = "button";
    editButton.className = "button button-secondary";
    editButton.textContent = "Edit";
    editButton.setAttribute("aria-label", `Edit ${taggingType.name}`);
    editButton.addEventListener("click", () => editTaggingType(taggingType));
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "button button-danger";
    deleteButton.textContent = "Hapus";
    deleteButton.setAttribute("aria-label", `Hapus ${taggingType.name}`);
    deleteButton.addEventListener("click", () => void deleteTaggingType(taggingType, deleteButton));
    const copyButton = document.createElement("button");
    copyButton.type = "button";
    copyButton.className = "button button-secondary";
    copyButton.textContent = "Duplikat";
    copyButton.setAttribute("aria-label", `Duplikat ${taggingType.name} ke tahun lain`);
    copyButton.addEventListener("click", () => void duplicateTaggingType(taggingType));
    actions.append(editButton, copyButton, deleteButton);
    actionCell.append(actions);
    row.append(actionCell);
    fragment.append(row);
  }
  elements.tableBody.replaceChildren(fragment);
}

async function loadTaggingTypes(preserveStatus = false) {
  const year = elements.year.value;
  const query = year ? `?year=${encodeURIComponent(year)}` : "";
  showTableMessage("Memuat data...");
  try {
    const result = await fetchJson(`/api/admin/tagging-types${query}`);
    renderTaggingTypes(result.tagging_types);
    fillSubtypeTypes(result.tagging_types);
    if (!preserveStatus) setStatus("");
    return true;
  } catch (error) {
    setStatus(error.message, "error");
    showTableMessage("Daftar jenis tagging tidak dapat dimuat.", true);
    return false;
  }
}

// Isi formulir dengan nama asal; admin memilih tahun tujuan lalu menyimpan.
async function duplicateTaggingType(taggingType) {
  resetForm();
  try {
    await loadYears();
  } catch (error) {
    setStatus(error.message, "error");
    return;
  }
  state.duplicatingCode = taggingType.code;
  elements.name.value = taggingType.name;
  elements.year.value = String(taggingType.year);
  elements.submit.textContent = "Simpan duplikat";
  elements.cancel.hidden = false;
  setStatus(`Duplikat "${taggingType.name}" (${taggingType.year}): sesuaikan nama atau tahun, lalu Simpan duplikat. `
    + "Di tahun yang sama nama otomatis diberi nomor versi. Sub tagging ikut disalin; penandaan sub kegiatan tidak.");
  elements.name.focus();
}

function editTaggingType(taggingType) {
  state.duplicatingCode = null;
  state.editingCode = taggingType.code;
  elements.name.value = taggingType.name;
  if (!Array.from(elements.year.options).some(
    (option) => option.value === String(taggingType.year),
  )) {
    elements.year.add(new Option(String(taggingType.year), String(taggingType.year)));
  }
  elements.year.value = String(taggingType.year);
  elements.submit.textContent = "Simpan perubahan";
  elements.cancel.hidden = false;
  void loadTaggingTypes();
  elements.name.focus();
}

function resetForm() {
  const selectedYear = elements.year.value;
  state.editingCode = null;
  state.duplicatingCode = null;
  elements.form.reset();
  if (selectedYear) elements.year.value = selectedYear;
  elements.submit.textContent = "Tambah jenis tagging";
  elements.cancel.hidden = true;
}

async function saveTaggingType(event) {
  event.preventDefault();
  const isEditing = state.editingCode !== null;
  const body = {
    name: elements.name.value.trim(),
    year: Number(elements.year.value),
  };
  if (state.duplicatingCode !== null) {
    await saveDuplicate(body);
    return;
  }
  elements.submit.disabled = true;
  setStatus(isEditing ? "Menyimpan perubahan..." : "Menambahkan jenis tagging...");
  try {
    const url = isEditing
      ? `/api/admin/tagging-types/${encodeURIComponent(state.editingCode)}`
      : "/api/admin/tagging-types";
    const saved = await fetchJson(url, {
      method: isEditing ? "PATCH" : "POST",
      body: JSON.stringify(body),
    });
    resetForm();
    const loaded = await loadTaggingTypes(true);
    if (loaded) {
      setStatus(
        isEditing
          ? "Jenis tagging berhasil diperbarui."
          : `Jenis tagging berhasil ditambahkan dengan kode ${saved.code}.`,
        "success",
      );
    }
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.submit.disabled = false;
  }
}

async function saveDuplicate(body) {
  elements.submit.disabled = true;
  setStatus("Menduplikat jenis tagging...");
  try {
    const saved = await fetchJson(
      `/api/admin/tagging-types/${encodeURIComponent(state.duplicatingCode)}/duplicate`,
      { method: "POST", body: JSON.stringify(body) },
    );
    resetForm();
    if (await loadTaggingTypes(true)) {
      // Sub tagging hasil salinan langsung tampil agar bisa disesuaikan.
      elements.subtypeType.value = String(saved.code);
      resetSubtypeForm();
      await loadSubtypes();
      setStatus(
        saved.merged
          ? `"${saved.name}" sudah ada di ${saved.year}; ${saved.subtypes_added} sub tagging ditambahkan.`
          : `"${saved.name}" ${saved.year} dibuat (kode ${saved.code}) dengan ${saved.subtypes_added} sub tagging.`,
        "success",
      );
    }
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    elements.submit.disabled = false;
  }
}

async function deleteTaggingType(taggingType, button) {
  if (!window.confirm(`Hapus jenis tagging "${taggingType.name}" (${taggingType.code})?`)) {
    return;
  }
  button.disabled = true;
  setStatus("Menghapus jenis tagging...");
  try {
    await fetchJson(`/api/admin/tagging-types/${encodeURIComponent(taggingType.code)}`, {
      method: "DELETE",
    });
    if (state.editingCode === taggingType.code) resetForm();
    const loaded = await loadTaggingTypes(true);
    if (loaded) setStatus("Jenis tagging berhasil dihapus.", "success");
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Sub tagging
// ---------------------------------------------------------------------------
function setSubtypeStatus(message, kind = "") {
  elements.subtypeStatus.textContent = message;
  elements.subtypeStatus.classList.toggle("is-error", kind === "error");
  elements.subtypeStatus.classList.toggle("is-success", kind === "success");
}

function fillSubtypeTypes(taggingTypes) {
  const previous = elements.subtypeType.value;
  elements.subtypeType.replaceChildren(new Option("Pilih jenis tagging", ""));
  for (const item of taggingTypes) {
    elements.subtypeType.add(new Option(`${item.name} (${item.year})`, String(item.code)));
  }
  if (taggingTypes.some((item) => String(item.code) === previous)) {
    elements.subtypeType.value = previous;
  }
  void loadSubtypes();
}

function subtypeMessage(message) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.className = "tagging-type-empty";
  cell.colSpan = 4;
  cell.textContent = message;
  row.append(cell);
  elements.subtypeBody.replaceChildren(row);
}

function resetSubtypeForm() {
  state.editingSubtypeId = null;
  elements.subtypeName.value = "";
  elements.subtypeOrder.value = "0";
  elements.subtypeSubmit.textContent = "Tambah sub tagging";
  elements.subtypeCancel.hidden = true;
  elements.subtypeType.disabled = false;
}

async function loadSubtypes(keepStatus = false) {
  const code = elements.subtypeType.value;
  if (!code) {
    subtypeMessage("Pilih jenis tagging.");
    return;
  }
  try {
    const result = await fetchJson(`/api/admin/tagging-types/${encodeURIComponent(code)}/subtypes`);
    if (result.subtypes.length === 0) {
      subtypeMessage("Belum ada sub tagging untuk jenis tagging ini.");
    } else {
      const fragment = document.createDocumentFragment();
      for (const item of result.subtypes) fragment.append(subtypeRow(item));
      elements.subtypeBody.replaceChildren(fragment);
    }
    if (!keepStatus) setSubtypeStatus("");
  } catch (error) {
    setSubtypeStatus(error.message, "error");
    subtypeMessage("Daftar sub tagging tidak dapat dimuat.");
  }
}

function subtypeRow(item) {
  const row = document.createElement("tr");
  for (const value of [item.name, String(item.sort_order), `${item.usage_count} baris`]) {
    const cell = document.createElement("td");
    cell.textContent = value;
    row.append(cell);
  }
  const actionCell = document.createElement("td");
  const actions = document.createElement("div");
  actions.className = "tagging-type-actions";
  const edit = document.createElement("button");
  edit.type = "button";
  edit.className = "button button-secondary";
  edit.textContent = "Edit";
  edit.setAttribute("aria-label", `Edit sub tagging ${item.name}`);
  edit.addEventListener("click", () => {
    state.editingSubtypeId = item.id;
    elements.subtypeName.value = item.name;
    elements.subtypeOrder.value = String(item.sort_order);
    elements.subtypeSubmit.textContent = "Simpan perubahan";
    elements.subtypeCancel.hidden = false;
    elements.subtypeType.disabled = true;
    elements.subtypeName.focus();
  });
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "button button-danger";
  remove.textContent = "Hapus";
  remove.setAttribute("aria-label", `Hapus sub tagging ${item.name}`);
  remove.addEventListener("click", () => void deleteSubtype(item, remove));
  actions.append(edit, remove);
  actionCell.append(actions);
  row.append(actionCell);
  return row;
}

async function saveSubtype(event) {
  event.preventDefault();
  const editing = state.editingSubtypeId !== null;
  const body = {
    name: elements.subtypeName.value.trim(),
    sort_order: Number(elements.subtypeOrder.value || 0),
  };
  setSubtypeStatus(editing ? "Menyimpan perubahan..." : "Menambahkan sub tagging...");
  try {
    const url = editing
      ? `/api/admin/tagging-subtypes/${state.editingSubtypeId}`
      : `/api/admin/tagging-types/${encodeURIComponent(elements.subtypeType.value)}/subtypes`;
    await fetchJson(url, { method: editing ? "PATCH" : "POST", body: JSON.stringify(body) });
    resetSubtypeForm();
    await loadSubtypes(true);
    setSubtypeStatus(editing ? "Sub tagging diperbarui." : "Sub tagging ditambahkan.", "success");
  } catch (error) {
    setSubtypeStatus(error.message, "error");
  }
}

async function deleteSubtype(item, button) {
  if (!window.confirm(`Hapus sub tagging "${item.name}"?`)) return;
  button.disabled = true;
  try {
    await fetchJson(`/api/admin/tagging-subtypes/${item.id}`, { method: "DELETE" });
    if (state.editingSubtypeId === item.id) resetSubtypeForm();
    await loadSubtypes(true);
    setSubtypeStatus("Sub tagging dihapus.", "success");
  } catch (error) {
    setSubtypeStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

elements.subtypeForm.addEventListener("submit", (event) => void saveSubtype(event));
elements.subtypeType.addEventListener("change", () => {
  resetSubtypeForm();
  void loadSubtypes();
});
elements.subtypeCancel.addEventListener("click", () => {
  resetSubtypeForm();
  setSubtypeStatus("");
});

// Tanpa cache: tahun yang baru ditambahkan di halaman ini harus langsung bisa dipilih.
async function loadYears() {
  const { years } = await fetchJson("/api/years", { cache: "no-store" });
  elements.year.replaceChildren(new Option("Pilih tahun", ""));
  for (const year of years) elements.year.add(new Option(String(year), String(year)));
  elements.year.disabled = years.length === 0;
  return years;
}

async function initialize() {
  try {
    const auth = await fetchJson("/api/auth/session");
    state.csrfToken = auth.csrf_token;
    if (!auth.authenticated) {
      window.location.replace("/login");
      return;
    }
    elements.identity.textContent = `Login sebagai ${auth.username}`;

    const years = await loadYears();
    if (years.length > 0) {
      elements.year.value = String(years[0]);
    } else {
      setStatus("Belum ada data tahun yang tersedia.");
    }
    await loadTaggingTypes();
  } catch (error) {
    setStatus(error.message, "error");
    showTableMessage("Daftar jenis tagging tidak dapat dimuat.", true);
  }
}

elements.form.addEventListener("submit", (event) => {
  void saveTaggingType(event);
});

elements.year.addEventListener("change", () => {
  void loadTaggingTypes();
});

elements.cancel.addEventListener("click", () => {
  resetForm();
  setStatus("");
});

if (!document.querySelector("#year-form")) {
}

void initialize();
})();
