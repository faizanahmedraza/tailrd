"""Accessibility scan (axe-core in Chromium) of the main pages in both themes."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

axe_module = pytest.importorskip("axe_playwright_python.sync_playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from tailrd.api.main import create_app  # noqa: E402
from tailrd.config import Settings  # noqa: E402
from tailrd.models.application import Application  # noqa: E402
from tailrd.models.profile import Profile  # noqa: E402
from tailrd.profile.store import ProfileStore  # noqa: E402
from tailrd.tracker.repo import TrackerRepo  # noqa: E402

ROOT = Path(__file__).parent.parent.parent
PAGES = [
    "/",
    "/jobs/new",
    "/answers",
    "/answers?app=1",
    "/profile",
    "/profile/assets",
    "/tracker",
    "/settings",
    "/tracker/compare?a=1&b=2",
]


def _serve(tmp: Path, *, with_profile: bool) -> Iterator[str]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
    )
    repo = TrackerRepo(tmp / "data" / "tailrd.db")
    for name in ("Acme", "Beta"):
        repo.add(Application(company=name, role="Dev", job_id=name[:2], jd_hash=name))
    if with_profile:
        sample = (ROOT / "samples" / "profile.sample.json").read_text(encoding="utf-8")
        ProfileStore(settings.profile_dir).save(Profile.model_validate_json(sample))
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


@pytest.fixture(scope="module")
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    yield from _serve(tmp_path_factory.mktemp("a11y"), with_profile=False)


@pytest.fixture(scope="module")
def profile_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The same app with a filled-in profile, so the full profile page is checked too."""
    yield from _serve(tmp_path_factory.mktemp("a11y-profile"), with_profile=True)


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
                    problems.append(
                        f"{theme} {path}: {v['id']} ({v['impact']}) {v['help']}: "
                        + ", ".join(str(n.get("target")) for n in v.get("nodes", [])[:3])
                    )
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


@pytest.mark.parametrize("width", [320, 375, 768])
def test_pages_fit_the_screen_without_sideways_scrolling(base_url: str, width: int) -> None:
    overflowing: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 800})
        for path in PAGES:
            page.goto(base_url + path)
            page.wait_for_load_state("load")
            sizes = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            if sizes[0] > sizes[1]:
                culprits = page.evaluate(
                    "Array.from(document.querySelectorAll('body *'))"
                    ".filter(e => e.getBoundingClientRect().right > window.innerWidth + 1)"
                    ".slice(0, 6).map(e => e.tagName + '.' + e.className)"
                )
                overflowing.append(f"{path} at {width}px: content {sizes[0]}px wide: {culprits}")
        browser.close()
    assert not overflowing, "\n".join(overflowing)


def test_layout_pickers_are_collapsed_and_show_samples_when_opened(base_url: str) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 900})
        page.goto(base_url + "/settings")
        page.locator("#set-layout > summary").click()  # the rows on Settings start closed
        pickers = page.locator("details.layout-details")
        assert pickers.count() == 2  # CV and cover letter
        assert page.locator("details.layout-details[open]").count() == 0  # collapsed by default
        assert page.locator(".layout-thumb img").count() == 12  # 8 CV + 4 cover letter layouts
        assert "Automatic" in pickers.nth(0).locator(".layout-current").inner_text()

        pickers.nth(0).locator("summary").click()
        page.wait_for_function(
            "Array.from(document.querySelectorAll('details.layout-details')[0].querySelectorAll('img'))"
            ".every(i => i.complete && i.naturalWidth > 0)",
            timeout=90000,
        )
        cards = pickers.nth(0).locator(".layout-card")
        assert cards.count() == 8 and page.locator(".layout-card input:checked").count() == 0
        cards.nth(1).click()
        assert page.locator("details.layout-details").nth(0).locator("input:checked").count() == 1
        name = (
            cards.nth(1).locator(".layout-name").evaluate("e => e.childNodes[0].textContent.trim()")
        )
        assert name in pickers.nth(0).locator(".layout-current").inner_text()  # summary follows
        page.get_by_role("button", name="Clear choice").first.click()
        assert pickers.nth(0).locator("input:checked").count() == 0
        assert "Automatic" in pickers.nth(0).locator(".layout-current").inner_text()

        pickers.nth(1).locator("summary").click()
        assert pickers.nth(1).locator(".layout-card").count() == 4
        browser.close()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_filled_profile_has_no_axe_findings_and_fits_a_phone(profile_url: str, theme: str) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(color_scheme=theme)
        context.add_init_script(f"localStorage.setItem('tailrd-theme', '{theme}')")
        page = context.new_page()
        problems: list[str] = []
        for path in ("/", "/profile"):
            page.goto(profile_url + path)
            for v in axe_module.Axe().run(page).response["violations"]:
                if v["impact"] in ("serious", "critical"):
                    problems.append(
                        f"{theme} {path}: {v['id']} ({v['impact']}) {v['help']}: "
                        + ", ".join(str(n.get("target")) for n in v.get("nodes", [])[:3])
                    )
        page.set_viewport_size({"width": 320, "height": 800})
        page.goto(profile_url + "/profile")
        sizes = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
        assert sizes[0] <= sizes[1], f"profile is {sizes[0]}px wide at 320px"
        assert (
            page.locator("[data-profile-section='skills'] table.compact-table tbody tr").count() > 0
        )
        browser.close()
    assert not problems, "\n".join(problems)


