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
  const labelledBy = (el) => {
    const root = el.getRootNode();
    const lookup = (id) => root.getElementById?.(id) || document.getElementById(id);
    return clean((el.getAttribute("aria-labelledby") || "")
      .split(/\s+/).map(id => lookup(id)?.innerText || "").join(" "));
  };
  const native = "a[href],button,input,select,textarea,summary";
  const selector = native + ',[role],[tabindex]:not([tabindex="-1"]),[contenteditable="true"],[onclick]';
  const candidates = [];
  const seen = new Set();
  const nodes = [];
  // Traverse open shadow roots as part of the same composed interactive surface.
  // Playwright's CSS/role locators can pierce open shadow roots, so extracted
  // semantic metadata remains actionable without site-specific selectors.
  const collect = (root) => {
    for (const el of root.querySelectorAll(selector)) {
      nodes.push(el);
      if (el.shadowRoot) collect(el.shadowRoot);
    }
  };
  collect(document);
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
        state, context, options,
        boundingBox: (() => { const r = el.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height)}; })(),
        isContentEditable: Boolean(el.isContentEditable)
      }
    });
  }
  candidates.sort((a, b) => a.priority - b.priority || a.order - b.order);
  return candidates.slice(0, maxElements).map(x => x.element);
}
"""

# Extract bounded, typed content regions as well as controls. This lets the planner reason
# over tables, lists, cards and page landmarks without relying on site-specific selectors.
STRUCTURE_JS = r"""
() => {
  const clean = (v, n = 180) => (v || "").replace(/\s+/g, " ").trim().slice(0, n);
  const visible = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== "none" && s.visibility !== "hidden";
  };
  const all = (selector) => {
    const found = [];
    const visit = (root) => {
      for (const el of root.querySelectorAll(selector)) {
        found.push(el);
        if (el.shadowRoot) visit(el.shadowRoot);
      }
    };
    visit(document);
    return found;
  };
  const take = (selector, kind, limit = 12) => all(selector)
    .filter(visible).slice(0, limit).map(el => ({
      kind,
      text: clean(el.innerText, kind === "table" ? 1200 : 500),
      label: clean(el.getAttribute("aria-label") || el.getAttribute("title")),
      role: clean(el.getAttribute("role"), 40)
    })).filter(x => x.text || x.label);
  const tables = all("table,[role='table'],[role='grid']")
    .filter(visible).slice(0, 8).map(table => {
      const allRows = [...table.querySelectorAll("tr,[role='row']")];
      const rows = allRows.slice(0, 30).map(row =>
        [...row.querySelectorAll("th,td,[role='columnheader'],[role='gridcell'],[role='rowheader']")]
          .slice(0, 16).map(cell => clean(cell.innerText, 120))
      ).filter(row => row.length);
      const hasWideRow = allRows.some(row =>
        row.querySelectorAll("th,td,[role='columnheader'],[role='gridcell'],[role='rowheader']").length > 16
      );
      const hasLongCell = allRows.some(row =>
        [...row.querySelectorAll("th,td,[role='columnheader'],[role='gridcell'],[role='rowheader']")]
          .some(cell => (cell.innerText || "").replace(/\s+/g, " ").trim().length > 120)
      );
      return {
        kind:"table",
        label:clean(table.getAttribute("aria-label") || table.querySelector("caption")?.innerText),
        rows,
        row_count:allRows.length,
        has_header:Boolean(table.querySelector("thead th,thead [role='columnheader'],th[scope='col'],[role='columnheader']")),
        truncated:allRows.length > 30 || hasWideRow || hasLongCell
      };
    });
  const lists = all("ul,ol,[role='list']")
    .filter(visible).slice(0, 10).map(list => ({
      kind:"list",
      label:clean(list.getAttribute("aria-label")),
      items:[...list.querySelectorAll(":scope > li,:scope > [role='listitem']")]
        .slice(0, 30).map(item => clean(item.innerText, 220)).filter(Boolean)
    })).filter(x => x.items.length);
  const cards = all("article,[itemtype*='Product'],[role='article']")
    .filter(visible).slice(0, 30).map(card => ({
      kind:"card",
      label:clean(card.getAttribute("aria-label") || card.querySelector("h1,h2,h3,h4")?.innerText),
      text:clean(card.innerText, 500),
      title_candidates:[...card.querySelectorAll("a[title],h1[title],h2[title],h3[title],h4[title],[itemprop='name'][content]")].slice(0, 8).map(el => clean(el.getAttribute("title") || el.getAttribute("content"), 220)).filter(Boolean),
      links:[...card.querySelectorAll("a[href]")].slice(0, 5).map(a => ({
        text:clean(a.innerText, 100), title:clean(a.getAttribute("title"), 220), aria_label:clean(a.getAttribute("aria-label"), 220), href:a.href
      }))
    })).filter(x => x.text);
  const headings = take("h1,h2,h3,h4,h5,h6,[role='heading']", "heading", 24);
  const landmarks = take("main,nav,header,footer,aside,[role='main'],[role='navigation'],[role='complementary'],[role='contentinfo']", "landmark", 10);
  const dialogs = take("dialog,[role='dialog'],[role='alertdialog']", "dialog", 5);
  return [...headings, ...landmarks, ...dialogs, ...tables, ...lists, ...cards].slice(0, 80);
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
            bounding_box=item.get("boundingBox"),
            is_contenteditable=item.get("isContentEditable", False),
            frame_selector=item.get("frameSelector", ""),
            frame_path=item.get("framePath", []),
            frame_url=item.get("frameUrl", ""),
        )
        for i, item in enumerate(raw, start=1)
    ]
