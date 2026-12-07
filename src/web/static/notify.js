// Browser desktop notifications (Notification API): local-only, no push server needed.
// Notifies when a long-running task finishes in a background tab or when a follow-up reminder is due.
(() => {
  const PREF_KEY = "tailrd-notify";
  const DUE_KEY = "tailrd-notified-due";
  const REMINDER_POLL_MS = 5 * 60 * 1000;
  const CHECK_COOLDOWN_MS = 30 * 1000;
  let lastCheckAt = 0;

  const isSupported = () => typeof window !== "undefined" && "Notification" in window;
  const permission = () => (isSupported() ? window.Notification.permission : "unsupported");

  const readPref = () => {
    try { return localStorage.getItem(PREF_KEY); } catch (_) { return null; }
  };

  const writePref = (value) => {
    try { localStorage.setItem(PREF_KEY, value); } catch (_) { /* private mode */ }
  };

  const isEnabled = () => isSupported() && permission() === "granted" && readPref() !== "off";
  const canPrompt = () => isSupported() && permission() === "default" && readPref() !== "off";

  // "3, 7, 8, 9" -> "#3, #7-9": the tracker search syntax, so a click shows only those rows.
  function trackerUrl(ids) {
    const nums = Array.from(new Set(ids.map(Number).filter(Number.isInteger))).sort((a, b) => a - b);
    const runs = [];
    nums.forEach((n) => {
      const last = runs[runs.length - 1];
      if (last && n === last[1] + 1) last[1] = n;
      else runs.push([n, n]);
    });
    const q = runs.map(([lo, hi]) => (lo === hi ? "#" + lo : "#" + lo + "-" + hi)).join(", ");
    return q && q.length <= 300 ? "/tracker?q=" + encodeURIComponent(q) : "/tracker";
  }

  function notify(title, options = {}) {
    if (!isEnabled() && !options.force) return null;
    if (!isSupported() || permission() !== "granted") return null;
    try {
      const n = new window.Notification(title, {
        body: options.body || "",
        tag: options.tag || undefined,
      });
      n.onclick = () => {
        try { window.focus(); } catch (_) {}
        if (options.url && window.location.pathname + window.location.search !== options.url) {
          window.location.href = options.url;
        }
        try { n.close(); } catch (_) {}
      };
      return n;
    } catch (_) {
      return null;
    }
  }

  function notifyIfBackground(title, body, options = {}) {
    if (!document.hidden && !options.evenIfVisible) return null;
    return notify(title, { ...options, body: body || "" });
  }

  function readNotifiedDue(today) {
    try {
      const raw = localStorage.getItem(DUE_KEY);
      if (!raw) return new Set();
      const parsed = JSON.parse(raw);
      if (parsed && parsed.date === today && Array.isArray(parsed.ids)) {
        return new Set(parsed.ids.map(String));
      }
    } catch (_) { /* ignore malformed storage */ }
    return new Set();
  }

  function writeNotifiedDue(today, ids) {
    try {
      localStorage.setItem(DUE_KEY, JSON.stringify({ date: today, ids: Array.from(ids) }));
    } catch (_) { /* private mode */ }
  }

  async function checkDueReminders(force = false) {
    if (!isEnabled()) return;
    if (!document.hidden && window.location.pathname === "/tracker" && !force) return;
    const now = Date.now();
    if (!force && now - lastCheckAt < CHECK_COOLDOWN_MS) return;
    lastCheckAt = now;
    try {
      const res = await fetch("/tracker/due.json", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (!data || !data.today || !Array.isArray(data.due) || data.due.length === 0) return;
      const seen = readNotifiedDue(data.today);
      const unseen = data.due.filter((item) => item && item.id != null && !seen.has(String(item.id)));
      if (unseen.length === 0) return;
      unseen.forEach((item) => seen.add(String(item.id)));
      writeNotifiedDue(data.today, seen);
      if (unseen.length === 1) {
        const a = unseen[0];
        const when = a.follow_up_on ? " (since " + a.follow_up_on + ")" : "";
        notify("Follow-up due: " + a.company, {
          body: a.role + when,
          tag: "tailrd-due-" + a.id,
          url: trackerUrl([a.id]),
        });
      } else {
        const preview = unseen.slice(0, 3).map((a) => a.company).join(", ") + (unseen.length > 3 ? ", ..." : "");
        notify(unseen.length + " follow-up reminders due", {
          body: preview,
          tag: "tailrd-due-batch",
          url: trackerUrl(unseen.map((a) => a.id)),
        });
      }
    } catch (_) { /* retry on next tick */ }
  }

  function syncSettingsUI() {
    const card = document.querySelector("[data-notify-settings]");
    if (!card) return;
    const badge = card.querySelector("[data-notify-status]");
    const toggle = card.querySelector("[data-notify-toggle]");
    const testBtn = card.querySelector("[data-notify-test]");
    const help = card.querySelector("[data-notify-help]");
    const perm = permission();
    const enabled = isEnabled();

    if (badge) {
      if (perm === "unsupported") {
        badge.textContent = "Unsupported";
        badge.className = "badge badge-muted";
      } else if (perm === "denied") {
        badge.textContent = "Blocked";
        badge.className = "badge badge-danger";
      } else if (enabled) {
        badge.textContent = "Active";
        badge.className = "badge badge-success";
      } else {
        badge.textContent = "Off";
        badge.className = "badge badge-muted";
      }
    }

    if (toggle instanceof HTMLButtonElement) {
      if (perm === "unsupported") {
        toggle.disabled = true;
        toggle.textContent = "Not supported";
        toggle.className = "sm";
      } else if (perm === "denied") {
        toggle.disabled = true;
        toggle.textContent = "Blocked in browser";
        toggle.className = "sm";
      } else if (enabled) {
        toggle.disabled = false;
        toggle.textContent = "Turn off";
        toggle.className = "sm";
      } else {
        toggle.disabled = false;
        toggle.textContent = "Enable notifications";
        toggle.className = "sm primary";
      }
    }

    if (testBtn instanceof HTMLButtonElement) {
      testBtn.hidden = !enabled;
    }

    if (help) {
      if (perm === "denied") {
        help.textContent = "Notifications are blocked for this site in your browser settings. Allow notifications there, then reload this page.";
        help.hidden = false;
      } else if (perm === "unsupported") {
        help.textContent = "This browser does not support desktop notifications.";
        help.hidden = false;
      } else {
        help.textContent = "";
        help.hidden = true;
      }
    }
  }

  async function requestPermission() {
    if (!isSupported()) return "unsupported";
    let result = permission();
    if (result === "default") {
      try {
        result = await window.Notification.requestPermission();
      } catch (_) {
        result = permission();
      }
    }
    if (result === "granted") {
      writePref("on");
      syncSettingsUI();
      void checkDueReminders(true);
    } else {
      syncSettingsUI();
    }
    return result;
  }

  document.addEventListener("click", async (ev) => {
    const target = ev.target instanceof Element ? ev.target.closest("button") : null;
    if (!target) return;
    if (target.hasAttribute("data-notify-toggle")) {
      if (isEnabled()) {
        writePref("off");
        syncSettingsUI();
      } else {
        await requestPermission();
      }
    } else if (target.hasAttribute("data-notify-test")) {
      notify("Tailrd test notification", {
        body: "Desktop notifications are working for this browser.",
        tag: "tailrd-test",
      });
    }
  });

  const onReadyOrUpdate = () => {
    syncSettingsUI();
    void checkDueReminders(false);
  };

  document.addEventListener("DOMContentLoaded", onReadyOrUpdate);
  document.addEventListener("tailrd:page-updated", onReadyOrUpdate);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) void checkDueReminders(false);
  });
  window.setInterval(() => {
    void checkDueReminders(false);
  }, REMINDER_POLL_MS);

  window.TailrdNotify = {
    isSupported,
    permission,
    isEnabled,
    canPrompt,
    requestPermission,
    notify,
    notifyIfBackground,
    checkDueReminders,
    syncSettingsUI,
  };
})();
