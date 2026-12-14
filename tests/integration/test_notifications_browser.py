"""Browser integration tests for desktop notifications (Notification API)."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
from playwright.sync_api import BrowserContext, Page, Route, sync_playwright

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.models.application import Application
from tailrd.models.profile import Profile
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent

# Installed before any page script runs so we can inspect Notification calls and simulate background tabs.
NOTIFICATION_SPY_SCRIPT = """
(() => {
  const state = {
    permission: window.__TAILRD_TEST_PERM || "default",
    hidden: Boolean(window.__TAILRD_TEST_HIDDEN),
    calls: [],
    requestCount: 0,
  };
  window.__TAILRD_NOTIFY_SPY = state;

  Object.defineProperty(document, "hidden", {
    configurable: true,
    get: () => state.hidden,
  });

  function FakeNotification(title, options = {}) {
    if (state.permission !== "granted") {
      throw new TypeError("Notification permission not granted");
    }
    const entry = {
      title,
      body: options.body || "",
      tag: options.tag || "",
      closed: false,
      onclick: null,
    };
    state.calls.push(entry);
    this.title = title;
    this.body = entry.body;
    this.tag = entry.tag;
    this.close = () => { entry.closed = true; };
    Object.defineProperty(this, "onclick", {
      get: () => entry.onclick,
      set: (fn) => { entry.onclick = fn; },
    });
  }
  Object.defineProperty(FakeNotification, "permission", {
    configurable: true,
    get: () => state.permission,
  });
  FakeNotification.requestPermission = async () => {
    state.requestCount += 1;
    state.permission = window.__TAILRD_NEXT_PERM || "granted";
    return state.permission;
  };
  window.Notification = FakeNotification;
})();
"""


@contextmanager
def _start_server(
    tmp: Path, *, with_profile: bool = False, seed_due: bool = False
) -> Iterator[str]:
    settings = Settings(
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
    )
    if with_profile:
        sample = (ROOT / "samples" / "profile.sample.json").read_text(encoding="utf-8")
        ProfileStore(settings.profile_dir).save(Profile.model_validate_json(sample))
    if seed_due:
        repo = TrackerRepo(tmp / "data" / "tailrd.db")
        today = date.today()
        repo.add(
            Application(
                company="Acme",
                role="Backend Engineer",
                job_id="A1",
                jd_hash="h1",
                status="applied",
                follow_up_on=today - timedelta(days=1),
            )
        )
        repo.add(
            Application(
                company="Beta",
                role="Platform Dev",
                job_id="B1",
                jd_hash="h2",
                status="applied",
                follow_up_on=today + timedelta(days=5),
            )
        )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(settings)
    app.state.env_path = tmp / ".env"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _new_page(context: BrowserContext, *, perm: str = "default", hidden: bool = False) -> Page:
    context.add_init_script(
        f"window.__TAILRD_TEST_PERM = {perm!r}; window.__TAILRD_TEST_HIDDEN = {str(hidden).lower()};"
        + NOTIFICATION_SPY_SCRIPT
    )
    return context.new_page()


def test_settings_notification_controls_and_states(tmp_path: Path) -> None:
    with _start_server(tmp_path) as base_url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        page = _new_page(ctx, perm="default")
        page.goto(base_url + "/settings")
        page.locator("#set-notify > summary").click()

        badge = page.locator("[data-notify-status]")
        toggle = page.locator("[data-notify-toggle]")
        test_btn = page.locator("[data-notify-test]")

        assert badge.inner_text() == "Off"
        assert toggle.inner_text() == "Enable notifications"
        assert test_btn.is_hidden()

        toggle.click()
        assert page.evaluate("window.__TAILRD_NOTIFY_SPY.requestCount") == 1
        assert page.evaluate("localStorage.getItem('tailrd-notify')") == "on"
        assert badge.inner_text() == "Active"
        assert toggle.inner_text() == "Turn off"
        assert test_btn.is_visible()

        test_btn.click()
        calls = page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert len(calls) == 1
        assert calls[0]["title"] == "Tailrd test notification"

        toggle.click()
        assert page.evaluate("localStorage.getItem('tailrd-notify')") == "off"
        assert badge.inner_text() == "Off"
        assert test_btn.is_hidden()

        # Denied state in a fresh context
        denied_ctx = browser.new_context()
        denied_page = _new_page(denied_ctx, perm="denied")
        denied_page.goto(base_url + "/settings")
        denied_page.locator("#set-notify > summary").click()
        assert denied_page.locator("[data-notify-status]").inner_text() == "Blocked"
        assert denied_page.locator("[data-notify-toggle]").is_disabled()
        assert denied_page.locator("[data-notify-help]").is_visible()
        browser.close()


def test_background_task_completion_and_busy_prompt(tmp_path: Path) -> None:
    jd_text = (ROOT / "samples" / "jd_en.txt").read_text(encoding="utf-8")
    with _start_server(tmp_path, with_profile=True) as base_url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        page = _new_page(ctx, perm="granted", hidden=False)

        # 1. Foreground tab: finishing a task should NOT fire a desktop notification
        page.goto(base_url + "/jobs/new")
        page.fill("#job-text", jd_text)
        page.get_by_role("button", name="Read job").click()
        page.wait_for_url("**/jobs/*")
        page.locator("h1").wait_for(state="visible")
        assert page.evaluate("window.__TAILRD_NOTIFY_SPY.calls") == []

        # 2. Background tab: finishing job analysis SHOULD fire a desktop notification
        page.goto(base_url + "/jobs/new")
        page.fill("#job-text", jd_text)
        page.evaluate("window.__TAILRD_NOTIFY_SPY.hidden = true")
        page.get_by_role("button", name="Read job").click()
        page.wait_for_url("**/jobs/*")
        page.wait_for_function("() => window.__TAILRD_NOTIFY_SPY.calls.length === 1")
        calls = page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert len(calls) == 1
        assert calls[0]["title"] == "Job analysis ready"

        # 3. Generating documents in background tab (CV + cover letter, and CV only)
        sid = urlparse(page.url).path.rstrip("/").split("/")[-1]
        page.goto(f"{base_url}/jobs/{sid}/options")
        page.evaluate("window.__TAILRD_NOTIFY_SPY.calls = []")
        page.evaluate("window.__TAILRD_NOTIFY_SPY.hidden = true")
        page.get_by_role("button", name="Create CV and cover letter").click()
        page.wait_for_url(f"**/jobs/{sid}/report", timeout=30000)
        page.wait_for_function("() => window.__TAILRD_NOTIFY_SPY.calls.length === 1")
        gen_calls = page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert len(gen_calls) == 1
        assert gen_calls[0]["title"] == "Your CV and cover letter are ready"

        page.goto(f"{base_url}/jobs/{sid}/options")
        page.evaluate("window.__TAILRD_NOTIFY_SPY.calls = []")
        page.evaluate("window.__TAILRD_NOTIFY_SPY.hidden = true")
        page.get_by_role("button", name="Create CV only").click()
        page.wait_for_url(f"**/jobs/{sid}/report", timeout=30000)
        page.wait_for_function("() => window.__TAILRD_NOTIFY_SPY.calls.length === 1")
        cv_only_calls = page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert len(cv_only_calls) == 1
        assert cv_only_calls[0]["title"] == "Your CV is ready"
        assert "cover letter" not in cv_only_calls[0]["title"].lower()
        assert "cover letter" not in cv_only_calls[0]["body"].lower()

        # 4. Inline 'Notify me when ready' prompt inside busy banner while request is in flight
        prompt_ctx = browser.new_context()
        prompt_page = _new_page(prompt_ctx, perm="default", hidden=False)
        prompt_page.goto(base_url + "/jobs/new")
        prompt_page.fill("#job-text", jd_text)

        held_routes: list[Route] = []
        prompt_page.route("**/jobs/analyze", lambda r: held_routes.append(r))
        prompt_page.get_by_role("button", name="Read job").click()
        notify_btn = prompt_page.locator(".busy-notify button")
        notify_btn.wait_for(state="visible", timeout=5000)
        notify_btn.click()
        prompt_page.locator(".busy-notify").wait_for(state="visible")
        assert "enabled" in prompt_page.locator(".busy-notify").inner_text().lower()
        prompt_page.evaluate("window.__TAILRD_NOTIFY_SPY.hidden = true")
        assert len(held_routes) == 1
        held_routes[0].continue_()
        prompt_page.wait_for_url("**/jobs/*")
        prompt_page.wait_for_function("() => window.__TAILRD_NOTIFY_SPY.calls.length === 1")
        prompt_calls = prompt_page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert len(prompt_calls) == 1
        assert prompt_calls[0]["title"] == "Job analysis ready"

        browser.close()


def test_due_followup_reminder_fires_once_per_day_and_links_to_tracker(tmp_path: Path) -> None:
    with _start_server(tmp_path, seed_due=True) as base_url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        page = _new_page(ctx, perm="granted", hidden=False)
        page.goto(base_url + "/")

        page.wait_for_function("() => window.__TAILRD_NOTIFY_SPY.calls.length === 1")
        calls = page.evaluate("window.__TAILRD_NOTIFY_SPY.calls")
        assert calls[0]["title"] == "Follow-up due: Acme"
        assert "Backend Engineer" in calls[0]["body"]

        # Re-checking on the same day must not re-notify for the same application
        page.evaluate("() => window.TailrdNotify.checkDueReminders(true)")
        page.wait_for_timeout(200)
        assert page.evaluate("window.__TAILRD_NOTIFY_SPY.calls.length") == 1

        # Clicking the notification opens the tracker filtered to that application (#1)
        page.evaluate("() => { window.__TAILRD_NOTIFY_SPY.calls[0].onclick(); }")
        page.wait_for_url("**/tracker?q=%231")

        # Navigating to another page on the same day also stays silent
        page.goto(base_url + "/settings")
        page.wait_for_timeout(200)
        assert page.evaluate("window.__TAILRD_NOTIFY_SPY.calls.length") == 0
        browser.close()
