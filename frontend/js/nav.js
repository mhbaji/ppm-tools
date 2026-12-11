// Public menu: dropdown groups and the small-screen "Menu" toggle.
// Without this script the groups still open on hover/focus and the menu stays visible.
(() => {
  const header = document.querySelector("[data-site-header]");
  if (!header) return;
  header.classList.add("js-nav");
  const toggle = header.querySelector(".nav-toggle");
  const groups = [...header.querySelectorAll("[data-nav-group]")];

  function setGroup(group, open) {
    group.classList.toggle("is-open", open);
    group.querySelector(".nav-group-toggle").setAttribute("aria-expanded", String(open));
  }

  function closeAll(except) {
    for (const group of groups) if (group !== except) setGroup(group, false);
  }

  for (const group of groups) {
    const button = group.querySelector(".nav-group-toggle");
    button.addEventListener("click", () => {
      const open = !group.classList.contains("is-open");
      closeAll(group);
      setGroup(group, open);
      if (open) group.querySelector(".nav-menu a")?.focus({ preventScroll: true });
    });
    group.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !group.classList.contains("is-open")) return;
      setGroup(group, false);
      button.focus();
    });
  }

  toggle?.addEventListener("click", () => {
    const open = !header.classList.contains("nav-open");
    header.classList.toggle("nav-open", open);
    toggle.setAttribute("aria-expanded", String(open));
  });

  document.addEventListener("click", (event) => {
    if (!header.contains(event.target)) closeAll();
  });
  header.addEventListener("focusout", (event) => {
    if (event.relatedTarget && !header.contains(event.relatedTarget)) closeAll();
  });
})();
