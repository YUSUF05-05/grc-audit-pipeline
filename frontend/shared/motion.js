const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const reveals = new WeakMap();
const surfaceEase = "cubic-bezier(.22,.8,.25,1)";

export function disclosure(details) {
  const summary = details.querySelector("summary");
  let animation;
  let expanded = details.open;
  summary.addEventListener("click", event => {
    if (reduced.matches && !animation) return;
    event.preventDefault();
    const from = details.getBoundingClientRect().height;
    animation?.cancel();
    animation = undefined;
    expanded = !expanded;
    details.open = expanded;
    const to = details.getBoundingClientRect().height;
    if (reduced.matches || Math.abs(from - to) < 1) return;
    details.open = true;
    animation = details.animate(
      [{ height: from + "px", overflow: "hidden" }, { height: to + "px", overflow: "hidden" }],
      { duration: 260, easing: surfaceEase },
    );
    animation.onfinish = () => {
      details.open = expanded;
      animation = undefined;
    };
  });
  details.addEventListener("toggle", () => {
    if (!animation) expanded = details.open;
  });
  return details;
}

export function reveal(element) {
  reveals.get(element)?.cancel();
  if (reduced.matches) return;
  const animation = element.animate(
    [{ opacity: 0.35, transform: "translateY(6px)" }, { opacity: 1, transform: "translateY(0)" }],
    { duration: 210, easing: surfaceEase },
  );
  reveals.set(element, animation);
  animation.addEventListener("finish", () => {
    if (reveals.get(element) === animation) reveals.delete(element);
  }, { once: true });
}

export function floatingDock(space, panel) {
  let floating = false;
  let frame = 0;
  function update() {
    frame = 0;
    const scroll = window.scrollY;
    const atDock = space.getBoundingClientRect().top <= 15;
    if (scroll <= 6 || !atDock) floating = false;
    else if (scroll > 36) floating = true;
    panel.classList.toggle("floating", floating);
  }
  const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
  addEventListener("scroll", schedule, { passive: true });
  addEventListener("resize", schedule);
}

