import { useCallback, useEffect, useState } from 'react';
import { FlaskConical, History, Play, TrendingDown, TrendingUp } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { BenchmarkRecord } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, PageHeader, Spinner } from '../components/ui';
import { MarkdownView } from '../components/MarkdownView';

export function BenchmarksPage() {
  const { selectedProject, selectedProjectId, notify } = useStudio();
  const [history, setHistory] = useState<BenchmarkRecord[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [label, setLabel] = useState('Studio run');
  const [runs, setRuns] = useState(2);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (!selectedProjectId) {
      setHistory([]);
      return;
    }
    setLoading(true);
    try {
      const list = await get<BenchmarkRecord[]>(`/api/projects/${selectedProjectId}/benchmarks`);
      setHistory(list);
      setSelectedId((current) => (current && list.some((item) => item.id === current) ? current : list[0]?.id || ''));
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    setSelectedId('');
    void load();
  }, [load]);

  const runBenchmark = async () => {
    if (!selectedProjectId) return;
    setRunning(true);
    setError('');
    try {
      const record = await post<BenchmarkRecord>(`/api/projects/${selectedProjectId}/benchmarks/run`, { runs, label });
      const list = await get<BenchmarkRecord[]>(`/api/projects/${selectedProjectId}/benchmarks`);
      setHistory(list);
      setSelectedId(record.id);
      notify(record.regression ? 'Benchmark finished; possible regression detected versus previous run.' : `Benchmark finished: measured improvement = ${record.measured_improvement}.`, record.regression ? 'info' : 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setRunning(false);
    }
  };

  const selected = history.find((item) => item.id === selectedId) || history[0] || null;
  const selectedResult = selected?.result || {};
  const arms = selectedResult.arms || {};

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Engineering Benchmark Lab" description="Run the real NeuroForge AI-First benchmark, store results and detect regressions between runs." />
        <EmptyState icon={<FlaskConical size={22} />} title="Open a project to run benchmarks" description="The benchmark runs on an isolated fixture created by the bundled NeuroForge engine and stores history in this project." />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Engineering Benchmark Lab"
        description="Runs the bundled NeuroForge AI-First deterministic benchmark: native-host baseline vs the same host with optional NeuroForge assistance. The engine runs on an isolated temporary fixture, not your project files."
        actions={<Button onClick={() => void load()} loading={loading}><History size={14} /> Refresh history</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row-wrap" style={{ alignItems: 'flex-end' }}>
          <div style={{ width: 240 }}>
            <Field label="Run label">
              <input className="input" value={label} onChange={(event) => setLabel(event.target.value)} placeholder="e.g. baseline or after change" />
            </Field>
          </div>
          <div style={{ width: 160 }}>
            <Field label="Repeated runs">
              <select className="select" value={runs} onChange={(event) => setRuns(Number(event.target.value))}>
                {[1, 2, 3, 5].map((count) => <option key={count} value={count}>{count} run{count === 1 ? '' : 's'}</option>)}
              </select>
            </Field>
          </div>
          <div style={{ marginBottom: 12 }}>
            <Button variant="accent" onClick={() => void runBenchmark()} loading={running} disabled={running}>
              <Play size={14} /> {running ? 'Running benchmark...' : 'Run benchmark'}
            </Button>
          </div>
          <div className="grow text-xs text-muted" style={{ marginBottom: 15 }}>
            Scope is deterministic and scripted. Live LLM comparisons and multi-model runs stay explicitly NOT_RUN.
          </div>
        </div>
      </div>

      <div className="two-col">
        <div className="stack">
          {!selected ? (
            <EmptyState
              icon={<FlaskConical size={22} />}
              title="No benchmark runs yet"
              description="Run the benchmark to measure defects found, false positives, evidence quality, readability and more for native vs optionally assisted work. Results are stored locally and compared with the previous run for regressions."
            />
          ) : (
            <>
              <div className="card">
                <div className="row-between" style={{ alignItems: 'flex-start', marginBottom: 8 }}>
                  <div>
                    <h2 className="card-title">{selected.label}</h2>
                    <p className="card-sub">{formatDateTime(selected.created_at)} · {selected.runs} run(s) · {selected.method || selectedResult.method || 'deterministic scripted fixture'}</p>
                  </div>
                  <div className="row-wrap">
                    <Badge tone={selected.measured_improvement ? 'ok' : 'warn'}>
                      {selected.measured_improvement ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
                      measured improvement: {selected.measured_improvement ? 'yes' : 'no'}
                    </Badge>
                    {selected.regression ? <Badge tone="danger">regression vs previous run</Badge> : <Badge tone="outline">no regression flagged</Badge>}
                  </div>
                </div>
                <div className="grid-2">
                  {Object.entries(arms).map(([name, arm]: [string, any]) => (
                    <div className="card" key={name} style={{ background: '#faf8f3' }}>
                      <div className="eyebrow">{name.replace(/_/g, ' ')}</div>
                      <div className="stack" style={{ gap: 4, marginTop: 6 }}>
                        {['defects_discovered', 'false_positives', 'missed_planted_issues', 'investigation_completeness', 'evidence_quality', 'report_human_readability'].map((metric) => (
                          arm && arm[metric] !== undefined ? (
                            <div className="row-between text-sm" key={metric}>
                              <span className="text-muted">{metric.replace(/_/g, ' ')}</span>
                              <strong>{typeof arm[metric] === 'number' ? Math.round(arm[metric] * 100) / 100 : String(arm[metric])}</strong>
                            </div>
                          ) : null
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
                <div style={{ marginTop: 12 }}>
                  <MarkdownView text={selectedResult.markdown || 'No markdown report stored.'} />
                </div>
              </div>
              <div className="banner banner-info">
                <FlaskConical size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>
                  <strong>Honest scope:</strong> this benchmark uses a deterministic scripted host agent on a small isolated Python fixture. It does not prove general model performance and is not a live LLM A/B test. Real-LLM arms, paid providers and human-usability studies remain <span className="mono">NOT_RUN</span>.
                </span>
              </div>
            </>
          )}
        </div>

        <div className="card">
          <div className="section-head">
            <h2 className="card-title">Run history</h2>
            <Badge tone="neutral">{history.length} stored</Badge>
          </div>
          {loading && !history.length ? (
            <Spinner label="Loading history" />
          ) : !history.length ? (
            <div className="card-sub">No runs stored for this project yet.</div>
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Label</th><th>Runs</th><th>Measured</th><th>When</th><th /></tr></thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.id} style={item.id === selected?.id ? { background: '#f0f6f5' } : undefined}>
                      <td><strong>{item.label}</strong></td>
                      <td>{item.runs}</td>
                      <td>{item.measured_improvement ? <Badge tone="ok">yes</Badge> : <Badge tone="warn">no</Badge>}</td>
                      <td className="text-xs text-muted">{formatDateTime(item.created_at)}</td>
                      <td><Button size="sm" variant="ghost" onClick={() => setSelectedId(item.id)}>View</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
