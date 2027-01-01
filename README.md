<p align="center">
  <img src="static/img/brand-icon-orange.png" alt="DataBrew logo" width="72" />
</p>

<h1 align="center">DataBrew</h1>

<p align="center">
  <strong>Messy sales exports in, clear dashboards out.</strong><br/>
  A multi-tenant analytics platform for businesses that sell across many branches, tills and delivery apps.
</p>

<p align="center">
  <a href="https://github.com/Nevvyboi/DataBrew/actions/workflows/ci.yml"><img src="https://github.com/Nevvyboi/DataBrew/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/Django-5.2-092E20?logo=django" alt="Django 5.2" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License" /></a>
</p>

<p align="center">
  <img src="static/img/screenshots/05-dashboard-overview.png" alt="Client dashboard with revenue trend, top products, categories and branches" width="100%" />
</p>

> **Project status.** DataBrew is a finished portfolio project. It is no longer hosted or sold, and it is shared
> here to read, run and learn from. The demo client, its branches and people, and every sales figure in the
> sample data and screenshots are invented. The landing and legal pages are copy written for the original service.

## The problem

A restaurant group with eight branches gets its sales from several places: a till system, a delivery app, a
catering spreadsheet. Each one names the same product differently ("Castle Lager 340", "CASTLE 340ML NRB"),
uses its own columns, and may or may not include VAT. Nobody can answer "what sold best last month?" without a
day of spreadsheet work.

DataBrew takes those files, works out which rows mean the same product and the same branch, and gives each
client a private dashboard.

## How it works

```mermaid
flowchart LR
    A[CSV, TSV or Excel file] --> B[RawRecord<br/>kept exactly as sent]
    B --> C[StagingRecord<br/>columns matched, VAT worked out]
    C --> D{Product known?}
    D -- yes --> E[AnalyticsRecord]
    D -- no --> F[Matching engine<br/>suggests, a person confirms]
    F --> E
    E --> G[(Star schema<br/>FactSale + dimensions)]
    G --> H[Client dashboard]
    G --> I[REST API]
    G --> J[Exports]
```

- **Nothing is lost.** The original rows are kept, so any import can be reviewed or redone.
- **The matching engine learns.** It tries the barcode first, then combines name similarity, pack size, brand and
  earlier decisions into one score. Confident matches pass; the rest wait for a person.
- **One decision, every branch.** Once a name is mapped, all later imports use it.
- **Clients only see their own data.** Every row belongs to a tenant, and the middleware, the views and the
  database managers each check it.

## A look inside

<table>
  <tr>
    <td width="50%"><strong>Branches on a map</strong><br/><img src="static/img/screenshots/13-client-locations.png" alt="Map of South Africa with branches and their revenue" /></td>
    <td width="50%"><strong>Product catalogue</strong><br/><img src="static/img/screenshots/09-dashboard-catalog.png" alt="Product cards with revenue and units sold" /></td>
  </tr>
  <tr>
    <td><strong>Imports</strong><br/><img src="static/img/screenshots/18-imports.png" alt="List of data sources and their last import" /></td>
    <td><strong>Product mapping</strong><br/><img src="static/img/screenshots/19-mapping.png" alt="Mapping coverage for each source" /></td>
  </tr>
  <tr>
    <td><strong>Matching engine</strong><br/><img src="static/img/screenshots/29-ml-models.png" alt="Matching steps, signal weights and thresholds" /></td>
    <td><strong>Exports</strong><br/><img src="static/img/screenshots/14-client-exports.png" alt="Export builder with format, dates and columns" /></td>
  </tr>
  <tr>
    <td><strong>Delivery dashboard</strong><br/><img src="static/img/screenshots/15-delivery-dashboard.png" alt="Which client sent data in which month" /></td>
    <td><strong>Live database schema</strong><br/><img src="static/img/screenshots/22-database-schema.png" alt="Every table with row counts and links" /></td>
  </tr>
</table>

## Run it yourself

