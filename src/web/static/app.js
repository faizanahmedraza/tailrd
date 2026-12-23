// Interactive UI behaviour: session-token form submission, live step progress,
// sample JD loader, clipboard copy, PDF preview tabs, layout hints, and filters.
(() => {
  const tokenMeta = document.querySelector('meta[name="tailrd-token"]');
  const token = tokenMeta ? tokenMeta.content : "";
  let lastSubmit = null; // the request behind the error page now shown, if any

  // The collapsed picker names the current choice.
  document.addEventListener("change", (ev) => {
    const radio = ev.target;
    if (!(radio instanceof HTMLInputElement) || radio.type !== "radio") return;
    const details = radio.closest(".layout-details");
    const card = radio.closest(".layout-card");
    const current = details && details.querySelector(".layout-current");
    const name = card && card.querySelector(".layout-name");
    if (current && name) current.textContent = name.childNodes[0].textContent.trim();
  });

  // ATS-safe layouts never contain images, so untick photo and signature when one is chosen.
  document.addEventListener("change", (ev) => {
    const radio = ev.target;
    if (!(radio instanceof HTMLInputElement) || radio.type !== "radio" || radio.name !== "layout") return;
    if (!radio.dataset.atsSafe) return;
    document.querySelectorAll('input[name="photo"], input[name="signature"]').forEach((box) => {
      if (box instanceof HTMLInputElement) box.checked = false;
    });
  });

  // "Use this answer": copy an earlier answer to a similar question into the field. Only on click.
  document.addEventListener("click", (ev) => {
    const btn = ev.target instanceof Element ? ev.target.closest("[data-use-answer]") : null;
    if (!btn) return;
    const q = btn.closest(".question");
    const field = q && q.querySelector("[data-answer]");
    if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) {
      field.value = btn.getAttribute("data-use-answer") || "";
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.focus();
    }
  });

  const TOAST_MS = { success: 7000, info: 7000, warning: 10000, error: 12000 };
  const TOAST_ORDER = ["error", "warning", "info"];

  // Moves server-rendered messages (data-toast) into one tray just below the header.
  function collectToasts() {
    const tray = document.getElementById("toast-tray");
    const header = document.querySelector("header.site-header");
    if (header) document.documentElement.style.setProperty("--header-h", header.offsetHeight + "px");
    if (!tray) return;
    const found = Array.from(document.querySelectorAll("[data-toast]")).filter((el) => !tray.contains(el));
    TOAST_ORDER.forEach((kind) => {
      const els = found.filter((el) => el.dataset.toast === kind);
      if (els.length) tray.appendChild(makeToast(kind, els));
    });
    found.forEach((el) => el.remove());
  }

  function makeToast(kind, els) {
    const box = document.createElement("div");
    box.className = "toast toast-" + kind;
    box.setAttribute("role", kind === "error" ? "alert" : "status");
    const body = document.createElement("div");
    body.className = "toast-body";
    const items = els.map((el) => {
      const copy = document.createElement(els.length > 1 ? "li" : "p");
      copy.innerHTML = el.innerHTML;
      if (el.id) copy.id = el.id;
      return copy;
    });
    if (els.length > 1) {
      const list = document.createElement("ul");
      items.forEach((li) => list.appendChild(li));
      body.appendChild(list);
    } else {
      body.appendChild(items[0]);
    }
    const close = document.createElement("button");
    close.type = "button";
    close.className = "toast-close";
    close.setAttribute("aria-label", "Dismiss message");
    close.textContent = "\u00d7";
    box.appendChild(body);
    box.appendChild(close);

    let timer = null;
    const remove = () => {
      window.clearTimeout(timer);
      box.classList.add("toast-hide");
      window.setTimeout(() => box.remove(), 420);
    };
    const start = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(remove, TOAST_MS[kind]);
    };
    close.addEventListener("click", remove);
    box.addEventListener("mouseenter", () => window.clearTimeout(timer));
    box.addEventListener("mouseleave", start);
    box.addEventListener("focusin", () => window.clearTimeout(timer));
    box.addEventListener("focusout", start);
    start();
    return box;
  }

  function showToast(kind, text) {
    const tray = document.getElementById("toast-tray");
    if (!tray) return;
    const holder = document.createElement("p");
    holder.textContent = text;
    tray.appendChild(makeToast(kind, [holder]));
  }

  // Status badge and AI note of one question: Skipped, AI suggestion, Answered or nothing.
  function refreshQuestion(q) {
    const field = q.querySelector("[data-answer]");
    const skip = q.querySelector('input[name^="skip_"]');
    const badge = q.querySelector("[data-status]");
    const note = q.querySelector("[data-ai-note]");
    if (!field || !badge) return;
    const has = field.value.trim() !== "";
    const ai = has && field.dataset.ai === "1";
    let label = "";
    if (skip && skip.checked) label = "Skipped";
    else if (ai) label = "AI suggestion";
    else if (has) label = "Answered";
    badge.textContent = label;
    badge.hidden = !label;
    if (note) note.hidden = !ai;
  }

  // Shows the AI options of every question as radio buttons. Returns how many questions got options.
  function applySuggestions(byKey) {
    let withOptions = 0;
    document.querySelectorAll("[data-question-key]").forEach((q) => {
      const key = q.getAttribute("data-question-key");
      const options = Array.isArray(byKey[key]) ? byKey[key] : [];
      const box = q.querySelector("[data-options]");
      const none = q.querySelector("[data-no-options]");
      const index = (q.querySelector("[data-answer]") || {}).id || key;
      if (!box) return;
      box.querySelectorAll("label.option").forEach((el) => el.remove());
      options.forEach((text) => {
        const label = document.createElement("label");
        label.className = "option";
        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = "opt_" + index;
        radio.value = text;
        radio.setAttribute("data-option", "");
        const span = document.createElement("span");
        span.textContent = text;
        label.appendChild(radio);
        label.appendChild(document.createTextNode(" "));
        label.appendChild(span);
        box.appendChild(label);
      });
      box.hidden = options.length === 0;
      if (none) none.hidden = options.length > 0;
      if (options.length) withOptions += 1;
    });
    return withOptions;
  }

  // ---------- Rows that open (.fold) ----------
  // Which rows are open is remembered for this tab, so saving a form or coming back does not close them.
  const FOLDS = "tailrd-folds";
  const savedFolds = () => {
    try { return JSON.parse(sessionStorage.getItem(FOLDS) || "{}"); } catch (_) { return {}; }
  };
  function rememberFolds() {
    const all = savedFolds();
    document.querySelectorAll("details[data-fold][id]").forEach((row) => { all[row.id] = row.open; });
    try { sessionStorage.setItem(FOLDS, JSON.stringify(all)); } catch (_) { /* not remembered */ }
  }
  window.addEventListener("pagehide", rememberFolds);
  function openAround(el) {
    for (let row = el && el.closest("details"); row; row = row.parentElement && row.parentElement.closest("details")) {
      row.open = true;
    }
  }
  // A field the browser wants corrected may sit in a closed row: open it, or the form seems stuck.
  document.addEventListener("invalid", (ev) => openAround(ev.target), true);
  document.addEventListener("click", (ev) => {
    const link = ev.target instanceof Element ? ev.target.closest('a[href^="#"]') : null;
    const target = link && document.getElementById(link.getAttribute("href").slice(1));
    if (target) openAround(target);
    // A small menu closes when you click anywhere else.
    document.querySelectorAll("details.menu[open]").forEach((menu) => {
      if (!(ev.target instanceof Node) || !menu.contains(ev.target)) menu.open = false;
    });
  });
  // The closed row says its current value: the labels of what is chosen in its [data-echo] fields.
  function echoFold(row) {
    const now = row.querySelector("[data-fold-now]");
    const fields = row.querySelectorAll("[data-echo]");
    if (!now || !fields.length) return;
    const said = [];
    fields.forEach((field) => {
      let text = field.dataset.echo;
      if (field.type === "radio" || field.type === "checkbox") {
        if (!field.checked) text = field.dataset.echoOff || "";
      } else if (!text) {
        const option = field.tagName === "SELECT" ? field.selectedOptions[0] : null;
        text = (option ? option.textContent : field.value).trim().replace(/\s*\(.*$/, "");
      }
      if (text) said.push(text);
    });
    now.textContent = said.join(", ");
  }
  document.addEventListener("input", (ev) => {
    const row = ev.target instanceof Element ? ev.target.closest("[data-fold]") : null;
    if (row) echoFold(row);
  });
  function setUpFolds() {
    const saved = savedFolds();
    document.querySelectorAll("details[data-fold]").forEach((row) => {
      if (row.id in saved) row.open = saved[row.id];
      echoFold(row);
    });
    openLinked();
  }
  function openLinked() {
    const hash = window.location.hash.slice(1);
    const target = hash && document.getElementById(hash);
    if (target) openAround(target);
  }
  window.addEventListener("hashchange", openLinked);

  function initInteractive() {
    collectToasts();
    document.querySelectorAll("[data-question-key]").forEach((q) => {
      refreshQuestion(q);
      q.addEventListener("input", (ev) => {
        const field = q.querySelector("[data-answer]");
        if (ev.target === field) {
          delete field.dataset.ai;
          q.querySelectorAll("[data-option]").forEach((r) => { r.checked = false; });
        }
        refreshQuestion(q);
      });
      q.addEventListener("change", (ev) => {
        const radio = ev.target;
        const field = q.querySelector("[data-answer]");
        if (radio instanceof HTMLInputElement && radio.hasAttribute("data-option") && field) {
          field.value = radio.value;
          field.dataset.ai = "1";
        }
        refreshQuestion(q);
      });
    });

    setUpFolds();

    // Profile quick filter & section expand/collapse controls
    const profileFilter = document.getElementById("profile-filter");
    if (profileFilter) {
      profileFilter.addEventListener("input", () => {
        const q = profileFilter.value.trim().toLowerCase();
        document.querySelectorAll("[data-profile-section]").forEach((sec) => {
          let visibleCards = 0;
          sec.querySelectorAll("[data-filter-item]").forEach((card) => {
            const match = !q || card.textContent.toLowerCase().includes(q);
            card.hidden = !match;
            if (match) visibleCards += 1;
          });
          sec.hidden = Boolean(q && visibleCards === 0);
          if (q && visibleCards > 0 && sec instanceof HTMLDetailsElement) sec.open = true;
        });
      });
    }
    document.querySelectorAll("[data-profile-toggle]").forEach((btn) => {
      if (btn.dataset.wired) return;
      btn.dataset.wired = "1";
      btn.addEventListener("click", () => {
        const open = btn.dataset.profileToggle === "open";
        document.querySelectorAll("details[data-profile-section]").forEach((sec) => {
          sec.open = open;
        });
      });
    });
    document.querySelectorAll(".profile-jump .pill-nav a[href^='#s-']").forEach((link) => {
      if (link.dataset.wired) return;
      link.dataset.wired = "1";
      link.addEventListener("click", () => {
        const target = document.querySelector(link.getAttribute("href") || "");
        const details = target ? target.closest("details[data-profile-section]") : null;
        if (details instanceof HTMLDetailsElement) details.open = true;
      });
    });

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

    // Live character counter for editable application answers
    document.querySelectorAll("[data-char-source]").forEach((field) => {
      if (!(field instanceof HTMLTextAreaElement) || field.dataset.charWired) return;
      field.dataset.charWired = "1";
      const key = field.getAttribute("data-char-source") || "";
      const badge = document.querySelector('[data-char-badge="' + key + '"]');
      if (!badge) return;
      const limit = Number(badge.getAttribute("data-char-limit") || "0");
      const updateCount = () => {
        const len = field.value.length;
        badge.textContent = limit ? len + " / " + limit + " characters" : len + " characters";
        const over = Boolean(limit && len > limit);
        badge.classList.toggle("badge-danger", over);
        badge.classList.toggle("badge-success", !over);
      };
      field.addEventListener("input", updateCount);
    });

    // Live tracker lookup on the Application Answers page
    const companyInput = document.querySelector('[data-tracker-lookup="company"]');
    const roleInput = document.querySelector('[data-tracker-lookup="role"]');
    const matchBox = document.getElementById("tracker-match-box");
    const linkInput = document.getElementById("ans-link");
    const linkedBar = document.getElementById("tracker-linked-bar");
    const linkedLabel = document.getElementById("tracker-linked-label");
    const unlinkBtn = document.getElementById("tracker-unlink-btn");
    if (
      companyInput instanceof HTMLInputElement &&
      roleInput instanceof HTMLInputElement &&
      matchBox &&
      !companyInput.dataset.lookupWired
    ) {
      companyInput.dataset.lookupWired = "1";
      let lookupTimer = null;
      let lookupSeq = 0;

      const clearLink = () => {
        if (linkInput instanceof HTMLInputElement) linkInput.value = "";
        if (linkedBar) linkedBar.hidden = true;
      };

      const renderMatches = (matches) => {
        matchBox.replaceChildren();
        if (!matches.length || (linkInput instanceof HTMLInputElement && linkInput.value.startsWith("app:"))) {
          matchBox.hidden = true;
          return;
        }
        const title = document.createElement("p");
        const strong = document.createElement("strong");
        strong.textContent =
          matches.length === 1
            ? "I found this application in your tracker:"
            : "I found these applications in your tracker:";
        title.appendChild(strong);
        title.appendChild(
          document.createTextNode(" Tie your answers to its folder (any status):")
        );
        matchBox.appendChild(title);

        const list = document.createElement("ul");
        list.className = "tracker-match-list";
        matches.forEach((m) => {
          const li = document.createElement("li");
          li.className = "tracker-match-row";

          const info = document.createElement("span");
          const name = document.createElement("strong");
          name.textContent = "#" + m.id + " " + m.company;
          info.appendChild(name);
          info.appendChild(document.createTextNode(" \u2014 " + m.role + " "));
          const status = document.createElement("span");
          status.className = "badge badge-muted";
          status.textContent = m.status.charAt(0).toUpperCase() + m.status.slice(1);
          info.appendChild(status);
          li.appendChild(info);

          const btns = document.createElement("span");
          btns.className = "tracker-match-actions";
          const tieBtn = document.createElement("button");
          tieBtn.type = "button";
          tieBtn.className = "sm primary";
          tieBtn.textContent = "Tie to #" + m.id;
          tieBtn.addEventListener("click", () => {
            if (linkInput instanceof HTMLInputElement) linkInput.value = "app:" + m.id;
            if (!companyInput.value.trim()) companyInput.value = m.company;
            if (!roleInput.value.trim()) roleInput.value = m.role;
            if (linkedLabel) {
              linkedLabel.textContent =
                "Tied to tracker #" + m.id + ": " + m.company + " \u2014 " + m.role + " (" + m.status + "). Answers will be saved in its folder.";
            }
            if (linkedBar) linkedBar.hidden = false;
            matchBox.hidden = true;
          });
          btns.appendChild(tieBtn);

          const openLink = document.createElement("a");
          openLink.className = "button sm";
          openLink.href = "/answers?app=" + encodeURIComponent(String(m.id));
          openLink.textContent = "Open folder";
          btns.appendChild(openLink);

          li.appendChild(btns);
          list.appendChild(li);
        });
        matchBox.appendChild(list);
        matchBox.hidden = false;
      };

      const runLookup = async () => {
        const company = companyInput.value.trim();
        const role = roleInput.value.trim();
        if (company.length < 2) {
          matchBox.hidden = true;
          matchBox.replaceChildren();
          return;
        }
        const seq = ++lookupSeq;
        try {
          const url =
            "/answers/lookup.json?company=" +
            encodeURIComponent(company) +
            "&role=" +
            encodeURIComponent(role);
          const res = await fetch(url, { cache: "no-store" });
          if (!res.ok || seq !== lookupSeq) return;
          const data = await res.json();
          renderMatches(Array.isArray(data.matches) ? data.matches : []);
        } catch (_) {
          /* ignore transient lookup errors */
        }
      };

      const scheduleLookup = () => {
        clearLink();
        window.clearTimeout(lookupTimer);
        lookupTimer = window.setTimeout(runLookup, 250);
      };

      companyInput.addEventListener("input", scheduleLookup);
      roleInput.addEventListener("input", scheduleLookup);
      if (unlinkBtn) {
        unlinkBtn.addEventListener("click", () => {
          clearLink();
          runLookup();
        });
      }
      if (companyInput.value.trim().length >= 2) runLookup();
    }

    // Live searchable "Open an application from your tracker" (#number, company, role, status)
    const jumpInput = document.querySelector("[data-tracker-jump]");
    const jumpResults = document.getElementById("tracker-jump-results");
    if (
      jumpInput instanceof HTMLInputElement &&
      jumpResults &&
      !jumpInput.dataset.jumpWired
    ) {
      jumpInput.dataset.jumpWired = "1";
      let jumpTimer = null;
      let jumpSeq = 0;

      const renderJumpHits = (items, query) => {
        jumpResults.replaceChildren();
        if (!items.length) {
          if (query) {
            const empty = document.createElement("li");
            empty.className = "muted";
            empty.textContent = 'No tracked application matched "' + query + '".';
            jumpResults.appendChild(empty);
            jumpResults.hidden = false;
          } else {
            jumpResults.hidden = true;
          }
          return;
        }
        items.forEach((m) => {
          const li = document.createElement("li");
          li.className = "tracker-match-row";

          const info = document.createElement("span");
          const strong = document.createElement("strong");
          strong.textContent = "#" + m.id + " " + m.company;
          info.appendChild(strong);
          info.appendChild(document.createTextNode(" \u2014 " + m.role + " "));
          const badge = document.createElement("span");
          badge.className = "badge badge-muted";
          badge.textContent = m.status.charAt(0).toUpperCase() + m.status.slice(1);
          info.appendChild(badge);
          li.appendChild(info);

          const openLink = document.createElement("a");
          openLink.className = "button sm";
          openLink.href = "/answers?app=" + encodeURIComponent(String(m.id));
          openLink.textContent = "Open";
          li.appendChild(openLink);

          jumpResults.appendChild(li);
        });
        jumpResults.hidden = false;
      };

      const runJumpSearch = async (showEmpty) => {
        const q = jumpInput.value.trim();
        if (!q && !showEmpty) {
          jumpResults.hidden = true;
          return;
        }
        const seq = ++jumpSeq;
        try {
          const res = await fetch(
            "/answers/lookup.json?q=" + encodeURIComponent(q),
            { cache: "no-store" }
          );
          if (!res.ok || seq !== jumpSeq) return;
          const data = await res.json();
          renderJumpHits(Array.isArray(data.matches) ? data.matches : [], q);
        } catch (_) {
          /* ignore transient errors */
        }
      };

      jumpInput.addEventListener("input", () => {
        window.clearTimeout(jumpTimer);
        jumpTimer = window.setTimeout(() => runJumpSearch(false), 180);
      });
      jumpInput.addEventListener("focus", () => {
        if (jumpResults.hidden) runJumpSearch(true);
      });
    }

    // Multi-question batch form (1 AI API call for multiple form questions)
    let batchRowSeq = 0;
    document.querySelectorAll("[data-question-batch]").forEach((form) => {
      if (!(form instanceof HTMLFormElement) || form.dataset.batchWired) return;
      form.dataset.batchWired = "1";
      const list = form.querySelector("[data-question-list]");
      const tpl = form.querySelector("template[data-question-template]");
      const addBtn = form.querySelector("[data-add-question]");
      const submitBtn = form.querySelector("[data-batch-submit]");
      const maxBatch = Number(form.dataset.maxBatch || "15");
      if (!list || !(tpl instanceof HTMLTemplateElement)) return;

      const refreshBatch = () => {
        const rows = Array.from(list.querySelectorAll("[data-question-row]"));
        rows.forEach((row, i) => {
          const heading = row.querySelector("[data-question-heading]");
          if (heading) heading.textContent = "Question " + (i + 1);
          const rm = row.querySelector("[data-remove-question]");
          if (rm instanceof HTMLElement) rm.hidden = rows.length <= 1;
        });
        if (addBtn instanceof HTMLButtonElement) {
          addBtn.disabled = rows.length >= maxBatch;
        }
        if (submitBtn instanceof HTMLButtonElement) {
          submitBtn.textContent =
            rows.length <= 1
              ? "Write answer"
              : "Write " + rows.length + " answers";
        }
      };

      if (addBtn) {
        addBtn.addEventListener("click", () => {
          const count = list.querySelectorAll("[data-question-row]").length;
          if (count >= maxBatch) return;
          batchRowSeq += 1;
          const prefix = "q-batch-" + batchRowSeq + "-";
          const frag = tpl.content.cloneNode(true);
          if (!(frag instanceof DocumentFragment)) return;
          frag.querySelectorAll("[data-id]").forEach((el) => {
            const suffix = el.getAttribute("data-id") || "";
            el.id = prefix + suffix;
            el.removeAttribute("data-id");
          });
          frag.querySelectorAll("[data-for]").forEach((el) => {
            const suffix = el.getAttribute("data-for") || "";
            el.setAttribute("for", prefix + suffix);
            el.removeAttribute("data-for");
          });
          list.appendChild(frag);
          refreshBatch();
          const newField = document.getElementById(prefix + "q");
          if (newField instanceof HTMLTextAreaElement) newField.focus();
        });
      }

      list.addEventListener("click", (ev) => {
        const btn = ev.target instanceof Element ? ev.target.closest("[data-remove-question]") : null;
        if (!btn) return;
        const row = btn.closest("[data-question-row]");
        if (row && list.querySelectorAll("[data-question-row]").length > 1) {
          row.remove();
          refreshBatch();
        }
      });

      refreshBatch();
    });

    document.querySelectorAll("form[data-live-search]").forEach(initLiveSearch);
  }

  function show(html) {
    rememberFolds();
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
    document.querySelectorAll("[data-retry]").forEach((b) => { b.hidden = !lastSubmit; });
    const target = document.querySelector("[aria-invalid=true]") || document.querySelector("h1");
    if (target) {
      if (target.tagName === "H1") target.setAttribute("tabindex", "-1");
      target.focus();
    }
  }

  // Click delegation for sample loaders, clipboard copy, PDF tabs, and diff toggles
  function closeHelpTips() {
    document.querySelectorAll('.help-tip-btn[aria-expanded="true"]').forEach((b) => b.setAttribute("aria-expanded", "false"));
  }
  function closeNavMenus(exceptGroup) {
    document.querySelectorAll("[data-nav-menu]").forEach((group) => {
      if (group === exceptGroup) return;
      const btn = group.querySelector(".nav-trigger");
      const menu = group.querySelector(".nav-dropdown");
      if (btn) btn.setAttribute("aria-expanded", "false");
      if (menu) menu.hidden = true;
    });
  }
  document.addEventListener("click", (ev) => {
    const el = ev.target instanceof Element ? ev.target : null;
    if (!el || !el.closest("[data-help-tip]")) closeHelpTips();
    const trigger = el ? el.closest(".nav-trigger") : null;
    if (trigger instanceof HTMLButtonElement) {
      const group = trigger.closest("[data-nav-menu]");
      const menu = group ? group.querySelector(".nav-dropdown") : null;
      if (menu) {
        const open = trigger.getAttribute("aria-expanded") !== "true";
        closeNavMenus(open ? group : null);
        trigger.setAttribute("aria-expanded", open ? "true" : "false");
        menu.hidden = !open;
      }
      return;
    }
    if (!el || !el.closest("[data-nav-menu]")) closeNavMenus(null);
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    const openMenuBtn = document.querySelector('.nav-trigger[aria-expanded="true"]');
    if (openMenuBtn instanceof HTMLElement) {
      closeNavMenus(null);
      openMenuBtn.focus();
      return;
    }
    const open = document.querySelector('.help-tip-btn[aria-expanded="true"]');
    if (open instanceof HTMLElement) { closeHelpTips(); open.focus(); }
  });

  document.addEventListener("click", async (ev) => {
    const target = ev.target instanceof Element ? ev.target.closest("button, [role=tab]") : null;
    if (!target) return;

    // 0. Clear a group of radio cards (e.g. the default layout)
    if (target.hasAttribute("data-clear-radios")) {
      const name = target.getAttribute("data-clear-radios");
      document.querySelectorAll('input[type=radio]').forEach((r) => {
        if (r instanceof HTMLInputElement && r.name === name) r.checked = false;
      });
      const group = document.querySelector('.layout-details:has(input[name="' + name + '"])');
      const label = group ? group.querySelector(".layout-current") : null;
      if (label) label.textContent = label.dataset.empty || "";
      return;
    }

    // 0b. Ask the AI for suggestions and fill the answer fields in place
    if (target.hasAttribute("data-suggest-url")) {
      const original = target.textContent;
      target.disabled = true;
      target.setAttribute("aria-busy", "true");
      target.textContent = "Asking the AI model...";
      try {
        const activeToken = document.querySelector('meta[name="tailrd-token"]')?.content || token;
        const res = await fetch(target.getAttribute("data-suggest-url") || "", {
          method: "POST",
          headers: { "x-tailrd-token": activeToken },
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || "The AI model could not suggest answers (HTTP " + res.status + ").");
        const filled = applySuggestions(data.suggestions || {});
        const asked = data.asked || document.querySelectorAll("[data-question-key]").length;
        if (filled) {
          showToast("success", "The AI suggested options for " + filled + " of " + asked + " questions. Open a question to pick one, or write your own answer.");
        } else {
          showToast("warning", "The AI found nothing in your profile to answer these questions with. Please write your own answers.");
        }
        if (window.TailrdNotify) {
          window.TailrdNotify.notifyIfBackground(
            "AI suggestions ready",
            filled ? ("Suggested options for " + filled + " of " + asked + " questions.") : "No matching profile facts found for these questions.",
            { tag: "tailrd-suggest" }
          );
        }
      } catch (err) {
        const errMsg = err && err.message && err.message !== "Failed to fetch" ? err.message : "Could not reach Tailrd. Is it still running?";
        showToast("error", errMsg);
        if (window.TailrdNotify) {
          window.TailrdNotify.notifyIfBackground("AI suggestions failed", errMsg, { tag: "tailrd-suggest" });
        }
      } finally {
        target.disabled = false;
        target.removeAttribute("aria-busy");
        target.textContent = original;
      }
      return;
    }

    // 0b2. Pin open (or close) a "?" help panel next to a label
    if (target.classList.contains("help-tip-btn")) {
      const open = target.getAttribute("aria-expanded") !== "true";
      closeHelpTips();
      target.setAttribute("aria-expanded", open ? "true" : "false");
      return;
    }

    // 0c. Expand or collapse the detail row of an application
    if (target.hasAttribute("data-row-toggle")) {
      const row = document.getElementById(target.getAttribute("data-row-toggle") || "");
      if (row) {
        row.hidden = !row.hidden;
        target.setAttribute("aria-expanded", row.hidden ? "false" : "true");
      }
      return;
    }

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
        if (el) {
          text =
            el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement
              ? el.value
              : el.textContent || "";
        }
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
    if (!(form instanceof HTMLFormElement) || (form.getAttribute("method") || "get").toLowerCase() !== "post") return;
    ev.preventDefault();
    if (form.dataset.confirm) {
      const sub = ev.submitter;
      const label = (sub && (sub.dataset.confirmLabel || sub.textContent.trim())) || "Confirm";
      if (!(await confirmDialog(form.dataset.confirm, label))) return;
    }
    const button = ev.submitter || form.querySelector("[type=submit]");
    // A field named "action" would shadow form.action, so read attributes (respecting button formaction).
    const actionAttr =
      (button && button.getAttribute("formaction")) ||
      form.getAttribute("action") ||
      window.location.href;
    const formUrl = new URL(actionAttr, window.location.href).href;
    // Capture FormData BEFORE disabling the submitter button so its name/value (e.g. action=confirm) is included!
    const formData = new FormData(form, ev.submitter || undefined);
    if (ev.submitter && ev.submitter.name && !formData.has(ev.submitter.name)) {
      formData.set(ev.submitter.name, ev.submitter.value);
    }
    const busyText =
      (button && button.getAttribute("data-busy")) ||
      form.dataset.busy ||
      "Processing... Please wait.";
    const notifyTitle = (button && button.getAttribute("data-notify-title")) || form.getAttribute("data-notify-title") || "";
    const notifyBody = (button && button.getAttribute("data-notify-body")) || form.getAttribute("data-notify-body") || "";
    const scrollTo = button && button.value === "search" ? form.dataset.scrollTarget : "";
    await send({ form, formUrl, formData, busyText, notifyTitle, notifyBody, scrollTo }, button, form);
  });

  // Sends one form's data and shows the page that comes back. Kept separate from the submit event so
  // a failed request can be sent again unchanged from the error page ("Try again"). By then the form
  // has left the page: its attributes still count, but the busy note goes into `host`.
  async function send(request, button, host) {
    const { form, formUrl, formData, busyText, notifyTitle, notifyBody, scrollTo } = request;
    const origButtonText = button ? button.textContent : "";
    const openInNewTab = form.hasAttribute("data-new-tab");
    const newTab = openInNewTab ? window.open("", "_blank") : null;
    if (newTab && !newTab.closed) {
      const cs = getComputedStyle(document.documentElement);
      const bg = cs.getPropertyValue("--bg").trim() || "#FBFCFB";
      const surface = cs.getPropertyValue("--surface").trim() || "#FFFFFF";
      const text = cs.getPropertyValue("--text").trim() || "#16211D";
      const muted = cs.getPropertyValue("--text-muted").trim() || "#53605A";
      const primary = cs.getPropertyValue("--primary").trim() || "#1A5A46";
      const border = cs.getPropertyValue("--border").trim() || "#D3DCD7";
      const d = newTab.document;
      d.open();
      d.write(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>" +
          "<title>Opening job - Tailrd</title><style>" +
          "body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;" +
          "background:" + bg + ";color:" + text + ";font:400 17px/1.5 Barlow,system-ui,sans-serif}" +
          ".box{max-width:460px;width:100%;padding:28px 32px;background:" + surface + ";" +
          "border:1px solid " + border + ";border-radius:4px}" +
          ".head{display:flex;align-items:center;gap:12px;margin-bottom:8px}" +
          ".spin{width:18px;height:18px;border:2px solid " + border + ";border-top-color:" + primary + ";" +
          "border-radius:50%;animation:r .8s linear infinite;flex-shrink:0}" +
          "@keyframes r{to{transform:rotate(360deg)}}" +
          "p{margin:0;color:" + muted + ";font-size:14px}" +
          ".time{margin-left:auto;color:" + muted + ";font-variant-numeric:tabular-nums;font-size:13px}" +
          "</style></head><body><div class='box' role='status' aria-live='polite'>" +
          "<div class='head'><span class='spin' aria-hidden='true'></span><strong id='t'></strong>" +
          "<span class='time' id='e'>0:00</span></div>" +
          "<p>Reading the job description and preparing your Review &amp; questions page.</p>" +
          "</div></body></html>"
      );
      d.close();
      const tEl = d.getElementById("t");
      if (tEl) tEl.textContent = busyText;
    }
    if (button) {
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      button.textContent = openInNewTab ? "Opening..." : "Working...";
    }
    let timer = null;
    const existingBusy = host.querySelector(".busy-banner");
    if (existingBusy) existingBusy.remove();
    const note = document.createElement("div");
    note.className = "notice busy-banner";
    note.setAttribute("role", "status");
    note.setAttribute("aria-live", "polite");
    note.tabIndex = -1;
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
    // Elapsed time (not announced) and, for document runs, the real steps the server reports.
    const started = Date.now();
    const elapsed = document.createElement("span");
    elapsed.className = "busy-elapsed";
    elapsed.setAttribute("aria-hidden", "true");
    row.appendChild(elapsed);
    const clock = window.setInterval(() => {
      const secs = Math.floor((Date.now() - started) / 1000);
      const formatted = Math.floor(secs / 60) + ":" + String(secs % 60).padStart(2, "0");
      elapsed.textContent = formatted;
      if (newTab && !newTab.closed) {
        try {
          const eEl = newTab.document.getElementById("e");
          if (eEl) eEl.textContent = formatted;
        } catch (_) { /* navigated */ }
      }
    }, 1000);
    const run = formUrl.match(/\/jobs\/([^/?#]+)\/(?:generate|report\/skill)$/);
    if (run) {
      const list = document.createElement("ol");
      list.className = "busy-steps";
      note.appendChild(list);
      let shown = "";
      const render = (steps) => {
        const key = steps.join("\n");
        if (key === shown) return;
        shown = key;
        list.textContent = "";
        steps.forEach((step, idx) => {
          const li = document.createElement("li");
          li.textContent = step;
          li.className = idx === steps.length - 1 ? "is-now" : "is-done";
          list.appendChild(li);
        });
      };
      render(["Starting"]);
      timer = window.setInterval(async () => {
        try {
          const res = await fetch("/jobs/" + run[1] + "/progress", { cache: "no-store" });
          if (!res.ok) return;
          const data = await res.json();
          if (Array.isArray(data.steps) && data.steps.length) render(data.steps);
        } catch (_) { /* the next poll tries again */ }
      }, 1000);
    }
    if ((notifyTitle || form.hasAttribute("data-lock-page")) && window.TailrdNotify && window.TailrdNotify.canPrompt()) {
      const nRow = document.createElement("div");
      nRow.className = "busy-notify";
      const nBtn = document.createElement("button");
      nBtn.type = "button";
      nBtn.className = "sm";
      nBtn.textContent = "Notify me when ready";
      nBtn.addEventListener("click", async () => {
        const perm = await window.TailrdNotify.requestPermission();
        if (perm === "granted") {
          nRow.textContent = "Desktop notification enabled for when this finishes.";
        } else if (perm === "denied") {
          nRow.textContent = "Notifications are blocked in your browser settings.";
        }
      });
      nRow.appendChild(nBtn);
      note.appendChild(nRow);
    }
    const stopTimers = () => {
      window.clearInterval(clock);
      if (timer) window.clearInterval(timer);
    };
    // Document runs lock the whole page: nothing else can be clicked or focused until it ends.
    let overlay = null;
    const locked = [];
    const inDialog = form.hasAttribute("data-in-dialog") ? form.querySelector("dialog[open]") : null;
    const unlock = () => {
      if (inDialog) { inDialog.inert = false; inDialog.close(); }
      if (overlay) overlay.remove();
      locked.forEach((el) => { el.inert = false; });
    };
    if (form.hasAttribute("data-lock-page")) {
      overlay = document.createElement("div");
      overlay.className = "busy-overlay";
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      overlay.setAttribute("aria-label", busyText);
      const track = document.createElement("div");
      track.className = "busy-bar";
      track.setAttribute("aria-hidden", "true");
      note.appendChild(track);
      overlay.appendChild(note);
      document.body.appendChild(overlay);
      Array.from(document.body.children).forEach((el) => {
        if (el !== overlay && !el.matches("script, #toast-tray")) {
          el.inert = true;
          locked.push(el);
        }
      });
      note.focus();
    } else if (inDialog) {
      inDialog.inert = true; // the pressed button already says "Working..."
    } else if (!openInNewTab) {
      const bar = button ? button.closest(".sticky-actions") : null;
      if (bar && host.contains(bar)) {
        bar.before(note);
        note.scrollIntoView({ block: "center", behavior: "smooth" });
      } else {
        host.appendChild(note);
      }
    }
    const controller = new AbortController();
    const abortTimer = window.setTimeout(() => controller.abort(), 900000);
    try {
      const activeToken = document.querySelector('meta[name="tailrd-token"]')?.content || token;
      let res = await fetch(formUrl, {
        method: "POST",
        body: formData,
        headers: { "x-tailrd-token": activeToken },
        signal: controller.signal,
        redirect: "follow",
      });
      // If server restarted and generated a new token, refresh token once and retry automatically
      if (res.status === 403) {
        const homeRes = await fetch("/", { cache: "no-store" });
        const homeDoc = new DOMParser().parseFromString(await homeRes.text(), "text/html");
        const freshToken = homeDoc.querySelector('meta[name="tailrd-token"]')?.content || "";
        if (freshToken) {
          if (tokenMeta) tokenMeta.content = freshToken;
          res = await fetch(formUrl, {
            method: "POST",
            body: formData,
            headers: { "x-tailrd-token": freshToken },
            signal: controller.signal,
            redirect: "follow",
          });
        }
      }
      stopTimers();
      const type = res.headers.get("content-type") || "";
      if (!type.includes("text/html")) {
        let message = "Something went wrong (HTTP " + res.status + "). Please try again.";
        if (type.includes("json")) {
          try { message = (await res.json()).error || message; } catch (_) { /* keep default */ }
        }
        throw new Error(message);
      }
      if (openInNewTab && res.redirected && res.url) {
        if (button) {
          button.disabled = false;
          button.removeAttribute("aria-busy");
          if (origButtonText) button.textContent = origButtonText;
        }
        note.remove();
        unlock();
        if (newTab && !newTab.closed) newTab.location.replace(res.url);
        else window.open(res.url, "_blank");
        if (notifyTitle && window.TailrdNotify) {
          window.TailrdNotify.notifyIfBackground(
            notifyTitle,
            notifyBody || "Your page is ready in Tailrd.",
            { tag: "tailrd-task" }
          );
        }
        return;
      }
      if (newTab && !newTab.closed) newTab.close();
      if (res.redirected && res.url) {
        window.history.pushState({}, "", res.url);
      }
      // An error page can offer the very same request again.
      lastSubmit = res.status >= 400 ? request : null;
      const html = await res.text();
      if (inDialog && document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        const fade = document.startViewTransition(() => show(html));
        fade.ready.catch(() => { /* no fade, the page is shown anyway */ });
        await fade.updateCallbackDone;
      } else {
        show(html);
      }
      if ((notifyTitle || form.hasAttribute("data-lock-page")) && window.TailrdNotify) {
        const errToast = document.querySelector("#toast-tray .toast-error");
        if (!res.ok || errToast) {
          window.TailrdNotify.notifyIfBackground(
            "Tailrd needs your attention",
            (errToast && errToast.textContent ? errToast.textContent.trim() : "") || "The task did not finish cleanly.",
            { tag: "tailrd-task" }
          );
        } else {
          window.TailrdNotify.notifyIfBackground(
            notifyTitle || "Task finished",
            notifyBody || document.title,
            { tag: "tailrd-task" }
          );
        }
      }
      const hash = res.url ? new URL(res.url).hash : "";
      const scrollSel = hash || scrollTo;
      const scrollTarget = scrollSel ? document.querySelector(scrollSel) : null;
      if (scrollTarget) {
        openAround(scrollTarget);
        scrollTarget.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    } catch (err) {
      stopTimers();
      if (newTab && !newTab.closed) newTab.close();
      if (button) {
        button.disabled = false;
        button.removeAttribute("aria-busy");
        if (origButtonText) button.textContent = origButtonText;
      }
      note.remove();
      unlock();
      const timedOut = err && err.name === "AbortError";
      const errText = timedOut
        ? "This is taking too long, so Tailrd stopped waiting. Try again, or turn off the AI model for this step."
        : err && err.message && err.message !== "Failed to fetch"
          ? err.message
          : "Could not reach Tailrd. Is it still running?";
      showToast("error", errText);
      if ((notifyTitle || form.hasAttribute("data-lock-page")) && window.TailrdNotify) {
        window.TailrdNotify.notifyIfBackground("Task could not finish", errText, { tag: "tailrd-task" });
      }
    } finally {
      window.clearTimeout(abortTimer);
    }
  }

  // "Try again" on an error page: the same request, unchanged.
  document.addEventListener("click", (ev) => {
    const btn = ev.target instanceof Element ? ev.target.closest("[data-retry]") : null;
    if (!btn || !lastSubmit) return;
    send(lastSubmit, btn, btn.closest("section") || document.querySelector("main"));
  });

  document.addEventListener("DOMContentLoaded", initInteractive);

  // "Add entry" appends a blank copy of a section's fields; one Save stores all of them.
  // A scope holds the template, the list for new entries and a counter for unique field names.
  const newEntryList = (scope) =>
    scope.querySelector("[data-new-entries]") || scope.querySelector("[data-entries]");
  function numberEntries(scope) {
    const holder = newEntryList(scope);
    if (!holder) return;
    holder.querySelectorAll("[data-entry]").forEach((box, i) => {
      const no = box.querySelector("[data-entry-no]");
      if (no) no.textContent = String(i + 1);
    });
  }
  document.addEventListener("click", (ev) => {
    if (!(ev.target instanceof Element)) return;
    const scope = ev.target.closest("[data-entry-scope]");
    if (!scope) return;
    if (ev.target.closest("[data-add-entry]")) {
      const tpl = scope.querySelector("template[data-entry-template]");
      const holder = newEntryList(scope);
      if (!tpl || !holder) return;
      const prefix = (scope.dataset.prefix || "e") + scope.dataset.nextIndex + "__";
      scope.dataset.nextIndex = String(Number(scope.dataset.nextIndex) + 1);
      const box = tpl.content.firstElementChild.cloneNode(true);
      box.querySelectorAll("[id],[for],[name],[aria-describedby]").forEach((el) => {
        ["id", "for", "name", "aria-describedby"].forEach((attr) => {
          if (el.hasAttribute(attr)) el.setAttribute(attr, el.getAttribute(attr).replace("__P__", prefix));
        });
      });
      holder.appendChild(box);
      numberEntries(scope);
      const first = box.querySelector("input, textarea, select");
      if (first) first.focus();
    } else if (ev.target.closest("[data-remove-entry]")) {
      const box = ev.target.closest("[data-entry]");
      if (box) box.remove();
      numberEntries(scope);
    }
  });

  // Confirmation in the app's own style. Esc, Cancel or a click outside answers no.
  function confirmDialog(message, okLabel) {
    return new Promise((resolve) => {
      const dlg = document.createElement("dialog");
      dlg.className = "confirm-dialog";
      dlg.setAttribute("aria-labelledby", "confirm-title");
      const text = document.createElement("p");
      text.className = "confirm-title";
      text.id = "confirm-title";
      text.textContent = message;
      const row = document.createElement("div");
      row.className = "actions";
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.textContent = "Cancel";
      const ok = document.createElement("button");
      ok.type = "button";
      ok.className = "danger";
      ok.textContent = okLabel;
      row.append(cancel, ok);
      dlg.append(text, row);
      cancel.addEventListener("click", () => dlg.close("cancel"));
      ok.addEventListener("click", () => dlg.close("ok"));
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close("cancel"); });
      dlg.addEventListener("close", () => {
        resolve(dlg.returnValue === "ok");
        dlg.remove();
      });
      document.body.appendChild(dlg);
      dlg.showModal();
      cancel.focus();
    });
  }

  // Header profile picker: choosing a profile asks at once, in place, what should change.
  // Cancel, Esc or a click outside puts the profile in use back into the picker.
  document.addEventListener("change", (ev) => {
    const select = ev.target instanceof Element ? ev.target.closest("#header-profile-select") : null;
    const dlg = select && select.form.querySelector("dialog");
    if (!dlg || dlg.open) return;
    const name = select.selectedOptions[0].textContent;
    dlg.querySelectorAll("[data-switch-name]").forEach((el) => { el.textContent = name; });
    dlg.addEventListener("close", () => select.form.reset(), { once: true });
    dlg.showModal();
  });
  document.addEventListener("click", (ev) => {
    const dlg = ev.target instanceof Element ? ev.target.closest(".switch-dialog") : null;
    if (dlg && (ev.target === dlg || ev.target.closest("[data-close-dialog]"))) dlg.close();
  });

  // "Compare two CVs": only a search box, until 2 characters or a #number are typed. Then the
  // matches open below it; picking one puts its name in the box and closes the list.
  // Buttons, not a <select>: phones draw a list of options as a closed, empty box.
  const choiceTimers = new WeakMap();
  const choiceParts = (el) => {
    const side = el.closest("[data-choices]");
    return {
      box: side.querySelector("input[type=search]"),
      chosen: side.querySelector("input[type=hidden]"),
      list: side.querySelector(".choice-list"),
      note: side.querySelector("[data-choices-note]"),
    };
  };
  async function searchChoices(box) {
    const { chosen, list, note } = choiceParts(box);
    const typed = box.value;
    const q = typed.trim();
    if (chosen.value || !/^#\d|^[^#].+/.test(q)) return;
    try {
      const res = await fetch("/tracker/compare/choices?" + new URLSearchParams({ q }), { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const found = await res.json();
      if (box.value !== typed) return; // a newer search is on its way
      list.replaceChildren(...found.map((c) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.choice = c.id;
        btn.textContent = c.label;
        return btn;
      }));
      list.scrollTop = 0;
      list.hidden = !found.length;
      note.textContent = found.length ? "Pick one from the list." : "No application with a CV matches.";
    } catch (_) {
      note.textContent = "The search did not work. Is Tailrd still running?";
    }
  }
  document.addEventListener("input", (ev) => {
    if (!(ev.target instanceof HTMLInputElement) || !ev.target.closest("[data-choices]")) return;
    const { box, chosen, list, note } = choiceParts(ev.target);
    chosen.value = ""; // another text means the earlier choice no longer counts
    list.hidden = true;
    note.textContent = "";
    box.setCustomValidity(box.value ? "Pick an application from the list." : "");
    window.clearTimeout(choiceTimers.get(box));
    choiceTimers.set(box, window.setTimeout(searchChoices, 200, box));
  });
  document.addEventListener("click", (ev) => {
    const btn = ev.target instanceof Element ? ev.target.closest("[data-choice]") : null;
    if (!btn) return;
    const { box, chosen, list, note } = choiceParts(btn);
    chosen.value = btn.dataset.choice;
    box.value = btn.textContent;
    box.setCustomValidity("");
    box.focus({ preventScroll: true });
    list.hidden = true;
    note.textContent = "";
  });
  document.addEventListener("keydown", (ev) => {
    // Enter in the box searches; it sends the form only once an application is chosen.
    if (ev.key !== "Enter" || !(ev.target instanceof HTMLInputElement) || !ev.target.closest("[data-choices]")) return;
    const { box, chosen } = choiceParts(ev.target);
    if (chosen.value) return;
    ev.preventDefault();
    window.clearTimeout(choiceTimers.get(box));
    searchChoices(box);
  });

  // Drop zones: show the chosen file name and highlight while a file is dragged over.
  document.addEventListener("change", (ev) => {
    const input = ev.target;
    if (!(input instanceof HTMLInputElement) || input.type !== "file") return;
    const zone = input.closest("[data-dropzone]");
    if (!zone) return;
    const name = zone.querySelector("[data-dropzone-name]");
    const file = input.files && input.files[0];
    if (name) name.textContent = file ? file.name : "";
    zone.classList.toggle("has-file", Boolean(file));
    zone.classList.remove("is-over");
  });
  ["dragenter", "dragover"].forEach((type) => document.addEventListener(type, (ev) => {
    const zone = ev.target instanceof Element ? ev.target.closest("[data-dropzone]") : null;
    if (zone) zone.classList.add("is-over");
  }));
  ["dragleave", "drop"].forEach((type) => document.addEventListener(type, (ev) => {
    const zone = ev.target instanceof Element ? ev.target.closest("[data-dropzone]") : null;
    if (zone) zone.classList.remove("is-over");
  }));

  // Phones: the nav is one scrollable line, so bring the current page's link into view.
  const showCurrentNav = () => {
    const nav = document.querySelector("header nav");
    const current = nav && nav.querySelector('[aria-current="page"]');
    if (nav && current && nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft = current.offsetLeft - (nav.clientWidth - current.offsetWidth) / 2;
    }
  };
  document.addEventListener("DOMContentLoaded", showCurrentNav);
  document.addEventListener("tailrd:page-updated", showCurrentNav);

  // Back-to-top button: shown after scrolling; the page body is swapped on navigation, so look it up each time.
  const toTop = () => document.querySelector(".to-top");
  const updateToTop = () => {
    const btn = toTop();
    if (btn) btn.hidden = window.scrollY < 400;
  };
  window.addEventListener("scroll", updateToTop, { passive: true });
  document.addEventListener("tailrd:page-updated", updateToTop);
  document.addEventListener("DOMContentLoaded", updateToTop);
  document.addEventListener("click", (ev) => {
    if (ev.target instanceof Element && ev.target.closest(".to-top")) {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  });
  // Live search (Applications): results follow the search box and filters as you type, and
  // clearing the box brings every application back; the Search button stays as a fallback.
  function initLiveSearch(form) {
    if (form.dataset.liveSearchWired) return;
    form.dataset.liveSearchWired = "1";
    const region = document.getElementById(form.dataset.liveSearch || "");
    if (!region) return;
    const clear = form.querySelector("[data-search-clear]");
    const refresh = form.querySelector("[data-live-refresh]");
    const box = form.querySelector('input[type="search"]');
    let timer = 0;
    let controller = null;
    let lastUrl = window.location.pathname + window.location.search;

    const urlFor = (keepPage = false) => {
      const params = new URLSearchParams(new FormData(form));
      if (keepPage) {
        const curPage = new URLSearchParams(window.location.search).get("page");
        if (curPage && curPage !== "1") params.set("page", curPage);
      }
      for (const [k, v] of [...params.entries()]) if (!v) params.delete(k);
      const qs = params.toString();
      return (form.getAttribute("action") || window.location.pathname) + (qs ? "?" + qs : "");
    };

    const run = async (force = false) => {
      window.clearTimeout(timer);
      // A search of only "#" is a number not typed yet: leave the list as it is.
      if (!force && box && /^[\s#,;|]*#[\s#,;|]*$/.test(box.value)) return;
      const url = urlFor(force);
      if (!force && url === lastUrl) return;
      lastUrl = url;
      if (controller) controller.abort();
      controller = new AbortController();
      region.setAttribute("aria-busy", "true");
      if (refresh) {
        refresh.classList.add("is-spinning");
        refresh.setAttribute("aria-busy", "true");
      }
      try {
        const resp = await fetch(url, {
          signal: controller.signal,
          cache: "no-store",
          headers: { Accept: "text/html" },
        });
        if (!resp.ok) throw new Error(String(resp.status));
        const doc = new DOMParser().parseFromString(await resp.text(), "text/html");
        const fresh = doc.getElementById(region.id);
        if (!fresh) throw new Error("no results");
        region.innerHTML = fresh.innerHTML;
        // Also refresh the status-filter counts, Follow-up reminders, and In progress card so counters never stay stale.
        const curStatus = form.querySelector("#status-filter");
        const freshStatus = doc.getElementById("status-filter");
        if (curStatus instanceof HTMLSelectElement && freshStatus instanceof HTMLSelectElement) {
          const byVal = new Map(
            Array.from(freshStatus.options).map((opt) => [opt.value, opt.textContent || ""])
          );
          Array.from(curStatus.options).forEach((opt) => {
            if (byVal.has(opt.value)) opt.textContent = byVal.get(opt.value) || opt.textContent;
          });
        }
        const curDrafts = document.querySelector("details.drafts-details");
        const freshDrafts = doc.querySelector("details.drafts-details");
        if (curDrafts && freshDrafts) {
          const wasOpen = curDrafts.open;
          curDrafts.innerHTML = freshDrafts.innerHTML;
          curDrafts.open = wasOpen;
        } else if (curDrafts && !freshDrafts) {
          curDrafts.remove();
        } else if (!curDrafts && freshDrafts) {
          form.before(document.importNode(freshDrafts, true));
        }
        const curFollowUp = document.getElementById("follow-up");
        const freshFollowUp = doc.getElementById("follow-up");
        if (curFollowUp && freshFollowUp) {
          const wasOpen = curFollowUp.open;
          curFollowUp.innerHTML = freshFollowUp.innerHTML;
          curFollowUp.open = wasOpen;
        } else if (curFollowUp && !freshFollowUp) {
          curFollowUp.remove();
        } else if (!curFollowUp && freshFollowUp) {
          const anchor = document.querySelector("details.drafts-details") || form;
          anchor.before(document.importNode(freshFollowUp, true));
        }
        window.history.replaceState(null, "", url);
        if (refresh instanceof HTMLAnchorElement) refresh.setAttribute("href", url);
        if (clear) {
          const q = box ? box.value.trim() : "";
          const status = form.querySelector('[name="status"]');
          clear.hidden = !q && !(status && status.value);
        }
        document.dispatchEvent(new CustomEvent("tailrd:page-updated"));
      } catch (err) {
        if (err && err.name === "AbortError") return;
        form.submit();  // fall back to a normal page load
      } finally {
        region.setAttribute("aria-busy", "false");
        if (refresh) {
          refresh.classList.remove("is-spinning");
          refresh.removeAttribute("aria-busy");
        }
      }
    };

    form.addEventListener("input", (ev) => {
      if (ev.isComposing) return;
      window.clearTimeout(timer);
      // An emptied box syncs at once; typing waits for a short pause.
      timer = window.setTimeout(run, box && ev.target === box && box.value === "" ? 0 : 250);
    });
    form.addEventListener("change", (ev) => {
      if (ev.target instanceof HTMLSelectElement) run();
    });
    // The clear "x" inside a search box: some browsers send only this event, not "input".
    if (box) box.addEventListener("search", () => { if (box.value === "") run(); });
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      run();
    });
    if (refresh) {
      refresh.addEventListener("click", (ev) => {
        ev.preventDefault();
        run(true);
      });
    }
    if (clear) {
      clear.addEventListener("click", (ev) => {
        ev.preventDefault();
        if (box) box.value = "";
        const status = form.querySelector('[name="status"]');
        if (status) status.value = "";
        run();
        if (box) box.focus();
      });
    }
  }
  // Format <time data-local-time="datetime|date"> in the user's browser locale and time zone.
  function formatLocalTimes(root = document) {
    if (typeof Intl === "undefined" || !Intl.DateTimeFormat) return;
    const dFmt = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
    const tFmt = new Intl.DateTimeFormat(undefined, { timeStyle: "short" });
    const dtFull = new Intl.DateTimeFormat(undefined, { dateStyle: "full", timeStyle: "short" });
    const dFull = new Intl.DateTimeFormat(undefined, { dateStyle: "full" });
    root.querySelectorAll("time[data-local-time]").forEach((el) => {
      const iso = el.getAttribute("datetime");
      if (!iso) return;
      const mode = el.getAttribute("data-local-time");
      if (mode === "date") {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
        if (!m) return;
        const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
        if (Number.isNaN(d.getTime())) return;
        const dateEl = el.querySelector(".dt-date");
        const timeEl = el.querySelector(".dt-time");
        if (dateEl) {
          dateEl.textContent = dFmt.format(d);
        } else {
          el.textContent = dFmt.format(d);
        }
        if (timeEl && el.hasAttribute("data-due-rel")) {
          const now = new Date();
          const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
          const diff = Math.round((d.getTime() - today.getTime()) / 86400000);
          timeEl.classList.toggle("is-due", diff <= 0);
          if (diff > 1) timeEl.textContent = `In ${diff} days`;
          else if (diff === 1) timeEl.textContent = "Tomorrow";
          else if (diff === 0) timeEl.textContent = "Due today";
          else if (diff === -1) timeEl.textContent = "1 day overdue";
          else timeEl.textContent = `${Math.abs(diff)} days overdue`;
        }
        el.title = dFull.format(d);
      } else {
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return;
        const dateEl = el.querySelector(".dt-date");
        const timeEl = el.querySelector(".dt-time");
        if (dateEl && timeEl) {
          dateEl.textContent = dFmt.format(d);
          if (el.hasAttribute("data-due-rel")) {
            const now = new Date();
            const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
            const day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
            const diff = Math.round((day.getTime() - today.getTime()) / 86400000);
            const overdue = d.getTime() <= now.getTime();
            timeEl.classList.toggle("is-due", overdue);
            let rel;
            if (diff > 1) rel = `In ${diff} days`;
            else if (diff === 1) rel = "Tomorrow";
            else if (diff === 0) rel = overdue ? "Due now" : "Today";
            else if (diff === -1) rel = "1 day overdue";
            else rel = `${Math.abs(diff)} days overdue`;
            timeEl.textContent = `${tFmt.format(d)} · ${rel}`;
          } else {
            timeEl.textContent = tFmt.format(d);
          }
        } else {
          el.textContent = `${dFmt.format(d)}, ${tFmt.format(d)}`;
        }
        el.title = dtFull.format(d);
      }
    });
  }
  function toLocalInputValue(d) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  // Auto-fill the calendar date+time reminder (+7 days by default) when switching status to applied or interview.
  function wireFollowUpDefaults(root = document) {
    root.querySelectorAll("input[data-follow-up-input]").forEach((input) => {
      if (input.dataset.followUpWired) return;
      input.dataset.followUpWired = "1";
      const iso = input.getAttribute("data-follow-up-iso");
      if (iso) {
        const parsed = new Date(iso);
        if (!Number.isNaN(parsed.getTime())) input.value = toLocalInputValue(parsed);
      }
      input.addEventListener("input", () => {
        input.dataset.userEdited = "1";
      });
    });
    root.querySelectorAll("select[data-status-select]").forEach((sel) => {
      if (sel.dataset.statusSelectWired) return;
      sel.dataset.statusSelectWired = "1";
      sel.addEventListener("change", () => {
        const form = sel.closest("form");
        const input = form && form.querySelector("input[data-follow-up-input]");
        if (!input) return;
        const val = sel.value;
        if (val !== "applied" && val !== "interview") return;
        const switched = val !== sel.dataset.initialStatus;
        if (!input.value || (!input.dataset.userEdited && switched)) {
          const days = Number(input.dataset.defaultDays) || 7;
          const target = new Date(Date.now() + days * 86400000);
          target.setSeconds(0, 0);
          input.value = toLocalInputValue(target);
        }
      });
    });
  }
  // Wire Gmail folder preset pills (Recommended / Include archive / Inbox only).
  function wireFolderPickers(root = document) {
    root.querySelectorAll("[data-folder-picker]").forEach((picker) => {
      if (picker.dataset.folderPickerWired) return;
      picker.dataset.folderPickerWired = "1";
      const boxes = () => Array.from(picker.querySelectorAll('input[type="checkbox"]'));
      const presets = Array.from(picker.querySelectorAll("[data-folder-preset]"));
      const syncPresets = () => {
        const active = boxes()
          .filter((b) => b.checked)
          .map((b) => b.value)
          .join(",");
        presets.forEach((btn) => {
          btn.setAttribute("aria-pressed", btn.dataset.folderPreset === active ? "true" : "false");
        });
      };
      presets.forEach((btn) => {
        btn.addEventListener("click", () => {
          const wanted = new Set((btn.dataset.folderPreset || "").split(",").filter(Boolean));
          boxes().forEach((b) => {
            b.checked = wanted.has(b.value);
          });
          syncPresets();
        });
      });
      picker.addEventListener("change", syncPresets);
      syncPresets();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    formatLocalTimes();
    wireFollowUpDefaults();
    wireFolderPickers();
  });
  document.addEventListener("tailrd:page-updated", () => {
    formatLocalTimes();
    wireFollowUpDefaults();
    wireFolderPickers();
  });
})();
