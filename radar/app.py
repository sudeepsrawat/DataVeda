"""Rhea's Monday page. Server-rendered; reads saved extractions (no API key needed)."""
from __future__ import annotations

import html
import json
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, quote as urlquote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import dates, pipeline

app = FastAPI(title="Renewal Radar")
e = html.escape

LABELS = {
    "vendor": "Vendor", "effective_date": "Effective date", "initial_term_months": "Initial term (months)",
    "term_type": "Renewal type", "renewal_term_months": "Renewal term (months)", "notice_days": "Notice (days)",
    "notice_basis": "Notice basis", "fee_amount": "Fee amount", "fee_currency": "Fee currency",
    "fee_period": "Fee period", "end_date": "Agreed end date",
    "auto_renew": "Auto-renew", "status": "Status", "current_term_end": "Current term end",
    "notice_deadline": "Notice deadline", "annual_fee_inr": "Annual fee (INR)", "needs_review": "Please check",
}
CHOICES = {
    "term_type": ["auto_renew", "no_renewal", "evergreen", "terminating"],
    "notice_basis": ["calendar", "business"], "fee_currency": ["INR", "USD"], "fee_period": ["monthly", "annual"],
}
INT_FIELDS = {"initial_term_months", "renewal_term_months", "notice_days"}
DATE_FIELDS = {"effective_date", "end_date"}

CSS = """
body{font:15px/1.45 system-ui,sans-serif;margin:24px auto;max-width:1200px;color:#1f2328;padding:0 16px}
h1{margin:0 0 4px} .sub{color:#57606a;margin-bottom:16px}
table{border-collapse:collapse;width:100%} th,td{padding:8px;border-bottom:1px solid #d0d7de;text-align:left;vertical-align:top}
th{background:#f6f8fa;font-size:13px} td.num{text-align:right;white-space:nowrap}
.b{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600;white-space:nowrap}
.over{background:#ffebe9;color:#a40e26}.soon{background:#fff8c5;color:#7d4e00}.later{background:#dafbe1;color:#116329}
.rev{background:#ddf4ff;color:#0550ae}.na{background:#eaeef2;color:#57606a}
tr.r-over td:first-child{border-left:4px solid #cf222e} tr.r-soon td:first-child{border-left:4px solid #d4a72c}
tr.r-rev td:first-child{border-left:4px solid #0969da}
details{margin-top:4px} summary{cursor:pointer;color:#0969da;font-size:13px}
.ev{font-size:13px;margin:6px 0;padding:6px 8px;background:#f6f8fa;border-radius:6px}
.q{font-family:ui-monospace,monospace;font-size:12px;background:#fff;border-left:3px solid #8c959f;padding:2px 6px;display:block;margin-top:2px}
.st-verified{color:#116329}.st-needs_review{color:#a40e26;font-weight:600}.st-human{color:#8250df;font-weight:600}.st-missing{color:#57606a}
.why{color:#a40e26;font-size:13px} .warn{color:#7d4e00;font-size:13px}
form.fix{display:flex;gap:6px;flex-wrap:wrap;margin-top:4px} form.fix input,form.fix select{font-size:13px;padding:2px 4px}
.check{color:#a40e26;font-weight:600}
.chg{margin:6px 0;padding:6px 8px;background:#fbefff;border-left:3px solid #8250df;font-size:13px;border-radius:4px}
.chg ul{margin:2px 0 4px 18px;padding:0}
.summary{flex-wrap:wrap;display:flex;gap:12px;margin:12px 0}.card{padding:8px 14px;border-radius:8px;border:1px solid #d0d7de}
"""


def _days_until(iso: str | None) -> int | None:
    return (date.fromisoformat(iso) - dates.TODAY).days if iso else None


def _bucket(p: dict) -> str:
    d = _days_until(p.get("notice_deadline"))
    if p.get("needs_review"):
        return "rev"
    if d is None:
        return "na"
    return "over" if d < 0 else "soon" if d <= 90 else "later"


