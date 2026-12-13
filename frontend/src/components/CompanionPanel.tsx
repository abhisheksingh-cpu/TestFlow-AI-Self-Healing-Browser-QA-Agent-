"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AssistantTestPlan, SavedTest } from "@/lib/types";
import type { RunState } from "@/lib/runState";
import { chatWithAssistant, createAssistantPlan, createRun } from "@/lib/api";
import ErrorBanner from "./ErrorBanner";
import CompanionMascot from "./CompanionMascot";

type RecognitionResult = { 0: { transcript: string }; isFinal: boolean };
type RecognitionEvent = { resultIndex: number; results: ArrayLike<RecognitionResult> };
interface SpeechRecognitionLike {
  lang: string; interimResults: boolean; continuous: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null; start(): void; stop(): void;
}
type SpeechWindow = Window & { SpeechRecognition?: new () => SpeechRecognitionLike; webkitSpeechRecognition?: new () => SpeechRecognitionLike };
type Message = { role: "assistant" | "user"; text: string };

export default function CompanionPanel({ onCreated, selectedTest, runState }: {
  onCreated: (runId: string) => void; selectedTest?: SavedTest | null; runState: RunState;
}) {
  const [url, setUrl] = useState("https://example.com");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [planBusy, setPlanBusy] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [plan, setPlan] = useState<AssistantTestPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [listening, setListening] = useState(false);
  const [voiceAvailable, setVoiceAvailable] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    { role: "assistant", text: "Hey! I’m your QA copilot. Ask me about test strategy, describe a bug, or tell me what your website should do. I can help plan a real browser test." },
  ]);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const lastSpokenRef = useRef("");
  const voiceSessionRef = useRef(false);

  useEffect(() => {
    const speechWindow = window as SpeechWindow;
    setVoiceAvailable(Boolean(speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition) && "speechSynthesis" in window);
    return () => { recognitionRef.current?.stop(); window.speechSynthesis?.cancel(); };
  }, []);

  useEffect(() => {
    if (!selectedTest) return;
    setUrl(selectedTest.url); setGoal(selectedTest.goal);
    setMessages((current) => [...current, { role: "assistant", text: `Loaded “${selectedTest.name}”. Edit it, ask me to improve the coverage, or generate a plan.` }]);
  }, [selectedTest]);

  function speak(text: string) {
    if (!voiceEnabled || !voiceSessionRef.current || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.02; utterance.pitch = 1.08; window.speechSynthesis.speak(utterance);
  }

  useEffect(() => {
    if (!runState.runId || !runState.status) return;
    let message = "";
    if (runState.status === "queued") message = "I’ve queued your test. I’m getting the browser ready.";
    else if (runState.status === "running" && runState.live?.action) message = `Step ${runState.live.index}: ${runState.live.action.reasoning || "I’m interacting with the page."}`;
    else if (runState.status === "needs_approval") message = "I need your approval before continuing. Please review the approval request in the run panel.";
    else if (runState.outcome) message = runState.outcome.status === "passed"
      ? `I’ve finished. Here’s what I found:\n\n${runState.outcome.summary || "The goal was verified."}`
      : `The run ${runState.outcome.status.replace("_", " ")}.\n\n${runState.outcome.summary || "I couldn’t verify the requested result. You can inspect the run details for more context."}`;
    if (message && message !== lastSpokenRef.current) {
      lastSpokenRef.current = message;
      setMessages((current) => [...current, { role: "assistant", text: message }]);
      if (runState.outcome) {
        speak(message.slice(0, 500));
        voiceSessionRef.current = false;
      }
    }
  }, [runState.runId, runState.status, runState.live?.index, runState.live?.action?.reasoning, runState.outcome, voiceEnabled]);

  function startListening() {
    const speechWindow = window as SpeechWindow;
    const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!Recognition) { setError("Voice input is not supported in this browser. You can still type."); return; }
    recognitionRef.current?.stop();
    const recognition = new Recognition();
    recognition.lang = "en-IN"; recognition.interimResults = true; recognition.continuous = false;
    recognition.onresult = (event) => {
      let transcript = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) transcript += event.results[index][0].transcript;
      if (transcript.trim()) {
        voiceSessionRef.current = true;
        setGoal((current) => current ? `${current.trim()} ${transcript.trim()}` : transcript.trim());
      }
    };
    recognition.onerror = (event) => {
      setListening(false);
      setError(event.error === "not-allowed" ? "Microphone permission was blocked. Allow microphone access in browser settings." : `Voice input stopped: ${event.error}`);
    };
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition; setError(null); setListening(true);
    try { recognition.start(); } catch { setListening(false); setError("Could not start the microphone. Please try again."); }
  }

  async function askAssistant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = chatInput.trim();
    if (!message || chatBusy) return;
    const prior = messages.slice(-8).map((item) => ({ role: item.role, content: item.text }));
    setMessages((current) => [...current, { role: "user", text: message }]);
    setChatInput(""); setChatBusy(true); setError(null);
    try {
      const response = await chatWithAssistant({
        message, url, goal, run_id: runState.runId || undefined, history: prior,
      });
      setMessages((current) => [...current, { role: "assistant", text: response.reply }]);
      if (voiceSessionRef.current) speak(response.reply.slice(0, 350));
    } catch (err) {
      const detail = err instanceof Error ? err.message : "Assistant request failed.";
      setError(detail);
      setMessages((current) => [...current, { role: "assistant", text: `I couldn't complete that answer: ${detail}` }]);
    } finally { setChatBusy(false); }
  }

  async function generatePlan() {
    if (!url.trim() || goal.trim().length < 10 || planBusy) return;
    setPlanBusy(true); setError(null);
    try {
      const generated = await createAssistantPlan({ url: url.trim(), goal: goal.trim() });
      setPlan(generated);
      setMessages((current) => [...current, { role: "assistant", text: `I drafted “${generated.title}” with ${generated.steps.length} steps and ${generated.acceptance_criteria.length} acceptance criteria. Review it below before using it.` }]);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create the plan."); }
    finally { setPlanBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    try {
      const parsed = new URL(url);
      if (!["http:", "https:"].includes(parsed.protocol)) throw new Error();
    } catch { setError("Enter a valid website URL starting with http:// or https://."); return; }
    if (goal.trim().length < 10) { setError("Tell me a little more about what you want tested (at least 10 characters)."); return; }
    setBusy(true);
    const instruction = goal.trim();
    setMessages((current) => [...current, { role: "user", text: instruction }, { role: "assistant", text: "Got it. I’m preparing the browser run now. I’ll keep you updated as I work." }]);
    // Keep execution updates silent; a voice-initiated run may speak its final findings.
    try {
      const response = await createRun({ url: url.trim(), goal: instruction, max_steps: 15 });
      onCreated(response.run_id); setGoal("");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start the test.";
      setError(message); setMessages((current) => [...current, { role: "assistant", text: `I couldn’t start that run: ${message}` }]);
      if (voiceSessionRef.current) { speak(`I couldn’t start that run. ${message}`); voiceSessionRef.current = false; }
    } finally { setBusy(false); }
  }

  return (
    <section className="companion-shell overflow-hidden rounded-sm border border-neutral-200 bg-white shadow-none">
      <div className="companion-hero relative overflow-hidden px-5 pb-5 pt-5 text-neutral-950">
        <div className="relative z-10 flex items-center gap-4">
          <CompanionMascot size="lg" mood={chatBusy || planBusy ? "thinking" : busy || runState.status === "running" ? "working" : runState.outcome?.status === "passed" ? "happy" : "idle"} />
          <div><p className="text-[11px] font-bold uppercase tracking-[0.16em] text-neutral-500">Your QA friend</p><h2 className="mt-1 text-xl font-extrabold tracking-tight">Hey, I’m Flow.</h2><p className="mt-1 text-xs text-neutral-500">I’ve got your back.</p></div>
        </div>
        <p className="relative z-10 mt-3 max-w-md text-sm leading-relaxed text-neutral-600">Tell me what’s on your mind or what you’re building. I’ll help you think it through, then we can test it together.</p>
      </div>

      <div className="space-y-3 px-4 py-4">
        <div className="companion-chat max-h-64 space-y-3 overflow-y-auto pr-1" aria-live="polite" aria-label="Conversation with TestFlow">
          {messages.slice(-10).map((message, index) => (
            <div key={`${index}-${message.text.slice(0, 18)}`} className={`flex items-end gap-2 ${message.role === "user" ? "justify-end" : "justify-start"}`}>
              {message.role === "assistant" && <CompanionMascot size="sm" mood={chatBusy ? "thinking" : "idle"} />}
              <div className={message.role === "user" ? "chat-bubble chat-user max-w-[88%]" : "chat-bubble chat-assistant chat-markdown max-w-[92%]"}>
                {message.role === "assistant" ? <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a> }}>{message.text}</ReactMarkdown> : message.text}
              </div>
            </div>
          ))}
          {chatBusy && <div className="chat-bubble chat-assistant max-w-[92%]" role="status">Thinking through your QA question…</div>}
        </div>
        <form onSubmit={askAssistant} className="flex gap-2">
          <input aria-label="Ask TestFlow a QA question" id="qa-chat-input" value={chatInput} onChange={(event) => setChatInput(event.target.value)} placeholder="Ask about testing, bugs, or this run…" className="companion-input min-w-0 flex-1 rounded-sm border border-neutral-300 bg-white px-4 py-2.5 text-sm text-slate-800 outline-none focus:border-neutral-950 focus:ring-1 focus:ring-neutral-950" />
          <button type="submit" disabled={chatBusy || !chatInput.trim()} className="companion-send rounded-sm px-4 py-2 text-xs font-extrabold text-white disabled:opacity-50">{chatBusy ? "…" : "Ask"}</button>
        </form>

        <form onSubmit={submit} className="companion-compose rounded-sm border border-neutral-200 bg-neutral-50 p-3">
          <label htmlFor="companion-url" className="mb-1 block text-xs font-bold text-slate-600">Website to test</label>
          <input id="qa-website-url" type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://your-app.com" required className="companion-input w-full rounded-xl border border-neutral-200 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none transition focus:border-neutral-950 focus:ring-1 focus:ring-neutral-950" />
          <label htmlFor="companion-goal" className="mb-1 mt-3 block text-xs font-bold text-slate-600">What should I test?</label>
          <textarea id="qa-test-goal" rows={4} value={goal} onChange={(event) => { voiceSessionRef.current = false; setGoal(event.target.value); }} placeholder="Try signing in, search for a product, add it to the cart, and verify the cart total…" className="companion-input w-full resize-none rounded-xl border border-neutral-200 bg-white px-3 py-3 text-sm leading-relaxed text-slate-800 outline-none transition focus:border-neutral-950 focus:ring-1 focus:ring-neutral-950" />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" onClick={listening ? () => recognitionRef.current?.stop() : startListening} disabled={!voiceAvailable} className={`voice-button inline-flex items-center gap-2 rounded-sm border border-neutral-300 bg-white px-3 py-2 text-xs font-bold text-neutral-800 transition ${listening ? "border-neutral-950 bg-neutral-100 text-neutral-950" : "text-neutral-700"} disabled:cursor-not-allowed disabled:opacity-40`} title={voiceAvailable ? "Speak your test instructions" : "Voice input is not available in this browser"}>{listening ? "Listening…" : "Speak"}</button>
              <button type="button" onClick={() => { setVoiceEnabled((enabled) => !enabled); if (voiceEnabled) { voiceSessionRef.current = false; window.speechSynthesis?.cancel(); } }} className={`rounded-sm border border-neutral-300 px-3 py-2 text-xs font-bold transition ${voiceEnabled ? "bg-neutral-100 text-neutral-950" : "bg-white text-neutral-500"}`} aria-pressed={voiceEnabled}>{voiceEnabled ? "Voice on" : "Voice off"}</button>
              <button id="create-plan-button" type="button" onClick={generatePlan} disabled={planBusy || goal.trim().length < 10} className="rounded-sm border border-neutral-300 bg-white px-3 py-2 text-xs font-bold text-neutral-800 disabled:opacity-50">{planBusy ? "Planning…" : "Create plan"}</button>
            </div>
            <button type="submit" disabled={busy} className="companion-send rounded-sm px-5 py-2.5 text-sm font-extrabold text-white shadow-none transition disabled:cursor-wait disabled:opacity-60">{busy ? "Starting…" : "Let’s go ↗"}</button>
          </div>
          {!voiceAvailable && <p className="mt-2 text-[11px] text-slate-500">Voice input needs browser speech recognition support. Text chat is always available.</p>}
        </form>

        {plan && <section className="rounded-sm border border-neutral-200 bg-neutral-50 p-3" aria-label="Generated test plan">
          <div className="flex items-start justify-between gap-2"><h3 className="text-sm font-extrabold text-slate-900">{plan.title}</h3><button type="button" onClick={() => { setGoal(`${goal.trim()}\n\nTest plan:\n${plan.steps.map((step, i) => `${i + 1}. ${step}`).join("\n")}\n\nAcceptance criteria:\n- ${plan.acceptance_criteria.join("\n- ")}`); }} className="shrink-0 rounded-sm border border-neutral-300 bg-white px-3 py-1.5 text-[11px] font-bold text-neutral-900">Use in test goal</button></div>
          <p className="mt-1 text-xs leading-relaxed text-slate-600">{plan.objective}</p>
          <ol className="mt-3 list-decimal space-y-1 pl-5 text-xs text-slate-700">{plan.steps.map((step, i) => <li key={i}>{step}</li>)}</ol>
          <p className="mt-3 text-xs font-bold text-slate-800">Acceptance criteria</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-slate-700">{plan.acceptance_criteria.map((item, i) => <li key={i}>{item}</li>)}</ul>
          {plan.risks.length > 0 && <p className="mt-2 text-[11px] text-slate-500">Consider: {plan.risks.join(" · ")}</p>}
        </section>}
        {error && <ErrorBanner message={error} />}
        <p className="px-1 text-[11px] leading-relaxed text-slate-500">Chat is read-only; browser actions only happen when you start a test. Your microphone is requested only when you press Speak.</p>
      </div>
    </section>
  );
}
