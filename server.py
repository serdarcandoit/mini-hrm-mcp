"""Mini HRM MCP server: SQLite üzerinde küçük bir İK asistanı (stdio).

Not: stdio kullanıldığı için stdout'a asla print yapılmaz.
"""
import functools
import inspect
import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server
    from mcp.server.fastmcp.exceptions import ToolError

DB = Path(__file__).with_name("hr.db")
mcp = Server("mini-hrm")


def tr_lower(s):
    """Türkçe uyumlu küçük harf: 'AYŞE' / 'Ayşe' -> 'ayşe', 'IŞIK' -> 'ışık'."""
    return None if s is None else s.replace("I", "ı").replace("İ", "i").lower()


db = sqlite3.connect(DB, check_same_thread=False)
db.row_factory = sqlite3.Row
db.create_function("tr_lower", 1, tr_lower, deterministic=True)

_sql = []  # o anki araç çağrısında çalışan SQL'ler (audit_log için)


def run(sql, params=()):
    """SQL çalıştırır, sonucu dict listesi olarak döner ve SQL'i audit için not eder."""
    sql = inspect.cleandoc(sql)
    _sql.append(sql + (f"\n-- params: {list(params)}" if params else ""))
    cur = db.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def tool(write=False):
    """@mcp.tool() + audit_log kaydı (parametreler, SQL, sonuç, yazma mı)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            _sql.clear()
            call = inspect.signature(fn).bind(*args, **kwargs)
            call.apply_defaults()
            error = None
            try:
                result = fn(*args, **kwargs)
            except Exception as e:
                error, result = e, {"error": str(e)}
            db.execute(
                "INSERT INTO audit_log (called_at, tool_name, arguments, sql_query, result, is_write) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (datetime.now().isoformat(timespec="seconds"), fn.__name__,
                 json.dumps(call.arguments, ensure_ascii=False), "\n\n".join(_sql),
                 json.dumps(result, ensure_ascii=False, default=str), int(write)))
            db.commit()
            if error:
                raise error
            return result
        return mcp.tool()(wrapper)
    return deco


# ---------- yardımcılar ----------

def today():
    return date.today()


def parse(d):
    return date.fromisoformat(d) if d else today()


def workdays(start, end):
    """İki tarih arasındaki (dahil) hafta içi gün sayısı."""
    s, e = parse(start), parse(end)
    return sum((s + timedelta(i)).weekday() < 5 for i in range((e - s).days + 1))


def next_workday(d):
    """Verilen günden sonraki ilk hafta içi gün (izinden dönüş günü)."""
    d = parse(d) + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


def find_one(name):
    """İsimle tek bir çalışan bulur; bulunamazsa ya da birden fazla eşleşirse hata verir."""
    q = tr_lower(name.strip())
    rows = run("""
        SELECT id, first_name || ' ' || last_name AS name FROM employees
        WHERE tr_lower(first_name || ' ' || last_name) = ?
           OR tr_lower(first_name) = ? OR tr_lower(last_name) = ?""", (q, q, q))
    if not rows:
        rows = run("""
            SELECT id, first_name || ' ' || last_name AS name FROM employees
            WHERE tr_lower(first_name || ' ' || last_name) LIKE ?""", (f"%{q}%",))
    if not rows:
        raise ToolError(f"'{name}' adında çalışan bulunamadı.")
    if len(rows) > 1:
        options = ", ".join(r["name"] for r in rows)
        raise ToolError(f"'{name}' birden fazla çalışanla eşleşti: {options}. Lütfen tam adı belirtin.")
    return rows[0]


def balance(emp_id, year):
    """Yıllık izin hakkı, kullanılan (onaylı, hafta içi) ve kalan gün."""
    entitled = run("SELECT annual_leave_days FROM employees WHERE id = ?", (emp_id,))[0]["annual_leave_days"]
    y0, y1 = f"{year}-01-01", f"{year}-12-31"
    leaves = run("""
        SELECT start_date, end_date FROM leaves
        WHERE employee_id = ? AND leave_type = 'annual' AND status = 'approved'
          AND start_date <= ? AND end_date >= ?""", (emp_id, y1, y0))
    used = sum(workdays(max(l["start_date"], y0), min(l["end_date"], y1)) for l in leaves)
    return {"year": year, "entitled": entitled, "used": used, "remaining": entitled - used}


# ---------- araçlar ----------

@tool()
def find_employees(department: str = "", name: str = "") -> list[dict]:
    """Çalışanları departmana ve/veya isme göre listeler.

    department: Software, Human Resources, Sales, Finance, Marketing (boş = hepsi).
    name: isim veya isim parçası (boş = hepsi). Büyük/küçük harf ve Türkçe karakter duyarlı değildir.
    """
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, e.title, d.name AS department, e.email
        FROM employees e JOIN departments d ON d.id = e.department_id
        WHERE (? = '' OR tr_lower(d.name) LIKE ?)
          AND (? = '' OR tr_lower(e.first_name || ' ' || e.last_name) LIKE ?)
        ORDER BY d.name, name""",
        (department, f"%{tr_lower(department)}%", name, f"%{tr_lower(name)}%"))