export function segment(root, activate) {
  const pill = root.querySelector(".selection");
  const buttons = () => [...root.querySelectorAll('[role="tab"]')];
  const stops = () => buttons().filter(button => !button.disabled).map(button => ({
    button, center: button.offsetLeft + button.offsetWidth / 2, width: button.offsetWidth,
  }));
  let selected;
  let position = 0;
  let velocity = 0;
  let target = 0;
  let width = 0;
  let widthVelocity = 0;
  let targetWidth = 0;
  let frame = 0;
  let last = 0;
  let gesture;
  let ignoreClick = false;

  function paint() {
    pill.style.transform = "translate3d(" + position + "px,0,0)";
    pill.style.width = width + "px";
  }

  function animate(now) {
    const dt = Math.min((now - last) / 1000, 0.035);
    last = now;
    // Small integration steps preserve velocity when the destination changes.
    const count = Math.max(1, Math.ceil(dt / 0.005));
    const interval = dt / count;
    for (let index = 0; index < count; index++) {
      velocity += (385 * (target - position) - 29 * velocity) * interval;
      widthVelocity += (440 * (targetWidth - width) - 34 * widthVelocity) * interval;
      position += velocity * interval;
      width += widthVelocity * interval;
    }
    if (Math.abs(position - target) < 0.2 && Math.abs(velocity) < 2
      && Math.abs(width - targetWidth) < 0.2 && Math.abs(widthVelocity) < 2) {
      position = target;
      width = targetWidth;
      velocity = 0;
      widthVelocity = 0;
      frame = 0;
    } else {
      frame = requestAnimationFrame(animate);
    }
    paint();
  }

  function move(button, instant = false) {
    if (!button?.offsetWidth) return;
    target = button.offsetLeft;
    targetWidth = button.offsetWidth;
    pill.style.top = button.offsetTop + "px";
    pill.style.height = button.offsetHeight + "px";
    if (instant || reduced.matches) {
      cancelAnimationFrame(frame);
      frame = 0;
      position = target;
      width = targetWidth;
      velocity = 0;
      widthVelocity = 0;
      paint();
    } else if (!frame) {
      last = performance.now();
      frame = requestAnimationFrame(animate);
    }
  }

  function keepVisible(button) {
    if (!button?.offsetWidth) return;
    const left = button.offsetLeft;
    const right = left + button.offsetWidth;
    if (left < root.scrollLeft) {
      root.scrollLeft = left;
    } else if (right > root.scrollLeft + root.clientWidth) {
      root.scrollLeft = right - root.clientWidth;
    }
  }

  function select(button, instant = false) {
    if (!button) return;
    const first = !selected;
    selected = button;
    for (const option of buttons()) {
      option.setAttribute("aria-selected", String(option === selected));
      option.tabIndex = option === selected ? 0 : -1;
    }
    keepVisible(button);
    move(button, first || instant);
  }

  function pointerPosition(event) {
    return event.clientX - root.getBoundingClientRect().left + root.scrollLeft;
  }

  function follow(event) {
    const options = stops();
    if (!options.length) return;
    const x = pointerPosition(event) - gesture.grab;
    const center = Math.max(options[0].center, Math.min(x, options.at(-1).center));
    const index = options.findIndex(option => option.center >= center);
    const right = options[index];
    const left = options[Math.max(0, index - 1)];
    const fraction = right === left ? 0 : (center - left.center) / (right.center - left.center);
    width = left.width + (right.width - left.width) * fraction;
    const next = center - width / 2;
    const elapsed = event.timeStamp - gesture.time;
    if (elapsed > 0) velocity = Math.max(-1100, Math.min(1100, 1000 * (next - position) / elapsed));
    gesture.time = event.timeStamp;
    position = next;
    paint();
  }

  function end(event, commit) {
    if (event.pointerId !== gesture?.id) return;
    const { dragging, time } = gesture;
    gesture = undefined;
    if (!dragging) return;
    root.classList.remove("dragging");
    ignoreClick = true;
    setTimeout(() => { ignoreClick = false; }, 0);
    if (root.hasPointerCapture(event.pointerId)) root.releasePointerCapture(event.pointerId);
    const impulse = commit && event.timeStamp - time < 90 ? velocity : 0;
    const reach = Math.max(-width * .3, Math.min(impulse * .045, width * .3));
    const projected = position + width / 2 + reach;
    const button = commit && stops().find((option, index, options) => {
      const next = options[index + 1];
      return !next || projected <= (option.center + next.center) / 2;
    })?.button;
    velocity = button && (button.offsetLeft - position) * impulse > 0 ? impulse : 0;
    if (button) {
      activate(button);
      button.focus({ preventScroll: true });
    }
    move(selected);
  }

  function cancel() {
    if (gesture) end({ pointerId: gesture.id }, false);
  }

  root.addEventListener("pointerdown", event => {
    const button = event.target.closest('[role="tab"]');
    if (event.button !== 0 || !event.isPrimary || !button || button.disabled) return;
    if (event.pointerType === "touch" && root.classList.contains("can-scroll") && button !== selected) return;
    const x = pointerPosition(event);
    const grab = x >= position && x <= position + width ? x - position - width / 2 : 0;
    gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, grab, time: event.timeStamp, dragging: false };
  });
  root.addEventListener("pointermove", event => {
    if (event.pointerId !== gesture?.id) return;
    // Trackpads can resume reporting hover after releasing outside the control.
    if (!(event.buttons & 1)) {
      end(event, true);
      return;
    }
    if (!gesture.dragging) {
      const dx = Math.abs(event.clientX - gesture.x);
      if (dx < 6 || dx <= Math.abs(event.clientY - gesture.y)) return;
      root.setPointerCapture(event.pointerId);
      cancelAnimationFrame(frame);
      frame = 0;
      velocity = 0;
      widthVelocity = 0;
      gesture.dragging = true;
      root.classList.add("dragging");
    }
    follow(event);
  });
  window.addEventListener("pointerup", event => end(event, true), true);
  window.addEventListener("pointercancel", event => end(event, false), true);
  window.addEventListener("blur", cancel);
  root.addEventListener("lostpointercapture", event => {
    if (event.target === root) end(event, false);
  });
  root.addEventListener("click", event => {
    const button = event.target.closest('[role="tab"]');
    if (button && !ignoreClick) activate(button);
  });
  root.addEventListener("keydown", event => {
    if (event.key === "Escape" && gesture) {
      cancel();
      return;
    }
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    const options = buttons().filter(button => !button.disabled);
    const offset = event.key === "ArrowRight" ? 1 : -1;
    const focused = options.indexOf(event.target);
    const index = focused < 0 ? options.indexOf(selected) : focused;
    const next = event.key === "Home" ? options[0] : event.key === "End" ? options.at(-1)
      : options[(index + offset + options.length) % options.length];
    if (!next) return;
    event.preventDefault();
    activate(next);
    next.focus({ preventScroll: true });
  });
  new ResizeObserver(() => {
    const lastTab = buttons().at(-1);
    root.classList.toggle("can-scroll", Boolean(lastTab && lastTab.offsetLeft + lastTab.offsetWidth > root.clientWidth));
    if (!gesture?.dragging) {
      keepVisible(selected);
      move(selected, true);
    }
  }).observe(root);
  reduced.addEventListener("change", () => move(selected, true));
  return select;
}
