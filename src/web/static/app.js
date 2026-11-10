// Sends POST forms with the session token, follows redirects, and re-renders validation errors.
(() => {
  const token = document.querySelector('meta[name="tailrd-token"]').content;

  function show(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    document.title = doc.title;
    document.body.replaceWith(doc.body);
    const target = document.querySelector("[aria-invalid=true]") || document.querySelector("h1");
    if (target) {
      if (target.tagName === "H1") target.setAttribute("tabindex", "-1");
      target.focus();
    }
  }

  document.addEventListener("submit", async (ev) => {
    const form = ev.target;
    if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") return;
    ev.preventDefault();
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;
    const button = ev.submitter || form.querySelector("[type=submit]");
    if (button) { button.disabled = true; button.setAttribute("aria-busy", "true"); }
    if (form.dataset.busy) {
      const note = document.createElement("p");
      note.className = "notice";
      note.setAttribute("role", "status");
      note.textContent = form.dataset.busy;
      form.appendChild(note);
    }
    try {
      const res = await fetch(form.action, {
        method: "POST",
        body: new FormData(form, ev.submitter),
        headers: { "x-tailrd-token": token },
        redirect: "follow",
      });
      if (res.redirected) { window.location.assign(res.url); return; }
      show(await res.text());
    } catch (err) {
      if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
      window.alert("Could not reach Tailrd. Is it still running?");
    }
  });
})();
