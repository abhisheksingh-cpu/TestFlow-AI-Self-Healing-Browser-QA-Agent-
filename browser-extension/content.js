(() => {
  if (window.__testflowObserverInstalled) return;
  window.__testflowObserverInstalled = true;

  const cleanUrl = () => {
    const url = new URL(location.href);
    url.search = "";
    url.hash = "";
    return url.toString();
  };

  const safeLabel = (element) => {
    if (!(element instanceof Element)) return "";
    const raw = element.getAttribute("aria-label")
      || element.getAttribute("title")
      || element.innerText
      || element.textContent
      || "";
    return String(raw).replace(/\s+/g, " ").trim()
      .replace(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g, "[redacted]")
      .replace(/\b(?:\+?\d[\d .()-]{7,}\d)\b/g, "[redacted]")
      .slice(0, 160);
  };

  const isSensitiveContext = (element) => {
    const form = element.closest("form");
    if (!form) return false;
    return Boolean(form.querySelector(
      'input[type="password"], input[type="email"], input[type="tel"], input[autocomplete*="cc-"], input[name*="card" i], input[name*="password" i]'
    ));
  };

  const emit = (kind, element) => {
    chrome.runtime.sendMessage({
      type: "TESTFLOW_OBSERVED_EVENT",
      event: {
        kind,
        url: cleanUrl(),
        label: element && !isSensitiveContext(element) ? safeLabel(element) : "",
        role: element?.getAttribute?.("role") || element?.tagName?.toLowerCase() || ""
      }
    });
  };

  const onClick = (event) => {
    const target = event.target instanceof Element
      ? event.target.closest("button, a, [role='button'], input[type='button'], input[type='submit']")
      : null;
    if (!target || isSensitiveContext(target)) return;
    emit("click", target);
  };

  const onSubmit = (event) => {\n    const form = event.target;\n    if (!(form instanceof HTMLFormElement) || isSensitiveContext(form)) return;\n    emit("submit", form);\n  };\n\n  document.addEventListener("click", onClick, true);\n  document.addEventListener("submit", onSubmit, true);
  window.addEventListener("pageshow", () => emit("navigate", null), { once: true });
  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === "TESTFLOW_STOP_OBSERVING") {
      document.removeEventListener("click", onClick, true);\n      document.removeEventListener("submit", onSubmit, true);
    }
  });
  emit("navigate", null);
})();