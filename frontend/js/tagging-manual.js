"use strict";

// Tagging manual: centang sub kegiatan, paket/kelompok, atau rekening belanja pada pohon anggaran.
// Perubahan disimpan per sub kegiatan. Terpisah dari daftar tagging; keduanya saling memberi tahu
// lewat event "tagging:changed".
(() => {
const $ = (id) => document.querySelector(`#manual-${id}`);
const elements = {
  year: $("year"), stage: $("stage"), type: $("type"), unit: $("unit"), search: $("search"),
  status: $("status"), tree: $("tree"), toggleAll: $("toggle-all"), saveAll: $("save-all"),
  previous: $("previous"), next: $("next"), page: $("page"),
};
const state = {
  csrfToken: "", items: [], subtypes: [], request: 0,
  open: new Set(), dirty: new Map(), page: 0,
};
// Sub kegiatan per halaman; pohon semua sub unit bisa ribuan baris.
const PAGE_SIZE = 25;

const fetchJson = (url, options = {}) => window.PPM.fetchJson(url, {
  ...options, csrfToken: state.csrfToken, loginRedirect: true,
});
const money = (value) => `Rp ${PPM.formatNumber(value, { fraction: 2, empty: "0" })}`;
const keyOf = (packageId, accountId) => `${packageId ?? ""}:${accountId ?? ""}`;

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function setStatus(message, kind = "") {
  elements.status.textContent = message;
  elements.status.classList.toggle("is-error", kind === "error");
  elements.status.classList.toggle("is-success", kind === "success");
}

// Tanda satu sub kegiatan: Map "paket:rekening" -> Set id sub tagging.
function selectionOf(item) {
  return state.dirty.get(item.key) || new Map(item.tags.map((tag) => [
    keyOf(tag.paket_kelompok_id, tag.rekening_id), new Set(tag.subtagging_ids),
  ]));
}

function editSelection(item, change) {
  const selection = new Map(Array.from(selectionOf(item), ([key, ids]) => [key, new Set(ids)]));
  change(selection);
  state.dirty.set(item.key, selection);
  render();
}

// Mencentang tingkat atas menggantikan tanda di bawahnya.
function toggle(item, node, checked) {
  editSelection(item, (selection) => {
    if (!checked) {
      selection.delete(node.key);
      return;
    }
    const subtypes = new Set();
    for (const key of node.descendants) {
      for (const id of selection.get(key) || []) subtypes.add(id);
      selection.delete(key);
    }
    selection.set(node.key, subtypes);
  });
}

// Susunan node: sub kegiatan > paket > rekening; rincian tanpa paket dikelompokkan tanpa kotak centang.
function activityNode(item) {
  const accountNode = (pack, account) => ({
    key: keyOf(pack.id, account.id), id: `${item.key}:${pack.id}:${account.id}`, level: "rekening",
    code: account.code, name: account.name, budget: account.budget, children: [], descendants: [],
  });
  const packages = item.packages.map((pack) => {
    const children = pack.accounts.map((account) => accountNode(pack, account));
    return {
      key: pack.id === null ? null : keyOf(pack.id, null), id: `${item.key}:${pack.id}`, level: "paket",
      code: "", name: pack.name ?? "(Tanpa paket/kelompok)", budget: pack.budget, children,
      descendants: children.map((child) => child.key),
    };
  });
  return {
    key: keyOf(null, null), id: item.key, level: "sub_kegiatan", code: item.code, name: item.name,
    budget: item.budget, children: packages,
    descendants: packages.flatMap((pack) => [...(pack.key ? [pack.key] : []), ...pack.descendants]),
  };
}

// Saring pohon: node yang cocok tampil beserta isinya; induk dari yang cocok ikut tampil.
function filterNode(node, term) {
  if (!term || `${node.code} ${node.name}`.toLocaleLowerCase("id-ID").includes(term)) return node;
  const children = node.children.map((child) => filterNode(child, term)).filter(Boolean);
  return children.length ? { ...node, children } : null;
}

function renderNode(item, node, selection, inherited, term) {
  const wrapper = element("div", `manual-node manual-${node.level}`);
  const row = element("div", "manual-row");
  const open = Boolean(term) || state.open.has(node.id);
  const expand = element("button", "tagging-hierarchy-toggle", open ? "−" : "+");
  expand.type = "button";
  expand.setAttribute("aria-label", `${open ? "Tutup" : "Buka"} rincian ${node.name}`);
  expand.setAttribute("aria-expanded", String(open));
  expand.disabled = node.children.length === 0;
  expand.style.visibility = node.children.length ? "" : "hidden";
  expand.addEventListener("click", () => {
    if (state.open.has(node.id)) state.open.delete(node.id);
    else state.open.add(node.id);
    render();
  });
  row.append(expand);

  const checked = node.key !== null && selection.has(node.key);
  const label = element("label", "manual-label");
  if (node.key !== null) {
    const box = element("input");
    box.type = "checkbox";
    box.checked = inherited || checked;
    box.disabled = inherited;
    box.indeterminate = !box.checked && node.descendants.some((key) => selection.has(key));
    box.addEventListener("change", () => toggle(item, node, box.checked));
    label.append(box);
  }
  const text = element("span", "manual-name");
  if (node.code) text.append(element("span", "manual-code", node.code));
  text.append(element("span", "", node.name));
  if (inherited) text.append(element("span", "manual-note", "ikut tingkat di atasnya"));
  label.append(text);
  row.append(label, element("span", "manual-budget", money(node.budget)));
  wrapper.append(row);

  if (checked && !inherited && state.subtypes.length) {
    const group = element("div", "manual-subtypes");
    group.append(element("span", "manual-note", "Sub tagging:"));
    for (const subtype of state.subtypes) {
      const option = element("label", "manual-subtype");
      const box = element("input");
      box.type = "checkbox";
      box.checked = selection.get(node.key).has(subtype.id);
      box.addEventListener("change", () => editSelection(item, (draft) => {
        if (box.checked) draft.get(node.key).add(subtype.id);
        else draft.get(node.key).delete(subtype.id);
      }));
      option.append(box, element("span", "", subtype.name));
      group.append(option);
    }
    wrapper.append(group);
  }
  if (open) {
    for (const child of node.children) {
      wrapper.append(renderNode(item, child, selection, inherited || checked, term));
    }
  }
  return wrapper;
}

function render() {
  // Jaga posisi fokus: elemen dibuat ulang setelah setiap perubahan.
  const focusable = () => Array.from(elements.tree.querySelectorAll("input, button"));
  const focused = focusable().indexOf(document.activeElement);
  const term = elements.search.value.trim().toLocaleLowerCase("id-ID");
  const fragment = document.createDocumentFragment();
  const matches = [];
  for (const item of state.items) {
    const tree = activityNode(item);
    const unit = `${item.sub_unit_code} ${item.sub_unit_name}`.toLocaleLowerCase("id-ID");
    const node = term && unit.includes(term) ? tree : filterNode(tree, term);
    if (node) matches.push([item, node]);
  }
  const pages = Math.max(1, Math.ceil(matches.length / PAGE_SIZE));
  state.page = Math.min(state.page, pages - 1);
  elements.page.textContent = matches.length
    ? `Halaman ${state.page + 1} dari ${pages} (${matches.length} sub kegiatan)` : "";
  elements.previous.disabled = state.page === 0;
  elements.next.disabled = state.page >= pages - 1;
  pager.set(state.page, matches.length ? pages : 0);
  for (const [item, node] of matches.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE)) {
    const card = element("article", "manual-activity");
    const selection = selectionOf(item);
    if (!elements.unit.value) {
      card.append(element("div", "manual-unit-name", `${item.sub_unit_code} — ${item.sub_unit_name}`));
    }
    card.append(renderNode(item, node, selection, false, term));
    if (state.dirty.has(item.key)) {
      card.classList.add("is-dirty");
      const actions = element("div", "manual-actions");
      const save = element("button", "button button-primary", "Simpan");
      save.type = "button";
      save.addEventListener("click", () => void saveItems([item]));
      const cancel = element("button", "button button-secondary", "Batal");
      cancel.type = "button";
      cancel.addEventListener("click", () => {
        state.dirty.delete(item.key);
        render();
      });
      actions.append(element("span", "manual-note", "Belum disimpan"), save, cancel);
      card.append(actions);
    }
    fragment.append(card);
  }
  if (state.items.length && !fragment.childNodes.length) {
    fragment.append(element("p", "helper-text", "Tidak ada yang cocok dengan pencarian."));
  }
  elements.tree.replaceChildren(fragment);
  if (focused >= 0) focusable()[focused]?.focus({ preventScroll: true });
  elements.toggleAll.disabled = state.items.length === 0;
  elements.saveAll.disabled = state.dirty.size === 0;
  elements.saveAll.textContent = state.dirty.size ? `Simpan semua (${state.dirty.size})` : "Simpan semua";
}

async function saveItems(items) {
  elements.saveAll.disabled = true;
  setStatus("Menyimpan...");
  let saved = 0;
  try {
    for (const item of items) {
      const selections = Array.from(selectionOf(item), ([key, ids]) => {
        const [packageId, accountId] = key.split(":").map((part) => (part === "" ? null : Number(part)));
        return { paket_kelompok_id: packageId, rekening_id: accountId, subtagging_ids: [...ids] };
      });
      await fetchJson("/api/admin/tagging-tree", {
        method: "PUT",
        body: JSON.stringify({
          year: Number(elements.year.value), tahapan_id: Number(elements.stage.value),
          tagging_code: elements.type.value, sub_unit_id: item.sub_unit_id,
          sub_kegiatan_id: item.id, selections,
        }),
      });
      item.tags = selections;
      state.dirty.delete(item.key);
      saved += 1;
    }
    setStatus(`${saved} sub kegiatan tersimpan.`, "success");
  } catch (error) {
    setStatus(error.message, "error");
  }
  render();
  if (saved) document.dispatchEvent(new CustomEvent("tagging:changed", { detail: "manual" }));
}

const confirmDiscard = () => state.dirty.size === 0
  || window.confirm("Perubahan tagging manual belum disimpan. Buang perubahan?");

function clearTree(message) {
  state.request += 1;
  state.items = [];
  state.dirty.clear();
  state.open.clear();
  state.page = 0;
  render();
  setStatus(message);
}

async function loadTree() {
  if (!elements.year.value || !elements.stage.value || !elements.type.value) {
    clearTree("Pilih tahun, tahapan, dan jenis tagging.");
    return;
  }
  const request = ++state.request;
  const parameters = new URLSearchParams({
    year: elements.year.value, tahapan_id: elements.stage.value,
    tagging_code: elements.type.value,
  });
  if (elements.unit.value) parameters.set("sub_unit_id", elements.unit.value);
  setStatus("Memuat anggaran...");
  try {
    const result = await fetchJson(`/api/admin/tagging-tree?${parameters}`);
    if (request !== state.request) return;
    state.items = result.items.map((item) => ({ ...item, key: `${item.sub_unit_id}:${item.id}` }));
    state.subtypes = result.subtypes;
    state.dirty.clear();
    render();
    const tagged = result.items.filter((item) => item.tags.length).length;
    setStatus(`${result.items.length} sub kegiatan, ${tagged} sudah bertanda.`);
  } catch (error) {
    if (request === state.request) clearTree(error.message);
  }
}

function fill(select, placeholder, options, selected = "") {
  select.replaceChildren(new Option(placeholder, ""), ...options.map(([value, text]) => new Option(text, value)));
  select.disabled = options.length === 0;
  select.value = options.some(([value]) => value === selected) ? selected : "";
}

async function loadUnits() {
  const previous = elements.unit.value;
  let units = [];
  if (elements.year.value && elements.stage.value) {
    const parameters = new URLSearchParams({ year: elements.year.value, tahapan_id: elements.stage.value });
    units = (await fetchJson(`/api/admin/tagging-tree?${parameters}`)).sub_units;
  }
  fill(elements.unit, "Semua sub unit", units.map((u) => [String(u.id), `${u.code} — ${u.name}`]), previous);
}

async function loadYear() {
  const year = elements.year.value;
  fill(elements.stage, "Pilih tahapan", []);
  fill(elements.type, "Pilih jenis tagging", []);
  fill(elements.unit, "Semua sub unit", []);
  clearTree("Pilih tahun, tahapan, dan jenis tagging.");
  if (!year) return;
  try {
    const [stages, types] = await Promise.all([
      fetchJson(`/api/tahapan?year=${encodeURIComponent(year)}`),
      fetchJson(`/api/admin/tagging-types?year=${encodeURIComponent(year)}`),
    ]);
    if (year !== elements.year.value) return;
    fill(elements.stage, "Pilih tahapan", stages.tahapan.map((s) => [String(s.id), s.name]),
      String(stages.default_tahapan_id ?? ""));
    fill(elements.type, "Pilih jenis tagging", types.tagging_types.map((t) => [String(t.code), t.name]));
    await loadUnits();
    if (!types.tagging_types.length) {
      setStatus(`Belum ada jenis tagging tahun ${year}. Buat dulu di menu Tahapan dan Jenis Tagging.`, "error");
    }
  } catch (error) {
    setStatus(error.message, "error");
  }
}

// Ganti pilihan: minta konfirmasi bila ada yang belum disimpan, kembalikan nilai lama bila batal.
function onChange(select, action) {
  let previous = "";
  select.addEventListener("focus", () => { previous = select.value; });
  select.addEventListener("change", () => {
    if (!confirmDiscard()) {
      select.value = previous;
      return;
    }
    previous = select.value;
    state.dirty.clear();
    void action();
  });
}
onChange(elements.year, loadYear);
onChange(elements.stage, async () => { await loadUnits(); await loadTree(); });
onChange(elements.type, loadTree);
onChange(elements.unit, async () => { state.open.clear(); state.page = 0; await loadTree(); });
elements.search.addEventListener("input", () => { state.page = 0; render(); });
const goToPage = (page) => {
  state.page = page;
  render();
  elements.tree.scrollTop = 0;
};
const pager = window.PPM.attachPager({
  previous: elements.previous, next: elements.next, goTo: goToPage,
});
elements.previous.addEventListener("click", () => goToPage(state.page - 1));
elements.next.addEventListener("click", () => goToPage(state.page + 1));
elements.toggleAll.addEventListener("click", () => {
  if (state.open.size) {
    state.open.clear();
  } else {
    for (const item of state.items) {
      const node = activityNode(item);
      state.open.add(node.id);
      for (const child of node.children) state.open.add(child.id);
    }
  }
  render();
});
elements.saveAll.addEventListener("click", () => {
  void saveItems(state.items.filter((item) => state.dirty.has(item.key)));
});
window.addEventListener("beforeunload", (event) => {
  if (state.dirty.size) event.preventDefault();
});
// Daftar tagging/impor mengubah data: muat ulang pohon bila tidak ada perubahan yang tertunda.
document.addEventListener("tagging:changed", (event) => {
  if (event.detail !== "manual" && state.items.length && !state.dirty.size) void loadTree();
});

async function initialize() {
  try {
    const auth = await fetchJson("/api/auth/session");
    if (!auth.authenticated) return;
    state.csrfToken = auth.csrf_token;
    const years = (await fetchJson("/api/years")).years;
    const current = new Date().getFullYear();
    fill(elements.year, "Pilih tahun", years.map((y) => [String(y), String(y)]),
      String(years.includes(current) ? current : years[0] ?? ""));
    await loadYear();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

void initialize();
})();
