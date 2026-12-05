"""hr.db veritabanını sıfırdan oluşturur. Tüm tarihler bugüne göre üretilir."""
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

DB = Path(__file__).with_name("hr.db")
T = date.today()
Y = T.year


def iso(d):
    return d.isoformat()


def ago(days):
    return iso(T - timedelta(days=days))


def monday_after(d):
    """d pazartesiyse kendisi, değilse sonraki pazartesi."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


def weekday_back(n):
    """Bugünden geriye n'inci hafta içi günü."""
    d = T
    while n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return iso(d)


def bday(day, month_offset=0):
    """Doğum tarihi: month_offset=0 ise bu ay."""
    return (day, (T.month - 1 + month_offset) % 12 + 1)


SCHEMA = """
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS absences;
DROP TABLE IF EXISTS performance;
DROP TABLE IF EXISTS leaves;
DROP TABLE IF EXISTS employees;
DROP TABLE IF EXISTS departments;

CREATE TABLE departments (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE employees (
    id INTEGER PRIMARY KEY, first_name TEXT, last_name TEXT, email TEXT, title TEXT,
    department_id INTEGER REFERENCES departments(id),
    manager_id INTEGER REFERENCES employees(id),
    hire_date TEXT, birth_date TEXT, probation_end_date TEXT,
    annual_leave_days INTEGER, salary INTEGER
);
CREATE TABLE leaves (
    id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id),
    leave_type TEXT CHECK (leave_type IN ('annual', 'sick', 'unpaid')),
    start_date TEXT, end_date TEXT, status TEXT, created_at TEXT
);
CREATE TABLE performance (
    id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id),
    quarter TEXT, target REAL, actual REAL
);
CREATE TABLE absences (
    id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id),
    absence_date TEXT, reason TEXT
);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY, called_at TEXT, tool_name TEXT, arguments TEXT,
    sql_query TEXT, result TEXT, is_write INTEGER DEFAULT 0
);
"""

DEPARTMENTS = ["Software", "Human Resources", "Sales", "Finance", "Marketing"]
SW, HR, SALES, FIN, MKT = 1, 2, 3, 4, 5

burak_hire = T - timedelta(days=min(T.day - 1, 3))   # bu ay işe başladı
deniz_hire = T - timedelta(days=80)                   # deneme süresi 10 gün sonra bitiyor

# id, ad, soyad, unvan, departman, yönetici, işe giriş, (gün, ay) doğum, doğum yılı, izin hakkı, maaş
EMPLOYEES = [
    (1,  "Elif",   "Kaya",    "Engineering Manager",       SW,    None, ago(2900), bday(14, 3), 1985, 20, 145000),
    (2,  "Mehmet", "Demir",   "Senior Backend Developer",  SW,    1,    ago(1500), bday(3, 5),  1990, 14, 110000),
    (3,  "Can",    "Öztürk",  "Frontend Developer",        SW,    1,    ago(900),  bday(21, 7), 1995, 14, 85000),
    (4,  "Zeynep", "Kaya",    "DevOps Engineer",           SW,    1,    ago(1100), bday(9),     1992, 14, 95000),
    (5,  "Burak",  "Şahin",   "Junior Developer",          SW,    1,    iso(burak_hire), bday(27, 2), 2001, 14, 55000),
    (6,  "Hakan",  "Aksoy",   "HR Specialist",             HR,    None, ago(2000), bday(2, 4),  1988, 20, 75000),
    (7,  "Emre",   "Koç",     "Sales Manager",             SALES, None, ago(2600), bday(18),    1984, 20, 130000),
    (8,  "Ozan",   "Aydın",   "Sales Representative",      SALES, 7,    ago(700),  bday(11, 6), 1996, 14, 60000),
    (9,  "Deniz",  "Yıldız",  "Sales Representative",      SALES, 7,    iso(deniz_hire), bday(5, 8), 1998, 14, 58000),
    (10, "Gökhan", "Polat",   "Finance Manager",           FIN,   None, ago(3100), bday(28, 9), 1982, 20, 140000),
    (11, "Merve",  "Erdoğan", "Accountant",                FIN,   10,   ago(1300), bday(25),    1993, 14, 70000),
    (12, "Selin",  "Çelik",   "Marketing Manager",         MKT,   None, ago(1800), bday(7, 10), 1987, 20, 120000),
    (13, "Ayşe",   "Yılmaz",  "Marketing Specialist",      MKT,   12,   ago(1000), bday(16, 11), 1994, 14, 72000),
]

ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")