def _deadline_cell(p: dict) -> str:
    dl, d = p.get("notice_deadline"), _days_until(p.get("notice_deadline"))
    if p.get("needs_review") and not dl:
        return '<span class="b rev">PLEASE CHECK</span><br><span class="check">deadline not confirmed</span>'
    if not dl:
        why = {"evergreen": "no fixed term: ends on notice", "expired": "contract has ended",
               "terminating": "ends without renewal"}.get(p.get("status"), "n/a")
        return f'<span class="b na">no deadline</span><br><small>{e(why)}</small>'
    badge = (f'<span class="b over">OVERDUE {-d} days</span>' if d < 0
             else f'<span class="b soon">due in {d} days</span>' if d <= 90
             else f'<span class="b later">in {d} days</span>')
    extra = '<br><span class="b rev">PLEASE CHECK</span>' if p.get("needs_review") else ""
    return f"<b>{date.fromisoformat(dl):%d %b %Y}</b><br>{badge}{extra}"


def _val(p, k, fmt=str):
    v = p.get(k)
    return '<span class="check">please check</span>' if v is None and p.get("needs_review") else (
        "—" if v is None else e(fmt(v)))


def _evidence(cid: str, row: dict) -> str:
    out = []
    for f, label in LABELS.items():
        r = row["fields"].get(f)
        if not r or (r["status"] == "missing" and f not in ("notice_days", "renewal_term_months")):
            continue
        st = {"verified": "✓ verified against source", "needs_review": "✗ needs review",
              "human": "✎ set by a person", "missing": "not stated"}[r["status"]]
        q = ""
        if r.get("quote"):
            link = f'/source/{urlquote(r["file"])}?q={urlquote(r["quote"])}'
            q = f'<span class="q">“{e(r["quote"])}”</span><small>— <a href="{link}">{e(r["file"])}</a></small>'
        over = ""
        if r.get("overrides"):
            over = (f'<br><small>amendment prevails over {e(r["overrides"]["file"])} '
                    f'(was {e(str(r["overrides"]["value"]))})</small>')
        human = ""
        if r["status"] == "human":
            human = (f'<br><small>model said: {e(str(r.get("model_value")))} · corrected by '
                     f'{e(str(r.get("corrected_by") or "?"))}: {e(str(r.get("reason") or ""))} '
                     f'<form method="post" action="/correct/{e(cid)}/clear" style="display:inline">'
                     f'<input type="hidden" name="field" value="{e(f)}"><button>undo</button></form></small>')
        why = f'<div class="why">{e(r["reason"])}</div>' if r["status"] == "needs_review" else ""
        if r.get("note"):
            why += f'<div><small>{e(r["note"])}</small></div>'
        shown = r["value"] if r["status"] in ("verified", "human") else "please check"
        out.append(f'<div class="ev"><b>{label}:</b> {e(str(shown))} '
                   f'<span class="st-{r["status"]}">{st}</span>{why}{q}{over}{human}</div>')
    return "".join(out)


def _fix_form(cid: str, row: dict) -> str:
    opts = [f for f, r in row["fields"].items() if f in LABELS]
    flagged = [f for f in opts if row["fields"][f]["status"] == "needs_review"]
    order = flagged + [f for f in opts if f not in flagged]
    sel = "".join(f'<option value="{f}">{LABELS[f]}{" (flagged)" if f in flagged else ""}</option>' for f in order)
    hint = "; ".join(f"{k}: {'/'.join(v)}" for k, v in CHOICES.items())
    return (f'<form class="fix" method="post" action="/correct/{e(cid)}">'
            f'<select name="field">{sel}</select>'
            f'<input name="value" placeholder="correct value" required size="12">'
            f'<input name="by" placeholder="your name" required size="10">'
            f'<input name="note" placeholder="where you checked" size="22">'
            f'<button>Save correction</button></form>'
            f'<small style="color:#57606a">dates YYYY-MM-DD · {e(hint)}</small>')


def _load_changes() -> dict:
    if pipeline.CHANGES_FILE.exists():
        return json.loads(pipeline.CHANGES_FILE.read_text(encoding="utf-8"))
    return {"changes": {}}


def _fmt(v):
    if v is None:
        return "—"
    if isinstance(v, str) and len(v) == 10 and v[4] == "-":
        return f"{date.fromisoformat(v):%d %b %Y}"
    return str(v)


