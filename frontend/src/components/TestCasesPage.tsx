"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import AppShell from "@/components/AppShell";
import SavedTestRunReview from "@/components/SavedTestRunReview";
import { createSavedTest, createAssistantPlan, deleteSavedTest, listSavedTests, updateSavedTest } from "@/lib/api";
import type { SavedTest } from "@/lib/types";

type Editor = { name: string; url: string; goal: string; folder: string; tags: string; description: string };
const emptyEditor: Editor = { name: "", url: "https://", goal: "", folder: "General", tags: "", description: "" };

export default function TestCasesPage() {
  const [items, setItems] = useState<SavedTest[]>([]);
  const [editor, setEditor] = useState<Editor>(emptyEditor);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [pendingTest, setPendingTest] = useState<SavedTest | null>(null);
  const [search, setSearch] = useState("");
  const [folder, setFolder] = useState("All folders");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function refresh() {
    setLoading(true);
    try { setItems(await listSavedTests()); setError(""); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load test cases."); }
    finally { setLoading(false); }
  }
  useEffect(() => { void refresh(); }, []);

  const folders = useMemo(() => ["All folders", ...Array.from(new Set(items.map((item) => item.folder || "General"))).sort()], [items]);
  const filtered = useMemo(() => items.filter((item) => {
    const matchesFolder = folder === "All folders" || (item.folder || "General") === folder;
    const haystack = [item.name, item.goal, item.description || "", item.url, ...(item.tags || [])].join(" ").toLowerCase();
    return matchesFolder && haystack.includes(search.toLowerCase());
  }), [items, folder, search]);

  function beginEdit(item: SavedTest) {
    setEditingId(item.id);
    setEditor({ name: item.name, url: item.url, goal: item.goal, folder: item.folder || "General", tags: (item.tags || []).join(", "), description: item.description || "" });
    setNotice("");
  }
  function resetEditor() { setEditingId(null); setEditor(emptyEditor); }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true); setError(""); setNotice("");
    const body = {
      name: editor.name.trim(), url: editor.url.trim(), goal: editor.goal.trim(),
      folder: editor.folder.trim() || "General",
      tags: editor.tags.split(",").map((tag) => tag.trim()).filter(Boolean),
      description: editor.description.trim() || null,
    };
    try {
      const saved = editingId ? await updateSavedTest(editingId, body) : await createSavedTest(body);
      setItems((current) => editingId ? current.map((item) => item.id === saved.id ? saved : item) : [saved, ...current]);
      setNotice(editingId ? "Test case updated." : "Test case created.");
      resetEditor();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save this test case."); }
    finally { setSaving(false); }
  }

  async function draftPlan() {
    if (!editor.url.trim() || !editor.goal.trim()) { setError("Enter a target URL and a natural-language objective first."); return; }
    setPlanning(true); setError("");
    try {
      const plan = await createAssistantPlan({ url: editor.url.trim(), goal: editor.goal.trim() });
      setEditor((current) => ({
        ...current,
        name: current.name || plan.title,
        description: current.description || plan.objective,
        goal: [plan.objective, "Steps:", ...plan.steps.map((step, index) => `${index + 1}. ${step}`), "Acceptance criteria:", ...plan.acceptance_criteria.map((item) => `- ${item}`)].join("\n"),
      }));
      setNotice("AI plan generated. Review and save it as a test case.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not generate a plan."); }
    finally { setPlanning(false); }
  }

  function run(item: SavedTest) {
    setRunningId(item.id);
    setPendingTest(item);
    setError("");
    setNotice("");
  }

  function cancelPendingRun() {
    setPendingTest(null);
    setRunningId(null);
  }

  async function remove(item: SavedTest) {
    if (!window.confirm(`Delete test case "${item.name}"?`)) return;
    try { await deleteSavedTest(item.id); setItems((current) => current.filter((test) => test.id !== item.id)); if (editingId === item.id) resetEditor(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not delete this test case."); }
  }

  return (
    <AppShell active="Test cases">
      <main className="tf-product-page tf-test-studio">
        <header className="tf-product-header">
          <div><p className="tf-product-eyebrow">REUSABLE QA ASSETS</p><h1>Test Case Studio</h1><p>Create, organize, reuse and execute natural-language browser tests.</p></div>
          <div className="tf-header-actions"><a className="tf-studio-explore-link" href="/explore/">Explore an application</a><button type="button" onClick={() => { resetEditor(); setNotice(""); }}>New test case</button></div>
        </header>
        {error && <p className="tf-inline-error" role="alert">{error}</p>}
        {notice && <p className="tf-studio-notice" role="status">{notice}</p>}
        {pendingTest && (
          <SavedTestRunReview
            test={pendingTest}
            onCancel={cancelPendingRun}
            onCreated={(runId) => window.location.assign(`/runs/?id=${encodeURIComponent(runId)}`)}
          />
        )}
        <div className="tf-studio-layout">
          <section className="tf-product-section tf-studio-editor">
            <div className="tf-studio-section-head"><div><h2>{editingId ? "Edit test case" : "Create a test case"}</h2><p>Describe the user journey and the observable result TestFlow must verify.</p></div>{editingId && <button type="button" onClick={resetEditor}>Cancel edit</button>}</div>
            <form onSubmit={submit} className="tf-studio-form">
              <label>Test name<input required maxLength={100} value={editor.name} onChange={(event) => setEditor({ ...editor, name: event.target.value })} placeholder="Checkout — cart total is correct" /></label>
              <label>Target URL<input required type="url" value={editor.url} onChange={(event) => setEditor({ ...editor, url: event.target.value })} placeholder="https://app.example.com" /></label>
              <label>Natural-language objective<textarea required minLength={10} maxLength={5000} rows={6} value={editor.goal} onChange={(event) => setEditor({ ...editor, goal: event.target.value })} placeholder="Add one product to the cart. Verify the cart count increases and the displayed total matches the product price." /></label>
              <div className="tf-studio-form-grid">
                <label>Folder<input maxLength={80} value={editor.folder} onChange={(event) => setEditor({ ...editor, folder: event.target.value })} placeholder="Smoke tests" /></label>
                <label>Tags<input value={editor.tags} onChange={(event) => setEditor({ ...editor, tags: event.target.value })} placeholder="checkout, critical, smoke" /></label>
              </div>
              <label>Description <span className="tf-studio-optional">Optional</span><textarea rows={2} maxLength={500} value={editor.description} onChange={(event) => setEditor({ ...editor, description: event.target.value })} placeholder="Purpose, preconditions or additional context" /></label>
              <div className="tf-studio-form-actions"><button type="button" className="tf-studio-secondary" onClick={() => void draftPlan()} disabled={planning}>{planning ? "Generating plan…" : "Draft structured plan with AI"}</button><button type="submit" disabled={saving}>{saving ? "Saving…" : editingId ? "Save changes" : "Create test case"}</button></div>
            </form>
          </section>
          <section className="tf-product-section tf-studio-library">
            <div className="tf-studio-section-head"><div><h2>Test library <span>{items.length}</span></h2><p>Workspace-owned test definitions. Reuse them individually or add them to suites.</p></div><button type="button" onClick={() => void refresh()} disabled={loading}>Refresh</button></div>
            <div className="tf-studio-filters"><input aria-label="Search test cases" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search tests, URLs and tags…" /><select aria-label="Filter by folder" value={folder} onChange={(event) => setFolder(event.target.value)}>{folders.map((value) => <option key={value}>{value}</option>)}</select></div>
            {loading ? <p className="tf-muted">Loading test cases…</p> : filtered.length ? <div className="tf-studio-test-list">
              {filtered.map((item) => <article key={item.id} className="tf-studio-test-card">
                <div className="tf-studio-test-top"><span>{item.folder || "General"}</span><small>{new Date(item.created_at).toLocaleDateString()}</small></div>
                <h3>{item.name}</h3><p className="tf-studio-test-url">{item.url}</p><p className="tf-studio-test-goal">{item.description || item.goal}</p>
                <div className="tf-studio-tags">{(item.tags || []).map((tag) => <span key={tag}>{tag}</span>)}</div>
                <div className="tf-studio-test-actions"><button type="button" onClick={() => void run(item)} disabled={runningId !== null}>{runningId === item.id ? "Preparing…" : "Run test"}</button><button type="button" onClick={() => beginEdit(item)}>Edit</button><button type="button" className="danger" onClick={() => void remove(item)}>Delete</button></div>
              </article>)}
            </div> : <div className="tf-studio-empty"><b>{items.length ? "No matching test cases" : "Your test library is empty"}</b><p>Create a test case here or explore an application to discover reusable workflows.</p></div>}
          </section>
        </div>
      </main>
    </AppShell>
  );
}