def test_tour_walks_across_pages_and_ends_with_escape(profile_url: str) -> None:
    def assert_card_in_viewport(page, width: int, height: int) -> None:  # type: ignore[no-untyped-def]
        box = page.locator(".tour-card").bounding_box()
        assert box is not None
        assert box["x"] >= 0 and box["y"] >= 0
        assert box["x"] + box["width"] <= width + 1
        assert box["y"] + box["height"] <= height + 1

    def assert_no_spot_overlap(page) -> None:  # type: ignore[no-untyped-def]
        spot = page.locator(".tour-spot").bounding_box()
        card = page.locator(".tour-card").bounding_box()
        assert spot and card
        separated = (
            card["y"] >= spot["y"] + spot["height"] - 1
            or card["y"] + card["height"] <= spot["y"] + 1
            or card["x"] >= spot["x"] + spot["width"] - 1
            or card["x"] + card["width"] <= spot["x"] + 1
        )
        assert separated, f"tour card {card} overlaps spotlight {spot}"

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 680})
        page.goto(profile_url + "/")
        page.locator("[data-tour-start]").first.click()
        card = page.locator(".tour-card")
        card.wait_for()
        assert "Step 1 of 12" in (card.text_content() or "")
        assert card.get_attribute("role") == "dialog"
        assert_card_in_viewport(page, 1280, 680)
        page.locator("[data-tour-next]").click()  # Step 2: open Apply dropdown
        assert_card_in_viewport(page, 1280, 680)
        menu_box = page.locator("#nav-apply-menu").bounding_box()
        card_box = card.bounding_box()
        assert menu_box and card_box and card_box["x"] >= menu_box["x"] + menu_box["width"]
        for _ in range(3):
            page.locator("[data-tour-next]").click()
        page.wait_for_url("**/profile")
        page.locator(".tour-card").wait_for()
        assert page.locator(".tour-card h2").inner_text() == "Your profile & multiple profiles"
        assert page.locator(".tour-spot").is_visible()  # the profile part is highlighted
        assert page.evaluate("document.activeElement.hasAttribute('data-tour-next')")
        assert_card_in_viewport(page, 1280, 680)
        assert_no_spot_overlap(page)
        page.locator('[data-tour-jump="6"]').click()  # Step 7: Application answers
        page.wait_for_url("**/answers")
        page.locator(".tour-card").wait_for()
        assert page.locator(".tour-card h2").inner_text() == "Open-ended application answers"
        assert_card_in_viewport(page, 1280, 680)
        assert_no_spot_overlap(page)
        spot7 = page.locator(".tour-spot").bounding_box()
        assert spot7 and spot7["width"] < 1200  # tight around heading, not stretched edge-to-edge
        page.locator("[data-tour-next]").click()  # Step 8: Best-fit roles
        page.wait_for_url("**/roles")
        page.locator(".tour-card").wait_for()
        assert page.locator(".tour-card h2").inner_text() == "Best-fit roles & Master CV"
        assert_card_in_viewport(page, 1280, 680)
        assert_no_spot_overlap(page)
        spot8 = page.locator(".tour-spot").bounding_box()
        assert spot8 and spot8["width"] < 1200
        page.keyboard.press("Escape")
        assert page.locator(".tour-card").count() == 0
        page.reload()
        assert page.locator(".tour-card").count() == 0  # an ended tour does not come back
        browser.close()


