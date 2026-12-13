# Building charge management

A Persian, server-rendered Django application for one building manager. See [the English specification](PROJECT.md) and [the Persian PDF](output/pdf/PROJECT-fa.pdf).

## Local setup

Use Python 3.11 or later with SQLite support. From the project directory:

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py migrate
python manage.py test
```

The PDF export uses Pango and an installed Persian-capable font. On Debian or Ubuntu, install
`libpango-1.0-0`, `libpangoft2-1.0-0`, `libharfbuzz-subset0`, and `fonts-noto-core` on the application host.

Set these environment variables in the process running the application:

| Variable | Value |
| --- | --- |
| MANAGER_PHONE | The manager's Iranian mobile number in 09xxxxxxxxx format |
| KAVENEGAR_API_KEY | Kavenegar API credential |
| KAVENEGAR_TEMPLATE | Approved verification template with the OTP token |

Run `python manage.py runserver` and open http://127.0.0.1:8000/. Sign in, choose the starting month, add each unit and its opening balance, then confirm the shared monthly charge. Enter Solar Hijri months as YYYY/MM and bank dates as YYYY/MM/DD. Persian digits are accepted. To correct an opening balance, select the unit number in the report.

## Verification

`DJANGO_DEBUG=1 python manage.py test` uses an isolated database and substitutes the SMS transport. The Unit 4 test signs in, enters the opening balance and charge, records a pending deposit, confirms it in Aban, reads the copyable Mehr statement and checks the next month's opening credit. Tests never send an SMS or create sample records in the live ledger.

## Server configuration

Serve `building.wsgi:application` with a production WSGI server behind HTTPS. Leave DJANGO_DEBUG unset, configure a strong random DJANGO_SECRET_KEY and set DJANGO_ALLOWED_HOSTS to your comma-separated hostnames. Collect static files with `python manage.py collectstatic` and serve the resulting .static directory under /static/. Run migrations before starting the application.

Set LEDGER_DB to a SQLite file on a writable persistent disk and back it up regularly. By default the database is ledger.sqlite3 in the project directory. Keep SMS credentials and the Django secret in the server's environment. Code delivery requires an active Kavenegar account and template.
