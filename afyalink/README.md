# AfyaLink Backend

A working backend prototype for a USSD-based diabetes support platform for
Community Health Promoters (CHPs) in Kenya. Built to match the architecture
agreed on: **rules-based advice engine as the safety-critical core**, with a
supplementary ML risk score and a timing-only insulin reminder system.

## What's included

- **USSD webhook** (`/ussd`) — registration + check-in flows, compatible with
  Africa's Talking's request format. (Included so the backend is runnable
  end-to-end on its own — if your USSD front-end is already deployed
  separately, point it at the `process_reading()` / registration logic
  instead, or call this same webhook.)
- **Rules-based advice engine** (`app/advice_engine.py`) — classifies glucose
  and BP into bands, looks up a pre-approved template. Deterministic and
  auditable — no AI runs live here.
- **ML risk-scoring model** (`train_ml_model.py`, `app/ml_risk.py`) — a
  Gradient Boosting classifier trained on the public Pima Indians Diabetes
  dataset. Outputs a supplementary Low/Moderate/High risk tier that becomes
  ONE INPUT to the advice engine's template lookup — it never writes advice
  text itself.
- **Insulin reminder scheduler** (`app/main.py` — `send_insulin_reminders`) —
  sends a scheduled SMS reminder to Type 1 patients at their doctor-prescribed
  times. **Never includes a dose amount** — the schema stores the prescribed
  dose for record-keeping only.
- **SMS dispatch** (`app/sms.py`) — wraps Africa's Talking's SMS API, runs in
  mock mode (prints instead of sending) until you add real credentials.
- **Available-food advice** — users can report foods they currently have during
  a check-in. The backend matches them against the reviewed local-food catalog
  and adds deterministic take/limit guidance to the reading SMS.
- **Admin food catalog API** (`app/main.py`) — regional food listing plus
  create/update/delete operations with a medical-personnel audit trail.
- **Reading-type thresholds** — fasting, post-meal, and random readings use
  `glucose_thresholds` rows seeded as `pending_review` drafts. These numbers
  are not clinically confirmed.
- **Clinician patient reports** — `/admin/patients` and
  `/admin/patients/{id}/report` provide a data summary only; the plan endpoint
  stores what a doctor entered and never generates treatment or dose advice.
- **Seed data** (`seed_data.py`) — starter local-food and advice-template
  content for a few food zones (Rift Valley, Nyanza, Coast, generic fallback).

## ⚠️ Before this touches a real patient

- **Every `advice_templates` entry is placeholder/demo content** written for
  illustration, not clinically reviewed. A nutritionist/clinician familiar
  with Kenyan dietary guidance for diabetes must review and approve real
  content before deployment. See `seed_data.py`.
- **The ML model is trained on a public, non-Kenyan dataset** (Pima Indians
  Diabetes, USA, 1988). Its risk tiers are illustrative for this prototype/
  hackathon, not clinically validated. Retrain on real, consented Kenyan
  patient data once available — `train_ml_model.py` is written so this is a
  drop-in swap of the CSV, not a rewrite.
- The Pima model uses the dataset's glucose test and is not validated for every
  reading context. Risk is experimental and highest-confidence only for
  `post_meal`; fasting and random readings are labeled lower confidence. It
  must not guide insulin dosing.
