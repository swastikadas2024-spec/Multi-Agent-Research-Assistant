"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "./context/AuthContext";
import ProtectedRoute from "./components/ProtectedRoute";

const API_BASE = "http://127.0.0.1:8000";

function HomeContent() {
  const router = useRouter();
  const { user, logout, accessToken } = useAuth();
  const [topic, setTopic] = useState("agentic AI credit risk workflow");
  const [maxResults, setMaxResults] = useState(3);
  const [theme, setTheme] = useState("light");
  const [isRunning, setIsRunning] = useState(false);
  const [stages, setStages] = useState([]);
  const [report, setReport] = useState("");
  const [citations, setCitations] = useState([]);
  const [error, setError] = useState("");
  const [cacheUsed, setCacheUsed] = useState(false);
  const streamRef = useRef(null);

  const stageLabel = useMemo(() => {
    if (!stages.length) return "Idle";
    const latest = stages[stages.length - 1]?.stage;
    if (latest === "planned") return "Planner completed";
    if (latest === "searched") return "Web research completed";
    if (latest === "summarized") return "Summarizer completed";
    if (latest === "completed") return "Final report ready";
    return "Running";
  }, [stages]);

  useEffect(() => {
    const storedTheme = typeof window !== "undefined" ? localStorage.getItem("ui-theme") : null;
    if (storedTheme === "dark" || storedTheme === "light") {
      setTheme(storedTheme);
      document.documentElement.setAttribute("data-theme", storedTheme);
      return;
    }

    const initialTheme = "dark";
    setTheme(initialTheme);
    document.documentElement.setAttribute("data-theme", initialTheme);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("ui-theme", theme);
  }, [theme]);

  const stopStream = () => {
    if (streamRef.current) {
      streamRef.current.close();
      streamRef.current = null;
    }
  };

  const resetRun = () => {
    setStages([]);
    setReport("");
    setCitations([]);
    setError("");
    setCacheUsed(false);
  };

  const runResearch = (e) => {
    e.preventDefault();
    if (!topic.trim()) {
      setError("Please enter a research topic.");
      return;
    }

    stopStream();
    resetRun();
    setIsRunning(true);

    const params = new URLSearchParams({
      topic: topic.trim(),
      max_results: String(maxResults)
    });

    const url = `${API_BASE}/research/stream?${params.toString()}`;

    // Use fetch instead of EventSource to support custom headers
    fetch(url, {
      method: 'GET',
      headers: {
        'Authorization': `Bearer ${accessToken}`,
      },
    })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();

        const processStream = () => {
          reader.read().then(({ done, value }) => {
            if (done) {
              setIsRunning(false);
              return;
            }

            const chunk = decoder.decode(value, { stream: true });
            const lines = chunk.split('\n');

            lines.forEach((line) => {
              if (line.startsWith('event: ')) {
                const eventType = line.slice(7);
                const dataLine = lines[lines.indexOf(line) + 1];

                if (dataLine?.startsWith('data: ')) {
                  const jsonData = dataLine.slice(6);
                  try {
                    const payload = JSON.parse(jsonData);

                    if (eventType === 'start') {
                      setStages((prev) => [...prev, { stage: 'start' }]);
                    } else if (eventType === 'progress') {
                      setStages((prev) => [...prev, payload]);
                    } else if (eventType === 'cache_hit') {
                      setCacheUsed(true);
                    } else if (eventType === 'completed') {
                      setStages((prev) => [...prev, { stage: 'completed' }]);
                      setReport(payload.report || '');
                      setCitations(payload.citations || []);
                      setIsRunning(false);
                    } else if (eventType === 'error') {
                      setError(payload.detail || 'Streaming request failed.');
                      setIsRunning(false);
                    }
                  } catch (err) {
                    console.error('Failed to parse SSE data:', err);
                  }
                }
              }
            });

            processStream();
          });
        };

        processStream();
      })
      .catch((err) => {
        setError(err.message || 'Streaming request failed.');
        setIsRunning(false);
      });
  };

  return (
    <main className="page">
      <section className="hero-card">
        <div className="hero-top">
          <p className="eyebrow">Research Agent Studio</p>
          <div className="hero-controls">
            <button
              type="button"
              className="theme-toggle"
              onClick={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
            >
              {theme === "light" ? "Dark mode" : "Light mode"}
            </button>
            <div className="user-menu">
              <span className="user-email">{user?.email}</span>
              <button
                type="button"
                className="logout-btn"
                onClick={() => {
                  logout();
                  router.push('/login');
                }}
              >
                Logout
              </button>
            </div>
          </div>
        </div>
        <h1>Classy Multi-Agent Research Console</h1>
        <p className="subtitle">
          Planner, Web Search, Summarizer, and Report Writer working as one orchestrated flow.
        </p>

        <form className="control-form" onSubmit={runResearch}>
          <label>
            Research Topic
            <input
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="ex: agentic AI for insurance claims"
            />
          </label>

          <label>
            Max Results Per Query
            <input
              type="number"
              min={1}
              max={10}
              value={maxResults}
              onChange={(e) => setMaxResults(Number(e.target.value || 1))}
            />
          </label>

          <div className="actions">
            <button type="submit" disabled={isRunning}>
              {isRunning ? "Running..." : "Run Research"}
            </button>
            <button
              type="button"
              className="ghost"
              onClick={() => {
                stopStream();
                setIsRunning(false);
              }}
            >
              Stop
            </button>
          </div>
        </form>
      </section>

      <section className="status-grid">
        <article className="status-card">
          <h2>Run Status</h2>
          <p className="pill">{isRunning ? "Live" : "Ready"}</p>
          <p>{stageLabel}</p>
          {cacheUsed && <p className="cache-pill">Served from cache</p>}
          {error && <p className="error">{error}</p>}
        </article>

        <article className="status-card">
          <h2>Agent Progress</h2>
          <ul>
            {stages.length === 0 && <li>No events yet.</li>}
            {stages.map((s, idx) => (
              <li key={`${s.stage}-${idx}`}>{s.stage}</li>
            ))}
          </ul>
        </article>
      </section>

      <section className="report-card">
        <h2>Final Report</h2>
        <pre>{report || "Run a research task to see report output here."}</pre>
      </section>

      <section className="report-card">
        <h2>Citations</h2>
        <ol>
          {citations.length === 0 && <li>No citations yet.</li>}
          {citations.map((url) => (
            <li key={url}>
              <a href={url} target="_blank" rel="noreferrer">
                {url}
              </a>
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}

export default function HomePage() {
  return (
    <ProtectedRoute>
      <HomeContent />
    </ProtectedRoute>
  );
}
