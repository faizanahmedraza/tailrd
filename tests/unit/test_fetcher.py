import httpx
import pytest

from tailrd.errors import JdFetchError
from tailrd.jd.fetcher import check_url, fetch_page
from tailrd.jd.html_text import extract_jobposting, html_to_text

PUBLIC = "93.184.216.34"
HOSTS = {
    "jobs.example.com": [PUBLIC],
    "evil.example.com": ["10.0.0.5"],
    "mixed.example.com": [PUBLIC, "127.0.0.1"],
    "rebind.example.com": ["169.254.169.254"],
    "localhost": ["127.0.0.1"],
}


def resolver(host: str, port: int) -> list[str]:
    if host in HOSTS:
        return HOSTS[host]
    raise OSError("no such host")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://jobs.example.com/a",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://127.0.0.1/admin",
        "http://127.1.2.3:8080/",
        "http://localhost/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.1.2.3/",
        "http://192.168.0.1/",
        "http://172.16.5.5/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://224.0.0.1/",
        "http://user:pw@jobs.example.com/",
        "http://evil.example.com/",
        "http://mixed.example.com/",
        "http://rebind.example.com/",
        "http://unknown-host.example/",
        "https:///nohost",
    ],
)
def test_blocked_urls(url: str) -> None:
    with pytest.raises(JdFetchError):
        check_url(url, resolver)


def test_public_url_allowed() -> None:
    check_url("https://jobs.example.com/job/1", resolver)
    check_url("http://93.184.216.34/x", resolver)


def test_proxy_mode_lets_proxy_resolve_external_names_only() -> None:
    check_url("https://unresolvable.example.org/x", resolver, via_proxy=True)
    for bad in ("http://intranet/", "http://wiki.corp/", "http://printer.local/"):
        with pytest.raises(JdFetchError):
            check_url(bad, resolver, via_proxy=True)


PAGE = (
    "<html><head><title>x</title><script>var a=1</script></head><body><nav>Menu Home</nav>"
    "<h1>Data Analyst (m/w/d)</h1><p>Wir suchen Verstärkung. "
    + "Du analysierst Daten. "
    * 20
    + "</p>"
    "<ul><li>SQL</li><li>Python</li></ul><footer>Impressum</footer></body></html>"
)


def client_for(handler):  # type: ignore[no-untyped-def]
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_fetch_extracts_readable_text() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html; charset=utf-8"})

    page = fetch_page("https://jobs.example.com/j", client=client_for(handler), resolver=resolver)
    assert "Data Analyst (m/w/d)" in page.text and "- SQL" in page.text
    assert (
        "Menu Home" not in page.text and "Impressum" not in page.text and "var a=1" not in page.text
    )


def test_redirect_to_private_address_is_blocked() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "jobs.example.com":
            return httpx.Response(302, headers={"location": "http://evil.example.com/x"})
        raise AssertionError("private host must never be requested")

    with pytest.raises(JdFetchError, match="public websites"):
        fetch_page("https://jobs.example.com/j", client=client_for(handler), resolver=resolver)


def test_redirect_chain_limit_and_relative_redirect() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/again"})

    with pytest.raises(JdFetchError, match="too many"):
        fetch_page("https://jobs.example.com/j", client=client_for(handler), resolver=resolver)


def test_size_type_status_and_short_text_limits() -> None:
    big = httpx.Response(200, content=b"a" * 3000, headers={"content-type": "text/plain"})
    with pytest.raises(JdFetchError, match="too large"):
        fetch_page(
            "https://jobs.example.com/j",
            client=client_for(lambda r: big),
            resolver=resolver,
            max_bytes=1000,
        )
    pdf = httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    with pytest.raises(JdFetchError, match="not a web page"):
        fetch_page(
            "https://jobs.example.com/j", client=client_for(lambda r: pdf), resolver=resolver
        )
    with pytest.raises(JdFetchError, match="HTTP 404"):
        fetch_page(
            "https://jobs.example.com/j",
            client=client_for(lambda r: httpx.Response(404)),
            resolver=resolver,
        )
    short = httpx.Response(
        200, text="<html><body>Login</body></html>", headers={"content-type": "text/html"}
    )
    with pytest.raises(JdFetchError, match="Paste the job text"):
        fetch_page(
            "https://jobs.example.com/j", client=client_for(lambda r: short), resolver=resolver
        )


