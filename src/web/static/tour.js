// Guided tour for new users: a short walk through the main pages, one highlighted part at a time.
// The current step lives in sessionStorage so the tour can move from page to page; Esc ends it.
(() => {
  const KEY = "tailrd-tour";
  const STEPS = [
    {
      path: "/", target: null, title: "Welcome to Tailrd",
      text: "This tour shows the places you will use, in about two minutes. Leave it any time with Esc or Skip tour.",
    },
    {
      path: "/", target: "nav", title: "Everything is one click away",
      text: "Home, Roles, Profile, Applications and Settings. Job search appears here once you turn it on in Settings. The badge on the right names the AI model and says whether it runs on this computer; with several profiles, a switcher shows next to it.",
    },
    {
      path: "/", target: "home-profile", title: "1. Your profile comes first",
      text: "Tailrd writes only from facts in your profile, so you set it up once: upload your CV or paste its text.",
    },
    {
      path: "/", target: "home-start", title: "2. Then paste a job",
      text: "Paste a job ad or a link. Tailrd reads the requirements and asks short questions about anything your profile does not cover.",
    },
    {
      path: "/", target: "home-ai", title: "AI is optional",
      text: "With an AI model the CV and letter are tailored to the job. Without one, Tailrd still works from your own wording. Your name, contact details, photo and signature are never sent.",
    },
    {
      path: "/profile", target: "profile-main", title: "Your profile",
      text: "Import your CV here. You review every field before anything is saved, and you can edit or remove any entry later.",
    },
    {
      path: "/jobs/new", target: "stepper", title: "Four steps for every job",
      text: "Job description, review and questions, options, then the fit report with your PDFs. Unfinished jobs are kept as drafts, so you can come back later.",
    },
    {
      path: "/roles", target: "roles-main", title: "Best-fit roles and Master CV",
      text: "Tailrd reads your profile and suggests the roles that fit you best, with the gaps to watch. For any of them it can write a Master CV in German and English.",
    },
    {
      path: "/tracker", target: "tracker", title: "Find any application fast",
      text: "Every job you generate is listed here. Results update as you type: separate names with commas, use #12 or #10-15 for numbers, or company: and status: to pick a field.",
    },
    {
      path: "/tracker", target: "tracker-actions", title: "Check Gmail, export and import",
      text: "Check Gmail looks for employer replies (read-only) and proposes status changes you confirm. Export or import your list as CSV. When a follow-up is due, a Time to follow up panel appears above the table with Done and Snooze, one at a time or all at once.",
    },
    {
      path: "/settings", target: "settings-ai", title: "Choose your AI model",
      text: "Use Ollama on this computer, or paste an API key for Gemini, OpenAI or Anthropic. Keys are saved in .env and never shown again. Gmail check and Job search are optional and set up further down.",
    },
    {
      path: "/settings", target: "settings-notify", title: "Desktop notifications",
      text: "Turn these on to get a browser notification when a long task finishes in a background tab or a follow-up is due. Clicking a reminder opens the Applications table with only those applications.",
    },
    {
      path: "/demo", target: "demo-run", title: "Try it with made-up data",
      text: "Run the demo to see the whole flow with a sample profile. Your own profile and applications are not touched. That is the tour!",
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

  // Scroll and resize fire many times per frame; reposition once per frame.
  function schedulePlace() {
    if (frame) return;
    frame = window.requestAnimationFrame(() => { frame = 0; place(); });
  }

  function end() {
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
    const { card } = layer;
    card.textContent = "";

    const kicker = document.createElement("span");
    kicker.className = "kicker";
    kicker.textContent = `Step ${index + 1} of ${STEPS.length}`;
    const title = document.createElement("h2");
    title.id = "tour-title";
    title.textContent = step.title;
    const text = document.createElement("p");
    text.id = "tour-text";
    text.textContent = step.text;
    const dots = document.createElement("ol");
    dots.className = "tour-dots";
    dots.setAttribute("aria-hidden", "true");
    STEPS.forEach((_, i) => {
      const dot = document.createElement("li");
      if (i <= index) dot.className = "is-on";
      dots.appendChild(dot);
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
    card.append(kicker, title, text, dots, row);

    const target = step.target ? document.querySelector(`[data-tour="${step.target}"]`) : null;
    if (target) {
      // Tall parts start just under the header; short ones are centred.
      const header = document.querySelector("header.site-header");
      const headerH = header ? header.offsetHeight : 0;
      const r = target.getBoundingClientRect();
      const tall = r.height > window.innerHeight - headerH - 220;
      const y = tall
        ? window.scrollY + r.top - headerH - 16
        : window.scrollY + r.top - (window.innerHeight - r.height) / 2;
      window.scrollTo({ top: Math.max(0, y), behavior: "instant" });
    }
    place();
    next.focus();
  }

  // Places the highlight over the target and the card next to it (below, above, or at the bottom).
  function place() {
    if (!layer || current < 0) return;
    const { backdrop, spot, card } = layer;
    const step = STEPS[current];
    const target = step.target ? document.querySelector(`[data-tour="${step.target}"]`) : null;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const gap = 12;
    const cardW = card.offsetWidth;
    const cardH = card.offsetHeight;

    if (!target) {
      backdrop.classList.add("is-plain");
      spot.hidden = true;
      card.style.left = `${Math.max(16, (vw - cardW) / 2)}px`;
      card.style.top = `${Math.max(16, (vh - cardH) / 2)}px`;
      return;
    }
    backdrop.classList.remove("is-plain");
    spot.hidden = false;
    const r = target.getBoundingClientRect();
    const pad = 8;
    const top = Math.max(0, r.top - pad);
    const bottom = Math.min(vh, r.bottom + pad);
    spot.style.left = `${Math.max(0, r.left - pad)}px`;
    spot.style.top = `${top}px`;
    spot.style.width = `${Math.min(vw, r.width + pad * 2)}px`;
    spot.style.height = `${Math.max(0, bottom - top)}px`;

    let x = Math.min(Math.max(16, r.left), vw - cardW - 16);
    let y;
    if (vh - bottom >= cardH + gap) y = bottom + gap;
    else if (top >= cardH + gap) y = top - gap - cardH;
    else if (vw - r.right - pad >= cardW + gap + 16) {
      x = r.right + pad + gap; // beside a tall part, on the right
      y = Math.min(Math.max(16, top), vh - cardH - 16);
    } else if (r.left - pad >= cardW + gap + 16) {
      x = r.left - pad - gap - cardW; // or on the left
      y = Math.min(Math.max(16, top), vh - cardH - 16);
    } else y = vh - cardH - 16;
    card.style.left = `${Math.max(16, x)}px`;
    card.style.top = `${Math.max(16, y)}px`;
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
