"""MCP Monitor: audit_log'u canlı gösteren küçük web sayfası (sadece standart kütüphane).

Çalıştır:  python dashboard.py   ->   http://localhost:8000
"""
import ast
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DB = Path(__file__).with_name("hr.db")
SERVER = Path(__file__).with_name("server.py")

PAGE = """<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<title>MCP Monitor – Mini HRM</title>
<style>
  body { background: #161616; color: #ddd; font: 15px/1.4 Consolas, monospace; margin: 20px; }
  h1 { font-size: 22px; font-weight: normal; margin-top: 0; }
  .wrap { display: flex; gap: 24px; align-items: flex-start; }
  aside { width: 260px; flex-shrink: 0; position: sticky; top: 20px; }
  aside div { padding: 3px 6px; border-left: 3px solid transparent; }
  aside div.active { border-left-color: #ddd; background: #262626; }
  aside span { float: right; color: #888; }
  main { flex: 1; min-width: 0; }
  .card { border: 1px solid #444; padding: 10px 14px; margin-bottom: 14px; }
  .card.new { animation: flash 1.5s; }
  @keyframes flash { from { background: #444; } to { background: none; } }
  .read { color: #6c6; }
  .write { color: #e55; }
  .label { color: #888; }
  aside a { color: #ddd; }
  pre { margin: 4px 0 10px; white-space: pre-wrap; }
</style>
</head>
<body>
<h1>MCP Monitor – Mini HRM</h1>
<div class="wrap">
<aside>
  <div class="label">araçlar</div>
  <div id="tools"></div>
  <br><div class="label">tablolar</div>
  <div id="tables"></div>
</aside>
<main>
  <div class="label" id="status">bekleniyor...</div><br>
  <div id="logs"></div>
</main>
</div>

<script>
let lastId = 0;

function pretty(text) {
  try { return JSON.stringify(JSON.parse(text), null, 2); } catch (e) { return text; }
}

function card(log) {
  const div = document.createElement("div");
  div.className = "card new";
  const kind = log.is_write ? '<b class="write">[YAZMA]</b>' : '<b class="read">[OKUMA]</b>';
  div.innerHTML =
    log.called_at.slice(11) + " &nbsp; " + kind + ' <b class="tool"></b>' +
    '<div class="label">parametreler</div><pre></pre>' +
    '<div class="label">sql</div><pre></pre>' +
    '<div class="label">sonuç</div><pre></pre>';
  div.querySelector(".tool").textContent = log.tool_name;
  const pres = div.querySelectorAll("pre");
  pres[0].textContent = pretty(log.arguments);
  pres[1].textContent = log.sql_query || "-";
  pres[2].textContent = pretty(log.result);
  return div;
}

function drawTools(tools, active, isNew) {
  const box = document.getElementById("tools");
  box.innerHTML = "";
  for (const t of tools) {
    const div = document.createElement("div");
    div.className = (t.write ? "write" : "read") + (t.name === active ? " active" : "") + (t.name === active && isNew ? " card new" : "");
    div.title = t.doc;
    div.textContent = t.name;
    const n = document.createElement("span");
    n.textContent = t.calls;
    div.append(n);
    box.append(div);
  }
}

async function refresh() {
  try {
    const [logs, tools] = await Promise.all([
      fetch("/api/logs").then(r => r.json()),
      fetch("/api/tools").then(r => r.json()),
    ]);
    const box = document.getElementById("logs");
    const top = logs.length ? logs[0].id : 0;
    if (top < lastId) { box.innerHTML = ""; lastId = 0; }  // veritabanı yeniden oluşturuldu
    logs.filter(l => l.id > lastId).reverse().forEach(l => box.prepend(card(l)));
    while (box.children.length > 20) box.lastChild.remove();
    drawTools(tools, logs.length ? logs[0].tool_name : "", top > lastId);
    lastId = Math.max(lastId, top);
    document.getElementById("status").textContent = "son güncelleme: " + new Date().toLocaleTimeString("tr-TR");
  } catch (e) {
    document.getElementById("status").textContent = "bağlantı yok";
  }
}

fetch("/api/tables").then(r => r.json()).then(names => {
  document.getElementById("tables").innerHTML =
    names.map(n => '<div><a href="/db?t=' + n + '" target="_blank">' + n + '</a></div>').join("");
});

refresh();
setInterval(refresh, 1000);
</script>
</body>
</html>"""