@tool()
def get_employee(name: str) -> dict:
    """Bir çalışanın unvanını, departmanını, yöneticisini, e-postasını ve işe giriş tarihini döner."""
    emp = find_one(name)
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, e.title, d.name AS department,
               m.first_name || ' ' || m.last_name AS manager, e.email, e.hire_date
        FROM employees e
        JOIN departments d ON d.id = e.department_id
        LEFT JOIN employees m ON m.id = e.manager_id
        WHERE e.id = ?""", (emp["id"],))[0]


@tool()
def new_hires(month: str = "") -> list[dict]:
    """Belirtilen ayda işe başlayan çalışanlar. month: 'YYYY-MM' (boş = bu ay)."""
    month = month or today().strftime("%Y-%m")
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, e.title, d.name AS department, e.hire_date
        FROM employees e JOIN departments d ON d.id = e.department_id
        WHERE strftime('%Y-%m', e.hire_date) = ?
        ORDER BY e.hire_date""", (month,))


@tool()
def birthdays(month: int = 0) -> list[dict]:
    """Belirtilen ayda doğum günü olan çalışanlar (doğum yılı gösterilmez). month: 1-12 (0 = bu ay)."""
    month = month or today().month
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, d.name AS department,
               strftime('%d.%m', e.birth_date) AS birthday
        FROM employees e JOIN departments d ON d.id = e.department_id
        WHERE CAST(strftime('%m', e.birth_date) AS INTEGER) = ?
        ORDER BY strftime('%d', e.birth_date)""", (month,))


@tool()
def probation_ending(within_days: int = 14) -> list[dict]:
    """Deneme süresi önümüzdeki `within_days` gün içinde bitecek çalışanlar."""
    t = today()
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, e.title, d.name AS department,
               e.hire_date, e.probation_end_date,
               CAST(julianday(e.probation_end_date) - julianday(?) AS INTEGER) AS days_left
        FROM employees e JOIN departments d ON d.id = e.department_id
        WHERE e.probation_end_date BETWEEN ? AND ?
        ORDER BY e.probation_end_date""",
        (t.isoformat(), t.isoformat(), (t + timedelta(days=within_days)).isoformat()))


@tool()
def get_leave_status(name: str) -> dict:
    """Çalışan şu an izinde mi, hangi gün işe dönecek ve yaklaşan onaylı izinleri neler."""
    emp, t = find_one(name), today().isoformat()
    current = run("""
        SELECT leave_type, start_date, end_date FROM leaves
        WHERE employee_id = ? AND status = 'approved' AND start_date <= ? AND end_date >= ?""",
        (emp["id"], t, t))
    upcoming = run("""
        SELECT leave_type, start_date, end_date FROM leaves
        WHERE employee_id = ? AND status = 'approved' AND start_date > ?
        ORDER BY start_date""", (emp["id"], t))
    status = {"name": emp["name"], "today": t, "on_leave": bool(current)}
    if current:
        status |= current[0] | {"return_date": next_workday(current[0]["end_date"])}
    return status | {"upcoming_leaves": upcoming}


@tool()
def who_is_on_leave(day: str = "") -> list[dict]:
    """Belirtilen gün izinli/raporlu olan çalışanlar. day: 'YYYY-MM-DD' (boş = bugün)."""
    day = parse(day).isoformat()
    rows = run("""
        SELECT e.first_name || ' ' || e.last_name AS name, d.name AS department,
               l.leave_type, l.start_date, l.end_date
        FROM leaves l
        JOIN employees e ON e.id = l.employee_id
        JOIN departments d ON d.id = e.department_id
        WHERE l.status = 'approved' AND l.start_date <= ? AND l.end_date >= ?
        ORDER BY d.name""", (day, day))
    return [r | {"return_date": next_workday(r["end_date"])} for r in rows]


@tool()
def get_leave_balance(name: str, year: int = 0) -> dict:
    """Yıllık izin bakiyesi: hak edilen, kullanılan ve kalan gün (sadece hafta içi sayılır). year: 0 = bu yıl."""
    emp = find_one(name)
    return {"name": emp["name"]} | balance(emp["id"], year or today().year)


