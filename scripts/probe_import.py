"""Dev helper: time POST /profile/import against a running server. Usage: probe_import.py PORT"""

import re
import sys
import time
from pathlib import Path

import httpx

port = sys.argv[1]
client = httpx.Client(
    base_url=f"http://127.0.0.1:{port}", timeout=90, follow_redirects=False, trust_env=False
)
page = client.get("/profile")
token = re.search(r'tailrd-token" content="([^"]+)', page.text).group(1)  # type: ignore[union-attr]
cv = Path("tests/fixtures/cv_en.txt").read_bytes()
about = {"about_me": "I am Sam Doe, python developer at Acme 2020-2024, BSc Maths Leeds 2019."}
cases = [
    ("file no AI", {"file": ("cv.txt", cv)}, {}),
    ("file + AI", {"file": ("cv.txt", cv)}, {"use_ai": "1"}),
    ("about me + AI", None, {"use_ai": "1", **about}),
]
for label, files, data in cases:
    start = time.time()
    try:
        r = client.post(
            "/profile/import", headers={"x-tailrd-token": token}, files=files, data=data
        )
        print(
            label,
            r.status_code,
            r.headers.get("location"),
            f"{time.time() - start:.1f}s",
            flush=True,
        )
    except httpx.HTTPError as exc:
        print(label, "ERROR", type(exc).__name__, f"{time.time() - start:.1f}s", flush=True)