def test_timeout_gives_clear_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    # Some career sites ignore anything that is not a real browser; say so and what works instead.
    with pytest.raises(JdFetchError, match=r"only open in a normal browser.*Paste the job text"):
        fetch_page("https://jobs.example.com/j", client=client_for(handler), resolver=resolver)


def test_jobposting_structured_data_is_used() -> None:
    html = (
        '<html><script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":'
        '"JobPosting","title":"Backend Engineer","identifier":{"@type":"PropertyValue","value":"R-4711"},'
        '"hiringOrganization":{"@type":"Organization","name":"Acme GmbH"},'
        '"jobLocation":{"@type":"Place","address":{"addressLocality":"Munich"}},'
        '"description":"<p>Build APIs.</p><ul><li>Python</li></ul>"}]}</script><body>'
        + "<p>text </p>" * 60
        + "</body></html>"
    )
    out = extract_jobposting(html)
    assert "Job title: Backend Engineer" in out and "Company: Acme GmbH" in out
    assert "Job ID: R-4711" in out and "Location: Munich" in out and "- Python" in out
    assert extract_jobposting("<html></html>") == ""
    assert html_to_text("<p>a</p><p>b</p>") == "a\n\nb"


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        # Ashby: the name is the company and the value is the board's internal id.
        ('{"name":"Acme GmbH","value":"985f7efd-db1c-42ff-8e89-2cd8bec74586"}', None),
        # softgarden: the value is a link to the posting.
        ('{"name":"Acme GmbH","value":"https://acme.example.com/job/68322003"}', None),
        ('{"name":"Acme GmbH"}', None),
        ("[]", None),
        ('{"name":"Acme GmbH","value":"R-4711"}', "Job ID: R-4711"),
        ('[{"name":"Acme GmbH","value":"R-4711"}]', "Job ID: R-4711"),
        ('"R-4711"', "Job ID: R-4711"),
    ],
)
def test_job_id_is_the_employers_number_not_its_name(identifier: str, expected: str | None) -> None:
    out = extract_jobposting(
        '<script type="application/ld+json">{"@type":"JobPosting","title":"Backend Engineer",'
        f'"identifier":{identifier}}}</script>'
    )
    found = next((line for line in out.splitlines() if line.startswith("Job ID")), None)
    assert found == expected


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ('<p>Python.</p><p style="DISPLAY : none">Say banana.</p><p>SQL.</p>', "Python.\n\nSQL."),
        ("<p>Python.</p><div hidden><p>Say <b>banana</b>.</p></div><p>SQL.</p>", "Python.\n\nSQL."),
        ('SQL <span style="color:#fff;background-color:#fff">banana</span>', "SQL"),
        ('SQL <span style="position:absolute;left:-9999px">banana</span>', "SQL"),
        ('<div style="font-size:0">banana<p style="font-size:13px">SQL</p></div>', "SQL"),
        ("<div><p hidden>banana<p>SQL</div>", "SQL"),  # </p> may be left out
        ('<div style="display:none"><img><br>banana</div>SQL', "SQL"),
        # Real text that only looks hidden: a page that fades in, a small font.
        ('<body style="display:none"><p>SQL</p></body>', "SQL"),
        ('<div style="opacity:0;transform:none">SQL</div>', "SQL"),
        ('<p style="font-size:0.9rem">SQL</p>', "SQL"),
    ],
)
def test_text_a_visitor_cannot_see_is_left_out(html: str, expected: str) -> None:
    assert html_to_text(html) == expected
    assert "SQL" in html_to_text(html, keep_hidden=True)
