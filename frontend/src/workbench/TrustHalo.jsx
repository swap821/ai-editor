import { useState, useEffect } from 'react';
import { computeTrustLevel } from './trustLevel';
import { AIOS_BASE } from '../superbrain/lib/aiosAdapter';
import { FETCH_CREDENTIALS } from '../superbrain/lib/aiosHttp';
import './TrustHalo.css';

const POLL_INTERVAL_MS = 30000;

export default function TrustHalo() {
  const [trustLevel, setTrustLevel] = useState('unknown');


  useEffect(() => {
    let cancelled = false;
    let latest = 0;
    async function poll() {
      const mine = ++latest;
      // An answer that comes after a newer question was asked is not shown.
      const show = (level) => { if (!cancelled && mine === latest) setTrustLevel(level); };
      try {
        const resp = await fetch(`${AIOS_BASE}/api/v1/development/metrics`, { credentials: FETCH_CREDENTIALS });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        show(computeTrustLevel(data));
      } catch {
        // Offline, signed out or error: what was measured before no longer holds.
        show('unknown');
      }
    }
    poll();
    const id = setInterval(poll, POLL_INTERVAL_MS);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  return (
    <div className={`trust-halo trust-halo--${trustLevel}`} aria-label={`System trust: ${trustLevel}`}>
      <div className="trust-halo__ring" />
      <div className="trust-halo__label">{trustLevel}</div>
    </div>
  );
}