You need Python 3.12, PostgreSQL 16 and `libmagic` (`brew install libmagic`, or `apt install libmagic1`).
Redis is optional.

```bash
git clone https://github.com/Nevvyboi/DataBrew.git
cd DataBrew
python3.12 -m venv venv && source venv/bin/activate    # Windows: venv\Scripts\activate
pip install -r requirements.txt

createuser databrew_user --pwprompt
createdb -O databrew_user databrew

cp .env.example .env
```

In `.env`, set these three values:

| Setting | Value |
|---|---|
| `DB_PASSWORD` | the password you just chose |
| `SECRET_KEY` | the output of `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `REDIS_URL` | leave it empty, so the database is used as the cache |

Then create the tables, load about a year of invented sales, and start it:

```bash
python manage.py migrate
python manage.py createcachetable
python manage.py generate_sample_data
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in as the demo client: `demo@flamebird.co.za` with the password `demo1234`.
This account exists only in the sample data, so don't load the sample data on a public server.

To see the staff side (imports, mapping, delivery, system pages), make an admin with
`python manage.py createsuperuser`. There are small files to import in [`sample_data/`](sample_data/).

## Tests

```bash
python manage.py test
ruff check .
```

More than 230 tests cover tenant isolation, the matching engine, VAT, the import pipeline, permissions and security. One test
fills the database with hostile names, then opens the staff and client pages to confirm that none of them runs.
Every push also runs the tests, the linter and a migrations check on GitHub Actions.

## REST API

Signed-in users read their own tenant's data under `/api/v1/`, with rate limits.

| Endpoint | Returns |
|---|---|
| `GET /api/v1/kpis/?start=YYYY-MM-DD&end=YYYY-MM-DD` | Key figures for a period |
| `GET /api/v1/snapshots/` | Revenue, volume and cost for each period |
| `GET /api/v1/products/` | The product catalogue |
| `GET /api/v1/locations/` | Branches |
| `GET /api/v1/sources/` | Data sources |

## Security

- Passwords are hashed with Argon2. Five wrong tries lock that visitor out for an hour, without locking out anyone else.
- Names from imported files are always shown as text, never run as code.
- Uploads are checked by their real contents, not only their file name.
- Session and CSRF cookies are restricted, and HTTPS is enforced in production.
- Sign-ins, password changes and imports go into an audit log.
- No secrets live in this repository. They come from `.env`, which Git ignores.

Found a problem? Please [report it privately](https://github.com/Nevvyboi/DataBrew/security/advisories/new).

## Where things are

| Folder | What it does |
|---|---|
| `apps/accounts` | Users, tenants, six roles, onboarding, audit log |
| `apps/ingestion` | Uploads, column matching, checks for duplicates and odd values |
| `apps/mapping` | Product catalogue, branches and the matching engine |
| `apps/pipeline` | The steps from raw rows to finished records |
| `apps/dashboards` | Star schema, client portal, forecasts, sharing, exports |
| `apps/delivery` | Staff view of who sent data and when |
| `apps/operations` | Settings, schema viewer, system health |
| `apps/notifications` | Alert rules and messages |
| `apps/analytics` | Traffic and usage figures |
| `apps/api` | The REST API |
| `apps/sharing` | Sources shared between tenants |
| `config`, `templates`, `static`, `locale` | Settings, pages, styles and scripts, French and Italian |

**Built with** Django, Django REST Framework, PostgreSQL, Redis, HTMX, Alpine.js, Chart.js, Leaflet, pandas and
RapidFuzz. The JavaScript libraries are kept in `static/`, so there is no front-end build step.

## Deploying

`scripts/deploy.sh` sets up Docker, Nginx and a Let's Encrypt certificate on a fresh Linux server. Read it first,
put the project in `/opt/databrew`, then run it with your own domain:

```bash
sudo DOMAIN=analytics.example.com ADMIN_EMAIL=you@example.com bash scripts/deploy.sh
```

## Licence

[MIT](LICENSE). Made in South Africa.