@tool(write=True)
def create_leave_request(name: str, start_date: str, end_date: str, leave_type: str = "annual") -> dict:
    """Yeni izin kaydı oluşturur (veritabanına YAZAN tek araç).

    Tarihler 'YYYY-MM-DD'. leave_type: annual, sick veya unpaid.
    Yıllık izin bakiyesi yetmezse ya da mevcut bir izinle çakışırsa talep reddedilir.
    """
    emp = find_one(name)
    if leave_type not in ("annual", "sick", "unpaid"):
        raise ToolError("leave_type annual, sick veya unpaid olmalı.")
    start_date, end_date = parse(start_date).isoformat(), parse(end_date).isoformat()
    days = workdays(start_date, end_date)
    if days == 0:
        return {"status": "rejected", "reason": "Seçilen aralıkta hiç iş günü yok."}

    clash = run("""
        SELECT leave_type, start_date, end_date FROM leaves
        WHERE employee_id = ? AND status = 'approved' AND start_date <= ? AND end_date >= ?""",
        (emp["id"], end_date, start_date))
    if clash:
        return {"status": "rejected", "reason": "Mevcut bir izinle çakışıyor.", "existing_leave": clash[0]}

    if leave_type == "annual":
        bal = balance(emp["id"], int(start_date[:4]))
        if days > bal["remaining"]:
            return {"status": "rejected", "workdays_requested": days, "remaining": bal["remaining"],
                    "reason": f"Yetersiz bakiye: {days} iş günü istendi, {bal['remaining']} gün kaldı."}

    run("""
        INSERT INTO leaves (employee_id, leave_type, start_date, end_date, status, created_at)
        VALUES (?, ?, ?, ?, 'approved', ?)""",
        (emp["id"], leave_type, start_date, end_date, datetime.now().isoformat(timespec="seconds")))
    db.commit()
    result = {"status": "approved", "name": emp["name"], "leave_type": leave_type,
              "start_date": start_date, "end_date": end_date, "workdays": days,
              "return_date": next_workday(end_date)}
    if leave_type == "annual":
        result["remaining_after"] = balance(emp["id"], int(start_date[:4]))["remaining"]
    return result


@tool()
def team_leave_overview(department: str, start_date: str, end_date: str) -> dict:
    """Bir departmanda verilen tarih aralığında kimlerin izinde olduğu, ekip büyüklüğü
    ve aynı gün en fazla kaç kişinin izinde olduğu (çakışma kontrolü için)."""
    size = run("""
        SELECT d.name AS department, COUNT(e.id) AS team_size
        FROM departments d LEFT JOIN employees e ON e.department_id = d.id
        WHERE tr_lower(d.name) LIKE ? GROUP BY d.id""", (f"%{tr_lower(department)}%",))
    if not size:
        raise ToolError(f"'{department}' departmanı bulunamadı.")
    leaves = run("""
        SELECT e.first_name || ' ' || e.last_name AS name, l.leave_type, l.start_date, l.end_date
        FROM leaves l
        JOIN employees e ON e.id = l.employee_id
        JOIN departments d ON d.id = e.department_id
        WHERE d.name = ? AND l.status = 'approved' AND l.start_date <= ? AND l.end_date >= ?
        ORDER BY l.start_date""", (size[0]["department"], end_date, start_date))
    busiest, peak = None, 0
    d, end = parse(start_date), parse(end_date)
    while d <= end:
        n = sum(l["start_date"] <= d.isoformat() <= l["end_date"] for l in leaves)
        if d.weekday() < 5 and n > peak:
            busiest, peak = d.isoformat(), n
        d += timedelta(days=1)
    return size[0] | {"people_on_leave": len({l["name"] for l in leaves}),
                      "max_same_day": peak, "busiest_day": busiest, "leaves": leaves}


@tool()
def department_report(last_days: int = 30) -> list[dict]:
    """Son `last_days` gün için departman bazında devamsızlık oranı
    (devamsızlık günü / (kişi sayısı x iş günü)), en yüksekten en düşüğe."""
    end = today()
    start = end - timedelta(days=last_days)
    rows = run("""
        SELECT d.name AS department, COUNT(DISTINCT e.id) AS headcount, COUNT(a.id) AS absence_days
        FROM departments d
        LEFT JOIN employees e ON e.department_id = d.id
        LEFT JOIN absences a ON a.employee_id = e.id AND a.absence_date BETWEEN ? AND ?
        GROUP BY d.id""", (start.isoformat(), end.isoformat()))
    wd = workdays(start.isoformat(), end.isoformat())
    for r in rows:
        r["absence_rate_pct"] = round(100 * r["absence_days"] / (r["headcount"] * wd), 1) if r["headcount"] else 0
    return sorted(rows, key=lambda r: r["absence_rate_pct"], reverse=True)


@tool()
def performance_summary(quarter: str = "", only_exceeded_target: bool = False) -> list[dict]:
    """Çeyrek bazında hedef / gerçekleşen karşılaştırması. quarter: 'YYYY-QN' (boş = bu çeyrek).
    only_exceeded_target=True ise sadece hedefi aşanlar."""
    t = today()
    quarter = quarter or f"{t.year}-Q{(t.month - 1) // 3 + 1}"
    return run("""
        SELECT e.first_name || ' ' || e.last_name AS name, d.name AS department,
               p.target, p.actual, ROUND(100.0 * p.actual / p.target, 1) AS achievement_pct
        FROM performance p
        JOIN employees e ON e.id = p.employee_id
        JOIN departments d ON d.id = e.department_id
        WHERE p.quarter = ? AND (? = 0 OR p.actual > p.target)
        ORDER BY achievement_pct DESC""", (quarter, int(only_exceeded_target)))


if __name__ == "__main__":
    mcp.run()
