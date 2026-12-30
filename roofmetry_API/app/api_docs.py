"""The documentation page of the API: a short guide, then every call from OpenAPI."""

from html import escape
from typing import Any

from app.accounts import KEY_CALLS, KEY_LOOKS
from app.settings import get_settings

STYLE = """
body{margin:0;font:16px/1.55 system-ui,sans-serif;color:#1b1d1a;background:#fff}
main{max-width:960px;margin:0 auto;padding:32px 20px 80px}
h1{font-size:34px;margin:0 0 8px}h2{margin:44px 0 8px;font-size:25px}h3{margin:28px 0 6px;font-size:18px}
pre{background:#1b1d1a;color:#f4f4ef;padding:14px 16px;border-radius:8px;overflow-x:auto;font-size:14px}
code{font-family:ui-monospace,Consolas,monospace;font-size:.93em}p code,td code,li code{background:#ecede8;padding:1px 5px;border-radius:4px}
section{border-top:1px solid #d8dad3;padding:18px 0}section h3{margin:0}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:15px}td,th{text-align:left;padding:6px 10px 6px 0;border-bottom:1px solid #e6e7e1;vertical-align:top}
.verb{display:inline-block;min-width:52px;font-weight:700}.soft{color:#555a50}nav a{margin-right:14px}td,code{overflow-wrap:anywhere}pre code{overflow-wrap:normal}a{color:#0b4fae}
"""

