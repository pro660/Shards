import { useState } from 'react';
import recordedMeasurements from './data/recorded-performance.json';
import { comparePerformance, parsePerformanceRun, readPerformanceRun } from './performance';
import type { PerformanceRun } from './performance';

const number = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 2 });
const recordedRuns = recordedMeasurements.map(readPerformanceRun).filter(run => run !== null);

export function PerformancePanel() {
  const [runs, setRuns] = useState<PerformanceRun[]>(recordedRuns);
  const [user, setUser] = useState('');
  const [rejected, setRejected] = useState<string[]>([]);
  const [skipped, setSkipped] = useState(0);
  const [loading, setLoading] = useState(false);
  const users = [...new Set(runs.flatMap(run => Object.keys(run.byUser)))]
    .sort((left, right) => left.length - right.length || left.localeCompare(right));
  const comparable = runs.every(run => run.workload === runs[0]?.workload);
  const results = comparePerformance(runs, user);
  const maxP95 = Math.max(...results.map(row => row.p95 ?? 0)) || 1;

  function showRecordedResults() {
    setRuns(recordedRuns);
    setUser('');
    setRejected([]);
    setSkipped(0);
  }

  async function load(files: File[]) {
    setLoading(true);
    const accepted = new Map<string, PerformanceRun>();
    const failures: string[] = [];
    let ignored = 0;
    for (const file of files) {
      try {
        const run = parsePerformanceRun(await file.text());
        if (run) accepted.set(run.scenario + '/' + run.measuredAt, run);
        else ignored++;
      } catch {
        failures.push(file.name);
      }
    }
    setRuns([...accepted.values()]);
    setUser('');
    setRejected(failures);
    setSkipped(ignored);
    setLoading(false);
  }

  return (
    <section className="panel performance-panel" aria-labelledby="performance-heading" aria-busy={loading}>
      <div className="panel-heading">
        <h2 id="performance-heading">Performance comparison</h2>
      </div>
      <div className="performance-controls">
        <label className="migration-field performance-files">
          Import measurement JSON
          <input type="file" accept=".json,application/json" multiple disabled={loading}
                 onChange={event => {
                   const files = Array.from(event.currentTarget.files ?? []);
                   event.currentTarget.value = '';
                   if (files.length) void load(files);
                 }} />
        </label>
        {runs !== recordedRuns && (
          <button type="button" className="secondary-button" disabled={loading} onClick={showRecordedResults}>
            Use recorded results
          </button>
        )}
        {runs.length > 0 && comparable && (
          <label className="migration-field">
            Latency and failures
            <select value={user} disabled={loading} onChange={event => setUser(event.target.value)}>
              <option value="">All users</option>
              {users.map(id => <option key={id} value={id}>User {id}</option>)}
            </select>
          </label>
        )}
      </div>
      {!runs.length && !loading && (
        <p className="performance-note">Select run files from one experiment to compare A + B, local C, and remote C.</p>
      )}
      <p className="performance-note" role="status">
        {loading ? 'Reading measurement files…' : (
          <>
            {runs === recordedRuns && 'Recorded results · 2026-12-08. '}
            {runs.length > 0 && `${runs.length} ${runs.length === 1 ? 'run' : 'runs'} loaded. `}
            {skipped > 0 && `${skipped} warm-up ${skipped === 1 ? 'file' : 'files'} ignored.`}
          </>
        )}
      </p>
      {rejected.length > 0 && (
        <p className="performance-warning" role="alert">
          Could not import {rejected.join(', ')}. Select JSON files from the performance measurement.
        </p>
      )}
      {!comparable && (
        <p className="performance-warning" role="alert">
          Workload settings differ. Select files with the same users, seed, concurrency, and requests per run.
        </p>
      )}
      {runs.length > 0 && comparable && (
        <>
          <div className="performance-scroll" role="region" aria-label="Measurement results" tabIndex={0}>
            <table className="performance-table" aria-describedby="performance-method">
              <thead>
                <tr>
                  <th scope="col">Configuration</th>
                  <th scope="col">Runs</th>
                  <th scope="col">Successful</th>
                  <th scope="col">Mean (ms)</th>
                  <th scope="col">p95 (ms)</th>
                  <th scope="col">All users OK/s</th>
                  <th scope="col">Failed</th>
                </tr>
              </thead>
              <tbody>
                {results.map(row => (
                  <tr key={row.id} data-scenario={row.id}>
                    <th scope="row">{row.name}</th>
                    <td>{row.runs || '—'}</td>
                    <td>{row.requests ? `${number.format(row.successful)} / ${number.format(row.requests)}` : '—'}</td>
                    <td>{row.mean === null ? '—' : number.format(row.mean)}</td>
                    <td>
                      {row.p95 === null ? '—' : (
                        <span className="performance-latency">
                          <span className="performance-track" aria-hidden="true">
                            <span className="performance-bar" style={{ inlineSize: `${row.p95 / maxP95 * 100}%` }} />
                          </span>
                          {number.format(row.p95)}
                        </span>
                      )}
                    </td>
                    <td>{row.successfulRate === null ? '—' : number.format(row.successfulRate)}</td>
                    <td>{row.failed === null ? '—' : percent.format(row.failed)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p id="performance-method" className="performance-note">
            Latency and OK/s are medians across runs. Latency uses successful requests. Failed includes all requests.
          </p>
        </>
      )}
    </section>
  );
}
