'use client';

import { useMemo, useState } from 'react';
import { ArrowUpRight, Search, X } from 'lucide-react';
import { formatScore, isFiniteNumber } from '../lib/format';

export default function RunbooksView({
  investigations,
  scenariosById,
  loading,
  onOpenReport,
  onGoToInvestigations,
}) {
  const [query, setQuery] = useState('');

  const runbooks = useMemo(() => {
    const map = new Map();

    for (const report of investigations) {
      const citations = Array.isArray(report?.citations) ? report.citations : [];
      if (citations.length === 0) continue;

      for (const cite of citations) {
        if (!cite || (!cite.id && !cite.title && !cite.text)) continue;
        const key = cite.id || cite.title;
        let entry = map.get(key);
        if (!entry) {
          entry = {
            key,
            id: cite.id || '',
            title: cite.title || cite.id || 'Untitled runbook',
            text: cite.text || '',
            maxScore: isFiniteNumber(cite.score) ? cite.score : null,
            scenarios: new Set(),
            reports: [],
          };
          map.set(key, entry);
        }

        if (cite.text && cite.text.length > entry.text.length) {
          entry.text = cite.text;
        }
        if (isFiniteNumber(cite.score)) {
          entry.maxScore =
            entry.maxScore === null ? cite.score : Math.max(entry.maxScore, cite.score);
        }
        if (report.scenario) {
          entry.scenarios.add(report.scenario);
        }
        if (!entry.reports.some((r) => r.id === report.id)) {
          entry.reports.push({
            id: report.id,
            scenario: report.scenario,
            score: cite.score,
          });
        }
      }
    }

    return Array.from(map.values()).sort((a, b) => {
      if (b.reports.length !== a.reports.length) {
        return b.reports.length - a.reports.length;
      }
      const scoreA = a.maxScore ?? -1;
      const scoreB = b.maxScore ?? -1;
      return scoreB - scoreA;
    });
  }, [investigations]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return runbooks;
    return runbooks.filter((rb) => {
      const scenarioTitles = Array.from(rb.scenarios)
        .map((id) => scenariosById.get(id)?.title || id)
        .join(' ');
      const haystack = `${rb.id} ${rb.title} ${rb.text} ${scenarioTitles}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [runbooks, query, scenariosById]);

  return (
    <section className="surface-panel" aria-label="Cited runbooks">
      <div className="toolbar">
        <div className="toolbar-left">
          <div className="search-field">
            <Search size={14} className="search-icon" aria-hidden="true" />
            <input
              type="search"
              className="search-input"
              placeholder="Search cited runbook titles, IDs, or passages…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="Search cited runbooks"
            />
            {query ? (
              <button
                type="button"
                className="search-clear"
                onClick={() => setQuery('')}
                aria-label="Clear search"
              >
                <X size={12} />
              </button>
            ) : null}
          </div>
        </div>

        <div className="toolbar-right">
          <span className="mono text-muted toolbar-count">
            {filtered.length} cited {filtered.length === 1 ? 'runbook' : 'runbooks'}
          </span>
        </div>
      </div>

      {loading && investigations.length === 0 ? (
        <div className="table-skeleton" aria-busy="true" aria-label="Loading cited runbooks">
          {[0, 1, 2].map((i) => (
            <div key={i} className="table-skeleton-row">
              <span className="skeleton-line skeleton-line--title" />
              <span className="skeleton-line skeleton-line--sub" />
            </div>
          ))}
        </div>
      ) : runbooks.length === 0 ? (
        <div className="empty-block">
          <h3 className="empty-title">No cited runbooks yet</h3>
          <p className="empty-desc">
            Runbook passages retrieved by the backend appear here automatically once an
            investigation completes and cites operational documentation.
          </p>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={onGoToInvestigations}
          >
            <span>Open Investigations</span>
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="empty-block">
          <h3 className="empty-title">No matching runbooks</h3>
          <p className="empty-desc">No cited passages match &ldquo;{query}&rdquo;.</p>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setQuery('')}
          >
            <span>Clear search</span>
          </button>
        </div>
      ) : (
        <div className="runbook-list">
          {filtered.map((rb) => {
            const scenarioList = Array.from(rb.scenarios);
            return (
              <article key={rb.key} className="runbook-row">
                <div className="runbook-row-head">
                  <div className="runbook-title-wrap">
                    <h3 className="runbook-title">{rb.title}</h3>
                    {rb.id ? <span className="mono citation-id">{rb.id}</span> : null}
                  </div>
                  <div className="runbook-stats mono">
                    {rb.maxScore !== null ? (
                      <span>Top match {formatScore(rb.maxScore)}</span>
                    ) : null}
                    <span className="dot-sep" aria-hidden="true">·</span>
                    <span>
                      Cited in {rb.reports.length}{' '}
                      {rb.reports.length === 1 ? 'report' : 'reports'}
                    </span>
                  </div>
                </div>

                {rb.text ? <p className="runbook-excerpt">{rb.text}</p> : null}

                <div className="runbook-footer">
                  <div className="runbook-scenarios">
                    {scenarioList.map((scId) => (
                      <span key={scId} className="runbook-scenario-tag">
                        {scenariosById.get(scId)?.title || scId}
                      </span>
                    ))}
                  </div>

                  <div className="runbook-links">
                    {rb.reports.slice(0, 4).map((ref) => (
                      <button
                        key={ref.id}
                        type="button"
                        className="btn-link mono"
                        onClick={() => onOpenReport(ref.id)}
                      >
                        <span>{ref.id}</span>
                        <ArrowUpRight size={12} />
                      </button>
                    ))}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
