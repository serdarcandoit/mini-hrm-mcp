"""MCP Monitor: audit_log'u canlı gösteren küçük web sayfası (sadece standart kütüphane).

Çalıştır:  python dashboard.py   ->   http://localhost:8000
"""
import ast
import asyncio
import functools
import json
import sqlite3
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DB = Path(__file__).with_name("hr.db")
SERVER = Path(__file__).with_name("server.py")

# Arayüzde gösterilen araçlar. server.py'deki diğer araçlar çalışmaya devam eder,
# sadece burada listelenmez. Göstermek için buraya eklemek yeterli.
# "code": sunumda göstermek için sadeleştirilmiş hali (gerçek kod server.py'de).
# Açıklama elle yazılmaz: LLM'in gördüğü tanım server.py'den okunur (llm_view).
SHOWN_TOOLS = {
    "get_employee": {
        "code": '''@mcp.tool()
def get_employee(name: str) -> dict:
    """Bir çalışanın unvanı, departmanı, yöneticisi, e-postası, işe giriş tarihi."""
    return db.execute("""
        SELECT e.first_name || ' ' || e.last_name AS name,
               e.title, d.name AS department,
               m.first_name || ' ' || m.last_name AS manager,
               e.email, e.hire_date
        FROM employees e
        JOIN departments d    ON d.id = e.department_id
        LEFT JOIN employees m ON m.id = e.manager_id
        WHERE e.first_name || ' ' || e.last_name = ?
    """, (name,)).fetchone()''',
    },
    "find_employees": {
        "code": '''@mcp.tool()
def find_employees(department: str = "", name: str = "") -> list[dict]:
    """Çalışanları departmana ve/veya isme göre listeler."""
    return db.execute("""
        SELECT e.first_name || ' ' || e.last_name AS name,
               e.title, d.name AS department, e.email
        FROM employees e
        JOIN departments d ON d.id = e.department_id
        WHERE d.name LIKE '%' || ? || '%'
          AND e.first_name || ' ' || e.last_name LIKE '%' || ? || '%'
    """, (department, name)).fetchall()''',
    },
    "get_leave_balance": {
        "code": '''@mcp.tool()
def get_leave_balance(name: str, year: int) -> dict:
    """Yıllık izin hakkı, kullanılan ve kalan gün."""
    emp = db.execute("""
        SELECT id, annual_leave_days FROM employees
        WHERE first_name || ' ' || last_name = ?
    """, (name,)).fetchone()
    leaves = db.execute("""
        SELECT start_date, end_date FROM leaves
        WHERE employee_id = ? AND leave_type = 'annual'
          AND status = 'approved' AND strftime('%Y', start_date) = ?
    """, (emp["id"], str(year))).fetchall()
    used = sum(workdays(l["start_date"], l["end_date"]) for l in leaves)
    return {"entitled": emp["annual_leave_days"], "used": used,
            "remaining": emp["annual_leave_days"] - used}''',
    },
}

# Arayüzde gösterilen tablolar.
SHOWN_TABLES = ["employees", "departments", "leaves", "audit_log"]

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
  #tools div { cursor: pointer; }
  #tools div.open { background: #262626; }
  #toolinfo { border: 1px solid #6c6; padding: 10px 14px; margin-bottom: 18px; }
  #toolinfo pre { background: #1e1e1e; padding: 10px; color: #cfc; }
  #toolinfo pre.llm { color: #9cf; border-left: 3px solid #9cf; }
  .hint { color: #666; font-size: 13px; }
</style>
</head>
<body>
<h1>MCP Monitor – Mini HRM</h1>
<div class="wrap">
<aside>
  <div class="label">araçlar</div>
  <div id="tools"></div>
  <div class="hint">kodu görmek için araca tıkla</div>
  <br><div class="label">tablolar</div>
  <div id="tables"></div>
</aside>
<main>
  <div id="toolinfo" hidden></div>
  <div class="label" id="status">bekleniyor...</div><br>
  <div id="logs"></div>
</main>
</div>

<script>
let lastId = 0;
let openTool = "";
let toolList = [];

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
    div.className = (t.write ? "write" : "read") + (t.name === active ? " active" : "") +
      (t.name === active && isNew ? " card new" : "") + (t.name === openTool ? " open" : "");
    div.title = t.doc;
    div.onclick = () => { openTool = openTool === t.name ? "" : t.name; drawInfo(); drawTools(toolList, active, false); };
    div.textContent = t.name;
    const n = document.createElement("span");
    n.textContent = t.calls;
    div.append(n);
    box.append(div);
  }
}

