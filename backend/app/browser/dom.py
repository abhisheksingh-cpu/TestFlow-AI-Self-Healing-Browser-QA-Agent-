"""Turn a live page into a short numbered list of interactive elements.

Why not send HTML? It is huge and noisy. A numbered list of ~60 elements is cheap,
and lets the LLM answer "click 7" instead of inventing a selector.
"""

from typing import Any

from app.models.agent import PageElement

# Runs inside the page. Returns one record per visible, enabled, interactive element.
EXTRACT_JS = r"""
(maxElements) => {
  const q = (s) => s.replace(/\\\\/g, "\\\\\\\").replace(/"/g, '\\"');
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = window.getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && st.display !== "none";
  };
  const cssPath = (el) => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node.tagName.toLowerCase() !== "html") {
      let i = 1, sib = node;
      while ((sib = sib.previousElementSibling)) { if (sib.tagName === node.tagName) i++; }
      parts.unshift(`${node.tagName.toLowerCase()}:nth-of-type(${i})`);
      node = node.parentElement;
    }
    return parts.join(" > ");
  };
  const nodes = document.querySelectorAll('a[href], button, input, select, textarea, [role="button"]');
  const candidates = [];
  let order = 0;
  for (const el of nodes) {
    if (!visible(el) || el.disabled) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "input" && type === "hidden") continue;

    let role = "button";
    if (tag === "a") role = "link";
    else if (tag === "select") role = "select";
    else if (tag === "textarea") role = "input";
    else if (tag === "input") role = ["submit", "button", "reset"].includes(type) ? "button" : "input";

    const assoc = el.labels && el.labels.length ? el.labels[0].innerText : "";
    const isTextField = role === "input";
    const label = (
      el.getAttribute("aria-label") || assoc || el.getAttribute("placeholder") ||
      (isTextField ? "" : (el.innerText || el.value || "")) ||
      el.getAttribute("title") || el.getAttribute("name") || ""
    ).trim().replace(/\\s+/g, " ").slice(0, 60);

    const locators = [];
    const testid = el.getAttribute("data-testid");
    if (testid) locators.push(`[data-testid="${q(testid)}"]`);
    if (el.id) locators.push(`[id="${q(el.id)}"]`);
    const aria = el.getAttribute("aria-label");
    if (aria) locators.push(`[aria-label="${q(aria)}"]`);
    const name = el.getAttribute("name");
    if (name) locators.push(`${tag}[name="${q(name)}"]`);
    const ph = el.getAttribute("placeholder");
    if (ph) locators.push(`${tag}[placeholder="${q(ph)}"]`);
    if ((role === "button" || role === "link") && label) locators.push(`role=${role}[name="${q(label)}"]`);
    locators.push(cssPath(el));

    const inProductCard = role === "link" && Boolean(
      el.closest('.product_pod, [itemtype*="Product"], [class*="product-card"], [class*="product-item"]')
    );
    candidates.push({
      priority: inProductCard ? 0 : 1,
      order: order++,
      element: {
        role, text: label, inputType: type, placeholder: ph || "",
        href: role === "link" && (el.href.startsWith("http://") || el.href.startsWith("https://")) ? el.href : "",
        locators
      }
    });
  }

  // Product cards often appear after a long sidebar/menu in DOM order. Put their links
  // first so the bounded observation still includes the actual listing, preserving the
  // DOM order among product links (and therefore the meaning of "first product").
  candidates.sort((a, b) => a.priority - b.priority || a.order - b.order);
  return candidates.slice(0, maxElements).map(candidate => candidate.element);
}
"""


# Runs inside the page on the element a click failed on. Returns what is sitting on top of it,
# such as "div#cookie-banner", or null if nothing covers it. Unlike the browser's error text, this
# does not depend on the browser's wording, which differs between Chromium, Edge and versions.
COVER_JS = r"""
(el) => {
  const r = el.getBoundingClientRect();
  const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  if (!top || el.contains(top) || top.contains(el)) return null;
  return top.tagName.toLowerCase() + (top.id ? "#" + top.id : "");
}
"""


def parse_elements(raw: list[dict[str, Any]]) -> list[PageElement]:
    """Number the raw records from 1..N (humans and LLMs both prefer 1-based)."""
    return [
        PageElement(
            ref=i,
            role=item["role"],
            text=item.get("text", ""),
            input_type=item.get("inputType", ""),
            placeholder=item.get("placeholder", ""),
            href=item.get("href", ""),
            locators=item.get("locators", []),
        )
        for i, item in enumerate(raw, start=1)
    ]
