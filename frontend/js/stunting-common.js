"use strict";

// Helper bersama halaman tematik (Stunting, Kemiskinan; publik dan admin): format angka, grafik SVG, bilah, URL.
(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const numberFormat = new Intl.NumberFormat("id-ID");
  const percentFormat = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function el(tag, className = "", text = "") {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== "" && text != null) node.textContent = text;
    return node;
  }

  function svg(tag, attributes = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    return node;
  }

  // Modul halaman ini dari <body data-module="poverty">; bawaan stunting.
  const MODULES = {
    stunting: { code: "stunting", label: "Stunting", api: "/api/stunting", base: "/stunting" },
    poverty: { code: "poverty", label: "Kemiskinan", api: "/api/kemiskinan", base: "/kemiskinan" },
  };
  const currentModule = MODULES[document.body && document.body.dataset.module] || MODULES.stunting;

  const num = (value) => (value == null || Number.isNaN(Number(value)) ? "–" : numberFormat.format(value));
  const pct = (value) => (value == null ? "–" : `${percentFormat.format(value)}%`);

  const decimalFormat = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 });
  const indexFormat = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 3 });

  /** Nilai indikator menurut satuannya: persen, rupiah, ribu jiwa, indeks. */
  function valueFmt(value, unit) {
    if (value == null) return "–";
    const name = String(unit || "").toLowerCase();
    if (name === "%" || name === "persen" || name === "persentase") return pct(value);
    if (name.startsWith("rp")) return `Rp ${numberFormat.format(Math.round(value))}`;
    if (name === "indeks") return indexFormat.format(value);
    return `${decimalFormat.format(value)}${unit ? ` ${String(unit).toLowerCase()}` : ""}`;
  }

  function rupiah(value, short = false) {
    if (value == null) return "–";
    if (short) {
      const units = [[1e12, "T"], [1e9, "M"], [1e6, "Jt"]];
      for (const [size, label] of units) {
        if (Math.abs(value) >= size) {
          return `Rp ${new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 }).format(value / size)} ${label}`;
        }
      }
    }
    return `Rp ${numberFormat.format(value)}`;
  }

  function fileSize(bytes) {
    if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function statusBadge(status) {
    const final = status === "final";
    const badge = el("span", `stunting-badge ${final ? "is-final" : "is-draft"}`,
      final ? "Final (dokumen resmi tersedia)" : "Data sementara (dokumen resmi belum diunggah)");
    return badge;
  }

  /** Selisih poin persen; untuk stunting/wasting, turun = membaik. */
  function delta(current, previous, label) {
    if (current == null || previous == null) return null;
    const diff = Math.round((current - previous) * 100) / 100;
    const span = el("span", `stunting-delta ${diff < 0 ? "is-better" : diff > 0 ? "is-worse" : ""}`);
    const arrow = diff < 0 ? "▼" : diff > 0 ? "▲" : "■";
    span.textContent = `${arrow} ${percentFormat.format(Math.abs(diff))} poin vs ${label}`;
    return span;
  }

  async function getJson(url) {
    return window.PPM.fetchJson(url);
  }

  /**
   * Grafik garis SVG. points: [{label, values: {key: number|null}, note}], series: [{key, label, cls}].
   * Label nilai ditulis pada titik terakhir; tabel data tersembunyi menyertai untuk pembaca layar.
   */
  function lineChart(points, series, {
    height = 220, unit = "%", title = "Grafik", format = pct, axisFormat = null, floorMax = 1,
    minWidth = 560, right = 46, left = 40, step = 64, compact = false,
  } = {}) {
    const wrap = el("figure", `stunting-chart-figure${compact ? " is-compact" : ""}`);
    const width = Math.max(minWidth, points.length * step + left + right);
    const pad = { top: 18, right, bottom: 28, left };
    const all = points.flatMap((point) => series.map((item) => point.values[item.key])).filter((value) => value != null);
    const max = Math.max(floorMax, ...all) * 1.15;
    const chart = svg("svg", { class: "stunting-chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title });
    const innerWidth = width - pad.left - pad.right;
    const innerHeight = height - pad.top - pad.bottom;
    const x = (index) => pad.left + (points.length === 1 ? innerWidth / 2 : (index * innerWidth) / (points.length - 1));
    const y = (value) => pad.top + innerHeight - (value / max) * innerHeight;
    for (let step = 0; step <= 4; step += 1) {
      const value = (max / 4) * step;
      chart.append(svg("line", { class: "grid-line", x1: pad.left, x2: width - pad.right, y1: y(value), y2: y(value) }));
      const text = svg("text", { x: pad.left - 6, y: y(value) + 4, "text-anchor": "end" });
      text.textContent = axisFormat ? axisFormat(value) : `${Math.round(value)}${unit}`;
      chart.append(text);
    }
    points.forEach((point, index) => {
      const text = svg("text", { x: x(index), y: height - 8, "text-anchor": "middle" });
      text.textContent = point.label;
      chart.append(text);
    });
    for (const item of series) {
      const coords = points
        .map((point, index) => [index, point.values[item.key]])
        .filter(([, value]) => value != null);
      if (!coords.length) continue;
      chart.append(svg("path", {
        class: `series-line series-${item.cls}`,
        fill: "none",
        d: coords.map(([index, value], i) => `${i ? "L" : "M"}${x(index).toFixed(1)},${y(value).toFixed(1)}`).join(" "),
      }));
      for (const [index, value] of coords) {
        const dot = svg("circle", { class: `series-dot series-${item.cls}`, cx: x(index), cy: y(value), r: 3.5 });
        const tip = svg("title");
        tip.textContent = `${item.label} ${points[index].label}: ${format(value)}${points[index].note ? ` (${points[index].note})` : ""}`;
        dot.append(tip);
        chart.append(dot);
      }
      const [lastIndex, lastValue] = coords[coords.length - 1];
      const label = svg("text", { class: "point-label", x: x(lastIndex) + 7, y: y(lastValue) + 4 });
      label.textContent = format(lastValue);
      chart.append(label);
    }
    const scroll = el("div", "table-scroll");
    scroll.append(chart);
    const legend = el("ul", "stunting-legend");
    for (const item of series) {
      const entry = el("li");
      entry.append(el("i", `is-${item.cls}`), document.createTextNode(item.label));
      legend.append(entry);
    }
    // Tabel dibungkus div: elemen <table> tidak menyusut ke 1px dan bisa melebarkan halaman.
    const hidden = el("div", "visually-hidden");
    const table = el("table");
    hidden.append(table);
    const head = el("tr");
    head.append(el("th", "", "Periode"), ...series.map((item) => el("th", "", item.label)));
    table.append(head);
    for (const point of points) {
      const row = el("tr");
      row.append(el("td", "", point.label), ...series.map((item) => el("td", "", format(point.values[item.key]))));
      table.append(row);
    }
    wrap.append(scroll, legend, hidden);
    return wrap;
  }

  /** Daftar bilah horizontal: items [{name, sub, value, display, href}]. */
  function bars(items, { cls = "", max = null } = {}) {
    const list = el("ul", "stunting-bars");
    const top = max ?? Math.max(...items.map((item) => item.value || 0), 1);
    for (const item of items) {
      const row = el("li", "stunting-bar");
      const name = el("span", "stunting-bar-name");
      name.title = item.name;
      if (item.href) {
        const link = el("a", "", item.name);
        link.href = item.href;
        name.append(link);
      } else {
        name.append(document.createTextNode(item.name));
      }
      if (item.sub) name.append(el("small", "", item.sub));
      const track = el("span", "stunting-bar-track");
      track.setAttribute("aria-hidden", "true");
      const fill = el("span", `stunting-bar-fill ${cls}`);
      fill.style.width = `${Math.max(1, ((item.value || 0) / top) * 100)}%`;
      track.append(fill);
      row.append(name, track, el("span", "stunting-bar-value", item.display));
      list.append(row);
    }
    return list;
  }

  function params() {
    return new URLSearchParams(window.location.search);
  }

  function setParams(values) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(values)) {
      if (value !== "" && value != null) search.set(key, value);
    }
    const query = search.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
  }

  function option(value, label, selected = false) {
    const node = el("option", "", label);
    node.value = String(value);
    node.selected = selected;
    return node;
  }

  function fileItem(file) {
    const item = el("li", "stunting-file");
    const text = el("div");
    text.append(
      el("p", "stunting-file-title", file.title),
      el("p", "stunting-file-meta",
        [file.category_label || file.role_label, file.year, fileSize(file.size_bytes), `diunggah ${file.uploaded_at}`]
          .filter(Boolean).join(" · ")),
    );
    const link = el("a", "button button-secondary", "Unduh");
    link.href = file.download_url;
    link.setAttribute("aria-label", `Unduh ${file.title}`);
    item.append(text, link);
    return item;
  }

  window.Stunting = {
    module: currentModule, valueFmt, el, svg, num, pct, rupiah, fileSize, statusBadge, delta, getJson,
    lineChart, bars, params, setParams, option, fileItem,
    MONTHS: ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
      "September", "Oktober", "November", "Desember"],
    SOURCE_NOTE: "Sumber: e-PPGBM (penimbangan rutin di posyandu), Dinas Kesehatan Kota Tegal. "
      + "Persen dihitung terhadap baduta yang diukur. Angka ini berbeda dari prevalensi hasil survei "
      + "(SSGI/SKI) yang dipakai untuk target nasional dan daerah.",
  };
})();
