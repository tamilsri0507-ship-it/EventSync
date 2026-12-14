/* EventSync – Shared UI, CSRF, Sidebar, and Notification Center */

window.EventSync = window.EventSync || {};

window.EventSync.getCsrfToken = function () {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.getAttribute("content") : "";
};

window.EventSync.escapeHtml = function (str) {
  const div = document.createElement("div");
  div.textContent = str == null ? "" : String(str);
  return div.innerHTML;
};

window.EventSync.openModal = function (id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
};

window.EventSync.closeModal = function (id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
};

document.addEventListener("DOMContentLoaded", () => {
  // Mobile sidebar drawer
  const menuBtn = document.getElementById("mobileMenuBtn");
  const sidebar = document.getElementById("appSidebar");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => {
      sidebar.classList.toggle("open");
    });
    document.addEventListener("click", (e) => {
      if (
        sidebar.classList.contains("open") &&
        !sidebar.contains(e.target) &&
        !menuBtn.contains(e.target)
      ) {
        sidebar.classList.remove("open");
      }
    });
  }

  // Modal backdrop click close
  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) {
        backdrop.classList.remove("open");
      }
    });
  });

  // Notification Center dropdown & live fetch
  const notifToggle = document.getElementById("notifToggleBtn");
  const notifDropdown = document.getElementById("notifDropdown");
  const notifBadge = document.getElementById("notifBadge");
  const notifList = document.getElementById("notifList");
  const markReadBtn = document.getElementById("markNotifsReadBtn");

  async function refreshNotifications() {
    if (!notifList) return;
    try {
      const resp = await fetch("/api/notifications", { credentials: "same-origin" });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data.ok) return;

      if (notifBadge) {
        if (data.unread_count > 0) {
          notifBadge.style.display = "grid";
          notifBadge.textContent = String(data.unread_count);
        } else {
          notifBadge.style.display = "none";
        }
      }

      if (!data.notifications.length) {
        notifList.innerHTML = '<div style="color:var(--text-secondary);font-size:12.5px;padding:10px;">No recent notifications.</div>';
        return;
      }

      notifList.innerHTML = data.notifications
        .map((n) => {
          const unreadCls = n.is_read ? "" : "unread";
          const title = window.EventSync.escapeHtml(n.title);
          const msg = window.EventSync.escapeHtml(n.message);
          const ts = window.EventSync.escapeHtml(n.created_at);
          return `
            <div class="notif-item ${unreadCls}">
              <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:3px;">
                <strong style="font-size:12.5px;color:var(--text-primary);">${title}</strong>
                <span style="font-size:11px;color:var(--text-secondary);">${ts}</span>
              </div>
              <div style="font-size:12px;color:var(--text-secondary);">${msg}</div>
            </div>
          `;
        })
        .join("");
    } catch (_err) {
      // Quietly ignore transient network checks
    }
  }

  if (notifToggle && notifDropdown) {
    notifToggle.addEventListener("click", (e) => {
      e.stopPropagation();
      notifDropdown.classList.toggle("open");
      if (notifDropdown.classList.contains("open")) {
        refreshNotifications();
      }
    });
    document.addEventListener("click", (e) => {
      if (!notifDropdown.contains(e.target) && !notifToggle.contains(e.target)) {
        notifDropdown.classList.remove("open");
      }
    });
    refreshNotifications();
    setInterval(refreshNotifications, 15000);
  }

  if (markReadBtn) {
    markReadBtn.addEventListener("click", async () => {
      await fetch("/api/notifications/read", {
        method: "POST",
        headers: { "X-CSRFToken": window.EventSync.getCsrfToken() },
        credentials: "same-origin",
      });
      refreshNotifications();
    });
  }
});
