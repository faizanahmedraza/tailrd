"""Dev helper: list Gemini models the configured key can use. Never prints the key."""

from tailrd.config import Settings
from tailrd.llm.http import build_client

s = Settings()
key = s.api_key()
r = build_client(30, s.http_proxy).get(
    "https://generativelanguage.googleapis.com/v1beta/models",
    headers={"x-goog-api-key": key},
    params={"pageSize": 100},
)
print("HTTP", r.status_code)
if r.status_code == 200:
    for m in r.json().get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            print(m["name"])
else:
    print(r.text[:300].replace(key, "[key]"))
