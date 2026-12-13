"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { SavedTest } from "@/lib/types";
import type { RunState } from "@/lib/runState";
import { createRun } from "@/lib/api";
import ErrorBanner from "./ErrorBanner";

type RecognitionResult = { 0: { transcript: string }; isFinal: boolean };
type RecognitionEvent = { resultIndex: number; results: ArrayLike<RecognitionResult> };
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}
type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
};

export default function CompanionPanel({
  onCreated,
  selectedTest,
  runState,
}: {
  onCreated: (runId: string) => void;
  selectedTest?: SavedTest | null;
  runState: RunState;
}) {
  const [url, setUrl] = useState("https://example.com");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [listening, setListening] = useState(false);
  const [voiceAvailable, setVoiceAvailable] = useState(false);
  const [messages, setMessages] = useState<Array<{ role: "assistant" | "user"; text: string }>>([
    { role: "assistant", text: "Hey! I’m your QA copilot. Tell me what your website should do, and I’ll turn it into a real browser test. You can type or use the microphone." },
  ]);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const lastSpokenRef = useRef("");

  useEffect(() => {
    const speechWindow = window as SpeechWindow;
    setVoiceAvailable(Boolean(speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition) && "speechSynthesis" in window);
    return () => {
      recognitionRef.current?.stop();
      window.speechSynthesis?.cancel();
    };
  }, []);

  useEffect(() => {
    if (!selectedTest) return;
    setUrl(selectedTest.url);
    setGoal(selectedTest.goal);
    setMessages((current) => [...current, { role: "assistant", text: `Loaded “${selectedTest.name}”. You can edit the instructions or run it as-is.` }]);
  }, [selectedTest]);

  function speak(text: string) {
    if (!voiceEnabled || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.02;
    utterance.pitch = 1.08;
    window.speechSynthesis.speak(utterance);
  }

  useEffect(() => {
    if (!runState.runId || !runState.status) return;
    let message = "";
    if (runState.status === "queued") message = "I’ve queued your test. I’m getting the browser ready.";
    else if (runState.status === "running" && runState.live?.action) {
      message = `Step ${runState.live.index}: ${runState.live.action.reasoning || "I’m interacting with the page."}`;
    } else if (runState.status === "needs_approval") message = "I need your approval before continuing. Please review the approval request in the run panel.";
    else if (runState.outcome) {
      message = runState.outcome.status === "passed"
        ? `Test passed. ${runState.outcome.summary || "The goal was verified."}`
        : `The test ${runState.outcome.status.replace("_", " ")}. ${runState.outcome.summary || "Open the result panel to inspect the evidence."}`;
    }
    if (message && message !== lastSpokenRef.current) {
      lastSpokenRef.current = message;
      setMessages((current) => [...current, { role: "assistant", text: message }]);
      speak(message);
    }
  }, [runState.runId, runState.status, runState.live?.index, runState.live?.action?.reasoning, runState.outcome, voiceEnabled]);

  function startListening() {
    const speechWindow = window as SpeechWindow;
    const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!Recognition) {
      setError("Voice input is not supported in this browser. You can still type your instructions.");
      return;
    }
    recognitionRef.current?.stop();
    const recognition = new Recognition();
    recognition.lang = "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.onresult = (event) => {
      let transcript = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        transcript += event.results[index][0].transcript;
      }
      if (transcript.trim()) setGoal((current) => current ? `${current.trim()} ${transcript.trim()}` : transcript.trim());
    };
    recognition.onerror = (event) => {
      setListening(false);
      setError(event.error === "not-allowed" ? "Microphone permission was blocked. Allow microphone access in your browser settings." : `Voice input stopped: ${event.error}`);
    };
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    setError(null);
    setListening(true);
    try {
      recognition.start();
    } catch {
      setListening(false);
      setError("Could not start the microphone. Please try again.");
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    try {
      const parsed = new URL(url);
      if (!["http:", "https:"].includes(parsed.protocol)) throw new Error();
    } catch {
      setError("Enter a valid website URL starting with http:// or https://.");
      return;
    }
    if (goal.trim().length < 10) {
      setError("Tell me a little more about what you want tested (at least 10 characters).");
      return;
    }
    setBusy(true);
    const instruction = goal.trim();
    setMessages((current) => [...current, { role: "user", text: instruction }, { role: "assistant", text: "Got it. I’m preparing the browser run now. I’ll keep you updated as I work." }]);
    speak("Got it. I’m preparing the browser run now.");
    try {
      const response = await createRun({ url: url.trim(), goal: instruction, max_steps: 15 });
      onCreated(response.run_id);
      setGoal("");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start the test.";
      setError(message);
      setMessages((current) => [...current, { role: "assistant", text: `I couldn’t start that run: ${message}` }]);
      speak(`I couldn’t start that run. ${message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="companion-shell overflow-hidden rounded-[28px] border border-white/80 bg-white/90 shadow-[0_18px_55px_rgba(112,91,180,0.12)]">
      <div className="companion-hero relative overflow-hidden px-5 pb-5 pt-5 text-white">
        <div className="companion-orb companion-orb-one" />
        <div className="companion-orb companion-orb-two" />
        <div className="relative z-10 flex items-center justify-between gap-2">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-[0.2em] text-white/75">Your AI QA teammate</p>
            <h2 className="mt-1 text-xl font-extrabold tracking-tight">Hey, let’s test it.</h2>
          </div>
          <div className="companion-avatar flex h-12 w-12 items-center justify-center rounded-2xl bg-white/20 text-2xl shadow-inner" aria-hidden="true">✳</div>
        </div>
        <p className="relative z-10 mt-2 max-w-xs text-sm leading-relaxed text-white/85">Describe the experience you expect. I’ll explore it, verify the result, and explain what I find.</p>
      </div>

      <div className="space-y-3 px-4 py-4">
        <div className="companion-chat max-h-56 space-y-3 overflow-y-auto pr-1" aria-live="polite" aria-label="Conversation with TestFlow">
          {messages.slice(-7).map((message, index) => (
            <div key={`${index}-${message.text.slice(0, 18)}`} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={message.role === "user" ? "chat-bubble chat-user max-w-[88%]" : "chat-bubble chat-assistant max-w-[92%]"}>
                {message.text}
              </div>
            </div>
          ))}
        </div>

        <form onSubmit={submit} className="companion-compose rounded-[22px] border border-violet-100 bg-[#fbfaff] p-3">
          <label htmlFor="companion-url" className="mb-1 block text-xs font-bold text-slate-600">Website to test</label>
          <input id="companion-url" type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://your-app.com" required className="companion-input w-full rounded-xl border border-violet-100 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none transition focus:border-violet-400 focus:ring-4 focus:ring-violet-100" />
          <label htmlFor="companion-goal" className="mb-1 mt-3 block text-xs font-bold text-slate-600">What should I test?</label>
          <textarea id="companion-goal" rows={4} value={goal} onChange={(event) => setGoal(event.target.value)} placeholder="Try signing in, search for a product, add it to the cart, and verify the cart total..." className="companion-input w-full resize-none rounded-xl border border-violet-100 bg-white px-3 py-3 text-sm leading-relaxed text-slate-800 outline-none transition focus:border-violet-400 focus:ring-4 focus:ring-violet-100" />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button type="button" onClick={listening ? () => recognitionRef.current?.stop() : startListening} disabled={!voiceAvailable} className={`voice-button inline-flex items-center gap-2 rounded-full px-3 py-2 text-xs font-bold transition ${listening ? "bg-rose-100 text-rose-700" : "bg-violet-100 text-violet-800"} disabled:cursor-not-allowed disabled:opacity-40`} title={voiceAvailable ? "Speak your test instructions" : "Voice input is not available in this browser"}>
                <span aria-hidden="true">{listening ? "■" : "●"}</span>{listening ? "Listening…" : "Speak"}
              </button>
              <button type="button" onClick={() => { setVoiceEnabled((enabled) => !enabled); if (voiceEnabled) window.speechSynthesis?.cancel(); }} className={`rounded-full px-3 py-2 text-xs font-bold transition ${voiceEnabled ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"}`} aria-pressed={voiceEnabled}>
                {voiceEnabled ? "Voice on" : "Voice off"}
              </button>
            </div>
            <button type="submit" disabled={busy} className="companion-send rounded-full px-5 py-2.5 text-sm font-extrabold text-white shadow-lg transition hover:-translate-y-0.5 disabled:cursor-wait disabled:opacity-60">
              {busy ? "Starting…" : "Let’s go ↗"}
            </button>
          </div>
          {!voiceAvailable && <p className="mt-2 text-[11px] text-slate-500">Voice input needs a browser with speech recognition support. Spoken replies work in supported browsers.</p>}
        </form>
        {error && <ErrorBanner message={error} />}
        <p className="px-1 text-[11px] leading-relaxed text-slate-500">Your browser may ask for microphone permission. Voice is optional; your instructions are still sent as text.</p>
      </div>
    </section>
  );
}