def test_confirmation_is_the_app_dialog_and_cancel_keeps_the_entry(base_url: str) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.on("dialog", lambda d: d.dismiss())  # a browser popup would be dismissed, not shown
        page.goto(base_url + "/tracker")
        rows = page.locator("tr.app-row").count()
        # The Drafts card above has delete buttons too, but it is collapsed on this page.
        page.locator("#tracker-results form[action$='/delete'] button").first.click()
        dialog = page.locator("dialog.confirm-dialog[open]")
        dialog.wait_for()
        assert "Delete the application at" in dialog.inner_text()
        assert page.evaluate("document.activeElement.textContent") == "Cancel"  # safe default
        dialog.get_by_role("button", name="Cancel").click()
        page.locator("dialog.confirm-dialog").wait_for(state="detached")
        assert page.locator("tr.app-row").count() == rows
        browser.close()


def test_error_page_sends_the_same_request_again(base_url: str) -> None:
    def is_import(url: str, method: str) -> bool:
        return method == "POST" and url.endswith("/profile/import-json")

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(base_url + "/profile")
        page.locator("#profile-json > summary").click()
        bad = {"name": "p.json", "mimeType": "application/json", "buffer": b"not json"}
        page.set_input_files("#json-file", bad)
        with page.expect_response(lambda r: is_import(r.url, r.request.method)) as first:
            page.get_by_role("button", name="Import JSON").click()
        assert first.value.status == 400
        retry = page.locator("[data-retry]")
        retry.wait_for()  # shown because there is a request to send again
        with page.expect_response(lambda r: is_import(r.url, r.request.method)) as second:
            retry.click()
        assert second.value.status == 400  # the same file went out again, unchanged
        page.locator("[data-retry]").wait_for()

        page.goto(base_url + "/tracker/compare?a=1&b=99")  # an error page opened directly
        assert page.locator("[data-retry]").is_hidden()  # nothing to resend
        browser.close()


def test_rows_say_their_value_stay_open_and_open_for_a_wrong_field(base_url: str) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(base_url + "/settings")
        assert page.locator("details.fold[open]").count() == 0  # everything starts closed
        theme = page.locator("#set-theme")
        assert theme.locator("[data-fold-now]").inner_text() == "Same as my system"
        theme.locator("summary").click()
        page.locator("#theme").select_option("dark")
        assert theme.locator("[data-fold-now]").text_content() == "Dark"

        page.reload()
        assert page.locator("details.fold[open]").count() == 1  # the open row is remembered

        # A wrong value in a closed row: the browser could not point at it, so the row opens.
        page.locator("#mail_scan_days").evaluate("e => { e.value = 9999; }")
        page.get_by_role("button", name="Save settings").click()
        assert page.locator("#set-gmail").evaluate("e => e.open")

        page.goto(base_url + "/settings#set-output")
        assert page.locator("#set-output").evaluate("e => e.open")  # a link opens its row
        browser.close()


def test_tracker_status_change_prefills_seven_day_datetime_picker(base_url: str) -> None:
    from datetime import date, timedelta

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(base_url + "/tracker")
        page.locator("tr.app-row [data-row-toggle]").first.click()
        detail = page.locator("tr.app-detail:not([hidden])").first
        status_select = detail.locator("select[data-status-select]")
        follow_input = detail.locator("input[data-follow-up-input]")
        assert follow_input.get_attribute("type") == "datetime-local"
        assert follow_input.input_value() == ""

        expected_day = (date.today() + timedelta(days=7)).isoformat()
        status_select.select_option("applied")
        val_applied = follow_input.input_value()
        assert val_applied.startswith(expected_day + "T"), val_applied

        status_select.select_option("interview")
        val_interview = follow_input.input_value()
        assert val_interview.startswith(expected_day + "T"), val_interview

        # A hand-picked date & time is preserved when toggling between applied and interview.
        follow_input.fill("2027-01-15T10:15")
        status_select.select_option("applied")
        assert follow_input.input_value() == "2027-01-15T10:15"
        browser.close()