def _change_box(c: dict) -> str:
    if not c:
        return ""
    lines = "".join(f'<li>{e(LABELS.get(x["field"], x["field"]).replace("_", " "))}: '
                    f'<s>{e(_fmt(x["old"]))}</s> → <b>{e(_fmt(x["new"]))}</b></li>' for x in c.get("fields", []))
    why = []
    for b in c.get("because", []):
        if b.get("quote"):
            link = f'/source/{urlquote(b["file"])}?q={urlquote(b["quote"])}'
            why.append(f'<span class="q">“{e(b["quote"])}”</span><small>— <a href="{link}">{e(b["file"])}</a></small>')
        elif b.get("file"):
            why.append(f'<small>new document: {e(b["file"])}</small>')
        elif b.get("note"):
            why.append(f'<small>{e(b["note"])}</small>')
    title = "New contract" if c.get("new_contract") else "Changed in the last update"
    return (f'<div class="chg"><b>↻ {title}</b><ul>{lines}</ul>'
            f'{"<div>Why:</div>" + "".join(why) if why else ""}</div>')


@app.get("/calendar.ics")
def calendar():
    """Subscribe in Outlook/Google Calendar: each CONFIRMED notice deadline, with an alert
    30 days before. 'Please check' items are left out on purpose — no unconfirmed date is sent."""
    from fastapi.responses import Response
    rows = pipeline.build_radar()
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ev = []
    for r in rows:
        p = r["prediction"]
        if p.get("needs_review") or not p.get("notice_deadline"):
            continue
        d = date.fromisoformat(p["notice_deadline"])
        fee = f"₹{p['annual_fee_inr']:,}/yr" if p.get("annual_fee_inr") else ""
        q = r["fields"].get("notice_days", {}).get("quote") or ""
        ev.append("\r\n".join([
            "BEGIN:VEVENT", f"UID:{p['contract_id']}-{d:%Y%m%d}@renewal-radar", f"DTSTAMP:{now}",
            f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"SUMMARY:Notice deadline: {p['vendor']} ({p['contract_id']})",
            "DESCRIPTION:" + f"Last day to send non-renewal notice. Term ends {p['current_term_end']}. {fee} "
            f"Contract: {q}".replace(",", "\\,").replace(";", "\\;"),
            "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P30D", "DESCRIPTION:Notice deadline in 30 days", "END:VALARM",
            "END:VEVENT"]))
    body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Renewal Radar//EN",
                        "X-WR-CALNAME:Saffron Stays notice deadlines", *ev, "END:VCALENDAR"]) + "\r\n"
    return Response(body, media_type="text/calendar",
                    headers={"Content-Disposition": "attachment; filename=notice-deadlines.ics"})


