export const byId = id => document.getElementById(id);

export function element(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value !== null && value !== false && value !== undefined) node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children);
  return node;
}

export function message(node, text = "") {
  node.hidden = !text;
  if (node.textContent !== text) node.textContent = text;
}
