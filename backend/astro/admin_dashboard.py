from __future__ import annotations

import html
import os
import secrets

from fastapi import FastAPI, Header, HTTPException

from .store import SQLiteStore


store = SQLiteStore(os.getenv("ASTRO_ADMIN_DB", os.getenv("ASTRO_SQLITE_PATH", "data/astro.sqlite3")))
admin_token = os.getenv("ASTRO_ADMIN_TOKEN") or secrets.token_urlsafe(32)
app = FastAPI(title="Astro Local Security Dashboard", docs_url=None, redoc_url=None)


def _authorize(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Local admin authorization required")
    if authorization.split(" ", 1)[1] != admin_token:
        raise HTTPException(status_code=403, detail="Invalid local admin authorization")


@app.get("/")
async def dashboard():
    snapshot = store.admin_snapshot()
    rows = []
    for section, entries in (("Security alerts", snapshot["alerts"]), ("Attack blocks", snapshot["blocks"]),
                             ("Code findings", snapshot["findings"]), ("Audit events", snapshot["audit"])):
        rows.append(f"<section><h2>{html.escape(section)}</h2>")
        if not entries:
            rows.append("<p>None</p></section>")
            continue
        rows.append("<table><thead><tr><th>Data</th></tr></thead><tbody>")
        for entry in entries:
            rows.append("<tr><td><pre>" + html.escape(str(entry)) + "</pre></td></tr>")
        rows.append("</tbody></table></section>")
    return _html("".join(rows))


@app.get("/api/snapshot")
async def snapshot(authorization: str | None = Header(default=None)):
    _authorize(authorization)
    return store.admin_snapshot()


if os.getenv("ASTRO_ADMIN_SHOW_TOKEN", "1") == "1":
    print(f"ASTRO_LOCAL_ADMIN_TOKEN={admin_token}")
    print("ASTRO_LOCAL_ADMIN_URL=http://127.0.0.1:8765/")


def _html(body: str) -> str:
    return """<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'>
<title>Astro Security</title><style>
body{font-family:ui-monospace,Consolas,monospace;margin:24px;background:#101713;color:#eaf0eb}
section{margin:24px 0;border:1px solid #355044;padding:16px}h2{color:#bdeB65}
table{width:100%;border-collapse:collapse}td{border-top:1px solid #355044;overflow-wrap:anywhere}
pre{white-space:pre-wrap}button,input{font:inherit;padding:8px}
</style></head><body><h1>Local Security Monitor</h1>
<p id='status'>Loading authorized local data…</p><button onclick='loadData()'>Refresh</button><pre id='json'></pre>
<script>
async function loadData(){const token=prompt('Local admin token');if(!token)return;
const response=await fetch('/api/snapshot',{headers:{Authorization:'Bearer '+token}});
const status=document.querySelector('#status');const output=document.querySelector('#json');
if(!response.ok){status.textContent='Authorization failed';return;}status.textContent='Authorized';
output.textContent=JSON.stringify(await response.json(),null,2);}
loadData();
</script></body></html>"""