function drawInfo() {
  const box = document.getElementById("toolinfo");
  const t = toolList.find(t => t.name === openTool);
  box.hidden = !t;
  if (!t) return;
  box.innerHTML =
    '<b class="read"></b>' +
    '<div class="label">1. LLM\\'in gördüğü (tools/list cevabı)</div><pre class="llm"></pre>' +
    '<div class="label">2. sunucuda çalışan kod (sadeleştirilmiş, LLM bunu görmez)</div><pre></pre>' +
    '<div class="hint">LLM sadece 1\\'i görür: hangi aracı hangi parametreyle çağıracağına karar verir. ' +
    'SQL\\'i sunucu çalıştırır, LLM\\'e sadece sonuç döner.</div>';
  box.querySelector("b").textContent = t.name;
  const pres = box.querySelectorAll("pre");
  pres[0].textContent = JSON.stringify(t.llm, null, 2);
  pres[1].textContent = t.code;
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
    toolList = tools;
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


@functools.cache
def llm_view():
    """MCP istemcisinin tools/list ile aldığı, LLM'e verilen tanımlar: ad, açıklama, parametre şeması."""
    try:
        import server  # server.py'deki gerçek araç tanımları (mcp paketi gerekir)
    except ImportError:
        # Dashboard mcp kurulu olmayan bir python'la açıldıysa tanımları .venv'deki python'a sordur.
        venv = Path(__file__).with_name(".venv") / "Scripts" / "python.exe"
        try:
            out = subprocess.run([str(venv), __file__, "--llm-view"], capture_output=True, check=True).stdout
            return json.loads(out)
        except (OSError, subprocess.CalledProcessError, ValueError) as e:
            print(f"Uyarı: araç tanımları okunamadı ({e}). .venv kurulu mu?", file=sys.stderr)
            return {}
    result = {}
    for t in asyncio.run(server.mcp.list_tools()):
        d = t.model_dump(by_alias=True, mode="json", exclude_none=True)
        result[t.name] = {k: d[k] for k in ("name", "description", "inputSchema") if k in d}
    return result


def tools():
    """server.py'deki @tool ile işaretli fonksiyonlardan SHOWN_TOOLS'takiler + kaç kez çağrıldıkları."""
    db = sqlite3.connect(DB)
    calls = dict(db.execute("SELECT tool_name, COUNT(*) FROM audit_log GROUP BY tool_name").fetchall())
    db.close()
    result = []
    for fn in ast.parse(SERVER.read_text(encoding="utf-8")).body:
        for dec in getattr(fn, "decorator_list", []):
            if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "tool":
                write = any(k.arg == "write" and k.value.value for k in dec.keywords)
                if fn.name in SHOWN_TOOLS:
                    llm = llm_view().get(fn.name, {})
                    result.append({"name": fn.name, "write": write, "doc": llm.get("description", ""),
                                   "llm": llm, "code": SHOWN_TOOLS[fn.name]["code"],
                                   "calls": calls.get(fn.name, 0)})
    return sorted(result, key=lambda t: list(SHOWN_TOOLS).index(t["name"]))


def table_names():
    db = sqlite3.connect(DB)
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    db.close()
    return [n for n in SHOWN_TABLES if n in names]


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
    if "--llm-view" in sys.argv:  # llm_view() için yardımcı mod
        print(json.dumps(llm_view()))
        sys.exit()
    print("MCP Monitor: http://localhost:8000  (durdurmak için Ctrl+C)")
    ThreadingHTTPServer(("localhost", 8000), Handler).serve_forever()
