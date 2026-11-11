// Interactive UI behaviour: session-token form submission, live step progress,
// sample JD loader, clipboard copy, PDF preview tabs, layout hints, and filters.
(() => {
  const tokenMeta = document.querySelector('meta[name="tailrd-token"]');
  const token = tokenMeta ? tokenMeta.content : "";

  const LAYOUT_NOTES = {
    "": "Recommended automatically: Lebenslauf (DE) for German jobs, International (EN) for English jobs.",
    lebenslauf_de: "Classic German two-column tabular CV with date column, optional photo (35x45 mm) and signature line.",
    international_en: "Single-column international resume ordering experience by job relevance. Photo off by default.",
    ats_safe: "Strict ATS portal mode: single column, pure black on white, zero images (photo and signature are automatically left out).",
    modern_two_column: "Modern two-column layout with a structured sidebar for contact, skills, languages, and certifications.",
    academic_compact: "Dense chronological academic/technical CV supporting up to 3 pages with compact spacing.",
  };

  function initInteractive() {
    // Layout selector live hint on Options page
    const layoutSelect = document.getElementById("layout");
    const layoutHint = document.getElementById("layout-live-hint");
    if (layoutSelect && layoutHint) {
      const updateLayoutHint = () => {
        const val = layoutSelect.value;
        layoutHint.textContent = LAYOUT_NOTES[val] || LAYOUT_NOTES[""];
        const photoBox = document.querySelector('input[name="photo"]');
        const sigBox = document.querySelector('input[name="signature"]');
        if (val === "ats_safe") {
          if (photoBox) photoBox.checked = false;
          if (sigBox) sigBox.checked = false;
        }
      };
      layoutSelect.addEventListener("change", updateLayoutHint);
      updateLayoutHint();
    }

    // Profile quick filter
    const profileFilter = document.getElementById("profile-filter");
    if (profileFilter) {
      profileFilter.addEventListener("input", () => {
        const q = profileFilter.value.trim().toLowerCase();
        document.querySelectorAll("[data-profile-section]").forEach((sec) => {
          let visibleCards = 0;
          sec.querySelectorAll(".card").forEach((card) => {
            const match = !q || card.textContent.toLowerCase().includes(q);
            card.hidden = !match;
            if (match) visibleCards += 1;
          });
          sec.hidden = Boolean(q && visibleCards === 0);
        });
      });
    }

    // Settings page: auto-select AI provider and default models when API credentials are entered
    const providerSelect = document.getElementById("provider");
    const defaultModels = window.TAILRD_DEFAULT_MODELS || null;
    if (providerSelect && defaultModels) {
      const updateModelPlaceholders = (prov) => {
        const defaults = defaultModels[prov];
        if (!defaults) return;
        const writeLabel = document.getElementById("default-write-label");
        const extractLabel = document.getElementById("default-extract-label");
        const writeInput = document.getElementById("write_model");
        const extractInput = document.getElementById("extract_model");
        if (writeLabel) writeLabel.textContent = defaults[0];
        if (extractLabel) extractLabel.textContent = defaults[1];
        if (writeInput) writeInput.setAttribute("placeholder", defaults[0]);
        if (extractInput) extractInput.setAttribute("placeholder", defaults[1]);
      };

      providerSelect.addEventListener("change", () => {
        updateModelPlaceholders(providerSelect.value);
      });

      document.querySelectorAll("[data-cred-provider]").forEach((input) => {
        input.addEventListener("input", () => {
          if (input instanceof HTMLInputElement && input.value.trim().length > 0) {
            const targetProvider = input.getAttribute("data-cred-provider") || "";
            if (targetProvider && providerSelect.value !== targetProvider) {
              providerSelect.value = targetProvider;
              updateModelPlaceholders(targetProvider);
            }
          }
        });
      });
    }
  }

  function show(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    document.title = doc.title;
    const newTokenMeta = doc.querySelector('meta[name="tailrd-token"]');
    if (newTokenMeta && tokenMeta) {
      tokenMeta.content = newTokenMeta.content;
    }
    document.body.replaceWith(doc.body);
    // Execute any page-specific scripts inside the new body (e.g. assets.js or inline settings data)
    document.body.querySelectorAll("script").forEach((oldScript) => {
      const s = document.createElement("script");
      Array.from(oldScript.attributes).forEach((attr) => s.setAttribute(attr.name, attr.value));
      s.textContent = oldScript.textContent;
      oldScript.replaceWith(s);
    });
    document.dispatchEvent(new CustomEvent("tailrd:page-updated"));
    initInteractive();
    const target = document.querySelector("[aria-invalid=true]") || document.querySelector("h1");
    if (target) {
      if (target.tagName === "H1") target.setAttribute("tabindex", "-1");
      target.focus();
    }
  }

  // Click delegation for sample loaders, clipboard copy, PDF tabs, and diff toggles
  document.addEventListener("click", async (ev) => {
    const target = ev.target instanceof Element ? ev.target.closest("button, [role=tab]") : null;
    if (!target) return;

    // 1. Sample JD filler
    if (target.hasAttribute("data-sample-source")) {
      const tplId = target.getAttribute("data-sample-source");
      const tpl = tplId ? document.getElementById(tplId) : null;
      const textarea = document.getElementById("job-text");
      if (tpl && textarea instanceof HTMLTextAreaElement) {
        textarea.value = tpl.textContent.trim();
        textarea.focus();
        const status = document.getElementById("sample-status");
        if (status) status.textContent = "Sample job description loaded below. Click 'Read job' to continue.";
      }
      return;
    }

    // 2. Copy text / target to clipboard
    if (target.hasAttribute("data-copy-text") || target.hasAttribute("data-copy-target")) {
      let text = target.getAttribute("data-copy-text") || "";
      const targetId = target.getAttribute("data-copy-target");
      if (targetId) {
        const el = document.getElementById(targetId);
        if (el) text = el.textContent || "";
      }
      if (text && navigator.clipboard) {
        try {
          await navigator.clipboard.writeText(text);
          const orig = target.textContent;
          target.textContent = "Copied!";
          setTimeout(() => { target.textContent = orig; }, 1600);
        } catch (_) { /* ignore clipboard permission error */ }
      }
      return;
    }

    // 3. PDF viewer tabs on Report page
    if (target.hasAttribute("data-pdf-url")) {
      const url = target.getAttribute("data-pdf-url") || "";
      const name = target.getAttribute("data-pdf-name") || "Document";
      const tablist = target.closest("[role=tablist]");
      if (tablist) {
        tablist.querySelectorAll("[role=tab]").forEach((t) => {
          t.setAttribute("aria-selected", t === target ? "true" : "false");
        });
      }
      const viewer = document.getElementById("pdf-viewer");
      const download = document.getElementById("pdf-download-link");
      if (viewer) {
        viewer.setAttribute("data", url);
        viewer.setAttribute("aria-label", "Preview of " + name);
      }
      if (download) {
        download.setAttribute("href", url);
        download.textContent = "Open " + name + " in new tab";
      }
      return;
    }

    // 4. Diff filter toggle on Compare CVs page
    if (target.hasAttribute("data-diff-toggle")) {
      const mode = target.getAttribute("data-diff-toggle");
      const onlyChanges = mode === "changes";
      document.querySelectorAll(".diff li.same").forEach((li) => {
        li.hidden = onlyChanges;
      });
      document.querySelectorAll("[data-diff-toggle]").forEach((btn) => {
        btn.setAttribute("aria-pressed", btn === target ? "true" : "false");
      });
    }
  });

  // Form submission with session token and live step progress
  document.addEventListener("submit", async (ev) => {
    const form = ev.target;
    if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") return;
    ev.preventDefault();
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;
    const button = ev.submitter || form.querySelector("[type=submit]");
    // Capture FormData BEFORE disabling the submitter button so its name/value (e.g. action=confirm) is included!
    const formData = new FormData(form, ev.submitter || undefined);
    if (ev.submitter && ev.submitter.name && !formData.has(ev.submitter.name)) {
      formData.set(ev.submitter.name, ev.submitter.value);
    }
    const origButtonText = button ? button.textContent : "";
    if (button) {
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      button.textContent = "Processing...";
    }
    let timer = null;
    const busyText = form.dataset.busy || "Processing... Please wait.";
    const existingBusy = form.querySelector(".busy-banner");
    if (existingBusy) existingBusy.remove();
    const note = document.createElement("div");
    note.className = "notice busy-banner";
    note.setAttribute("role", "status");
    note.setAttribute("aria-live", "polite");
    const row = document.createElement("div");
    row.className = "busy-head";
    const spinner = document.createElement("span");
    spinner.className = "spinner";
    spinner.setAttribute("aria-hidden", "true");
    const title = document.createElement("strong");
    title.textContent = busyText;
    row.appendChild(spinner);
    row.appendChild(title);
    note.appendChild(row);
    if (form.action.endsWith("/generate")) {
      const steps = [
        "1. Preparing allow-listed profile facts & confirmed answers...",
        "2. Tailoring CV and cover letter to job requirements...",
        "3. Running fact verifier & humanizer checks...",
        "4. Rendering embedded-font A4 PDFs & computing ATS fit score...",
      ];
      const list = document.createElement("ul");
      list.style.margin = "8px 0 0";
      steps.forEach((s, idx) => {
        const li = document.createElement("li");
        li.textContent = s;
        if (idx > 0) li.className = "muted";
        list.appendChild(li);
      });
      note.appendChild(list);
      let currentStep = 0;
      timer = window.setInterval(() => {
        currentStep = Math.min(steps.length - 1, currentStep + 1);
        Array.from(list.children).forEach((li, idx) => {
          li.className = idx <= currentStep ? "" : "muted";
        });
      }, 1800);
    }
    form.appendChild(note);
    try {
      const activeToken = document.querySelector('meta[name="tailrd-token"]')?.content || token;
      let res = await fetch(form.action, {
        method: "POST",
        body: formData,
        headers: { "x-tailrd-token": activeToken },
        redirect: "follow",
      });
      // If server restarted and generated a new token, refresh token once and retry automatically
      if (res.status === 403) {
        const homeRes = await fetch("/", { cache: "no-store" });
        const homeDoc = new DOMParser().parseFromString(await homeRes.text(), "text/html");
        const freshToken = homeDoc.querySelector('meta[name="tailrd-token"]')?.content || "";
        if (freshToken) {
          if (tokenMeta) tokenMeta.content = freshToken;
          res = await fetch(form.action, {
            method: "POST",
            body: formData,
            headers: { "x-tailrd-token": freshToken },
            redirect: "follow",
          });
        }
      }
      if (timer) window.clearInterval(timer);
      if (res.redirected && res.url) {
        window.history.pushState({}, "", res.url);
      }
      show(await res.text());
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (_) {
      if (timer) window.clearInterval(timer);
      if (button) {
        button.disabled = false;
        button.removeAttribute("aria-busy");
        if (origButtonText) button.textContent = origButtonText;
      }
      note.remove();
      window.alert("Could not reach Tailrd. Is it still running?");
    }
  });

  document.addEventListener("DOMContentLoaded", initInteractive);
})();
