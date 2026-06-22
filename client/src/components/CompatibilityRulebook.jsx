import React, { useMemo, useState } from "react";
import { rulebookEntries, rulebookFamilies } from "../data/compatibilityRulebook";

function searchableText(entry) {
  return [
    entry.title,
    entry.family,
    entry.versions,
    entry.status,
    entry.summary,
    ...entry.requirements,
    ...entry.tags,
    ...entry.checks.flatMap(check => [check.label, check.command]),
  ].join(" ").toLowerCase();
}

function highlight(text, query) {
  const terms = query.trim().split(/\s+/).filter(term => term.length > 2);
  if (!terms.length) return text;
  const escaped = terms.map(term => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "ig");
  return String(text).split(pattern).map((part, index) =>
    terms.some(term => term.toLowerCase() === part.toLowerCase())
      ? <mark key={`${part}-${index}`}>{part}</mark>
      : part
  );
}

export default function CompatibilityRulebook() {
  const [query, setQuery] = useState("");
  const [family, setFamily] = useState("All");
  const [expandedId, setExpandedId] = useState(rulebookEntries[0].id);

  const results = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    const terms = normalized.split(/\s+/).filter(Boolean);
    return rulebookEntries
      .filter(entry => family === "All" || entry.family === family)
      .map(entry => {
        const haystack = searchableText(entry);
        const score = terms.reduce((total, term) => total + (haystack.includes(term) ? 1 : 0), 0);
        return { entry, score };
      })
      .filter(item => !terms.length || item.score === terms.length)
      .sort((a, b) => b.score - a.score || a.entry.title.localeCompare(b.entry.title))
      .map(item => item.entry);
  }, [family, query]);

  const bestMatch = query.trim() ? results[0] : null;

  return (
    <div className="rulebook-page">
      <section className="rulebook-intro">
        <div>
          <span className="rulebook-eyebrow">Built-in operations reference</span>
          <h2>Compatibility Rulebook</h2>
          <p>Find platform requirements, version boundaries, validation commands, and official references before approving a compatibility rule.</p>
        </div>
        <div className="rulebook-updated">
          <span>Reference edition</span>
          <strong>June 2026</strong>
        </div>
      </section>

      <section className="rulebook-search-band" aria-label="Rulebook search">
        <label className="rulebook-search">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
          <input
            value={query}
            onChange={event => setQuery(event.target.value)}
            placeholder="Ask about TPM, Ubuntu LTS, CUDA drivers, ESXi firmware..."
            aria-label="Search compatibility rulebook"
          />
          {query && <button type="button" onClick={() => setQuery("")} aria-label="Clear search">Clear</button>}
        </label>
        <div className="rulebook-filters" role="tablist" aria-label="Platform family">
          {rulebookFamilies.map(item => (
            <button
              key={item}
              type="button"
              className={family === item ? "active" : ""}
              onClick={() => setFamily(item)}
              role="tab"
              aria-selected={family === item}
            >
              {item}
            </button>
          ))}
        </div>
      </section>

      {bestMatch && (
        <section className="rulebook-answer" aria-live="polite">
          <div className="rulebook-answer__icon">A</div>
          <div>
            <span>Best matching guidance</span>
            <h3>{bestMatch.title}</h3>
            <p>{highlight(bestMatch.summary, query)}</p>
            <button type="button" onClick={() => setExpandedId(bestMatch.id)}>Open full guidance</button>
          </div>
        </section>
      )}

      <div className="rulebook-results-head">
        <div><strong>{results.length}</strong> references</div>
        <span>Always confirm final support status with the linked vendor source.</span>
      </div>

      {results.length ? (
        <div className="rulebook-grid">
          {results.map(entry => {
            const expanded = expandedId === entry.id;
            return (
              <article className={`rulebook-entry ${expanded ? "expanded" : ""}`} key={entry.id}>
                <button className="rulebook-entry__summary" type="button" onClick={() => setExpandedId(expanded ? null : entry.id)} aria-expanded={expanded}>
                  <div className={`rulebook-family rulebook-family--${entry.family.toLowerCase().replace(/[^a-z]+/g, "-")}`}>{entry.family}</div>
                  <div className="rulebook-entry__main">
                    <h3>{highlight(entry.title, query)}</h3>
                    <p>{highlight(entry.summary, query)}</p>
                    <div className="rulebook-entry__meta"><span>{entry.versions}</span><span>{entry.status}</span></div>
                  </div>
                  <svg className="rulebook-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
                </button>

                {expanded && (
                  <div className="rulebook-entry__details">
                    <div className="rulebook-guidance">
                      <h4>Compatibility checks</h4>
                      <ul>{entry.requirements.map(item => <li key={item}>{highlight(item, query)}</li>)}</ul>
                    </div>
                    <div className="rulebook-commands">
                      <h4>Verification commands</h4>
                      {entry.checks.map(check => (
                        <div key={check.command}>
                          <span>{check.label}</span>
                          <code>{check.command}</code>
                        </div>
                      ))}
                    </div>
                    <div className="rulebook-entry__footer">
                      <div className="rulebook-tags">{entry.tags.map(tag => <span key={tag}>{tag}</span>)}</div>
                      <a href={entry.sourceUrl} target="_blank" rel="noreferrer">{entry.sourceLabel}<span aria-hidden="true"> ↗</span></a>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      ) : (
        <section className="rulebook-empty">
          <strong>No matching guidance</strong>
          <p>Try a platform, component, command, or requirement such as “Secure Boot”, “kernel”, “CUDA”, or “version skew”.</p>
          <button type="button" onClick={() => { setQuery(""); setFamily("All"); }}>Reset search</button>
        </section>
      )}

      <footer className="rulebook-note">
        This rulebook is an operational starting point, not a substitute for vendor certification. Support windows and compatibility matrices change over time.
      </footer>
    </div>
  );
}
