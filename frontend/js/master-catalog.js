"use strict";

const state = { csrfToken: "" };

function createCatalog(catalog, label, prefix) {
  return {
    catalog,
    label,
    form: document.querySelector(`#${prefix}-form`),
    name: document.querySelector(`#${prefix}-name`),
    submit: document.querySelector(`#${prefix}-form button[type="submit"]`),
    cancel: document.querySelector(`#${prefix}-cancel`),
    status: document.querySelector(`#${prefix}-status`),
    rows: document.querySelector(`#${prefix}-rows`),
    pageSizeSelect: document.querySelector(`#${prefix}-page-size`),
    previous: document.querySelector(`#${prefix}-previous`),
    next: document.querySelector(`#${prefix}-next`),
    pageIndicator: document.querySelector(`#${prefix}-page-indicator`),
    search: document.querySelector(`#${prefix}-search`),
    editingId: null,
    items: [],
    page: 0,
    pageSize: 10,
    searchTerm: "",
  };
}

const catalogs = [createCatalog("satuan", "Satuan", "satuan")];

const elements = { identity: document.querySelector("#admin-identity") };

function fetchJson(url, options = {}) {
  return window.PPM.fetchJson(url, {
    ...options,
    csrfToken: state.csrfToken,
    loginRedirect: true,
  });
}

function setStatus(context, message, isError = false) {
  context.status.textContent = message;
  context.status.classList.toggle("is-error", isError);
  context.status.classList.toggle("is-success", Boolean(message) && !isError);
}

function makeButton(label, className, action) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", action);
  return button;
}

async function loadItems(context) {
  const result = await fetchJson(`/api/admin/catalog/${context.catalog}`);
  context.items = result.items;
  renderItems(context);
}

function renderItems(context) {
  const fragment = document.createDocumentFragment();
  const filteredItems = context.items.filter((item) =>
    item.name.toLocaleLowerCase().includes(context.searchTerm.toLocaleLowerCase()),
  );
  const start = context.page * context.pageSize;
  const pageItems = filteredItems.slice(start, start + context.pageSize);
  if (filteredItems.length === 0) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 3;
    cell.textContent = `Belum ada data ${context.label}.`;
    row.append(cell);
    fragment.append(row);
  }
  for (const item of pageItems) {
    const row = document.createElement("tr");
    for (const value of [item.id, item.name]) {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      row.append(cell);
    }
    const actions = document.createElement("td");
    actions.append(
      makeButton("Edit", "button button-secondary", () => {
        context.editingId = item.id;
        context.name.value = item.name;
        context.submit.textContent = "Simpan Perubahan";
        context.cancel.hidden = false;
        context.name.focus();
      }),
      makeButton("Hapus", "button button-danger", () => void deleteItem(context, item)),
    );
    row.append(actions);
    fragment.append(row);
  }
  context.rows.replaceChildren(fragment);
  if (context.pageIndicator) {
    const pageCount = Math.ceil(filteredItems.length / context.pageSize);
    context.pageIndicator.textContent = pageCount
      ? `Halaman ${context.page + 1} dari ${pageCount}`
      : "Belum ada data";
    context.previous.disabled = context.page === 0;
    context.next.disabled = context.page + 1 >= pageCount;
    if (context.pager) context.pager.set(context.page, pageCount);
  }
}

function resetForm(context) {
  context.editingId = null;
  context.form.reset();
  context.submit.textContent = "Tambah";
  context.cancel.hidden = true;
}

async function saveItem(context, event) {
  event.preventDefault();
  const editing = context.editingId !== null;
  const url = editing
    ? `/api/admin/catalog/${context.catalog}/${context.editingId}`
    : `/api/admin/catalog/${context.catalog}`;
  try {
    await fetchJson(url, {
      method: editing ? "PATCH" : "POST",
      body: JSON.stringify({ name: context.name.value.trim() }),
    });
    resetForm(context);
    await loadItems(context);
    setStatus(
      context,
      editing ? "Data berhasil diperbarui." : "Data berhasil ditambahkan.",
    );
  } catch (error) {
    setStatus(context, error.message, true);
  }
}

async function deleteItem(context, item) {
  if (!window.confirm(`Hapus "${item.name}"?`)) return;
  try {
    await fetchJson(
      `/api/admin/catalog/${context.catalog}/${item.id}`,
      { method: "DELETE" },
    );
    await loadItems(context);
    setStatus(context, "Data berhasil dihapus.");
  } catch (error) {
    setStatus(context, error.message, true);
  }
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
    await Promise.all(catalogs.map((context) => loadItems(context)));
  } catch (error) {
    for (const context of catalogs) setStatus(context, error.message, true);
  }
}

for (const context of catalogs) {
  context.form.addEventListener("submit", (event) => void saveItem(context, event));
  context.cancel.addEventListener("click", () => resetForm(context));
  if (context.search) {
    context.search.addEventListener("input", () => {
      context.searchTerm = context.search.value.trim();
      context.page = 0;
      renderItems(context);
    });
  }
  if (context.pageSizeSelect) {
    context.pageSizeSelect.addEventListener("change", () => {
      context.pageSize = Number(context.pageSizeSelect.value);
      context.page = 0;
      renderItems(context);
    });
    context.pager = window.PPM.attachPager({
      previous: context.previous,
      next: context.next,
      goTo: (page) => {
        context.page = page;
        renderItems(context);
      },
    });
    context.previous.addEventListener("click", () => {
      context.page = Math.max(0, context.page - 1);
      renderItems(context);
    });
    context.next.addEventListener("click", () => {
      const filteredCount = context.items.filter((item) =>
        item.name.toLocaleLowerCase().includes(context.searchTerm.toLocaleLowerCase()),
      ).length;
      if ((context.page + 1) * context.pageSize < filteredCount) {
        context.page += 1;
        renderItems(context);
      }
    });
  }
}
void initialize();