# Yazılım ekibinde önümüzdeki ay çakışan izinler
nm = monday_after((T.replace(day=1) + timedelta(days=32)).replace(day=1) + timedelta(days=7))
feb, mar, jul = (monday_after(date(Y, m, 1)) for m in (2, 3, 7))

# employee_id, tür, başlangıç, bitiş
LEAVES = [
    (13, "annual", ago(6), iso(T + timedelta(days=3))),                   # Ayşe şu an izinde
    (8,  "sick",   iso(T), iso(T)),                                       # Ozan bugün raporlu
    (2,  "annual", iso(mar), iso(mar + timedelta(days=3))),               # Mehmet: 4 gün kullandı
    (3,  "annual", iso(feb), iso(feb + timedelta(days=4))),               # Can: 5 + 5 = 10 gün
    (3,  "annual", iso(jul), iso(jul + timedelta(days=4))),
    (4,  "annual", iso(nm), iso(nm + timedelta(days=4))),                 # Zeynep  Pzt-Cum
    (1,  "annual", iso(nm + timedelta(days=2)), iso(nm + timedelta(days=8))),  # Elif  Çar-Sal
    (5,  "unpaid", iso(nm + timedelta(days=3)), iso(nm + timedelta(days=4))),  # Burak Per-Cum
    (12, "annual", iso(jul + timedelta(days=14)), iso(jul + timedelta(days=16))),
]

# Son 30 günde devamsızlıklar: Sales en yüksek
ABSENCES = [
    (8, 2, "Late arrival"), (8, 6, "Unexcused"), (8, 11, "Unexcused"), (8, 15, "Family matter"),
    (9, 3, "Unexcused"), (9, 9, "Transport problem"), (7, 12, "Unexcused"),
    (3, 4, "Late arrival"), (2, 14, "Unexcused"),
    (13, 18, "Family matter"), (11, 7, "Unexcused"),
]

QUARTER = f"{Y}-Q{(T.month - 1) // 3 + 1}"
# employee_id, hedef, gerçekleşen
PERFORMANCE = [
    (1, 100, 104), (2, 100, 118), (3, 100, 92), (4, 100, 101), (5, 100, 85),
    (6, 100, 97), (7, 500000, 560000), (8, 300000, 245000), (9, 300000, 330000),
    (10, 100, 99), (11, 100, 110), (12, 100, 95), (13, 100, 106),
]


def main():
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO departments VALUES (?, ?)", list(enumerate(DEPARTMENTS, 1)))
    for (eid, fn, ln, title, dep, mgr, hire, (bd, bm), by, days, salary) in EMPLOYEES:
        email = f"{fn}.{ln}@minihrm.example".translate(ASCII).lower()
        probation = iso(date.fromisoformat(hire) + timedelta(days=90))
        con.execute("INSERT INTO employees VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (eid, fn, ln, email, title, dep, mgr, hire, iso(date(by, bm, bd)), probation, days, salary))
    created = datetime.now().isoformat(timespec="seconds")
    con.executemany("INSERT INTO leaves (employee_id, leave_type, start_date, end_date, status, created_at) "
                    "VALUES (?, ?, ?, ?, 'approved', ?)", [(*l, created) for l in LEAVES])
    con.executemany("INSERT INTO absences (employee_id, absence_date, reason) VALUES (?, ?, ?)",
                    [(e, weekday_back(n), r) for e, n, r in ABSENCES])
    con.executemany("INSERT INTO performance (employee_id, quarter, target, actual) VALUES (?, ?, ?, ?)",
                    [(e, QUARTER, t, a) for e, t, a in PERFORMANCE])
    con.commit()
    con.close()
    print(f"hr.db hazır ({T}): {len(EMPLOYEES)} çalışan, {len(LEAVES)} izin, çeyrek {QUARTER}")


if __name__ == "__main__":
    main()