@app.get("/", response_class=HTMLResponse)
def radar():
    rows = sorted(pipeline.build_radar(), key=pipeline.sort_key)
    changes = _load_changes()
    counts = {k: sum(_bucket(r["prediction"]) == k for r in rows) for k in ("over", "soon", "rev")}
    body = []
    for r in rows:
        p, cid = r["prediction"], r["prediction"]["contract_id"]
        b = _bucket(p)
        reasons = "".join(f'<div class="why">• {e(x)}</div>' for x in r["review_reasons"])
        warns = "".join(f'<div class="warn">⚠ {e(w)}</div>' for w in r["warnings"])
        renewal = (f'{p["renewal_term_months"]} mo' if p.get("renewal_term_months")
                   else _val(p, "renewal_term_months"))
        notice = (f'{p["notice_days"]} {p["notice_basis"]} days' if p.get("notice_days") is not None
                  else _val(p, "notice_days"))
        fee = _val(p, "annual_fee_inr", lambda v: f"₹{v:,}")
        ar = _val(p, "auto_renew", lambda v: "yes" if v else "no")
        end = _val(p, "current_term_end", lambda v: f"{date.fromisoformat(v):%d %b %Y}")
        body.append(f"""<tr class="r-{b}">
<td>{_deadline_cell(p)}</td>
<td><b>{e(str(p.get("vendor") or cid))}</b> <small>{e(cid)}</small>
 <br><small>{e(", ".join(r.get("files", [])))}</small>{_change_box(changes["changes"].get(cid))}{reasons}{warns}
 <details {"open" if p.get("needs_review") else ""}><summary>proof from the contract{" & fix" if p.get("needs_review") else ""}</summary>
 {_evidence(cid, r)}{_fix_form(cid, r)}</details></td>
<td>{_val(p, "status")}</td><td>{ar}</td><td>{renewal}</td><td>{notice}</td>
<td class="num">{fee}</td><td>{end}</td></tr>""")
    total_fee = sum(r["prediction"].get("annual_fee_inr") or 0 for r in rows
                    if r["prediction"].get("status") in ("active", "evergreen"))
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Renewal Radar</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body>
<h1>Renewal Radar — Saffron Stays</h1>
<div class="sub">Today is {dates.TODAY:%A %d %B %Y}. Sorted by notice deadline, soonest first; anything the system
could not confirm against the contract text is marked <span class="b rev">PLEASE CHECK</span> and is never shown as fact.</div>
<div class="summary"><div class="card"><span class="b over">overdue</span> {counts["over"]}</div>
<div class="card"><span class="b soon">due ≤ 90 days</span> {counts["soon"]}</div>
<div class="card"><span class="b rev">please check</span> {counts["rev"]}</div>
<div class="card">{len(rows)} contracts · confirmed running cost ₹{total_fee:,}/yr</div>
<div class="card"><a href="/calendar.ics">📅 Calendar: reminders 30 days before each confirmed deadline</a></div></div>
<table><tr><th>Notice deadline</th><th>Vendor · proof</th><th>Status</th><th>Auto-renew</th><th>Renewal term</th>
<th>Notice</th><th>Annual fee (INR, ex-tax)</th><th>Current term ends</th></tr>{"".join(body)}</table>
</body></html>"""
    return page


@app.get("/source/{name}", response_class=HTMLResponse)
def source(name: str, q: str = ""):
    path = (pipeline.CONTRACTS / name).resolve()
    if path.parent != pipeline.CONTRACTS.resolve() or not path.exists():
        raise HTTPException(404)
    text = e(path.read_text(encoding="utf-8"))
    if q and e(q) in text:
        text = text.replace(e(q), f'<mark id="hit">{e(q)}</mark>', 1)
    elif q:
        text = (f'<p style="color:#7d4e00">Exact quote not found character-for-character '
                f'(OCR differences); it was matched OCR-tolerantly:</p><p><mark>{e(q)}</mark></p>') + text
    return (f'<!doctype html><meta charset="utf-8"><title>{e(name)}</title><style>{CSS} pre{{white-space:pre-wrap}}'
            f' mark{{background:#fff8c5;padding:2px}}</style><a href="/">← back to radar</a><h2>{e(name)}</h2>'
            f'<pre>{text}</pre><script>document.getElementById("hit")?.scrollIntoView({{block:"center"}})</script>')


def _coerce(field: str, raw: str):
    raw = raw.strip()
    if field in INT_FIELDS:
        return int(raw)
    if field == "fee_amount":
        return float(raw.replace(",", ""))
    if field in DATE_FIELDS:
        return date.fromisoformat(raw).isoformat()
    if field in CHOICES:
        if raw not in CHOICES[field]:
            raise ValueError(f"must be one of {CHOICES[field]}")
        return raw
    if field == "vendor":
        return raw
    raise ValueError("unknown field")


async def _form(request: Request) -> dict:
    body = (await request.body()).decode("utf-8")
    return {k: v[0] for k, v in parse_qs(body).items()}


@app.post("/correct/{cid}")
async def correct(cid: str, request: Request):
    f = await _form(request)
    field = f.get("field", "")
    try:
        value = _coerce(field, f.get("value", ""))
    except ValueError as ex:
        raise HTTPException(400, f"Invalid value for {field}: {ex}")
    corr = pipeline.load_corrections()
    corr.setdefault(cid, {})[field] = {"value": value, "by": f.get("by", "").strip() or None,
                                       "note": f.get("note", "").strip() or None,
                                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    pipeline.CORRECTIONS.write_text(json.dumps(corr, indent=2), encoding="utf-8", newline="\n")
    return RedirectResponse("/", status_code=303)


@app.post("/correct/{cid}/clear")
async def clear(cid: str, request: Request):
    field = (await _form(request)).get("field")
    corr = pipeline.load_corrections()
    if corr.get(cid, {}).pop(field, None) is not None:
        if not corr[cid]:
            del corr[cid]
        pipeline.CORRECTIONS.write_text(json.dumps(corr, indent=2), encoding="utf-8", newline="\n")
    return RedirectResponse("/", status_code=303)
