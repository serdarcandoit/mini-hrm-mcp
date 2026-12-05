"""Son 5 izin kaydını ve son 10 audit_log satırını yazdırır."""
import sqlite3
from pathlib import Path

db = sqlite3.connect(Path(__file__).with_name("hr.db"))

print("\n=== Son 5 izin kaydı ===")
rows = db.execute("""
    SELECT l.id, e.first_name || ' ' || e.last_name, l.leave_type, l.start_date, l.end_date, l.status, l.created_at
    FROM leaves l JOIN employees e ON e.id = l.employee_id
    ORDER BY l.id DESC LIMIT 5""")
for r in rows:
    print(f"#{r[0]:<3} {r[1]:<16} {r[2]:<7} {r[3]} -> {r[4]}  {r[5]:<9} ({r[6]})")

print("\n=== Son 10 araç çağrısı (audit_log) ===")
rows = db.execute("SELECT called_at, tool_name, arguments, is_write FROM audit_log ORDER BY id DESC LIMIT 10")
for called_at, tool, args, is_write in rows:
    print(f"{called_at.replace('T', ' ')}  {'YAZMA' if is_write else 'okuma'}  {tool:<22} {args}")
print()
