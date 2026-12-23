import { useCallback, useEffect, useState } from 'react';
import { Server, Play, Square, FileText, Slash } from 'lucide-react';
import { API_BASE, API_HEADERS } from '../config';
import { sendGuardedCommand } from '../livingMirror/commands';

async function fetchJson(path, signal) {
  const response = await fetch(`${API_BASE}${path}`, {
    signal,
    credentials: 'include',
    headers: API_HEADERS,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function postJson(path, body = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...API_HEADERS },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function invalidResponse(message) {
  const error = new Error(message);
  error.code = 'INVALID_RESPONSE';
  return error;
}

function metric(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function normalizeService(service, fallbackName) {
  if (!service || typeof service !== 'object') {
    throw invalidResponse('Council service entry is not an object');
  }

  const name = typeof service.name === 'string' && service.name.trim()
    ? service.name
    : fallbackName;
  const running = typeof service.running === 'boolean'
    ? service.running
    : typeof service.alive === 'boolean'
      ? service.alive
      : null;
  if (!name || running === null) {
    throw invalidResponse('Council service entry is missing identity or lifecycle state');
  }

  if (typeof service.description === 'string' && service.description.trim()) {
    return { name, running, description: service.description };
  }

  const metrics = [
    ['queue_depth', 'queue'],
    ['processed', 'processed'],
    ['errors', 'errors'],
  ]
    .map(([key, label]) => {
      const value = metric(service[key]);
      return value === null ? null : `${label} ${value}`;
    })
    .filter(Boolean);

  return {
    name,
    running,
    description: metrics.length ? metrics.join(' · ') : 'Description unavailable',
  };
}

function parseServicesPayload(data) {
  if (!data || typeof data !== 'object' || !Object.prototype.hasOwnProperty.call(data, 'services')) {
    throw invalidResponse('Council services response did not contain a services field');
  }

  if (Array.isArray(data.services)) {
    return data.services.map((service, index) => normalizeService(service, `service-${index + 1}`));
  }

  if (!data.services || typeof data.services !== 'object') {
    throw invalidResponse('Council services response contained an invalid services field');
  }

  return Object.entries(data.services).map(([name, service]) => normalizeService(service, name));
}

export default function CouncilServicesPanel() {
  const [services, setServices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyAction, setBusyAction] = useState(null);
  
  const [rejectMissionId, setRejectMissionId] = useState('');
  const [rejectReason, setRejectReason] = useState('');
  const [rejectBusy, setRejectBusy] = useState(false);
  
  const [reportMissionId, setReportMissionId] = useState('');
  const [reportData, setReportData] = useState(null);
  const [reportBusy, setReportBusy] = useState(false);

  const loadServices = useCallback(async (signal) => {
    setLoading(true);
    setError('');
    try {
      const data = await fetchJson('/api/v1/council/services', signal);
      setServices(parseServicesPayload(data));
    } catch (err) {
      if (err?.name !== 'AbortError') {
        setError(err?.code === 'INVALID_RESPONSE' ? 'Council services unavailable' : 'Council services offline');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void loadServices(ctrl.signal);
    return () => ctrl.abort();
  }, [loadServices]);

  const toggleService = async (serviceName, start) => {
    setBusyAction(serviceName);
    try {
      await postJson(`/api/v1/council/services/${encodeURIComponent(serviceName)}/${start ? 'start' : 'stop'}`);
      void loadServices();
    } catch {
      alert(`Could not toggle service ${serviceName}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleReject = async (e) => {
    e.preventDefault();
    if (!rejectMissionId.trim()) return;
    setRejectBusy(true);
    try {
      const missionId = rejectMissionId.trim();
      // The backend asks which contract is refused, and for a confirmation that
      // only a guarded command answers. Without both every refusal failed.
      const mission = await fetchJson(`/api/v1/council/missions/${encodeURIComponent(missionId)}`);
      const result = await sendGuardedCommand('/api/v1/council/reject', {
        missionId, reason: rejectReason, contractDigest: mission.missionAuthority?.contractDigest,
      });
      if (result.status !== 'accepted') throw new Error(result.message);
      setRejectMissionId('');
      setRejectReason('');
      alert('Mission rejected.');
    } catch (err) {
      alert('Failed to reject mission: ' + err.message);
    } finally {
      setRejectBusy(false);
    }
  };

  const handleReport = async (e) => {
    e.preventDefault();
    if (!reportMissionId.trim()) return;
    setReportBusy(true);
    setReportData(null);
    try {
      const data = await fetchJson(`/api/v1/council/reports/${encodeURIComponent(reportMissionId)}`);
      setReportData(data);
    } catch {
      alert('Report not found or error loading.');
    } finally {
      setReportBusy(false);
    }
  };

  return (
    <div className="council-dashboard__body" aria-label="Council Services">
      <div className="council-dashboard__detail">
        
        <section className="council-dashboard__section">
          <h3>
            <Server size={14} aria-hidden="true" /> Daemon Workers
          </h3>
          <p className="council-dashboard__muted" style={{ marginBottom: '8px' }}>
            Background autonomic services operating in the Council space.
          </p>
          {loading ? (
            <p className="council-dashboard__muted">Loading services...</p>
          ) : error ? (
            <p className="council-dashboard__error">{error}</p>
          ) : services.length === 0 ? (
            <p className="council-dashboard__muted">No services found.</p>
          ) : (
            services.map((svc) => (
              <div key={svc.name} className="council-dashboard__route" style={{ display: 'flex', alignItems: 'center' }}>
                <div style={{ flex: 1 }}>
                  <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                    <span className={`council-dashboard__risk-dot is-${svc.running ? 'ok' : 'danger'}`} />
                    <strong>{svc.name}</strong>
                  </div>
                  <div className="council-dashboard__muted" style={{ fontSize: '0.85em', marginTop: '2px' }}>
                    {svc.description}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={busyAction === svc.name}
                  onClick={() => toggleService(svc.name, !svc.running)}
                  aria-label={`Toggle ${svc.name}`}
                  className={svc.running ? 'is-reject' : ''}
                  style={{ padding: '4px 8px' }}
                >
                  {svc.running ? <Square size={12} /> : <Play size={12} />}
                </button>
              </div>
            ))
          )}
        </section>

        <section className="council-dashboard__section">
          <h3>
            <FileText size={14} aria-hidden="true" /> Fetch Mission Report
          </h3>
          <form className="council-dashboard__originate" onSubmit={handleReport}>
            <input
              type="text"
              className="council-dashboard__origin-files"
              value={reportMissionId}
              onChange={(e) => setReportMissionId(e.target.value)}
              placeholder="Mission ID (e.g. mission-123)"
              required
            />
            <button type="submit" disabled={reportBusy}>
              {reportBusy ? 'Fetching...' : 'Fetch Report'}
            </button>
          </form>
          {reportData && (
             <div className="council-dashboard__verdicts" style={{ marginTop: '12px' }}>
                <pre style={{ margin: 0, fontSize: '10px', overflowX: 'auto' }}>
                  {JSON.stringify(reportData, null, 2)}
                </pre>
             </div>
          )}
        </section>

        <section className="council-dashboard__section">
          <h3>
            <Slash size={14} aria-hidden="true" /> Manually Reject Mission
          </h3>
          <p className="council-dashboard__muted" style={{ marginBottom: '8px' }}>
            Force a mission to fail immediately with a custom reason.
          </p>
          <form className="council-dashboard__originate" onSubmit={handleReject}>
            <input
              type="text"
              className="council-dashboard__origin-files"
              style={{ marginBottom: '4px' }}
              value={rejectMissionId}
              onChange={(e) => setRejectMissionId(e.target.value)}
              placeholder="Mission ID"
              required
            />
            <input
              type="text"
              className="council-dashboard__origin-files"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              placeholder="Rejection Reason"
              required
            />
            <button type="submit" className="is-reject" disabled={rejectBusy}>
              Force Reject
            </button>
          </form>
        </section>

      </div>
    </div>
  );
}
