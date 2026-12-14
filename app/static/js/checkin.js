/* EventSync – Live Check-In Submission, Verification Animations & QR Scanner */

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("liveCheckinForm");
  const codeInput = document.getElementById("checkinCodeInput");
  const sessionSelect = document.getElementById("checkinSessionSelect");
  const methodInput = document.getElementById("checkinMethodInput");
  const notesInput = document.getElementById("checkinNotesInput");
  const submitBtn = document.getElementById("checkinSubmitBtn");
  const resultBox = document.getElementById("checkinResultBox");

  const scannerFrame = document.getElementById("qrScannerFrame");
  const startCamBtn = document.getElementById("startCameraBtn");
  const stopCamBtn = document.getElementById("stopCameraBtn");
  const videoEl = document.getElementById("qrVideoPreview");
  const canvasEl = document.getElementById("qrCanvasBuffer");
  const qrStatusText = document.getElementById("qrScannerStatus");
  const qrFileInput = document.getElementById("qrFileInput");

  let mediaStream = null;
  let scanTimer = null;
  let lastScannedCode = "";
  let lastScannedAt = 0;

  // Detect camera support up front without throwing errors
  const cameraSupported = Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  if (!cameraSupported && startCamBtn) {
    startCamBtn.disabled = true;
    if (qrStatusText) {
      qrStatusText.textContent = "Camera API not available in this browser — use Manual Code Verification or QR image upload.";
    }
  }

  function renderResult(ok, data) {
    if (!resultBox) return;
    const esc = window.EventSync.escapeHtml;
    const isDuplicateOrWarn = !ok && (data.status_code === 409 || data.reason === "DUPLICATE_CHECKIN");
    const cls = ok ? "alert-success checkin-anim-success" : isDuplicateOrWarn ? "alert-warning checkin-anim-warning" : "alert-danger checkin-anim-warning";
    const badgeCls = ok ? "badge-success" : isDuplicateOrWarn ? "badge-warning" : "badge-danger";
    const badgeText = ok ? "VERIFIED CHECK-IN" : isDuplicateOrWarn ? "DUPLICATE / BLOCKED" : esc(data.reason || "REJECTED");
    const p = data.participant;
    const s = data.session;

    resultBox.innerHTML = `
      <div class="alert ${cls}" style="flex-direction:column;align-items:stretch;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <strong>${esc(data.message)}</strong>
          <span class="badge ${badgeCls}">${badgeText}</span>
        </div>
        ${
          p
            ? `<div style="font-size:12.5px;opacity:0.95;margin-top:6px;">
                 Participant: <strong>${esc(p.full_name)}</strong> (${esc(p.participant_code)})
                 ${s ? ` • Session: <strong>${esc(s.title)}</strong> (${s.checked_in_count}/${s.capacity} occupied)` : ""}
               </div>`
            : ""
        }
      </div>
    `;
  }

  async function refreshCheckinWidgets() {
    try {
      const resp = await fetch("/api/live/snapshot", { credentials: "same-origin" });
      if (!resp.ok) return;
      const data = await resp.json();

      const stats = data.stats || {};
      const map = {
        kpiTotalParticipants: stats.total_participants,
        kpiCheckedIn: stats.total_checked_in,
        kpiAvailableSeats: stats.available_seats,
        kpiAttendancePct: `${stats.attendance_percentage}%`,
        kpiCapacityPct: `${stats.capacity_percentage}%`,
      };
      Object.entries(map).forEach(([id, val]) => {
        const el = document.getElementById(id);
        if (el && val !== undefined) el.textContent = String(val);
      });

      const feed = document.getElementById("checkinRecentList");
      if (feed && Array.isArray(data.recent_checkins)) {
        const esc = window.EventSync.escapeHtml;
        feed.innerHTML = data.recent_checkins.length
          ? data.recent_checkins
              .map(
                (c) => `
              <div class="timeline-item">
                <span class="timeline-dot" style="background:var(--color-success);"></span>
                <div style="flex:1;min-width:0;">
                  <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                    <strong>${esc(c.participant_name)}</strong>
                    <span class="code-chip">${esc(c.participant_code)}</span>
                  </div>
                  <div style="font-size:12px;color:var(--text-secondary);">
                    ${esc(c.session_title)} • via ${esc(c.method.toUpperCase())} • ${esc(c.checked_in_at)}
                  </div>
                </div>
              </div>`
              )
              .join("")
          : '<div style="color:var(--text-secondary);font-size:13px;">No check-ins recorded yet.</div>';
      }

      const rej = document.getElementById("liveRejectionsFeed");
      if (rej && Array.isArray(data.recent_rejections)) {
        const esc = window.EventSync.escapeHtml;
        rej.innerHTML = data.recent_rejections.length
          ? data.recent_rejections
              .map(
                (r) => `
              <div class="timeline-item">
                <span class="timeline-dot" style="background:var(--color-warning);"></span>
                <div style="flex:1;min-width:0;">
                  <div style="display:flex;justify-content:space-between;gap:8px;">
                    <strong style="font-size:12px;color:#B45309;">${esc(r.action)}</strong>
                    <span style="font-size:11px;color:var(--text-secondary);">${esc(r.created_at)}</span>
                  </div>
                  <div style="font-size:12px;color:var(--text-secondary);">${esc(r.reason)}</div>
                </div>
              </div>`
              )
              .join("")
          : '<div style="color:var(--text-secondary);font-size:13px;">No duplicate or invalid attempts logged.</div>';
      }
    } catch (_err) {}
  }

  async function submitCheckin(code, methodOverride) {
    const trimmed = (code || "").trim();
    if (!trimmed) return;
    const chosenMethod = methodOverride || (methodInput ? methodInput.value : "code");

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Verifying...";
    }

    try {
      const resp = await fetch("/api/checkin", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": window.EventSync.getCsrfToken(),
        },
        credentials: "same-origin",
        body: JSON.stringify({
          code: trimmed,
          session_id: sessionSelect ? sessionSelect.value : "auto",
          method: chosenMethod,
          notes: notesInput ? notesInput.value : "",
        }),
      });
      const data = await resp.json();
      renderResult(Boolean(data.ok), data);
      if (data.ok && codeInput) {
        codeInput.value = "";
        codeInput.focus();
      }
      await refreshCheckinWidgets();
    } catch (_err) {
      renderResult(false, {
        reason: "NETWORK_ERROR",
        message: "Unable to reach check-in server. Check connection.",
      });
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Validate & Check In Participant";
      }
    }
  }

  if (form) {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      submitCheckin(codeInput ? codeInput.value : "");
    });
  }

  // Quick-fill participant codes from pending list
  document.querySelectorAll("[data-quick-code]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (codeInput) {
        codeInput.value = btn.getAttribute("data-quick-code");
        codeInput.focus();
      }
    });
  });

  function stopScanner() {
    if (scanTimer) {
      clearInterval(scanTimer);
      scanTimer = null;
    }
    if (mediaStream) {
      mediaStream.getTracks().forEach((t) => t.stop());
      mediaStream = null;
    }
    if (videoEl) videoEl.srcObject = null;
    if (scannerFrame) scannerFrame.classList.remove("scanning");
    if (qrStatusText && cameraSupported) qrStatusText.textContent = "Camera scanner idle — manual code verification ready.";
  }

  async function decodeCanvasFrame() {
    if (!videoEl || !canvasEl || videoEl.readyState < 2) return;
    canvasEl.width = videoEl.videoWidth;
    canvasEl.height = videoEl.videoHeight;
    const ctx = canvasEl.getContext("2d");
    ctx.drawImage(videoEl, 0, 0, canvasEl.width, canvasEl.height);

    let detected = null;
    if ("BarcodeDetector" in window) {
      try {
        const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
        const codes = await detector.detect(canvasEl);
        if (codes && codes.length) detected = codes[0].rawValue;
      } catch (_e) {}
    }
    if (!detected && typeof window.jsQR === "function") {
      const imgData = ctx.getImageData(0, 0, canvasEl.width, canvasEl.height);
      const qr = window.jsQR(imgData.data, imgData.width, imgData.height);
      if (qr && qr.data) detected = qr.data;
    }

    if (detected) {
      const now = Date.now();
      if (detected !== lastScannedCode || now - lastScannedAt > 3500) {
        lastScannedCode = detected;
        lastScannedAt = now;
        if (codeInput) codeInput.value = detected;
        if (qrStatusText) qrStatusText.textContent = `Scanned QR: ${detected}`;
        submitCheckin(detected, "qr");
      }
    }
  }

  if (startCamBtn && videoEl && cameraSupported) {
    startCamBtn.addEventListener("click", async () => {
      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        });
        videoEl.srcObject = mediaStream;
        if (scannerFrame) scannerFrame.classList.add("scanning");
        if (qrStatusText) qrStatusText.textContent = "Scanning live camera feed...";
        scanTimer = setInterval(decodeCanvasFrame, 450);
      } catch (err) {
        if (scannerFrame) scannerFrame.classList.remove("scanning");
        if (qrStatusText) {
          qrStatusText.textContent = `Camera permission unavailable (${err.message}). Use Manual Code Verification below.`;
        }
      }
    });
  }

  if (stopCamBtn) {
    stopCamBtn.addEventListener("click", stopScanner);
  }

  if (qrFileInput && canvasEl) {
    qrFileInput.addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const img = new Image();
      img.onload = async () => {
        canvasEl.width = img.width;
        canvasEl.height = img.height;
        const ctx = canvasEl.getContext("2d");
        ctx.drawImage(img, 0, 0);
        let decoded = null;
        if ("BarcodeDetector" in window) {
          try {
            const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
            const codes = await detector.detect(canvasEl);
            if (codes && codes.length) decoded = codes[0].rawValue;
          } catch (_err) {}
        }
        if (!decoded && typeof window.jsQR === "function") {
          const imgData = ctx.getImageData(0, 0, canvasEl.width, canvasEl.height);
          const qr = window.jsQR(imgData.data, imgData.width, imgData.height);
          if (qr && qr.data) decoded = qr.data;
        }
        if (decoded) {
          if (codeInput) codeInput.value = decoded;
          submitCheckin(decoded, "qr");
        } else if (qrStatusText) {
          qrStatusText.textContent = "Could not detect a QR code in the uploaded image.";
        }
      };
      img.src = URL.createObjectURL(file);
    });
  }
});
