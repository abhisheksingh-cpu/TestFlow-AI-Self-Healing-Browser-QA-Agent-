const apiInput = document.getElementById("api");
const keyInput = document.getElementById("key");\nconst workflowInput = document.getElementById("workflow");
const startButton = document.getElementById("start");
const stopButton = document.getElementById("stop");
const statusBox = document.getElementById("status");

const show = (text) => { statusBox.textContent = text; };

async function load() {
  const saved = await chrome.storage.local.get(["testflowApiUrl", "testflowApiKey", "testflowWorkflowName", "testflowRecording", "testflowEvents"]);
  apiInput.value = saved.testflowApiUrl || apiInput.value;
  keyInput.value = saved.testflowApiKey || "";\n  workflowInput.value = saved.testflowWorkflowName || "";
  const active = Boolean(saved.testflowRecording);
  startButton.disabled = active;
  stopButton.disabled = !active;
  show(active ? `Recording · ${(saved.testflowEvents || []).length} events` : "Not recording.");
}
load();

startButton.addEventListener("click", async () => {
  const api = apiInput.value.trim().replace(/\/$/, "");
  const key = keyInput.value.trim();
  if (!api || !key) { show("Enter your API URL, workflow name, and workspace API key first."); return; }
  try {
    const tab = (await chrome.tabs.query({ active: true, currentWindow: true }))[0];
    if (!tab?.id || !tab.url?.startsWith("http")) { show("Open a normal website tab first."); return; }
    await chrome.storage.local.set({
      testflowApiUrl: api, testflowApiKey: key, testflowWorkflowName: workflowName, testflowRecording: true,
      testflowOrigin: new URL(tab.url).origin, testflowEvents: []
    });
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
    await load();
  } catch (error) { show(`Could not start observation: ${error.message}`); }
});

stopButton.addEventListener("click", async () => {
  const state = await chrome.storage.local.get(["testflowApiUrl", "testflowApiKey", "testflowWorkflowName", "testflowOrigin", "testflowEvents"]);
  await chrome.storage.local.set({ testflowRecording: false });
  const tab = (await chrome.tabs.query({ active: true, currentWindow: true }))[0];
  if (tab?.id) chrome.tabs.sendMessage(tab.id, { type: "TESTFLOW_STOP_OBSERVING" }).catch(() => {});
  const events = state.testflowEvents || [];
  if (events.length < 2) { show("Not enough activity to save a workflow. Nothing was uploaded."); await load(); return; }
  const name = prompt("Name this workflow (for example, Product search):");
  if (!name?.trim()) { show("Workflow not saved. Your recording remains local until cleared."); await load(); return; }
  try {
    const response = await fetch(`${state.testflowApiUrl}/api/workflows`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": state.testflowApiKey },
      body: JSON.stringify({ name: name.trim(), origin: state.testflowOrigin, events })
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(`API ${response.status}: ${detail.slice(0, 220)}`);
    }
    await chrome.storage.local.set({ testflowEvents: [], testflowOrigin: "" });
    show("Workflow saved to TestFlow. Review it in your workspace.");
  } catch (error) {
    show(`Could not save workflow: ${error.message}. Recording remains on this device.`);
    await chrome.storage.local.set({ testflowEvents: events });
  }
  await load();
  if (statusBox.textContent === "Not recording.") show("Workflow saved to TestFlow. Review it in your workspace.");
});