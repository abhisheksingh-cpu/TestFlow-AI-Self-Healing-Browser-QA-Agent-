"""Framework-neutral browser perception.

The extractor deliberately relies on browser semantics (native controls, ARIA roles,
labels, state and relationships), not website names, CSS frameworks or URL conventions.
"""

from typing import Any

from app.models.agent import PageElement

# Runs in the page. Keep the payload bounded, but include custom ARIA controls and
# keyboard-focusable widgets in addition to native HTML controls.
EXTRACT_JS = r"""
(maxElements) => {
  const clean = (value, limit = 100) => (value || "").replace(/\s+/g, " ").trim().slice(0, limit);
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== "hidden" &&
      st.display !== "none" && Number(st.opacity || 1) > 0;
  };
  const cssPath = (el) => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node.tagName.toLowerCase() !== "html") {
      if (node.id) { parts.unshift("#" + CSS.escape(node.id)); break; }
      let i = 1, sibling = node;
      while ((sibling = sibling.previousElementSibling)) {
        if (sibling.tagName === node.tagName) i++;
      }
      parts.unshift(node.tagName.toLowerCase() + ":nth-of-type(" + i + ")");
      node = node.parentElement;
    }
    return parts.join(" > ");
  };
  const labelledBy = (el) => clean((el.getAttribute("aria-labelledby") || "")
    .split(/\s+/).map(id => document.getElementById(id)?.innerText || "").join(" "));
  const native = "a[href],button,input,select,textarea,summary";
  const candidates = [];
  const seen = new Set();
  const nodes = document.querySelectorAll(
    native + ',[role],[tabindex]:not([tabindex="-1"]),[contenteditable="true"],[onclick]'
  );
  let order = 0;
  const interactiveRoles = new Set([
    "button","link","textbox","searchbox","combobox","listbox","option",
    "checkbox","radio","switch","slider","spinbutton","menuitem","menuitemcheckbox",
    "menuitemradio","tab","treeitem"
  ]);
  for (const el of nodes) {
    if (seen.has(el) || !visible(el)) continue;
    seen.add(el);
    const tag = el.tagName.toLowerCase();
    const type = clean(el.getAttribute("type"), 30).toLowerCase();
    const semanticRole = clean(el.getAttribute("role"), 40).toLowerCase() ||
      (tag === "a" ? "link" : tag === "button" || tag === "summary" ? "button" :
       tag === "select" ? "combobox" : tag === "textarea" ? "textbox" :
       tag === "input" ? (type === "search" ? "searchbox" :
         ["checkbox","radio","range","number"].includes(type) ? (type === "range" ? "slider" : type) : "textbox") :
       el.isContentEditable ? "textbox" : "");
    const focusable = el.tabIndex >= 0 || el.hasAttribute("onclick") || el.isContentEditable;
    if (!interactiveRoles.has(semanticRole) && !focusable) continue;
    if (el.disabled || el.getAttribute("aria-disabled") === "true" || type === "hidden") continue;

    const associated = el.labels?.length ? clean([...el.labels].map(x => x.innerText).join(" ")) : "";
    const accessibleName = clean(
      el.getAttribute("aria-label") || labelledBy(el) || associated ||
      el.getAttribute("title") || el.getAttribute("placeholder") ||
      (semanticRole === "textbox" || semanticRole === "searchbox" ? "" : el.innerText) ||
      el.value || el.getAttribute("name")
    );
    const label = accessibleName || clean(el.getAttribute("name"));
    const role = semanticRole === "link" ? "link" :
      ["textbox","searchbox","spinbutton"].includes(semanticRole) ? "input" :
      ["combobox","listbox"].includes(semanticRole) && tag === "select" ? "select" :
      tag === "select" ? "select" : "button";

    const componentType = semanticRole === "checkbox" || type === "checkbox" ? "checkbox" :
      semanticRole === "radio" || type === "radio" ? "radio" :
      semanticRole === "switch" ? "switch" :
      semanticRole === "slider" || type === "range" ? "slider" :
      semanticRole === "combobox" || tag === "select" ? "select" :
      semanticRole === "searchbox" || type === "search" ? "search" :
      semanticRole === "textbox" || ["text","email","password","number","tel","url"].includes(type) ||
        tag === "textarea" || el.isContentEditable ? "text-input" :
      semanticRole === "tab" ? "tab" :
      semanticRole === "option" ? "option" :
      semanticRole === "menuitem" ? "menu-item" :
      semanticRole === "link" ? "link" : "button";

    const state = {
      checked: typeof el.checked === "boolean" ? el.checked :
        (el.getAttribute("aria-checked") === "true" ? true :
         el.getAttribute("aria-checked") === "false" ? false : null),
      selected: typeof el.selected === "boolean" ? el.selected : el.getAttribute("aria-selected") === "true",
      expanded: el.getAttribute("aria-expanded") === "true" ? true :
        el.getAttribute("aria-expanded") === "false" ? false : null,
      pressed: el.getAttribute("aria-pressed") === "true" ? true :
        el.getAttribute("aria-pressed") === "false" ? false : null,
      required: Boolean(el.required || el.getAttribute("aria-required") === "true"),
      readonly: Boolean(el.readOnly || el.getAttribute("aria-readonly") === "true"),
      value: ["password","hidden"].includes(type) ? null :
        (typeof el.value === "string" && el.value ? clean(el.value, 80) : null)
    };

    const locators = [];
    const testid = el.getAttribute("data-testid");
    if (testid) locators.push('[data-testid="' + CSS.escape(testid) + '"]');
    if (el.id) locators.push("#" + CSS.escape(el.id));
    if (accessibleName && semanticRole) {
      locators.push('role=' + semanticRole + '[name="' + accessibleName.replace(/"/g, '\\"') + '"]');
    }
    const name = el.getAttribute("name");
    if (name) locators.push(tag + '[name="' + CSS.escape(name) + '"]');
    const ph = el.getAttribute("placeholder");
    if (ph) locators.push(tag + '[placeholder="' + CSS.escape(ph) + '"]');
    if (type) locators.push(tag + '[type="' + CSS.escape(type) + '"]');
    locators.push(cssPath(el));

    const container = el.closest('label,fieldset,form,[role="group"],[role="radiogroup"],[role="dialog"],article,li,section') ||
      el.parentElement;
    const context = clean(container?.innerText || "", 180);
    const description = clean(el.getAttribute("aria-description") || el.getAttribute("title"));
    const options = tag === "select"
      ? [...el.options].filter(o => !o.disabled).slice(0, 30).map(o => clean(o.label || o.textContent, 80))
      : [];
    const href = tag === "a" && el.href ? el.href : "";
    const inCard = Boolean(el.closest('article,li,[itemtype*="Product"],[class*="card"],[class*="product"]'));
    candidates.push({
      priority: inCard && (role === "link" || componentType === "button") ? 0 : 1,
      order: order++,
      element: {
        role, text: label.slice(0, 80), inputType: type, placeholder: clean(ph, 100),
        href, locators, semanticRole, tagName: tag, componentType,
        accessibleName: accessibleName.slice(0, 100), description,
        state, context, options
      }
    });
  }
  candidates.sort((a, b) => a.priority - b.priority || a.order - b.order);
  return candidates.slice(0, maxElements).map(x => x.element);
}
"""

COVER_JS = r"""
(el) => {
  const r = el.getBoundingClientRect();
  const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  if (!top || el.contains(top) || top.contains(el)) return null;
  return top.tagName.toLowerCase() + (top.id ? "#" + top.id : "");
}
"""


def parse_elements(raw: list[dict[str, Any]]) -> list[PageElement]:
    """Convert browser-native semantic records into stable, numbered model objects."""
    return [
        PageElement(
            ref=i,
            role=item["role"],
            text=item.get("text", ""),
            input_type=item.get("inputType", ""),
            placeholder=item.get("placeholder", ""),
            href=item.get("href", ""),
            locators=item.get("locators", []),
            semantic_role=item.get("semanticRole", ""),
            tag_name=item.get("tagName", ""),
            component_type=item.get("componentType", ""),
            accessible_name=item.get("accessibleName", ""),
            description=item.get("description", ""),
            state=item.get("state", {}),
            context=item.get("context", ""),
            options=item.get("options", []),
        )
        for i, item in enumerate(raw, start=1)
    ]
