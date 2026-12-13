chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type !== "TESTFLOW_OBSERVED_EVENT" || !sender.tab?.id) return;
  chrome.storage.local.get(["testflowRecording", "testflowEvents"], (state) => {
    if (!state.testflowRecording) return;
    const events = Array.isArray(state.testflowEvents) ? state.testflowEvents : [];
    if (events.length >= 100) return;
    const event = message.event;
    if (!event || !["navigate", "click", "submit"].includes(event.kind)) return;
    try {
      const url = new URL(event.url);
      if (!["http:", "https:"].includes(url.protocol)) return;
      url.search = "";
      url.hash = "";
      events.push({
        kind: event.kind,
        url: url.toString(),
        label: String(event.label || "").slice(0, 160),
        role: String(event.role || "").slice(0, 40),
        timestamp: new Date().toISOString()
      });
      chrome.storage.local.set({ testflowEvents: events });
    } catch { /* Ignore malformed page URLs. */ }
  });
});