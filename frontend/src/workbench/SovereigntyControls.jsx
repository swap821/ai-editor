import { useState } from 'react';
import { Power, RotateCcw, Box, Activity, Droplet, Wind, Zap } from 'lucide-react';
import { API_BASE, API_HEADERS } from '../config';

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

export default function SovereigntyControls() {
  const [busyAction, setBusyAction] = useState(null);
  const [actionError, setActionError] = useState('');
  const [actionResult, setActionResult] = useState(null);

  const [pheromoneResource, setPheromoneResource] = useState('');
  const [pheromoneId, setPheromoneId] = useState('');
  const [pheromoneType, setPheromoneType] = useState('success-trail');
  const [rollbackSnapshotId, setRollbackSnapshotId] = useState('');
  const [rollbackMissionId, setRollbackMissionId] = useState('');
  const [rollbackWorkspaceRoot, setRollbackWorkspaceRoot] = useState('');
  const [rollbackFiles, setRollbackFiles] = useState('');

  const executeAction = async (actionId, path, body = {}, customSuccess = null) => {
    setBusyAction(actionId);
    setActionError('');
    setActionResult(null);
    try {
      const data = await postJson(path, body);
      setActionResult(customSuccess || data.message || 'Operation successful');
      return data;
    } catch (err) {
      setActionError(`${actionId} failed: ${err.message}`);
      return null;
    } finally {
      setBusyAction(null);
    }
  };

  const handlePheromone = async (e, actionType) => {
    e.preventDefault();
    let body = {};
    if (actionType === 'deposit') {
      if (!pheromoneResource.trim()) return;
      body = { resource: pheromoneResource.trim(), ptype: pheromoneType, strength: 1.0, payload: {} };
    } else if (actionType === 'reinforce') {
      const id = Number(pheromoneId);
      if (!Number.isSafeInteger(id) || id < 1) return;
      body = { pheromoneId: id, boost: 0.2 };
    }
    const target = actionType === 'deposit' ? pheromoneResource.trim() : actionType === 'reinforce' ? `#${pheromoneId}` : 'surface';
    await executeAction(`pheromone-${actionType}`, `/api/v1/pheromones/${actionType}`, body, `Pheromone ${actionType} triggered on ${target}`);
  };

  const rollbackReady = rollbackSnapshotId.trim() && rollbackMissionId.trim() && rollbackWorkspaceRoot.trim();
  const registerRollback = () => executeAction('register-rollback', '/api/v1/runtime/rollbacks/register', {
    snapshotId: rollbackSnapshotId.trim(),
    missionId: rollbackMissionId.trim(),
    workspaceRoot: rollbackWorkspaceRoot.trim(),
    filesCovered: rollbackFiles.split(/[\n,]/).map((entry) => entry.trim()).filter(Boolean),
    metadata: {},
  });

  return (
    <div className="council-dashboard__body" aria-label="Sovereignty Controls">
      <div className="council-dashboard__detail">
        
        {(actionError || actionResult) && (
          <div className="council-dashboard__section">
             {actionError && <p className="council-dashboard__error">{actionError}</p>}
             {actionResult && <p className="council-dashboard__badge is-ok" style={{display: 'inline-block'}}>{actionResult}</p>}
          </div>
        )}

        <section className="council-dashboard__section">
          <h3>
            <Power size={14} aria-hidden="true" /> Hibernation Engine
          </h3>
          <p className="council-dashboard__muted" style={{ marginBottom: '12px' }}>
            Preview the memory clean-up and rebuild the project summary, on this laptop only. It changes nothing and stops nothing. To stop work, use the emergency stop.
          </p>
          <button 
            type="button" 
            className="is-reject"
            onClick={() => {
              if (window.confirm('Run the hibernation preview?')) {
                executeAction('hibernation', '/api/v1/hibernation/run')
              }
            }}
            disabled={busyAction !== null}
          >
            <Power size={14} /> Trigger Hibernation
          </button>
        </section>

        <section className="council-dashboard__section">
          <h3>
            <RotateCcw size={14} aria-hidden="true" /> System Rollbacks
          </h3>
          <p className="council-dashboard__muted" style={{ marginBottom: '12px' }}>
            Manage the V7 snapshot ledgers. 
          </p>
          <div className="council-dashboard__decision-actions" style={{ justifyContent: 'flex-start', gap: '8px' }}>
            <button 
              type="button" 
              onClick={registerRollback}
              disabled={busyAction !== null || !rollbackReady}
            >
              <Box size={14} /> Register Snapshot
            </button>
            <button 
              type="button" 
              className="is-reject"
              onClick={() => {
                if (window.confirm('Prune old snapshots? This cannot be undone.')) {
                  executeAction('prune-rollbacks', '/api/v1/runtime/rollbacks/prune')
                }
              }}
              disabled={busyAction !== null}
            >
              <RotateCcw size={14} /> Prune Old Snapshots
            </button>
          </div>
          <div className="council-dashboard__originate" style={{ marginTop: '12px' }}>
            <label>
              Rollback snapshot ID
              <input aria-label="Rollback snapshot ID" value={rollbackSnapshotId} onChange={(e) => setRollbackSnapshotId(e.target.value)} placeholder="Snapshot digest or ID" />
            </label>
            <label>
              Rollback mission ID
              <input aria-label="Rollback mission ID" value={rollbackMissionId} onChange={(e) => setRollbackMissionId(e.target.value)} placeholder="Mission ID" />
            </label>
            <label>
              Rollback workspace root
              <input aria-label="Rollback workspace root" value={rollbackWorkspaceRoot} onChange={(e) => setRollbackWorkspaceRoot(e.target.value)} placeholder="Enrolled workspace root" />
            </label>
            <label>
              Files covered (optional)
              <input aria-label="Rollback files covered" value={rollbackFiles} onChange={(e) => setRollbackFiles(e.target.value)} placeholder="One path per line or comma separated" />
            </label>
          </div>
        </section>

        <section className="council-dashboard__section">
          <h3>
            <Activity size={14} aria-hidden="true" /> Pheromone Injection
          </h3>
          <p className="council-dashboard__muted" style={{ marginBottom: '12px' }}>
            Put a pheromone on one resource to steer workers. Decay weakens every pheromone, not only the one on this resource.
          </p>
          <form className="council-dashboard__originate">
            <input
              type="text"
              className="council-dashboard__origin-files"
              style={{ marginBottom: '4px' }}
              value={pheromoneResource}
              onChange={(e) => setPheromoneResource(e.target.value)}
              placeholder="Resource (e.g. /frontend/src/App.jsx)"
              required
            />
            <select 
              className="council-dashboard__origin-files" 
              style={{ marginBottom: '8px', background: 'rgba(255,255,255,0.05)' }}
              value={pheromoneType}
              onChange={(e) => setPheromoneType(e.target.value)}
            >
              <option value="success-trail">Success trail</option>
              <option value="failure-warning">Failure warning</option>
              <option value="file-lock">File lock</option>
              <option value="attention-signal">Attention signal</option>
            </select>
            <input
              type="number"
              min="1"
              step="1"
              className="council-dashboard__origin-files"
              style={{ marginBottom: '8px' }}
              value={pheromoneId}
              onChange={(e) => setPheromoneId(e.target.value)}
              placeholder="Pheromone ID"
              aria-label="Pheromone ID"
            />

            <div className="council-dashboard__decision-actions" style={{ justifyContent: 'flex-start', gap: '8px' }}>
              <button 
                type="submit" 
                onClick={(e) => handlePheromone(e, 'deposit')}
                disabled={busyAction !== null || !pheromoneResource.trim()}
              >
                <Droplet size={14} /> Deposit
              </button>
              <button 
                type="submit" 
                onClick={(e) => handlePheromone(e, 'reinforce')}
                disabled={busyAction !== null || !Number.isSafeInteger(Number(pheromoneId)) || Number(pheromoneId) < 1}
              >
                <Zap size={14} /> Reinforce
              </button>
              <button 
                type="submit" 
                className="is-reject"
                onClick={(e) => handlePheromone(e, 'decay')}
                disabled={busyAction !== null}
              >
                <Wind size={14} /> Decay
              </button>
            </div>
          </form>
        </section>

      </div>
    </div>
  );
}