- Draft glucose bands are informed by ADA Standards of Care (hypoglycemia
  thresholds and commonly used fasting/post-meal targets) and WHO diabetes
  guidance. The source documents do not define every `Elevated`, `High`, or
  `Critical_High` boundary used here; local protocols, pregnancy, age,
  medicines, and comorbidities may require different thresholds. A clinician
  must verify every seeded row before use. References:
  [ADA Standards of Care](https://diabetesjournals.org/care/issue/49/Supplement_1)
  and [WHO diabetes guidance](https://www.who.int/health-topics/diabetes).
- **Insulin dosage is never calculated or suggested anywhere in this system.**
  `InsulinSchedule.prescribed_dose_note` stores what a doctor already
  prescribed, for record-keeping only — the automated reminder message is a
  fixed, hardcoded string that never includes an amount. Keep this boundary
  if you extend the system.

## Setup

```bash
pip install -r requirements.txt

# Train the ML risk model (creates model/risk_model.joblib)
python3 train_ml_model.py

# Seed the database with starter food/advice content
python3 seed_data.py

# Run the server
uvicorn app.main:app --reload --port 8000
```

Visit `http://localhost:8000/docs` for the auto-generated API docs, or
`http://localhost:8000/health` to confirm it's running.

## Admin food catalog API

The frontend dashboard can load the reviewed food catalog grouped by region:

```http
GET /admin/foods
X-Medical-Personnel-ID: clinician-42
```

Medical personnel can add, edit, and remove catalog entries with the same
header. Every change is recorded in `food_audit_log`, including the staff ID,
action, timestamp, and before/after values:

```json
{
  "food_zone": "nyanza",
  "category": "vegetable",
  "local_name": "Sukuma wiki",
  "language": "en",
  "glycemic_note": "Low carbohydrate vegetable"
}
```

Use `POST`, `PUT /admin/foods/{id}`, and `DELETE /admin/foods/{id}` for
catalog changes, and `GET /admin/food-audit` for the review history. The
header currently provides staff attribution for this prototype; production
deployment must replace it with authenticated accounts and role-based access
control before exposing these routes.

## Clinician patient report API

All patient endpoints require `X-Medical-Personnel-ID`. Patient list phone
numbers are masked; the report contains the full number and records report
generation in `patient_audit_log`:

```http
GET /admin/patients?search=nyanza
GET /admin/patients/42/report
POST /admin/patients/42/plan
```

The plan accepts `insulin_schedule_note`, `scheduled_reminder_times`, and
`diet_notes`. These are stored clinician entries; the service never creates a
dose or treatment recommendation. This repository is backend-only; a separate
dashboard should use these typed contracts for its Patients list/report view,
charts, printable export, loading/error/empty states, and prototype-auth label.

## Connecting to Africa's Talking

1. Expose your local server to the internet for testing (e.g. `ngrok http 8000`
   or pagekite, as you've already set up).
2. Point your AT sandbox's Callback URL at `https://<your-tunnel>/ussd`.
3. Dial your service code (e.g. `*384*45380#`) in the AT USSD simulator.

For **real SMS sending** (not mock mode), set environment variables:
```bash
export AT_USERNAME="your_at_username"
export AT_API_KEY="your_at_api_key"
```
and install the SDK: `pip install africastalking`. Without these set, SMS
sends print to the console instead — useful for development without burning
SMS credits.

## Testing without a phone

You can exercise the full pipeline directly in Python:

```python
from app.database import SessionLocal
from app import models
from app.main import process_reading

db = SessionLocal()
patient = db.query(models.Patient).first()  # or create one
result = process_reading(db, patient, glucose=145, systolic=130, diastolic=85)
print(result["advice"]["message"])
```

Food-aware readings accept a comma-separated string or a list:

```python
result = process_reading(
  db, patient, glucose=145, systolic=130, diastolic=85,
  available_foods="beans, sukuma wiki, ugali",
)
print(result["advice"]["food_advice"]["message"])
```

Or use the FastAPI TestClient to simulate raw USSD requests — see the
docstring examples in `app/main.py`.

## Moving to Postgres

The default is SQLite (`afyalink.db`) for zero-config local running. To use
Postgres with Docker Compose, the backend connects to the `db` service by its
Compose service name. Do not use `localhost` as the database host inside the
backend container. Compose builds the URL from `POSTGRES_USER`,
`POSTGRES_PASSWORD`, and `POSTGRES_DB`; to override it, set `DATABASE_URL` to a
Postgres URL whose host is `db`:
```bash
export DATABASE_URL="postgresql+psycopg://user:pass@db:5432/afyalink"
```
The SQLAlchemy models in `app/models.py` are compatible with both.

## What's stubbed / needs real integration before production

- **Urgent CHP alerts** currently just log a warning (`logger.warning(...)` in
  `process_reading()`). Wire this to an actual notification channel (SMS to
  the CHP, a call-task queue, etc).
- **Consent capture** is set to `True` by default in the demo registration
  flow — replace with an actual verbal-consent confirmation step.
- **Encryption at rest** for phone numbers/health data is noted in the schema
  comments but not implemented in this prototype — add field-level encryption
  or database-level encryption before handling real patient data.
- **Webhook authentication** (verifying requests actually come from Africa's
  Talking) isn't implemented — add signature/IP validation before going live.
- **County list** in `app/main.py` (`COUNTIES_BY_REGION`) only covers a few
  regions as a starter — expand to all 47 counties.

## Project structure

```
afyalink/
├── app/
│   ├── main.py          # FastAPI app, USSD webhook, pipeline orchestration, scheduler
│   ├── models.py         # SQLAlchemy models
│   ├── database.py       # DB engine/session setup
│   ├── advice_engine.py  # Rules-based decision logic (safety-critical core)
│   ├── ml_risk.py        # ML risk score inference
│   └── sms.py             # SMS dispatch (Africa's Talking, mock mode default)
├── data/
│   └── pima.csv           # Public Pima Indians Diabetes dataset (training data)
├── model/
│   └── risk_model.joblib  # Trained ML model (generated by train_ml_model.py)
├── train_ml_model.py       # Trains the ML risk model
├── seed_data.py             # Seeds food zones + advice templates
├── requirements.txt
└── README.md
```
