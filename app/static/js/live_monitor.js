/* EventSync – Real-Time SSE + Polling Attendance Monitor & Connection Health */

window.EventSync = window.EventSync || {};

window.EventSync.startLiveTelemetry = function (options) {
  const pollIntervalMs = Number(options.pollIntervalMs || 3000);
  const staleThresholdMs = Number(options.staleThresholdMs || 10000);
  const useSse = Boolean(options.useSse);
  const trendChart = options.trendChart || null;

  const pillEl = document.getElementById("liveStatusPill");
  const pillTextEl = document.getElementById("liveStatusText");
  const lastUpdatedEl = document.getElementById("liveLastUpdated");

  let lastSuccessTime = Date.now();
  let modeLabel = useSse ? "Live (SSE)" : "Live (Polling)";
  let eventSource = null;
  let pollTimer = null;

  function setConnectionState(state, label) {
    if (!pillEl || !pillTextEl) return;
    pillEl.classList.remove("stale", "disconnected");
    if (state === "stale") pillEl.classList.add("stale");
    if (state === "disconnected") pillEl.classList.add("disconnected");
    pillTextEl.textContent = label;
  }

  function applySnapshot(data) {
    if (!data || !data.ok) return;
    lastSuccessTime = Date.now();
    setConnectionState("live", modeLabel);

    if (lastUpdatedEl) {
      lastUpdatedEl.textContent = data.server_timestamp;
    }

    const stats = data.stats || {};
    const bindings = {
      kpiTotalParticipants: stats.total_participants,
      kpiCheckedIn: stats.total_checked_in,
      kpiAvailableSeats: stats.available_seats,
      kpiAttendancePct: `${stats.attendance_percentage}%`,
      kpiCapacityPct: `${stats.capacity_percentage}%`,
    };
    Object.entries(bindings).forEach(([id, value]) => {
      const node = document.getElementById(id);
      if (node && value !== undefined) node.textContent = String(value);
    });

    if (trendChart && data.trend) {
      trendChart.data.labels = data.trend.labels;
      trendChart.data.datasets[0].data = data.trend.counts;
      trendChart.update("none");
    }

    // Update live session cards if present
    const sessionsContainer = document.getElementById("liveSessionsGrid");
    if (sessionsContainer && Array.isArray(data.sessions)) {
      if (!data.sessions.length) {
        sessionsContainer.innerHTML = '<div class="card-secondary">No active sessions configured.</div>';
      } else {
        sessionsContainer.innerHTML = data.sessions
          .map((s) => {
            const esc = window.EventSync.escapeHtml;
            const fillCls = s.capacity_percentage >= 100 ? "full" : s.capacity_percentage >= 70 ? "healthy" : "";
            const statusCls = s.status === "live" ? "badge-success" : "badge-accent";
            return `
              <div class="card-secondary">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
                  <div style="min-width:0;flex:1;">
                    <div style="font-weight:600;color:var(--text-primary);">${esc(s.title)}</div>
                    <div style="font-size:12px;color:var(--text-secondary);">${esc(s.event_title)} • ${esc(s.room)}</div>
                  </div>
                  <span class="badge ${statusCls}">${esc(s.status.toUpperCase())}</span>
                </div>
                <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:6px;flex-wrap:wrap;gap:6px;">
                  <span>Checked In: <strong>${s.checked_in_count} / ${s.capacity}</strong></span>
                  <span style="color:var(--text-secondary);">${s.available_seats} seats left (${s.capacity_percentage}%)</span>
                </div>
                <div class="progress-track">
                  <div class="progress-fill ${fillCls}" style="width:${s.capacity_percentage}%"></div>
                </div>
              </div>
            `;
          })
          .join("");
      }
    }

    // Update recent check-ins feed if present
    const feedContainer = document.getElementById("liveRecentFeed");
    if (feedContainer && Array.isArray(data.recent_checkins)) {
      if (!data.recent_checkins.length) {
        feedContainer.innerHTML = '<div style="color:var(--text-secondary);font-size:13px;">Waiting for incoming check-ins...</div>';
      } else {
        const esc = window.EventSync.escapeHtml;
        feedContainer.innerHTML = data.recent_checkins
          .map(
            (c) => `
            <div class="timeline-item">
              <span class="timeline-dot" style="background:var(--color-success);"></span>
              <div style="flex:1;min-width:0;">
                <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                  <strong style="font-size:13px;">${esc(c.participant_name)}</strong>
                  <span class="code-chip">${esc(c.participant_code)}</span>
                </div>
                <div style="font-size:12px;color:var(--text-secondary);margin-top:2px;">
                  ${esc(c.session_title)} • via ${esc(c.method.toUpperCase())} • ${esc(c.checked_in_at)}
                </div>
              </div>
            </div>
          `
          )
          .join("");
      }
    }

    // Update rejection alerts if present
    const rejContainer = document.getElementById("liveRejectionsFeed");
    if (rejContainer && Array.isArray(data.recent_rejections)) {
      if (!data.recent_rejections.length) {
        rejContainer.innerHTML = '<div style="color:var(--text-secondary);font-size:13px;">No rejected check-in attempts recorded.</div>';
      } else {
        const esc = window.EventSync.escapeHtml;
        rejContainer.innerHTML = data.recent_rejections
          .map(
            (r) => `
            <div class="timeline-item">
              <span class="timeline-dot" style="background:var(--color-warning);"></span>
              <div style="flex:1;">
                <div style="display:flex;justify-content:space-between;gap:8px;">
                  <strong style="font-size:12.5px;color:#B45309;">${esc(r.action)}</strong>
                  <span style="font-size:11px;color:var(--text-secondary);">${esc(r.created_at)}</span>
                </div>
                <div style="font-size:12px;color:var(--text-secondary);">${esc(r.reason)}</div>
              </div>
            </div>
          `
          )
          .join("");
      }
    }
  }

  async function fetchSnapshot() {
    if (!navigator.onLine) {
      setConnectionState("disconnected", "Disconnected (Offline)");
      return;
    }
    try {
      const resp = await fetch("/api/live/snapshot", { credentials: "same-origin" });
      if (!resp.ok) {
        setConnectionState("disconnected", `Disconnected (HTTP ${resp.status})`);
        return;
      }
      const data = await resp.json();
      applySnapshot(data);
    } catch (_err) {
      setConnectionState("disconnected", "Disconnected");
    }
  }

  function startPollingFallback() {
    modeLabel = "Live (Polling)";
    if (pollTimer) clearInterval(pollTimer);
    fetchSnapshot();
    pollTimer = setInterval(fetchSnapshot, pollIntervalMs);
  }

  function startSse() {
    if (!window.EventSource) {
      startPollingFallback();
      return;
    }
    modeLabel = "Live (SSE)";
    eventSource = new EventSource("/api/live/stream");
    eventSource.addEventListener("snapshot", (ev) => {
      try {
        applySnapshot(JSON.parse(ev.data));
      } catch (_e) {}
    });
    eventSource.onerror = () => {
      setConnectionState("stale", "Reconnecting...");
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      // Fall back to polling cleanly if SSE fails, and retry SSE later
      if (!pollTimer) {
        startPollingFallback();
      }
    };
  }

  // Health watchdog detects stale connection when no update succeeded past threshold
  setInterval(() => {
    if (!navigator.onLine) {
      setConnectionState("disconnected", "Disconnected (Offline)");
      return;
    }
    const elapsed = Date.now() - lastSuccessTime;
    if (elapsed > staleThresholdMs * 2) {
      setConnectionState("disconnected", "Disconnected (Timeout)");
    } else if (elapsed > staleThresholdMs) {
      setConnectionState("stale", `Stale (${Math.round(elapsed / 1000)}s ago)`);
    }
  }, 2000);

  window.addEventListener("online", fetchSnapshot);
  window.addEventListener("offline", () => setConnectionState("disconnected", "Disconnected (Offline)"));

  if (useSse) {
    startSse();
  } else {
    startPollingFallback();
  }
};
