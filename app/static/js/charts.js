/* EventSync – Chart.js Visualizations (3D Lavender + White + Soft Grey Theme) */

window.EventSync = window.EventSync || {};

window.EventSync.initDashboardTrendChart = function (canvasId, labels, values) {
  const el = document.getElementById(canvasId);
  if (!el || typeof Chart === "undefined") return null;

  const ctx = el.getContext("2d");
  return new Chart(ctx, {
    type: "line",
    data: {
      labels: labels,
      datasets: [
        {
          label: "Check-Ins",
          data: values,
          borderColor: "#6E5CA8",
          backgroundColor: "rgba(142, 124, 195, 0.16)",
          pointBackgroundColor: "#3D3856",
          pointBorderColor: "#FFFFFF",
          pointBorderWidth: 2,
          pointRadius: 4.5,
          borderWidth: 2.5,
          fill: true,
          tension: 0.35,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
      },
      scales: {
        x: {
          grid: { color: "rgba(212, 206, 234, 0.6)" },
          ticks: { color: "#686C7E" },
        },
        y: {
          beginAtZero: true,
          grid: { color: "rgba(212, 206, 234, 0.6)" },
          ticks: { color: "#686C7E", precision: 0 },
        },
      },
    },
  });
};

window.EventSync.initReportsCharts = function (config) {
  if (typeof Chart === "undefined") return;

  const sessionEl = document.getElementById("sessionAttendanceChart");
  if (sessionEl && config.sessionChart) {
    new Chart(sessionEl.getContext("2d"), {
      type: "bar",
      data: {
        labels: config.sessionChart.labels,
        datasets: [
          {
            label: "Checked In",
            data: config.sessionChart.checked_in,
            backgroundColor: "#6E5CA8",
            borderRadius: 6,
          },
          {
            label: "Registered",
            data: config.sessionChart.registered,
            backgroundColor: "#A99BE0",
            borderRadius: 6,
          },
          {
            label: "Capacity",
            data: config.sessionChart.capacity,
            backgroundColor: "#EAE4F8",
            borderColor: "#C8BCEB",
            borderWidth: 1,
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#1F222C" } },
        },
        scales: {
          x: { grid: { color: "rgba(212, 206, 234, 0.5)" }, ticks: { color: "#686C7E" } },
          y: { beginAtZero: true, grid: { color: "rgba(212, 206, 234, 0.5)" }, ticks: { color: "#686C7E", precision: 0 } },
        },
      },
    });
  }

  const methodEl = document.getElementById("methodBreakdownChart");
  if (methodEl && config.methodCounts) {
    new Chart(methodEl.getContext("2d"), {
      type: "doughnut",
      data: {
        labels: ["QR Scan", "Code Entry", "Manual"],
        datasets: [
          {
            data: [config.methodCounts.qr, config.methodCounts.code, config.methodCounts.manual],
            backgroundColor: ["#6E5CA8", "#16A34A", "#D97706"],
            borderColor: "#FFFFFF",
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { color: "#1F222C" } },
        },
      },
    });
  }

  const rejectionEl = document.getElementById("rejectionBreakdownChart");
  if (rejectionEl && config.rejectionStats) {
    new Chart(rejectionEl.getContext("2d"), {
      type: "bar",
      data: {
        labels: ["Duplicate", "Expired", "Revoked", "Capacity Full", "Invalid/Wrong Session"],
        datasets: [
          {
            label: "Blocked Attempts",
            data: [
              config.rejectionStats.duplicate,
              config.rejectionStats.expired,
              config.rejectionStats.revoked,
              config.rejectionStats.capacity,
              config.rejectionStats.invalid,
            ],
            backgroundColor: ["#D97706", "#8E8AA8", "#DC2626", "#6E5CA8", "#CFC7EA"],
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: "rgba(212, 206, 234, 0.5)" }, ticks: { color: "#686C7E" } },
          y: { beginAtZero: true, grid: { color: "rgba(212, 206, 234, 0.5)" }, ticks: { color: "#686C7E", precision: 0 } },
        },
      },
    });
  }
};
