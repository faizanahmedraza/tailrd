// Guided tour for Tailrd: walks through the main pages, highlighting one part at a time.
// State lives in sessionStorage so the tour continues across page navigations; Esc ends it.
(() => {
  const KEY = "tailrd-tour";
  const STEPS = [
    {
      path: "/", section: "Overview", target: null, title: "Welcome to Tailrd",
      text: "Tailrd turns one master profile into tailored, fact-checked DE/EN CVs, cover letters, and portal essay answers, all on your computer.",
      points: [
        "Zero fabrication: every claim is verified against your real profile facts.",
        "Privacy boundary: personal details, photo, signature & EEO data never leave your PC.",
        "Works in the Web UI, CLI, and with AI agents via MCP.",
      ],
    },
    {
      path: "/", section: "Navigation", target: "nav", openMenu: "nav-apply-menu",
      title: "The menu",
      text: "Four entries hold everything:",
      points: [
        "Apply: New application, Applications tracker, Application answers, optional Job search & Gmail replies.",
        "Profile: My profile, Best-fit roles & Master CV, and Photo & signature.",
        "Header right: switch active profile anytime and see your current AI provider.",
      ],
    },
    {
      path: "/", section: "Home", target: "home-profile", title: "1. Build your master profile once",
      text: "Upload your CV (PDF/DOCX/TXT) or paste its text. Tailrd extracts your experience, education, projects, and skills for you to review before saving.",
      points: [
        "Keep multiple profiles side by side (e.g. Data vs Backend).",
        "Reuse confirmed gap answers automatically on future jobs.",
      ],
    },
    {
      path: "/", section: "Home", target: "home-start", title: "2. Paste a job ad or link",
      text: "Start any application by pasting the job description or URL right here.",
      points: [
        "Extracts must-have & nice-to-have requirements automatically.",
        "Asks short questions only for gaps your profile does not already cover.",
      ],
    },
    {
      path: "/profile", section: "Profile", target: "profile-main", title: "Your profile & multiple profiles",
      text: "Your single source of truth for every CV, cover letter, and portal answer.",
      points: [
        "Mark roles 'Only if relevant' so irrelevant jobs stay off targeted CVs.",
        "Store local-only personal/EEO fields (gender, race/ethnicity, disability, veteran status, children) for fast portal filling.",
        "Manage your Photo & signature under Profile → Photo & signature (auto-skipped if a posting asks for no photo).",
      ],
    },
    {
      path: "/jobs/new", section: "Apply", target: "stepper", title: "Four steps for every job",
      text: "Every tailored application follows four transparent steps:",
      points: [
        "1. Job description → 2. Review & gap questions → 3. Layout, language & privacy options.",
        "4. Fit report & PDFs: deterministic ATS score, live PDF preview, DOCX export, interview prep, and batch portal questions.",
      ],
    },
    {
      path: "/answers", section: "Answers", target: "answers-main", title: "Open-ended application answers",
      text: "Handle questions like 'Tell us more' or 'Why us?' for any company and role, without starting a full CV run.",
      points: [
        "Add multiple questions and answer all of them in a single AI request.",
        "Search tracked apps by #number (e.g. #12) or auto-tie to matching tracker applications in any status.",
        "Review, edit, and copy. They are saved as answers.json & answers.md inside each job's folder, never in the database.",
      ],
    },
    {
      path: "/roles", section: "Roles", target: "roles-main", title: "Best-fit roles & Master CV",
      text: "Not sure which titles fit your profile best? Let Tailrd analyse your active profile.",
      points: [
        "Suggests strong-fit and good-fit target roles with clear reasoning and gaps to watch.",
        "Generate reusable German & English Master CVs for any suggested role in one click.",
      ],
    },
    {
      path: "/tracker", section: "Applications", target: "tracker", title: "Find, resume & compare applications",
      text: "Every generated application is tracked with status, timestamps, files, and notes.",
      points: [
        "Instant live search: use commas, #12 or #10-15, company:, role:, or status:.",
        "The In progress row lists unfinished jobs and every application that is ready to send: click its #number to filter, or Continue to reopen Fit report & PDFs directly.",
        "Compare any two tailored CVs line-by-line at the bottom of this page.",
      ],
    },
    {
      path: "/tracker", section: "Applications", target: "tracker-actions", title: "Gmail check, CSV & follow-ups",
      text: "Stay on top of replies and reminders without manual spreadsheets:",
      points: [
        "Check Gmail scans employer replies locally (read-only, never sent to AI) and proposes status updates you confirm.",
        "Due follow-up reminders appear in one panel with Done and Snooze (individually or all at once).",
        "Export or import your full tracker history as CSV anytime.",
      ],
    },
    {
      path: "/settings", section: "Settings", target: "settings-ai", title: "AI models, privacy & extra docs",
      text: "Run offline with Ollama, connect a cloud API (Gemini, OpenAI, Anthropic), or work without AI at all:",
      points: [
        "API keys & Gmail App Password stay in .env (never echoed); every LLM call strips personal data and runs the humanizer.",
        "Enable optional live Job search, set default CV/letter layouts, and point to your additional documents folder (transcripts, certificates, references).",
      ],
    },
    {
      path: "/settings", section: "Settings", target: "settings-notify", title: "Notifications & theme",
      text: "Finish setting up your workspace:",
      points: [
        "Turn on desktop notifications for long runs and due follow-up reminders.",
        "Switch between system, light, and dark theme anytime.",
      ],
    },
  ];

  const state = {
    get() {
      try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch (_) { return null; }
    },
    set(value) {
      try { sessionStorage.setItem(KEY, JSON.stringify(value)); } catch (_) { /* tour ends on reload */ }
    },
    clear() {
      try { sessionStorage.removeItem(KEY); } catch (_) { /* nothing to clear */ }
    },
  };

  let layer = null;
  let current = -1;
  let opener = null;
  let frame = 0;
  let openedMenuId = null;

  function setTourMenu(menuId) {
    if (openedMenuId && openedMenuId !== menuId) {
      const prevMenu = document.getElementById(openedMenuId);
      const prevBtn = document.querySelector(`[aria-controls="${openedMenuId}"]`);
      if (prevMenu) prevMenu.hidden = true;
      if (prevBtn) prevBtn.setAttribute("aria-expanded", "false");
      openedMenuId = null;
    }
    if (menuId) {
      const menu = document.getElementById(menuId);
      const btn = document.querySelector(`[aria-controls="${menuId}"]`);
      if (menu && btn) {
        menu.hidden = false;
        btn.setAttribute("aria-expanded", "true");
        openedMenuId = menuId;
      }
    }
  }

  // Scroll and resize fire many times per frame; reposition once per frame.
  function schedulePlace() {
    if (frame) return;
    frame = window.requestAnimationFrame(() => { frame = 0; place(); });
  }

  function end() {
    setTourMenu(null);
    state.clear();
    current = -1;
    if (frame) { window.cancelAnimationFrame(frame); frame = 0; }
    if (layer) {
      layer.backdrop.remove();
      layer.spot.remove();
      layer.card.remove();
      layer = null;
    }
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("resize", schedulePlace);
    window.removeEventListener("scroll", schedulePlace, true);
    if (opener && document.contains(opener)) opener.focus();
  }

  function go(index) {
    if (index < 0) return;
    if (index >= STEPS.length) { end(); return; }
    state.set({ i: index });
    if (window.location.pathname !== STEPS[index].path) {
      setTourMenu(null);
      window.location.href = STEPS[index].path;
      return;
    }
    show(index);
  }

  function build() {
    const backdrop = document.createElement("div");
    backdrop.className = "tour-backdrop";
    const spot = document.createElement("div");
    spot.className = "tour-spot";
    spot.setAttribute("aria-hidden", "true");
    const card = document.createElement("div");
    card.className = "tour-card";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true");
    card.setAttribute("aria-labelledby", "tour-title");
    card.setAttribute("aria-describedby", "tour-text");
    document.body.append(backdrop, spot, card);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", schedulePlace);
    window.addEventListener("scroll", schedulePlace, true);
    return { backdrop, spot, card };
  }

  function button(label, attr, extra) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.setAttribute(attr, "");
    if (extra) b.className = extra;
    return b;
  }

  function show(index) {
    current = index;
    if (!layer) layer = build();
    const step = STEPS[index];
    setTourMenu(step.openMenu || null);
    const { card } = layer;
    card.textContent = "";

    const head = document.createElement("div");
    head.className = "tour-head";
    const count = document.createElement("span");
    count.className = "tour-step";
    count.textContent = `Step ${index + 1} of ${STEPS.length}`;
    const close = button("\u00d7", "data-tour-skip", "tour-close");
    close.setAttribute("aria-label", "Close tour");
    close.title = "Close tour (Esc)";
    head.append(count, close);

    const title = document.createElement("h2");
    title.id = "tour-title";
    title.textContent = step.title;
    const text = document.createElement("p");
    text.id = "tour-text";
    text.textContent = step.text;

    const pointsList = document.createElement("ul");
    pointsList.className = "tour-points";
    (step.points || []).forEach((pt) => {
      const li = document.createElement("li");
      li.textContent = pt;
      pointsList.appendChild(li);
    });

    const defaultHint = "Arrow keys move, a click on a bar jumps, Esc closes.";
    const hint = document.createElement("p");
    hint.className = "tour-keys";
    hint.textContent = defaultHint;

    const dots = document.createElement("ol");
    dots.className = "tour-dots";
    dots.setAttribute("aria-label", "Tour steps");
    STEPS.forEach((s, i) => {
      const li = document.createElement("li");
      const dotBtn = document.createElement("button");
      dotBtn.type = "button";
      dotBtn.className = "tour-dot-btn" + (i < index ? " is-done" : i === index ? " is-on" : "");
      dotBtn.setAttribute("data-tour-jump", String(i));
      dotBtn.setAttribute("aria-label", `Go to step ${i + 1}: ${s.title}`);
      if (i === index) dotBtn.setAttribute("aria-current", "step");
      dotBtn.title = `${i + 1}. ${s.title}`;
      dotBtn.addEventListener("mouseenter", () => {
        hint.textContent = `Jump to step ${i + 1}: ${s.title}`;
      });
      dotBtn.addEventListener("mouseleave", () => {
        hint.textContent = defaultHint;
      });
      dotBtn.addEventListener("focus", () => {
        hint.textContent = `Jump to step ${i + 1}: ${s.title}`;
      });
      dotBtn.addEventListener("blur", () => {
        hint.textContent = defaultHint;
      });
      li.appendChild(dotBtn);
      dots.appendChild(li);
    });

    const row = document.createElement("div");
    row.className = "actions";
    const skip = button("Skip tour", "data-tour-skip", "link-button");
    const nav = document.createElement("div");
    nav.className = "tour-nav";
    if (index > 0) nav.appendChild(button("Back", "data-tour-back", "sm"));
    const last = index === STEPS.length - 1;
    const next = button(last ? "Finish" : "Next", "data-tour-next", "sm primary");
    nav.appendChild(next);
    row.append(skip, nav);

    card.append(head, title, text);
    if (pointsList.children.length) card.append(pointsList);
    card.append(dots, hint, row);

    const target = step.target ? document.querySelector(`[data-tour="${step.target}"]`) : null;
    const fold = target && target.closest("details");
    if (fold) fold.open = true; // a closed row would show only its name
    if (!target || target.closest("header.site-header")) {
      window.scrollTo({ top: 0, behavior: "instant" }); // the header is always in view: show the page from the top
    } else {
      // Position the target near the top when centering it would leave too little room for the card
      // above or below (otherwise the card has to overlap the highlighted area).
      const header = document.querySelector("header.site-header");
      const headerH = header ? header.offsetHeight : 0;
      const r = target.getBoundingClientRect();
      const cardH = card.offsetHeight;
      const needed = cardH + 28;
      const centeredTop = (window.innerHeight - r.height) / 2;
      const centeredBottomSpace = window.innerHeight - (centeredTop + r.height);
      const needsTop =
        r.height > window.innerHeight - headerH - 220 ||
        (centeredTop < needed && centeredBottomSpace < needed);
      const y = needsTop
        ? window.scrollY + r.top - headerH - 16
        : window.scrollY + r.top - centeredTop;
      window.scrollTo({ top: Math.max(0, y), behavior: "instant" });
    }
    place();
    schedulePlace();
    next.focus({ preventScroll: true });
  }

  // The part to highlight: the target, together with the menu that is open below it.
  function outline(target, menuId) {
    const r = target.getBoundingClientRect();
    const menu = menuId ? document.getElementById(menuId) : null;
    if (!menu || menu.hidden) return r;
    const m = menu.getBoundingClientRect();
    const left = Math.min(r.left, m.left);
    const top = Math.min(r.top, m.top);
    return new DOMRect(left, top, Math.max(r.right, m.right) - left, Math.max(r.bottom, m.bottom) - top);
  }

  // Places the highlight over the target and the card next to it, always clamped inside the viewport.
  function place() {
    if (!layer || current < 0) return;
    const { backdrop, spot, card } = layer;
    const step = STEPS[current];
    const target = step.target ? document.querySelector(`[data-tour="${step.target}"]`) : null;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 16;
    const gap = 12;
    const cardW = card.offsetWidth;
    const cardH = card.offsetHeight;
    const clampX = (val) => Math.min(Math.max(margin, val), Math.max(margin, vw - cardW - margin));
    const clampY = (val) => Math.min(Math.max(margin, val), Math.max(margin, vh - cardH - margin));

    if (!target) {
      backdrop.classList.add("is-plain");
      spot.hidden = true;
      card.style.left = `${clampX((vw - cardW) / 2)}px`;
      card.style.top = `${clampY((vh - cardH) / 2)}px`;
      return;
    }
    backdrop.classList.remove("is-plain");
    spot.hidden = false;
    const r = outline(target, step.openMenu);
    const pad = 8;
    const spotLeft = Math.max(4, r.left - pad);
    const spotRight = Math.min(vw - 4, r.right + pad);
    const top = Math.max(4, r.top - pad);
    const bottom = Math.min(vh - 4, r.bottom + pad);
    spot.style.left = `${spotLeft}px`;
    spot.style.top = `${top}px`;
    spot.style.width = `${Math.max(0, spotRight - spotLeft)}px`;
    spot.style.height = `${Math.max(0, bottom - top)}px`;

    let x = clampX(r.left);
    let y;
    const openMenu = step.openMenu ? document.getElementById(step.openMenu) : null;
    const menuRect = openMenu && !openMenu.hidden ? openMenu.getBoundingClientRect() : null;
    const besideRight = menuRect ? Math.max(menuRect.right + pad, spotRight) : 0;
    if (menuRect && vw - besideRight >= cardW + gap + margin) {
      // Open nav dropdown: sit beside the whole spotlight so neither dropdown nor border overlaps.
      x = besideRight + gap;
      y = menuRect.top;
    } else if (menuRect && vw - (menuRect.right + pad) >= cardW + gap + margin) {
      x = menuRect.right + pad + gap;
      y = menuRect.top;
    } else if (vh - bottom >= cardH + gap + margin) {
      y = bottom + gap;
    } else if (top >= cardH + gap + margin) {
      y = top - gap - cardH;
    } else if (vw - spotRight >= cardW + gap + margin) {
      x = spotRight + gap; // beside a tall part, on the right
      y = top;
    } else if (spotLeft >= cardW + gap + margin) {
      x = spotLeft - gap - cardW; // or on the left
      y = top;
    } else {
      y = vh - cardH - margin;
    }
    card.style.left = `${clampX(x)}px`;
    card.style.top = `${clampY(y)}px`;
  }

  function onKey(ev) {
    if (!layer) return;
    if (ev.key === "Escape") { ev.preventDefault(); end(); return; }
    if (ev.key === "ArrowRight") { ev.preventDefault(); go(current + 1); return; }
    if (ev.key === "ArrowLeft" && current > 0) { ev.preventDefault(); go(current - 1); return; }
    if (ev.key === "Tab") {
      // Keep the focus inside the tour card while it is open.
      const items = Array.from(layer.card.querySelectorAll("button"));
      const first = items[0];
      const lastItem = items[items.length - 1];
      if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); lastItem.focus(); }
      else if (!ev.shiftKey && document.activeElement === lastItem) { ev.preventDefault(); first.focus(); }
    }
  }

  document.addEventListener("click", (ev) => {
    const el = ev.target instanceof Element ? ev.target : null;
    if (!el) return;
    const start = el.closest("[data-tour-start]");
    if (start) { opener = start; go(0); return; }
    if (!layer) return;
    const jump = el.closest("[data-tour-jump]");
    if (jump) {
      const idx = Number(jump.getAttribute("data-tour-jump"));
      if (!Number.isNaN(idx)) go(idx);
      return;
    }
    if (el.closest("[data-tour-next]")) go(current + 1);
    else if (el.closest("[data-tour-back]")) go(current - 1);
    else if (el.closest("[data-tour-skip]")) end();
  });

  // Continue a tour that moved to this page; any other page ends it.
  const resume = () => {
    const saved = state.get();
    if (!saved) return;
    const step = STEPS[saved.i];
    if (step && step.path === window.location.pathname) show(saved.i);
    else end();
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", resume);
  else resume();
  document.addEventListener("tailrd:page-updated", () => {
    if (layer) { layer = null; current = -1; }
    resume();
  });
})();