DB_PAGE = """<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<title>Tablolar – Mini HRM</title>
<style>
  body { background: #161616; color: #ddd; font: 15px/1.4 Consolas, monospace; margin: 20px; }
  h1 { font-size: 22px; font-weight: normal; margin-top: 0; }
  a { color: #ddd; margin-right: 14px; }
  a.on { color: #161616; background: #ddd; text-decoration: none; padding: 0 4px; }
  table { border-collapse: collapse; margin-top: 16px; }
  th, td { border: 1px solid #444; padding: 4px 10px; text-align: left; white-space: nowrap; }
  th { color: #888; font-weight: normal; }
  tr.new { animation: flash 2s; }
  @keyframes flash { from { background: #555; } to { background: none; } }
  .label { color: #888; }
</style>
</head>
<body>
<h1>Tablolar – Mini HRM</h1>
<div id="tabs"></div>
<p class="label" id="status"></p>
<table id="data"></table>

<script>
const table = new URLSearchParams(location.search).get("t") || "employees";
let seen = null;

fetch("/api/tables").then(r => r.json()).then(names => {
  document.getElementById("tabs").innerHTML = names.map(n =>
    '<a href="/db?t=' + n + '"' + (n === table ? ' class="on"' : "") + ">" + n + "</a>").join("");
});

async function refresh() {
  const rows = await (await fetch("/api/table?name=" + table)).json();
  const t = document.getElementById("data");
  t.innerHTML = "";
  if (rows.length) {
    const head = t.insertRow();
    Object.keys(rows[0]).forEach(k => { const th = document.createElement("th"); th.textContent = k; head.append(th); });
  }
  const ids = new Set();
  for (const r of rows) {
    const tr = t.insertRow();
    if (seen && !seen.has(r.id)) tr.className = "new";
    ids.add(r.id);
    Object.values(r).forEach(v => { tr.insertCell().textContent = v === null ? "" : v; });
  }
  seen = ids;
  document.getElementById("status").textContent =
    table + ": " + rows.length + " satır · son güncelleme: " + new Date().toLocaleTimeString("tr-TR");
}

refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>"""


def last_logs(limit=20):
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    db.close()
    return [dict(r) for r in rows]


def tools():
    """server.py'deki @tool ile işaretli fonksiyonlar + kaç kez çağrıldıkları."""
    db = sqlite3.connect(DB)
    calls = dict(db.execute("SELECT tool_name, COUNT(*) FROM audit_log GROUP BY tool_name").fetchall())
    db.close()
    result = []
    for fn in ast.parse(SERVER.read_text(encoding="utf-8")).body:
        for dec in getattr(fn, "decorator_list", []):
            if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "tool":
                write = any(k.arg == "write" and k.value.value for k in dec.keywords)
                doc = (ast.get_docstring(fn) or "").partition(chr(10))[0]
                result.append({"name": fn.name, "write": write, "doc": doc, "calls": calls.get(fn.name, 0)})
    return result


def table_names():
    db = sqlite3.connect(DB)
    names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
    db.close()
    return names


def table_rows(name):
    """Bir tablonun tüm satırları (sadece var olan tablo adlarına izin verilir)."""
    if name not in table_names():
        return []
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    rows = db.execute(f"SELECT * FROM {name} ORDER BY id DESC" if name == "audit_log" else f"SELECT * FROM {name}").fetchall()
    db.close()
    return [dict(r) for r in rows]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/tables":
            body, ctype = json.dumps(table_names()), "application/json"
        elif url.path == "/api/table":
            name = parse_qs(url.query).get("name", [""])[0]
            body, ctype = json.dumps(table_rows(name), ensure_ascii=False), "application/json"
        elif url.path == "/db":
            body, ctype = DB_PAGE, "text/html"
        elif self.path == "/api/logs":
            body, ctype = json.dumps(last_logs(), ensure_ascii=False), "application/json"
        elif self.path == "/api/tools":
            body, ctype = json.dumps(tools(), ensure_ascii=False), "application/json"
        elif self.path == "/":
            body, ctype = PAGE, "text/html"
        else:
            return self.send_error(404)
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # her saniyelik isteği terminale basmasın
        pass


if __name__ == "__main__":
    print("MCP Monitor: http://localhost:8000  (durdurmak için Ctrl+C)")
    ThreadingHTTPServer(("localhost", 8000), Handler).serve_forever()
