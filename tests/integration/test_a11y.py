"""Accessibility scan (axe-core in Chromium) of the main pages in both themes."""

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn

axe_module = pytest.importorskip("axe_playwright_python.sync_playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from tailrd.api.main import create_app  # noqa: E402
from tailrd.config import Settings  # noqa: E402
from tailrd.models.application import Application  # noqa: E402
from tailrd.tracker.repo import TrackerRepo  # noqa: E402

PAGES = [
    "/",
    "/jobs/new",
    "/profile",
    "/profile/assets",
    "/tracker",
    "/settings",
    "/demo",
    "/tracker/compare?a=1&b=2",
]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    tmp = tmp_path_factory.mktemp("a11y")
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
    )
    repo = TrackerRepo(tmp / "data" / "tailrd.db")
    for name in ("Acme", "Beta"):
        repo.add(Application(company=name, role="Dev", job_id=name[:2], jd_hash=name))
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
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_no_serious_or_critical_axe_findings(base_url: str, theme: str) -> None:
    problems: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(color_scheme="dark" if theme == "dark" else "light")
        context.add_init_script(f"localStorage.setItem('tailrd-theme', '{theme}')")
        page = context.new_page()
        for path in PAGES:
            page.goto(base_url + path)
            result = axe_module.Axe().run(page)
            assert result.response["passes"], f"axe did not run on {path}"
            for v in result.response["violations"]:
                if v["impact"] in ("serious", "critical"):
                    problems.append(f"{theme} {path}: {v['id']} ({v['impact']}) {v['help']}")
        browser.close()
    assert not problems, "\n".join(problems)


def test_error_message_appears_under_the_header_closes_and_fades(base_url: str) -> None:
    url = (
        base_url + "/tracker/compare?a=1&b=99"
    )  # unknown application: an error page with a message
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.clock.install()
        page.goto(url)
        toast = page.locator("#toast-tray .toast-error")
        assert toast.count() == 1 and "does not exist" in toast.inner_text()
        header_bottom = page.locator("header.site-header").bounding_box()
        box = toast.bounding_box()
        assert (
            header_bottom and box and box["y"] >= header_bottom["y"] + header_bottom["height"] - 1
        )
        assert page.locator("main .alert").count() == 0  # moved out of the page body
        assert toast.locator("button[aria-label='Dismiss message']").count() == 1
        page.clock.run_for(13000)
        assert page.locator("#toast-tray .toast").count() == 0  # faded away

        page.goto(url)
        page.locator("#toast-tray .toast-close").click()
        page.clock.run_for(600)
        assert page.locator("#toast-tray .toast").count() == 0  # closed by hand
        browser.close()


def test_saving_settings_works_even_if_a_field_is_named_action(base_url: str) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(base_url + "/settings")
        # A control named "action" shadows form.action in the DOM; the script must not trip on it.
        page.evaluate(
            "document.querySelector('form[action=\"/settings\"]').insertAdjacentHTML("
            '\'beforeend\', \'<input type="hidden" name="action" value="x">\')'
        )
        page.get_by_role("button", name="Save settings").click()
        page.wait_for_selector("#toast-tray .toast-info")
        assert page.url.endswith("/settings") and errors == []
        assert "Saved" in page.locator("#toast-tray .toast-info").inner_text()
        assert page.get_by_role("button", name="Save settings").is_enabled()
        browser.close()
