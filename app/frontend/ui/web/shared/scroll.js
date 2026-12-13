export function restoreScroll(view, position, reserveThrough = position) {
  view.style.minHeight = "";
  const padding = parseFloat(getComputedStyle(view.parentElement).paddingBottom);
  const bottom = view.getBoundingClientRect().bottom + window.scrollY + padding;
  const shortfall = reserveThrough + document.documentElement.clientHeight - bottom;
  if (position > 0 && shortfall > 0) {
    // Reserve enough space for the same scroll position when the new panel is shorter.
    view.style.minHeight = Math.ceil(view.offsetHeight + shortfall) + "px";
  }
  window.scrollTo(0, position);
}