GUIDE = """
<p>Order roof measurements from your own software and read the results.</p>
<nav><a href="#start">Start</a><a href="#order">Order a measurement</a><a href="#once">Send safely twice</a>
<a href="#limits">Limits</a><a href="#webhooks">Webhooks</a><a href="#errors">Errors</a><a href="#calls">All calls</a></nav>

<h2 id="start">Start</h2>
<p>An owner of your company makes a key in the app under "API". It starts with <code>rk_</code> and is
shown once. Send it with every call:</p>
<pre>Authorization: Bearer rk_your_key</pre>
<p>Keep the key on your server. Never put it into a web page or an app that others can open.
A key stops working when it is stopped, or when the person who made it leaves the company.</p>

<h2 id="order">Order a measurement</h2>
<p>Search the address, pick the building, and order. The answer comes at once; photos and heights are
collected in the background. A person in your company checks the drawing and confirms it. Then
<code>status</code> is <code>confirmed</code>, and the result, the reports and the files can be read.</p>
<h3>curl</h3>
<pre>curl -G "{base}/address/search" -H "Authorization: Bearer $KEY" \\
  --data-urlencode "q=12 Sample St, Lexington, KY"

curl "{base}/address/buildings?lon=-84.5&amp;lat=38.05" -H "Authorization: Bearer $KEY"

curl "{base}/projects/from-address" -H "Authorization: Bearer $KEY" \\
  -H "Content-Type: application/json" -H "Idempotency-Key: order-1001" \\
  -d '{{"name": "Order 1001", "label": "12 Sample St, Lexington, KY",
       "match": "exact", "lon": -84.5, "lat": 38.05, "building_id": "…"}}'

curl "{base}/projects" -H "Authorization: Bearer $KEY" -H "Idempotency-Key: plan-7" \\
  -F "name=Lot 7" -F "source_kind=drawing" -F "file=@plan.pdf"</pre>
<h3>Python</h3>
<pre>import os, requests

api = requests.Session()
api.headers["Authorization"] = f"Bearer {{os.environ['KEY']}}"
base = "{base}"

place = api.get(f"{{base}}/address/search", params={{"q": "12 Sample St, Lexington, KY"}}).json()["matches"][0]
near = api.get(f"{{base}}/address/buildings", params={{"lon": place["lon"], "lat": place["lat"]}}).json()
order = {{key: place[key] for key in ("label", "match", "lon", "lat")}}
order |= {{"name": "Order 1001", "building_id": near["buildings"][0]["id"]}}
answer = api.post(f"{{base}}/projects/from-address", json=order, headers={{"Idempotency-Key": "order-1001"}})
answer.raise_for_status()
project = answer.json()["id"]

# Later, when a person has confirmed it:
state = api.get(f"{{base}}/projects/{{project}}").json()
if state["status"] == "confirmed":
    print(state["result"]["totals"]["area_m2"], "square metres")
    report = api.post(f"{{base}}/projects/{{project}}/reports", json={{"product": "roof"}}).json()
    pdf = api.get(f"{{base}}/reports/{{report['id']}}/download").content</pre>
<h3>JavaScript (Node)</h3>
<pre>const base = '{base}'
const headers = {{ Authorization: `Bearer ${{process.env.KEY}}`, 'Content-Type': 'application/json' }}

const answer = await fetch(`${{base}}/projects/from-address`, {{
  method: 'POST',
  headers: {{ ...headers, 'Idempotency-Key': 'order-1001' }},
  body: JSON.stringify({{ name: 'Order 1001', label: '12 Sample St, Lexington, KY',
    match: 'exact', lon: -84.5, lat: 38.05, building_id: '…' }}),
}})
if (!answer.ok) throw new Error((await answer.json()).message)
const project = await answer.json()</pre>
<p>All lengths and areas are in metres and square metres. Pitches are inches of rise per 12 inches.</p>

<h2 id="once">Send safely twice</h2>
<p>When you do not know whether an order arrived, send it again with the same <code>Idempotency-Key</code>,
a text of your choice of up to 200 characters. The same key with the same content gives the first answer
again and orders nothing twice. The same key with other content is refused with <code>409</code>. Keys are
kept for 7 days.</p>

<h2 id="limits">Limits</h2>
<p>{calls} calls a minute for each key, and {looks} address lookups a minute. Above that the answer is
<code>429</code>, and the header <code>Retry-After</code> says how many seconds to wait.</p>

<h2 id="webhooks">Webhooks</h2>
<p>Instead of asking again and again, let us tell you. An owner adds an <code>https://</code> address in the
app under "API" and gets its secret once. We send a <code>POST</code> with JSON:</p>
<pre>{{"id": "…", "event": "measurement.confirmed", "created_at": "…",
 "data": {{"project_id": "…", "version": 1, "automatic": false, "area_m2": 212.4, "estimated_share": 0.0}}}}</pre>
<table><tr><th>Event</th><th>When</th></tr>
<tr><td><code>project.needs_review</code></td><td>A project is prepared and waits for a person.</td></tr>
<tr><td><code>measurement.confirmed</code></td><td>A roof is confirmed. Again with the next <code>version</code> when it is corrected.</td></tr>
<tr><td><code>project.failed</code></td><td>A project could not be prepared.</td></tr>
<tr><td><code>group.finished</code></td><td>Every building of a job is confirmed.</td></tr>
<tr><td><code>request.created</code></td><td>A customer sent a request.</td></tr></table>
<p>Answer with any status from 200 to 299 within 10 seconds. Otherwise we try again after 1 minute, 5 minutes,
30 minutes, 2 hours and 12 hours. A message can arrive twice; its <code>id</code> stays the same. Redirects are
not followed.</p>
<p>Check that a message is from us: the header <code>Webhook-Signature</code> is <code>t=…,v1=…</code>, where
<code>v1</code> is HMAC-SHA256 of the time, a dot and the body as it arrived.</p>
<pre>import hashlib, hmac, time

def is_from_us(secret: str, header: str, body: bytes) -> bool:
    parts = dict(part.split("=", 1) for part in header.split(","))
    sign = hmac.new(secret.encode(), parts["t"].encode() + b"." + body, hashlib.sha256)
    fresh = abs(time.time() - int(parts["t"])) &lt; 300
    return fresh and hmac.compare_digest(sign.hexdigest(), parts["v1"])</pre>

<h2 id="errors">Errors</h2>
<p>Every error is <code>{{"code": "…", "message": "…"}}</code>. The code never changes; the message is for people.</p>
<table><tr><th>Status</th><th>Meaning</th></tr>
<tr><td>401</td><td>The key is missing, not valid, or was stopped.</td></tr>
<tr><td>403</td><td>The key does not have the right for this call.</td></tr>
<tr><td>404</td><td>It does not exist, or belongs to another company.</td></tr>
<tr><td>409</td><td>Not possible in this state, such as a report before the roof is confirmed.</td></tr>
<tr><td>422</td><td>Something in the request is not right. The message says what.</td></tr>
<tr><td>429</td><td>Too many calls. Wait as long as <code>Retry-After</code> says.</td></tr>
<tr><td>503</td><td>A map service does not answer right now. Try again later.</td></tr></table>
"""


