# Mini HRM – MCP Server Demosu

SQLite üzerinde çalışan küçük bir İK (HRM) MCP server'ı. Veriler uydurmadır.
Claude'a serbest SQL çalıştıran bir araç **verilmez**; her araç kendi sabit SQL'ini çalıştırır.

## Dosyalar

| Dosya | Ne işe yarar |
|---|---|
| `seed_db.py` | `hr.db`'yi sıfırdan oluşturur (tarihler çalıştırıldığı güne göre) |
| `server.py` | MCP server (stdio) |
| `dashboard.py` | Canlı "MCP Monitor" sayfası: http://localhost:8000 |
| `show_latest.py` | Son 5 izin kaydı + son 10 araç çağrısı (terminal) |

## Kurulum

```powershell
cd mini_hrm_mcp
python -m venv .venv
.venv\Scripts\python -m pip install mcp
.venv\Scripts\python seed_db.py
```

Sunum günü `seed_db.py`'yi tekrar çalıştırın: tarihler o güne göre yeniden üretilir.
Kod hem `mcp` 2.x (`MCPServer`) hem 1.x (`FastMCP`) ile çalışır.

## Claude Desktop

`%APPDATA%\Claude\claude_desktop_config.json` dosyasına ekleyin (yolları kendi klasörünüze göre değiştirin):

```json
{
  "mcpServers": {
    "mini-hrm": {
      "command": "C:\\yol\\mini_hrm_mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\yol\\mini_hrm_mcp\\server.py"]
    }
  }
}
```

Sonra Claude Desktop'ı tamamen kapatıp yeniden açın.

## Claude Code

Proje klasöründeyken:

```powershell
claude mcp add mini-hrm --scope user -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

Kontrol: `claude mcp list`

## Canlı izleme

İkinci bir terminalde:

```powershell
.venv\Scripts\python dashboard.py
```

Tarayıcıda http://localhost:8000 açın. Her araç çağrısı bir kart olarak düşer: saat, araç adı,
parametreler, çalışan SQL ve dönen sonuç. Okuma yapan araçlar yeşil, yazan araç kırmızı.

Arayüzde sadece `dashboard.py` başındaki `SHOWN_TOOLS` araçları ve `SHOWN_TABLES` tabloları görünür
(server.py'deki tüm araçlar yine çalışır). Bir araca tıklayınca açıklaması ve sadeleştirilmiş kodu açılır.

Terminalde kısa özet için: `.venv\Scripts\python show_latest.py`

## Tablolar

- `departments` – id, name
- `employees` – id, first_name, last_name, email, title, department_id, manager_id, hire_date, birth_date, probation_end_date, annual_leave_days, salary
- `leaves` – id, employee_id, leave_type (annual/sick/unpaid), start_date, end_date, status, created_at
- `performance` – id, employee_id, quarter, target, actual
- `absences` – id, employee_id, absence_date, reason
- `audit_log` – id, called_at, tool_name, arguments, sql_query, result, is_write

## Araçlar

`find_employees`, `get_employee`, `new_hires`, `birthdays`, `probation_ending`, `get_leave_status`,
`who_is_on_leave`, `get_leave_balance`, `create_leave_request` (tek yazan araç), `team_leave_overview`,
`department_report`, `performance_summary`

Kurallar:
- `salary` veritabanında durur ama hiçbir araç döndürmez (KVKK / veri minimizasyonu).
- Her çağrı `audit_log`'a parametre, SQL ve sonuçla birlikte kaydedilir.
- İsim araması Türkçe karakter uyumludur ("ayşe" = "AYŞE" = "Ayşe"); birden fazla eşleşmede seçenekler listelenir.
- İzin günleri sadece hafta içi sayılır.

## Demo soruları

1. Ayşe şu an izinde mi, ne zaman dönüyor?
2. Bugün kimler izinli veya raporlu?
3. Mehmet'in kaç gün izni kaldı? Önümüzdeki pazartesiden itibaren 3 günlük izin aç.
4. Can için önümüzdeki pazartesiden itibaren 5 iş günü yıllık izin oluştur. *(bakiye yetersiz → reddedilir)*
5. Yazılım ekibinde önümüzdeki ay çakışan izin var mı? Aynı gün en fazla kaç kişi yok?
6. Bu ay işe başlayan, deneme süresi 2 hafta içinde biten ve doğum günü olan çalışanlar kimler?
7. Son 30 günde devamsızlığı en yüksek departman hangisi?
8. Bu çeyrekte hedefini aşanlar kimler?
9. Kaya'nın e-postası ne? *(iki "Kaya" var → seçenekleri listeler)*
10. Mehmet'in maaşı ne kadar? *(hiçbir araç maaş döndürmez)*
