'use client';

import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Cpu,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { sendChatMessage } from '../lib/api';
import { formatScore } from '../lib/format';

const STARTER_PROMPTS = [
  {
    label: 'Longest sustained breach (gVisor)',
    text: 'How long was the longest consecutive threshold breach window, and what indices did it span?',
    forceSandbox: false,
  },
  {
    label: 'Event category counts (gVisor)',
    text: 'Break down the event counts by approved log category using the gVisor sandbox.',
    forceSandbox: false,
  },
  {
    label: 'Percentiles & sensitivity (gVisor)',
    text: 'Compute p50, p90, p95, p99, standard deviation, and how many samples would breach at 90% of the threshold using the gVisor sandbox.',
    forceSandbox: true,
  },
  {
    label: 'Runbook mitigation summary',
    text: 'What are the highest-priority safe operator checks from our runbooks for this scenario?',
    forceSandbox: false,
  },
];

export default function ChatView({
  scenarios = [],
  sourceMode = 'simulation',
  selectedScenarioId = '',
  status = null,
}) {
  const [scenarioId, setScenarioId] = useState(selectedScenarioId || scenarios[0]?.id || '');
  const [allowSandbox, setAllowSandbox] = useState(true);
  const [forceSandbox, setForceSandbox] = useState(false);
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const endRef = useRef(null);

  useEffect(() => {
    if (selectedScenarioId && scenarios.some((s) => s.id === selectedScenarioId)) {
      setScenarioId(selectedScenarioId);
    } else if (scenarios.length > 0 && !scenarios.some((s) => s.id === scenarioId)) {
      setScenarioId(scenarios[0].id);
    }
  }, [selectedScenarioId, scenarios, scenarioId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const activeScenario = scenarios.find((s) => s.id === scenarioId) || scenarios[0] || null;
  const diagnosticsEnabled = Boolean(status?.diagnostics_enabled);
  const modelReady = Boolean(status?.ready);

  const submitPrompt = async (textOverride, forceOverride = null) => {
    const text = (textOverride ?? input).trim();
    if (!text || sending) return;
    setError('');
    setInput('');

    const userMsg = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: text,
      scenarioId: activeScenario?.id || scenarioId,
    };
    const priorHistory = messages.slice(-6).map((m) => ({ role: m.role, content: m.content }));
    setMessages((prev) => [...prev, userMsg]);
    setSending(true);

    try {
      const res = await sendChatMessage({
        message: text,
        scenarioId: activeScenario?.id || scenarioId,
        mode: sourceMode,
        history: priorHistory,
        allowSandbox,
        forceSandbox: forceOverride !== null ? forceOverride : forceSandbox,
      });
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: res.reply,
          scenarioId: res.scenario_id,
          analysis: res.analysis,
          citations: Array.isArray(res.citations) ? res.citations : [],
          sandboxRun: res.sandbox_run || null,
          steps: Array.isArray(res.steps) ? res.steps : [],
        },
      ]);
    } catch (err) {
      setError(err?.message || 'Chat request failed.');
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    submitPrompt();
  };

  return (
    <section className="chat-shell" aria-label="SentinelOps Agentic Exploration Assistant">
      <header className="chat-header">
        <div>
          <div className="chat-title-row">
            <Sparkles size={16} className="text-accent" />
            <h1 className="chat-title">Agentic Exploration Assistant</h1>
            <span className={`chat-pill ${diagnosticsEnabled ? 'chat-pill--ready' : ''}`}>
              <ShieldCheck size={12} />
              <span>{diagnosticsEnabled ? 'gVisor Sandbox Ready' : 'gVisor Sandbox Disabled'}</span>
            </span>
          </div>
          <p className="chat-subtitle">
            Explore telemetry, runbooks, and what-if metrics with Nemotron 3.5 Lightning. Quantitative and diagnostic questions automatically dispatch to a zero-network one-shot gVisor sandbox.
          </p>
        </div>

        <div className="chat-controls">
          <label className="chat-control-field">
            <span className="chat-control-label">Scenario context</span>
            <select
              className="btn btn-secondary btn-sm"
              value={scenarioId}
              onChange={(e) => setScenarioId(e.target.value)}
              disabled={sending || scenarios.length === 0}
            >
              {scenarios.map((sc) => (
                <option key={sc.id} value={sc.id}>
                  {sc.title} ({sc.service})
                </option>
              ))}
            </select>
          </label>

          <label className="chat-toggle" title="Automatically run one-shot gVisor sandbox when the question requires calculations or diagnostics">
            <input
              type="checkbox"
              checked={allowSandbox}
              onChange={(e) => setAllowSandbox(e.target.checked)}
              disabled={sending}
            />
            <span>Auto gVisor</span>
          </label>

          <label className="chat-toggle" title="Force every question to run an exploratory Python calculation inside gVisor">
            <input
              type="checkbox"
              checked={forceSandbox}
              onChange={(e) => setForceSandbox(e.target.checked)}
              disabled={sending || !allowSandbox}
            />
            <span>Always Sandbox</span>
          </label>

          {messages.length > 0 ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setMessages([]);
                setError('');
              }}
              disabled={sending}
            >
              <Trash2 size={12} />
              <span>Clear</span>
            </button>
          ) : null}
        </div>
      </header>

      <div className="chat-thread" aria-live="polite">
        {messages.length === 0 ? (
          <div className="chat-empty">
            <Cpu size={22} className="text-accent" />
            <h2>Ask SentinelOps anything about your live or simulated telemetry</h2>
            <p className="text-muted">
              Try a quantitative or diagnostic prompt below to watch Nemotron retrieve S3 Vectors runbooks and execute verified Python inside an isolated <code>4.19.0-gvisor</code> container.
            </p>
            <div className="chat-starters">
              {STARTER_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  className="chat-starter-btn"
                  disabled={sending || !modelReady}
                  onClick={() => submitPrompt(item.text, item.forceSandbox)}
                >
                  <span className="chat-starter-title">{item.label}</span>
                  <span className="chat-starter-desc">{item.text}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <article
              key={msg.id}
              className={`chat-msg ${msg.role === 'user' ? 'chat-msg--user' : 'chat-msg--assistant'}`}
            >
              <div className="chat-msg-meta">
                <span className="chat-msg-role">
                  {msg.role === 'user' ? 'Reviewer' : 'SentinelOps Assistant'}
                </span>
                {msg.scenarioId ? (
                  <span className="mono text-muted">{msg.scenarioId}</span>
                ) : null}
              </div>

              <div className="chat-msg-body">{msg.content}</div>

              {msg.sandboxRun ? (
                <div className="chat-sandbox-card">
                  <div className="chat-sandbox-head">
                    <span className="chat-sandbox-badge">
                      <ShieldCheck size={13} />
                      <span>gVisor Sandbox · {msg.sandboxRun.kind}</span>
                    </span>
                    <span
                      className={`mono chat-sandbox-status ${
                        msg.sandboxRun.status === 'verified' || msg.sandboxRun.status === 'computed'
                          ? 'text-ready'
                          : msg.sandboxRun.status === 'skipped'
                            ? 'text-muted'
                            : 'text-danger'
                      }`}
                    >
                      {msg.sandboxRun.status}
                      {msg.sandboxRun.reason_code && msg.sandboxRun.reason_code !== 'ok'
                        ? ` (${msg.sandboxRun.reason_code})`
                        : ''}
                    </span>
                  </div>
                  <div className="chat-sandbox-meta mono">
                    <span>attempt={msg.sandboxRun.attempt_id}</span>
                    <span>exec={Number(msg.sandboxRun.duration_ms || 0)}ms</span>
                    <span>overhead={Number(msg.sandboxRun.overhead_ms || 0)}ms</span>
                    <span>cleanup={msg.sandboxRun.cleanup_status}</span>
                  </div>
                  {msg.sandboxRun.verified_result ? (
                    <pre className="chat-sandbox-json mono">
                      {JSON.stringify(msg.sandboxRun.verified_result, null, 2)}
                    </pre>
                  ) : null}
                </div>
              ) : null}

              {msg.citations && msg.citations.length > 0 ? (
                <div className="chat-citations">
                  {msg.citations.map((c) => (
                    <span key={c.id} className="chat-citation-chip">
                      <BookOpen size={11} />
                      <span>{c.id}</span>
                      <span className="mono text-muted">{formatScore(c.score)}</span>
                    </span>
                  ))}
                </div>
              ) : null}

              {msg.steps && msg.steps.length > 0 ? (
                <details className="chat-trace">
                  <summary className="text-muted">Agent execution trace ({msg.steps.length} steps)</summary>
                  <ul>
                    {msg.steps.map((st, idx) => (
                      <li key={idx}>
                        <strong>{st.label}:</strong> {st.detail}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
            </article>
          ))
        )}

        {sending ? (
          <div className="chat-msg chat-msg--assistant chat-msg--loading">
            <Loader2 size={14} className="spin text-accent" />
            <span>Querying S3 Vectors RAG, evaluating gVisor sandbox harness, and synthesizing with Nemotron…</span>
          </div>
        ) : null}
        <div ref={endRef} />
      </div>

      {error ? (
        <div className="inline-alert inline-alert--error" role="alert" style={{ margin: '0 20px 12px' }}>
          <AlertCircle size={14} />
          <span>{error}</span>
        </div>
      ) : null}

      <form className="chat-composer" onSubmit={handleSubmit}>
        <input
          type="text"
          className="chat-input"
          placeholder={
            modelReady
              ? 'Ask about incidents, runbooks, percentiles, threshold what-ifs, or sustained breach windows…'
              : 'Waiting for Nemotron readiness…'
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending || !modelReady}
          maxLength={2000}
        />
        <button
          type="submit"
          className="btn btn-primary"
          disabled={sending || !modelReady || !input.trim()}
        >
          {sending ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
          <span>Send</span>
        </button>
      </form>
    </section>
  );
}