def _kind(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[1]
    for many in ("anyOf", "oneOf", "allOf"):
        if many in schema:
            return " or ".join(dict.fromkeys(_kind(s) for s in schema[many]))
    if "const" in schema:
        return f'"{schema["const"]}"'
    if "enum" in schema:
        return " | ".join(f'"{v}"' for v in schema["enum"])
    if schema.get("type") == "array":
        return f"list of {_kind(schema.get('items', {}))}"
    if schema.get("format") == "binary" or "contentMediaType" in schema:
        return "file"
    return {"object": "object", "null": "null"}.get(schema.get("type"), schema.get("type", "any"))


def _fields(schema: dict[str, Any], all_of_them: dict[str, Any]) -> str:
    if "$ref" in schema:
        schema = all_of_them[schema["$ref"].rsplit("/", 1)[1]]
    must = schema.get("required", [])
    rows = "".join(
        f"<tr><td><code>{escape(name)}</code></td><td>{escape(_kind(field))}</td>"
        f"<td>{'needed' if name in must else ''}</td></tr>"
        for name, field in schema.get("properties", {}).items()
    )
    return f"<table>{rows}</table>" if rows else ""


def _call(verb: str, path: str, call: dict, right: str, schemas: dict) -> str:
    out = [
        f"<section><h3><span class=verb>{verb}</span> <code>{escape(path)}</code></h3>",
        f"<p>{escape(call.get('summary', ''))}. <span class=soft>Right: <code>{right}</code></span></p>",
    ]
    asked = [p for p in call.get("parameters", []) if p["in"] == "query"]
    if asked:
        rows = "".join(
            f"<tr><td><code>{escape(p['name'])}</code></td><td>{escape(_kind(p['schema']))}</td>"
            f"<td>{'needed' if p.get('required') else ''}</td></tr>"
            for p in asked
        )
        out.append(f"<b>In the address</b><table>{rows}</table>")
    for media, body in call.get("requestBody", {}).get("content", {}).items():
        words = "Form fields" if "form" in media else "JSON"
        out.append(f"<b>{words}</b>{_fields(body['schema'], schemas)}")
    good = next((c for s, c in call["responses"].items() if s.startswith("2")), {})
    for media, body in good.get("content", {}).items():
        schema = body.get("schema", {})
        if media == "application/json" and schema:
            out.append(f"<b>Answer</b>: {escape(_kind(schema))}")
    return "".join(out) + "</section>"


def page(spec: dict[str, Any], rights: dict[str, str], product: str) -> str:
    base = f"{get_settings().APP_URL.rstrip('/')}/api/v1"
    guide = GUIDE.format(base=escape(base), calls=KEY_CALLS, looks=KEY_LOOKS)
    schemas = spec.get("components", {}).get("schemas", {})
    calls, shapes = [], []
    for name, right in rights.items():
        verb, path = name.split(" ")
        calls.append(_call(verb, path, spec["paths"][path][verb.lower()], right, schemas))
    for name, schema in sorted(schemas.items()):
        if schema.get("properties") and not name.startswith(("Body_", "HTTPValid", "ValidationE")):
            shapes.append(f"<section><h3>{escape(name)}</h3>{_fields(schema, schemas)}</section>")
    title = escape(f"{product} API")
    return (
        f"<!doctype html><html lang=en><meta charset=utf-8><title>{title}</title>"
        f'<meta name=viewport content="width=device-width"><style>{STYLE}</style><main>'
        f"<h1>{title}</h1>{guide}<h2 id=calls>All calls</h2>"
        f"<p>Every address starts with <code>{escape(base)}</code>. For machines: "
        f'<a href="openapi.json">openapi.json</a>.</p>{"".join(calls)}'
        f"<h2>What the answers hold</h2>{''.join(shapes)}</main></html>"
    )
