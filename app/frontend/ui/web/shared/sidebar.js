import { byId } from "./dom.js";

export function mountSidebar() {
  const panel = byId("sidebar");
  const toggle = byId("sidebar-toggle");
  const trigger = toggle.parentElement;
  const shell = panel.closest(".shell");
  const main = shell.querySelector("main");
  const scrim = shell.querySelector(".sidebar-scrim");
  const mobile = matchMedia("(max-width: 850px)");

  function updateEdgeHover(event) {
    // The moving button can receive pointer events beyond the fixed reveal area.
    const { left, right, top, bottom } = trigger.getBoundingClientRect();
    const inside = event.clientX >= left && event.clientX < right
      && event.clientY >= top && event.clientY < bottom;
    trigger.classList.toggle("edge-hovered", inside && event.pointerType !== "touch");
  }

  trigger.addEventListener("pointerenter", updateEdgeHover);
  trigger.addEventListener("pointermove", updateEdgeHover);
  trigger.addEventListener("pointerdown", updateEdgeHover);
  trigger.addEventListener("pointerleave", () => trigger.classList.remove("edge-hovered"));

  function setOpen(open) {
    shell.dataset.sidebar = open ? "open" : "closed";
    toggle.setAttribute("aria-expanded", String(open));
    const label = open ? "Close workspace navigation" : "Open workspace navigation";
    toggle.setAttribute("aria-label", label);
    panel.inert = !open;
    main.inert = mobile.matches && open;
  }

  const open = () => shell.dataset.sidebar === "open";
  const close = () => {
    setOpen(false);
    toggle.focus({ preventScroll: true });
  };

  toggle.addEventListener("click", () => setOpen(!open()));
  scrim.addEventListener("click", close);
  panel.addEventListener("click", event => {
    if (event.target.closest("[data-view]")) close();
  }, { capture: true });
  document.addEventListener("pointerdown", event => {
    if (open() && !mobile.matches && !panel.contains(event.target) && !toggle.contains(event.target)) {
      setOpen(false);
    }
  });
  document.addEventListener("keydown", event => {
    if (!open()) return;
    if (event.key === "Escape" && !event.defaultPrevented) {
      event.preventDefault();
      if (mobile.matches || panel.contains(event.target) || event.target === toggle) close();
      else setOpen(false);
    } else if (event.key === "Tab" && mobile.matches) {
      const last = [...panel.querySelectorAll("a[href], button:not(:disabled)")].at(-1);
      if (event.shiftKey && event.target === toggle) {
        event.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!event.shiftKey && event.target === last) {
        event.preventDefault();
        toggle.focus({ preventScroll: true });
      }
    }
  });
  mobile.addEventListener("change", () => {
    const focusedInside = panel.contains(document.activeElement);
    if (focusedInside) close();
    else setOpen(false);
  });
  requestAnimationFrame(() => requestAnimationFrame(() => shell.classList.add("sidebar-ready")));
}
