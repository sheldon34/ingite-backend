"""
AfyaLink backend — main FastAPI app.

Handles:
- /ussd  — Africa's Talking USSD webhook (registration + check-in flows)
- Backend pipeline after a reading is submitted: classify -> ML risk score ->
  rules-based advice lookup -> SMS -> (urgent CHP alert if needed)
- Scheduled insulin reminders (timing only, never dosage) for Type 1 patients

Run locally:
    uvicorn app.main:app --reload --port 8000
Then point your Africa's Talking sandbox callback URL (via ngrok/pagekite) at
POST http://<your-tunnel>/ussd
"""
from fastapi import FastAPI, Form, Depends, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import cast, inspect, String
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime
import logging
import json
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from the repository root .env so all modules
# (including `app.sms`) can read secrets from the same file. The repo root
# is two levels above this file: afyalink/app -> afyalink -> repo root.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from .database import SessionLocal, engine, Base, get_db
from . import models
from .migrations import run_migrations
from .advice_engine import build_advice, build_food_advice, classify_glucose
from .ml_risk import compute_risk
from .sms import send_sms

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("afyalink")

Base.metadata.create_all(bind=engine)
run_migrations()

app = FastAPI(title="AfyaLink Backend")

# In-memory USSD session state, keyed by sessionId (fine for a single-instance
# demo; use Redis for production/multi-instance deployments)
SESSIONS = {}

# In-memory stores for demo/testing (easy to swap to a DB later)
PATIENTS = {}  # phone_number -> {phone_number, age, diabetes_type, region, county, food_zone}
READINGS = []  # list of {patient_phone, glucose, systolic, diastolic, timestamp}

REGIONS = ["Nairobi", "Central", "Coast", "Eastern", "North Eastern", "Nyanza", "Rift Valley", "Western"]
COUNTIES_BY_REGION = {
    "Rift Valley": ["Nakuru", "Uasin Gishu", "Kericho", "Bomet", "Turkana", "West Pokot", "Nandi", "Trans Nzoia", "Narok", "Kajiado", "Baringo", "Elgeyo-Marakwet", "Samburu", "Laikipia"],
    "Nyanza": ["Kisumu", "Siaya", "Homa Bay", "Migori", "Kisii", "Nyamira"],
    "Coast": ["Mombasa", "Kwale", "Kilifi", "Tana River", "Lamu", "Taita-Taveta"],
    "Central": ["Kiambu", "Nyeri", "Murang'a", "Kirinyaga", "Nyandarua"],
    "Nairobi": ["Nairobi"],
    "Western": ["Kakamega", "Bungoma", "Busia", "Vihiga"],
    "Eastern": ["Machakos", "Kitui", "Makueni", "Embu", "Meru", "Tharaka-Nithi", "Isiolo", "Marsabit"],
    "North Eastern": ["Garissa", "Wajir", "Mandera"],
}
FOOD_ZONE_MAP = {
    "Rift Valley": "rift_valley",
    "Nyanza": "nyanza",
    "Coast": "coast",
    "Central": "central",
    "Nairobi": "central",
    "Western": "western",
    "Eastern": "eastern",
    "North Eastern": "eastern",
}
REGIONS_BY_FOOD_ZONE = {}
for region, zone in FOOD_ZONE_MAP.items():
    REGIONS_BY_FOOD_ZONE.setdefault(zone, []).append(region)


class FoodInput(BaseModel):
    food_zone: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    local_name: str = Field(..., min_length=1)
    language: str = Field(default="en", min_length=2, max_length=10)
    glycemic_note: str | None = None


class DoctorPlanInput(BaseModel):
    insulin_schedule_note: str | None = None
    scheduled_reminder_times: list[str] = Field(default_factory=list)
    diet_notes: str | None = None


def _record_patient_audit(db, patient_id: int, action: str, personnel_id: str):
    db.add(models.PatientAuditLog(
        patient_id=patient_id, action=action, medical_personnel_id=personnel_id,
    ))


def _food_data(food: models.LocalFood) -> dict:
    return {
        "id": food.id,
        "regions": REGIONS_BY_FOOD_ZONE.get(food.food_zone, [food.food_zone]),
        "food_zone": food.food_zone,
        "category": food.category,
        "local_name": food.local_name,
        "language": food.language,
        "glycemic_note": food.glycemic_note,
    }


def _record_food_audit(
    db: Session, food_id: int | None, action: str, personnel_id: str,
    before_data: dict | None, after_data: dict | None,
):
    db.add(models.FoodAuditLog(
        food_id=food_id, action=action, medical_personnel_id=personnel_id,
        before_data=before_data, after_data=after_data,
    ))


def _require_medical_personnel(personnel_id: str | None) -> str:
    if not personnel_id or not personnel_id.strip():
        raise HTTPException(
            status_code=401,
            detail="X-Medical-Personnel-ID header is required.",
        )
    return personnel_id.strip()


def _validate_food_input(food: FoodInput):
    if food.category.lower() not in {"starch", "protein", "vegetable"}:
        raise HTTPException(
            status_code=422,
            detail="category must be starch, protein, or vegetable.",
        )


@app.get("/admin/foods")
def list_foods_by_region(
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    """Return the reviewed food catalog grouped for an admin dashboard."""
    _require_medical_personnel(x_medical_personnel_id)
    grouped = {region: [] for region in REGIONS}
    grouped.setdefault("Generic", [])
    for food in db.query(models.LocalFood).order_by(models.LocalFood.local_name).all():
        item = _food_data(food)
        for region in item["regions"]:
            grouped.setdefault(region, []).append(item)
    return {"regions": grouped}


@app.post("/admin/foods", status_code=201)
def create_food(
    food: FoodInput,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    personnel_id = _require_medical_personnel(x_medical_personnel_id)
    _validate_food_input(food)
    duplicate = db.query(models.LocalFood).filter_by(
        food_zone=food.food_zone, local_name=food.local_name, language=food.language,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="Food already exists in this region.")
    created = models.LocalFood(**food.model_dump())
    db.add(created)
    db.flush()
    after_data = _food_data(created)
    _record_food_audit(db, created.id, "create", personnel_id, None, after_data)
    db.commit()
    return after_data


@app.put("/admin/foods/{food_id}")
def update_food(
    food_id: int,
    food: FoodInput,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    personnel_id = _require_medical_personnel(x_medical_personnel_id)
    _validate_food_input(food)
    existing = db.query(models.LocalFood).filter_by(id=food_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Food not found.")
    before_data = _food_data(existing)
    for key, value in food.model_dump().items():
        setattr(existing, key, value)
    after_data = _food_data(existing)
    _record_food_audit(db, existing.id, "update", personnel_id, before_data, after_data)
    db.commit()
    return after_data


@app.delete("/admin/foods/{food_id}")
def delete_food(
    food_id: int,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    personnel_id = _require_medical_personnel(x_medical_personnel_id)
    existing = db.query(models.LocalFood).filter_by(id=food_id).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Food not found.")
    before_data = _food_data(existing)
    db.delete(existing)
    _record_food_audit(db, food_id, "delete", personnel_id, before_data, None)
    db.commit()
    return {"deleted": True, "id": food_id}


@app.get("/admin/food-audit")
def list_food_audit(
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    _require_medical_personnel(x_medical_personnel_id)
    entries = db.query(models.FoodAuditLog).order_by(
        models.FoodAuditLog.created_at.desc()
    ).all()
    return {"entries": [
        {
            "id": entry.id,
            "food_id": entry.food_id,
            "action": entry.action,
            "medical_personnel_id": entry.medical_personnel_id,
            "before": entry.before_data,
            "after": entry.after_data,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
        }
        for entry in entries
    ]}


def _masked_phone(phone: str) -> str:
    if not phone or len(phone) < 7:
        return "***"
    return f"{phone[:4]} *** {phone[-3:]}"


def _trend(readings, days: int) -> str:
    cutoff = datetime.utcnow().timestamp() - days * 86400
    values = [r.glucose_value for r in readings if r.timestamp and r.timestamp.timestamp() >= cutoff]
    if len(values) < 2:
        return "insufficient_data"
    half = max(1, len(values) // 2)
    delta = sum(values[-half:]) / half - sum(values[:half]) / half
    return "increasing" if delta > 5 else "decreasing" if delta < -5 else "stable"


def _patient_report(db: Session, patient: models.Patient, personnel_id: str) -> dict:
    readings = db.query(models.Reading).filter_by(patient_id=patient.id).order_by(
        models.Reading.timestamp.asc()
    ).all()
    grouped = {}
    for reading_type in ("fasting", "post_meal", "random"):
        typed = [r for r in readings if r.reading_type == reading_type]
        class_counts = {}
        for reading in typed:
            class_name = classify_glucose(db, reading.glucose_value, reading_type)
            class_counts[class_name] = class_counts.get(class_name, 0) + 1
        grouped[reading_type] = {
            "readings": [{
                "id": r.id, "date": r.timestamp, "glucose": r.glucose_value,
                "class": classify_glucose(db, r.glucose_value, reading_type),
                "bp": {"systolic": r.systolic, "diastolic": r.diastolic}
                if r.systolic is not None or r.diastolic is not None else None,
            } for r in typed],
            "summary": {
                "count": len(typed),
                "average": round(sum(r.glucose_value for r in typed) / len(typed), 2) if typed else None,
                "min": min((r.glucose_value for r in typed), default=None),
                "max": max((r.glucose_value for r in typed), default=None),
                "class_share": {
                    name: (class_counts.get(name, 0) / len(typed) if typed else 0)
                    for name in (
                        "Low", "Normal", "Elevated", "High",
                        "Critical_Low", "Critical_High",
                    )
                },
                "trend": {str(days): _trend(typed, days) for days in (7, 30, 90)},
            },
        }
    bp_readings = [r for r in readings if r.systolic is not None and r.diastolic is not None]
    risk_scores = db.query(models.MLRiskScore).join(models.Reading).filter(
        models.Reading.patient_id == patient.id
    ).order_by(models.MLRiskScore.computed_at.asc()).all()
    advice = db.query(models.AdviceLog).join(models.Reading).filter(
        models.Reading.patient_id == patient.id
    ).order_by(models.AdviceLog.timestamp.desc()).all()
    schedules = db.query(models.InsulinSchedule).filter_by(patient_id=patient.id).all()
    reminders = db.query(models.InsulinReminderLog).filter_by(patient_id=patient.id).order_by(
        models.InsulinReminderLog.sent_at.desc()
    ).all()
    _record_patient_audit(db, patient.id, "report_generated", personnel_id)
    db.commit()
    return {
        "generated_at": datetime.utcnow(),
        "generated_by": personnel_id,
        "profile": {
            "id": patient.id, "phone": patient.phone_number, "age": patient.age,
            "diabetes_type": patient.diabetes_type, "region": patient.region,
            "food_zone": patient.food_zone, "registration_date": patient.created_at,
        },
        "readings": grouped,
        "bp_summary": {
            "count": len(bp_readings),
            "average_systolic": round(sum(r.systolic for r in bp_readings) / len(bp_readings), 2) if bp_readings else None,
            "average_diastolic": round(sum(r.diastolic for r in bp_readings) / len(bp_readings), 2) if bp_readings else None,
            "latest": {"systolic": bp_readings[-1].systolic, "diastolic": bp_readings[-1].diastolic}
            if bp_readings else None,
        },
        "ml_risk_history": [{
            "reading_id": score.reading_id, "risk_tier": score.risk_tier,
            "probability": score.probability, "model_version": score.model_version,
            "confidence": "high" if next(
                (r for r in readings if r.id == score.reading_id), None
            ).reading_type == "post_meal" else "lower",
            "experimental": True, "computed_at": score.computed_at,
        } for score in risk_scores],
        "advice_messages": [{
            "text": item.advice_text_sent, "date": item.timestamp, "sms_status": item.sms_status,
        } for item in advice],
        "insulin": {
            "schedules": [{
                "note": schedule.prescribed_dose_note, "scheduled_times": schedule.scheduled_times,
                "diet_notes": schedule.diet_notes, "active": schedule.active,
            } for schedule in schedules] if patient.diabetes_type == "type1" else [],
            "reminder_adherence": {
                "sent": len(reminders),
                "delivered": sum(1 for reminder in reminders if reminder.sms_status == "delivered"),
            } if patient.diabetes_type == "type1" else None,
        },
        "clinical_disclaimer": "Data summary for clinician review. Not a treatment recommendation.",
    }


@app.get("/admin/patients")
def list_patients(
    search: str | None = None,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    _require_medical_personnel(x_medical_personnel_id)
    query = db.query(models.Patient)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            models.Patient.phone_number.ilike(term)
            | models.Patient.region.ilike(term)
            | models.Patient.diabetes_type.ilike(term)
            | cast(models.Patient.age, String).ilike(term)
        )
    patients = query.order_by(models.Patient.created_at.desc()).all()
    return {"patients": [{
        "id": p.id, "phone": _masked_phone(p.phone_number), "age": p.age,
        "type": p.diabetes_type, "region": p.region,
        "last_reading_date": max((r.timestamp for r in p.readings), default=None),
    } for p in patients]}


@app.get("/admin/patients/{patient_id}/report")
def patient_report(
    patient_id: int,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    personnel_id = _require_medical_personnel(x_medical_personnel_id)
    patient = db.query(models.Patient).filter_by(id=patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return _patient_report(db, patient, personnel_id)


@app.post("/admin/patients/{patient_id}/plan")
def record_patient_plan(
    patient_id: int,
    plan: DoctorPlanInput,
    db: Session = Depends(get_db),
    x_medical_personnel_id: str | None = Header(default=None, alias="X-Medical-Personnel-ID"),
):
    personnel_id = _require_medical_personnel(x_medical_personnel_id)
    patient = db.query(models.Patient).filter_by(id=patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found.")
    if patient.diabetes_type != "type1" and plan.insulin_schedule_note:
        raise HTTPException(status_code=422, detail="Insulin schedule notes are only stored for Type 1 patients.")
    schedule = models.InsulinSchedule(
        patient_id=patient.id, prescribed_dose_note=plan.insulin_schedule_note,
        scheduled_times=plan.scheduled_reminder_times, diet_notes=plan.diet_notes,
        prescribing_doctor_note=personnel_id,
    )
    db.add(schedule)
    _record_patient_audit(db, patient.id, "doctor_plan_recorded", personnel_id)
    db.commit()
    return {"id": schedule.id, "stored": True, "reminder_times": schedule.scheduled_times}


# --------------------------------------------------------------------------
# USSD WEBHOOK
# --------------------------------------------------------------------------
@app.post("/ussd")
async def ussd_webhook(
    sessionId: str = Form(...),
    serviceCode: str = Form(...),
    phoneNumber: str = Form(...),
    text: str = Form(""),
    db: Session = Depends(get_db),
):
    """
    Africa's Talking posts sessionId, serviceCode, phoneNumber, and the
    cumulative 'text' input (e.g. '1*2*450') on every key press.

    NOTE: per your setup, the USSD front-end/menu flow is already built —
    this handler is included so the backend is runnable/demoable end-to-end
    on its own. Swap this out for your existing USSD layer if you already
    have it deployed separately; the important part for your backend is the
    process_reading() / register_patient() functions below.
    """
    logger.info(
        "USSD webhook received: sessionId=%s serviceCode=%s phoneNumber=%s text=%s",
        sessionId,
        serviceCode,
        phoneNumber,
        text,
    )
    # Detect JSON event payloads embedded in `text`
    if text:
        stripped = text.strip()
        if (stripped.startswith("{") or stripped.startswith("[")):
            try:
                payload = json.loads(stripped)
                return PlainTextResponse(handle_event_payload(payload), status_code=200)
            except Exception:
                # not JSON — fall through to normal USSD parsing
                pass

    inputs = text.split("*") if text else []
    current = inputs[-1] if inputs else ""

    # Ensure a session record exists
    session = SESSIONS.setdefault(sessionId, {"flow": None, "step": 0, "data": {}})

    # If no input, show root menu
    if not inputs:
        session.update({"flow": None, "step": 0, "data": {}})
        return PlainTextResponse("CON Welcome\n1. Register patient\n2. Enter readings", status_code=200)

    # Determine requested top-level action from first token
    first = inputs[0]
    if session["flow"] is None:
        if first == "2":
            session.update({"flow": "register", "step": 1, "data": {}})
        elif first == "1":
            session.update({"flow": "reading", "step": 1, "data": {}})
        else:
            return PlainTextResponse("END Invalid option. Please dial again.", status_code=200)

    # Replay any provided inputs (excluding the first top-level choice) into the session
    provided = inputs[1:]
    try:
        if session["flow"] == "register":
            resp = _process_register_session(session, provided)
            return PlainTextResponse(resp, status_code=200)
        elif session["flow"] == "reading":
            resp = _process_reading_session(session, provided, db)
            return PlainTextResponse(resp, status_code=200)
    except USSDError as e:
        # End the session on validation error with an instructive message
        SESSIONS.pop(sessionId, None)
        return PlainTextResponse(f"END {e}", status_code=200)

    return PlainTextResponse("END Session error. Please dial again.", status_code=200)


def handle_registration(inputs, db: Session, chp_phone: str):
    # Flow: 2 * patient_phone * age * type * region_idx * county_idx
    if len(inputs) == 1:
        return "CON Enter patient's phone number:"
    if len(inputs) == 2:
        return "CON Enter patient's age:"
    if len(inputs) == 3:
        return "CON Diabetes type:\n1. Type 1\n2. Type 2\n3. Not sure / undiagnosed"
    if len(inputs) == 4:
        region_list = "\n".join(f"{i+1}. {r}" for i, r in enumerate(REGIONS))
        return f"CON Select region:\n{region_list}"
    if len(inputs) == 5:
        # after region selection, prompt for county selection for that region
        try:
            region_choice = inputs[4]
            region = REGIONS[int(region_choice) - 1]
        except (ValueError, IndexError):
            return "END Invalid region selection. Please dial again."

        counties = COUNTIES_BY_REGION.get(region, [region])
        county_list = "\n".join(f"{i+1}. {c}" for i, c in enumerate(counties))
        return f"CON Select county:\n{county_list}"
    if len(inputs) == 6:
        try:
            patient_phone, age, type_choice, region_choice, county_choice = (
                inputs[1], inputs[2], inputs[3], inputs[4], inputs[5]
            )
            age = int(age)
            region = REGIONS[int(region_choice) - 1]
            counties = COUNTIES_BY_REGION.get(region, [region])
            county = counties[int(county_choice) - 1]
        except (ValueError, IndexError):
            return "END Invalid input. Please dial again and check your entries."

        diabetes_type = {"1": "type1", "2": "type2", "3": "undiagnosed"}.get(type_choice, "undiagnosed")
        food_zone = FOOD_ZONE_MAP.get(region, "generic")

        existing = db.query(models.Patient).filter_by(phone_number=patient_phone).first()
        if existing:
            return "END Patient already registered."

        new_patient = models.Patient(
            phone_number=patient_phone, age=age, diabetes_type=diabetes_type,
            region=region, county=county, food_zone=food_zone,
            preferred_language="sw", consent_given=True,
        )
        db.add(new_patient)
        db.commit()
        return f"END Patient registered successfully.\nType: {diabetes_type}\nRegion: {region}\nCounty: {county}"

    return "END Session error. Please dial again."


class USSDError(Exception):
    pass


def handle_event_payload(payload: dict) -> str:
    """Handle structured JSON events embedded in the `text` field.

    This implementation is tolerant of both camelCase and snake_case keys,
    parses `bloodPressure` strings (including 'Skipped'), and attempts to
    run the full DB pipeline via `process_reading` when a matching patient
    exists. Falls back to in-memory storage for demo/test setups.
    """

    def pick(d: dict, *keys, default=None):
        for k in keys:
            if isinstance(d, dict) and k in d:
                return d[k]
        return default

    evt = payload.get("event")
    logger.info("Handling event payload: %s", json.dumps(payload))
    if evt == "patient_lookup":
        patient = payload.get("patient") or {}
        phone = (
            pick(patient, "phoneNumber", "phone_number", "phone")
            or pick(payload, "phoneNumber", "phone_number", "phone")
        )
        if isinstance(phone, str):
            phone = phone.strip()
        if not phone:
            return json.dumps({"ok": False, "error": "missing_phone"})

        try:
            db = SessionLocal()
            patient_obj = db.query(models.Patient).filter_by(phone_number=phone).first()
            db.close()
        except Exception as e:
            logger.exception("DB error during patient_lookup: %s", e)
            try:
                db.close()
            except Exception:
                pass
            return json.dumps({"ok": False, "error": "db_error"})

        if not patient_obj:
            return json.dumps({"ok": False, "error": "not_found"})

        patient_data = {
            "phoneNumber": patient_obj.phone_number,
            "age": patient_obj.age,
            "diabetesType": patient_obj.diabetes_type,
            "region": patient_obj.region,
            "county": patient_obj.county,
            "foodZone": patient_obj.food_zone,
            "preferredLanguage": patient_obj.preferred_language,
            "consentGiven": patient_obj.consent_given,
        }
        return json.dumps({"ok": True, "patient": patient_data})

    if evt == "patient_registered":
        patient = payload.get("patient") or {}
        phone = pick(patient, "phoneNumber", "phone_number", "phone")
        if isinstance(phone, str):
            phone = phone.strip()
        if not phone:
            return "END Invalid patient payload: missing phone"

        try:
            db = SessionLocal()
            existing = db.query(models.Patient).filter_by(phone_number=phone).first()
            if existing:
                existing.age = int(pick(patient, "age", "Age") or existing.age)
                existing.diabetes_type = pick(patient, "diabetesType", "diabetes_type") or existing.diabetes_type
                existing.region = pick(patient, "region") or existing.region
                existing.county = pick(patient, "county") or existing.county
                existing.food_zone = pick(patient, "foodZone", "food_zone", existing.food_zone or "generic")
                existing.preferred_language = pick(patient, "preferredLanguage", "preferred_language", existing.preferred_language or "en")
                existing.consent_given = bool(pick(patient, "consentGiven", "consent_given", existing.consent_given))
                patient_obj = existing
            else:
                patient_obj = models.Patient(
                    phone_number=phone,
                    age=int(pick(patient, "age", "Age") or 0),
                    diabetes_type=pick(patient, "diabetesType", "diabetes_type") or "undiagnosed",
                    region=pick(patient, "region") or "Unknown",
                    county=pick(patient, "county") or "Unknown",
                    food_zone=pick(patient, "foodZone", "food_zone", "generic"),
                    preferred_language=pick(patient, "preferredLanguage", "preferred_language", "sw"),
                    consent_given=bool(pick(patient, "consentGiven", "consent_given", True)),
                )
                db.add(patient_obj)

            db.commit()
            db.close()
        except Exception as e:
            logger.exception("DB error during patient_registered: %s", e)
            try:
                db.close()
            except Exception:
                pass
            return "END Patient payload failed to save to DB."

        PATIENTS[phone] = {
            "phone_number": phone,
            "age": pick(patient, "age", "Age"),
            "diabetes_type": pick(patient, "diabetesType", "diabetes_type"),
            "region": pick(patient, "region"),
            "county": pick(patient, "county"),
            "food_zone": pick(patient, "foodZone", "food_zone", "generic"),
        }
        return "END Patient recorded and stored to backend database."

    if evt == "reading_saved":
        reading = payload.get("reading") or {}
        phone = (
            pick(reading, "phoneNumber", "phone_number", "patient_phone", "phone")
            or pick(payload, "phoneNumber", "phone_number", "phone")
        )
        if isinstance(phone, str):
            phone = phone.strip()
        if not phone:
            return "END Invalid reading payload: missing phone"

        try:
            db = SessionLocal()
            patient_obj = db.query(models.Patient).filter_by(phone_number=phone).first()
            if not patient_obj:
                db.close()
                return "END Patient not found. Please register the patient first."

            # glucose value (various possible keys)
            glucose_raw = pick(reading, "glucose", "reading", "value")
            try:
                glucose = float(glucose_raw) if glucose_raw is not None else None
            except (ValueError, TypeError):
                glucose = None

            bp_raw = pick(reading, "bloodPressure", "blood_pressure", "bp")
            systolic = diastolic = None
            if isinstance(bp_raw, str):
                if bp_raw.strip().lower() in ("skipped", "skip", "0", ""):
                    systolic = diastolic = None
                elif "/" in bp_raw:
                    try:
                        s, d = bp_raw.split("/")
                        systolic, diastolic = int(s.strip()), int(d.strip())
                    except Exception:
                        systolic = diastolic = None

            if glucose is None:
                db.close()
                return "END Invalid glucose value."

            available_foods = pick(
                reading, "availableFoods", "available_foods", "foods", "food"
            )
            process_reading(db, patient_obj, glucose, systolic, diastolic, available_foods)
            db.close()
            return "END Reading saved to backend database and advice processed."
        except Exception as e:
            logger.exception("Error while saving reading or processing advice: %s", e)
            try:
                db.close()
            except Exception:
                pass
            return "END Reading save failed on backend."

    return "END Unknown event payload."


def _process_register_session(session: dict, inputs: list) -> str:
    """Process registration inputs (a list of tokens excluding the initial '2').
    Returns the USSD response (CON/END).
    """
    data = session.setdefault("data", {})
    step = session.get("step", 1)

    i = 0
    while i < len(inputs):
        val = inputs[i]
        if step == 1:
            # phone number
            data["phone_number"] = val
            step = 2
        elif step == 2:
            # age
            if not val.isdigit() or not (0 < int(val) < 121):
                raise USSDError("Invalid age. Please dial again and enter a valid numeric age.")
            data["age"] = int(val)
            step = 3
        elif step == 3:
            if val not in ("1", "2", "3"):
                raise USSDError("Invalid diabetes type. Please dial again.")
            data["diabetes_type"] = {"1": "type1", "2": "type2", "3": "undiagnosed"}[val]
            step = 4
        elif step == 4:
            # region index
            try:
                idx = int(val) - 1
                region = REGIONS[idx]
            except Exception:
                raise USSDError("Invalid region selection. Please dial again.")
            data["region"] = region
            step = 5
        elif step == 5:
            # county index within region
            counties = COUNTIES_BY_REGION.get(data.get("region"), [data.get("region")])
            try:
                cidx = int(val) - 1
                county = counties[cidx]
            except Exception:
                raise USSDError("Invalid county selection. Please dial again.")
            data["county"] = county
            # move to confirmation
            step = 6
        elif step == 6:
            # confirmation step
            if val == "1":
                # save patient in-memory
                phone = data.get("phone_number")
                PATIENTS[phone] = {
                    "phone_number": phone,
                    "age": data.get("age"),
                    "diabetes_type": data.get("diabetes_type"),
                    "region": data.get("region"),
                    "county": data.get("county"),
                    "food_zone": FOOD_ZONE_MAP.get(data.get("region"), "generic"),
                }
                # clear session
                session.update({"flow": None, "step": 0, "data": {}})
                return "END Patient saved successfully. You can now continue to readings."
            else:
                session.update({"flow": None, "step": 0, "data": {}})
                return "END Registration cancelled."
        i += 1

    # If we consumed provided inputs without reaching confirmation, prompt next
    session["step"] = step
    if step == 1:
        return "CON Enter patient's phone number:"
    if step == 2:
        return "CON Enter patient's age:"
    if step == 3:
        return "CON Diabetes type:\n1. Type 1\n2. Type 2\n3. Not sure / undiagnosed"
    if step == 4:
        region_list = "\n".join(f"{i+1}. {r}" for i, r in enumerate(REGIONS))
        return f"CON Select region:\n{region_list}"
    if step == 5:
        counties = COUNTIES_BY_REGION.get(session["data"].get("region"), [session["data"].get("region")])
        county_list = "\n".join(f"{i+1}. {c}" for i, c in enumerate(counties))
        return f"CON Select county:\n{county_list}"
    if step == 6:
        d = session["data"]
        msg = (
            f"CON Please confirm:\nPhone: {d.get('phone_number')}\nAge: {d.get('age')}\n"
            f"Diabetes: {d.get('diabetes_type')}\nRegion: {d.get('region')}\nCounty: {d.get('county')}\n1. Confirm\n2. Cancel"
        )
        return msg


def _process_reading_session(session: dict, inputs: list, db: Session) -> str:
    """Process reading inputs (list excluding the initial '1')."""
    data = session.setdefault("data", {})
    step = session.get("step", 1)

    i = 0
    while i < len(inputs):
        val = inputs[i]
        if step == 1:
            # patient phone
            data["patient_phone"] = val
            # check exists
            if data["patient_phone"] not in PATIENTS:
                raise USSDError("Patient not found. Please register them first.")
            step = 2
        elif step == 2:
            # glucose
            try:
                glucose = float(val)
                if not (20 <= glucose <= 600):
                    raise USSDError("Invalid glucose value. Please dial again.")
            except ValueError:
                raise USSDError("Invalid glucose value. Please dial again.")
            data["glucose"] = glucose
            step = 3
        elif step == 3:
            # blood pressure or 0 to skip
            if val == "0":
                data["systolic"] = None
                data["diastolic"] = None
            elif "/" in val:
                try:
                    s, d = val.split("/")
                    data["systolic"] = int(s)
                    data["diastolic"] = int(d)
                except Exception:
                    raise USSDError("Invalid BP format. Please dial again.")
            else:
                raise USSDError("Invalid BP format. Please dial again.")
            step = 4
        elif step == 4:
            data["available_foods"] = val
            step = 5
        elif step == 5:
            # confirmation of reading
            if val == "1":
                patient = db.query(models.Patient).filter_by(
                    phone_number=data.get("patient_phone")
                ).first()
                if not patient:
                    raise USSDError("Patient not found. Please register them first.")
                process_reading(
                    db, patient, data.get("glucose"), data.get("systolic"),
                    data.get("diastolic"), data.get("available_foods")
                )
                READINGS.append({
                    "patient_phone": data.get("patient_phone"),
                    "glucose": data.get("glucose"),
                    "systolic": data.get("systolic"),
                    "diastolic": data.get("diastolic"),
                    "available_foods": data.get("available_foods"),
                    "timestamp": datetime.utcnow().isoformat(),
                })
                session.update({"flow": None, "step": 0, "data": {}})
                return "END Reading saved successfully. Food and health advice was sent by SMS."
            else:
                session.update({"flow": None, "step": 0, "data": {}})
                return "END Reading cancelled."
        i += 1

    session["step"] = step
    if step == 1:
        return "CON Enter patient's phone number:"
    if step == 2:
        return "CON Enter glucose reading (mg/dL):"
    if step == 3:
        return "CON Andika shinikizo la damu kama systolic/diastolic mfano 130/85, au 0 ukikataa:"
    if step == 4:
        return "CON Andika vyakula vilivyopo, vikitenganishwa kwa koma (k.m. ndengu, sukuma wiki, ugali wa mtama):"
    if step == 5:
        d = session["data"]
        bp = (
            "Not measured" if d.get("systolic") is None else f"{d.get('systolic')}/{d.get('diastolic')}"
        )
        msg = (
            f"CON Please confirm reading:\nPhone: {d.get('patient_phone')}\nGlucose: {d.get('glucose')} mg/dL\nBP: {bp}\nFoods: {d.get('available_foods')}\n1. Confirm\n2. Cancel"
        )
        return msg


def handle_checkin(inputs, db: Session):
    # 1 * patient_phone * glucose * bp(optional, 'skip' allowed) * foods
    if len(inputs) == 1:
        return "CON Enter patient's phone number:"
    if len(inputs) == 2:
        patient_phone = inputs[1]
        patient = db.query(models.Patient).filter_by(phone_number=patient_phone).first()
        if not patient:
            return "END Patient not found. Please register them first."
        return "CON Enter glucose reading (mg/dL):"
    if len(inputs) == 3:
        return "CON Andika shinikizo la damu kama systolic/diastolic mfano 130/85, au 0 ukikataa:"
    if len(inputs) == 4:
        return "CON Andika vyakula vilivyopo, vikitenganishwa kwa koma (k.m. ndengu, sukuma wiki, ugali wa mtama):"
    if len(inputs) == 5:
        patient_phone, glucose_str, bp_str, available_foods = inputs[1], inputs[2], inputs[3], inputs[4]
        patient = db.query(models.Patient).filter_by(phone_number=patient_phone).first()
        if not patient:
            return "END Patient not found."

        try:
            glucose = float(glucose_str)
            if not (20 <= glucose <= 600):
                return "END Invalid glucose value. Please dial again."
        except ValueError:
            return "END Invalid glucose value. Please dial again."

        systolic, diastolic = None, None
        if bp_str != "0" and "/" in bp_str:
            try:
                s, d = bp_str.split("/")
                systolic, diastolic = int(s), int(d)
            except ValueError:
                return "END Invalid BP format. Please dial again."

        result = process_reading(db, patient, glucose, systolic, diastolic, available_foods)
        return f"END Reading saved.\nGlucose: {glucose} mg/dL\nAdvice sent by SMS."

    return "END Session error. Please dial again."


# --------------------------------------------------------------------------
# CORE BACKEND PIPELINE — this is the part that matters most for your build
# --------------------------------------------------------------------------
def process_reading(
    db: Session, patient: models.Patient, glucose: float, systolic, diastolic,
    available_foods=None, reading_type: str = "random",
):
    """
    The full pipeline for a submitted reading:
    1. Save the reading
    2. Compute ML risk score (supplementary — logged, and used as ONE lookup
       key in the decision table)
    3. Rules-based advice engine picks a pre-approved template
    4. Send SMS
    5. If urgent, log/trigger a CHP alert
    """
    if reading_type not in {"fasting", "post_meal", "random"}:
        raise HTTPException(status_code=422, detail="reading_type must be fasting, post_meal, or random.")
    reading = models.Reading(
        patient_id=patient.id, glucose_value=glucose, systolic=systolic, diastolic=diastolic,
        reading_type=reading_type,
    )
    db.add(reading)
    db.commit()
    db.refresh(reading)

    # --- ML risk score (supplementary, parallel to rules classification) ---
    risk_result = compute_risk(
        glucose=glucose, systolic=systolic, age=patient.age, reading_type=reading_type,
    )
    ml_score = models.MLRiskScore(
        reading_id=reading.id, risk_tier=risk_result["risk_tier"],
        probability=risk_result["probability"], model_version="pima-v1-demo",
    )
    db.add(ml_score)
    db.commit()

    # --- Local foods for this patient's zone (feeds the template) ---
    foods = db.query(models.LocalFood).filter_by(food_zone=patient.food_zone).all()
    if not foods:
        foods = db.query(models.LocalFood).filter_by(food_zone="generic").all()
    local_foods = {f.category: f.local_name for f in foods}

    # --- Rules-based advice engine (safety-critical decision) ---
    advice = build_advice(
        db=db, name=None, diabetes_type=patient.diabetes_type, glucose_value=glucose,
        systolic=systolic, diastolic=diastolic, risk_tier=risk_result["risk_tier"],
        food_zone=patient.food_zone, language=patient.preferred_language, local_foods=local_foods,
        reading_type=reading_type,
    )

    food_advice = build_food_advice(
        db, available_foods, patient.food_zone, preferred_language=patient.preferred_language
    )
    advice["food_advice"] = food_advice
    template_includes_food = advice.pop("_template_includes_food", False)
    if advice["glucose_class"] in {"Critical_Low", "Critical_High"} or advice["bp_class"] == "Critical":
        advice["message"] = (
            "See your health worker now. "
            + ("Take something sugary right now and contact your health worker."
               if advice["glucose_class"] == "Critical_Low" else
               "This reading may be dangerous; seek urgent help.")
        )
    else:
        advice["message"] += "\n" + food_advice["message"]
        if template_includes_food:
            advice["message"] = advice["message"].replace(
                "\n" + food_advice["message"], ""
            )
        if len(advice["message"]) > 459:
            logger.warning("Advice template output exceeds three SMS segments: %d characters",
                           len(advice["message"]))
            advice["message"] = advice["message"][:456] + "..."
    db.add(models.FoodAvailability(
        reading_id=reading.id,
        foods=available_foods if isinstance(available_foods, list) else [available_foods] if available_foods else [],
        advice_text=food_advice["message"],
    ))

    # --- SMS ---
    sms_result = send_sms(patient.phone_number, advice["message"])

    advice_log = models.AdviceLog(
        reading_id=reading.id, advice_text_sent=advice["message"],
        sms_status=sms_result["status"], risk_tier_used=risk_result["risk_tier"],
        urgent_alert_triggered=advice["urgent"],
    )
    db.add(advice_log)
    db.commit()

    if advice["urgent"]:
        logger.warning(
            f"URGENT ALERT — Patient {patient.phone_number} needs CHP follow-up. "
            f"Glucose class: {advice['glucose_class']}, BP class: {advice['bp_class']}, "
            f"ML risk: {risk_result['risk_tier']}"
        )
        # TODO: wire this to an actual CHP notification channel (SMS/call task
        # queue) — logging here as the demo's stand-in for that integration.

    return {"reading": reading, "advice": advice, "risk": risk_result, "sms": sms_result}


# --------------------------------------------------------------------------
# INSULIN REMINDER SCHEDULER (timing only — NEVER sends a dose amount)
# --------------------------------------------------------------------------
def send_insulin_reminders():
    """
    Runs periodically. Checks all active Type 1 insulin schedules and sends a
    reminder SMS at matching times. The message NEVER includes a dose amount
    — prescribed_dose_note exists only for the patient/CHP's own record, never
    for inclusion in the automated message.
    """
    db = SessionLocal()
    try:
        now_str = datetime.now().strftime("%H:%M")
        schedules = db.query(models.InsulinSchedule).filter_by(active=True).all()
        for sched in schedules:
            if now_str in (sched.scheduled_times or []):
                patient = db.query(models.Patient).get(sched.patient_id)
                if not patient:
                    continue
                message = (
                    "Reminder: it's time for your insulin dose, as prescribed "
                    "by your doctor. Stay well. — AfyaLink"
                )
                result = send_sms(patient.phone_number, message)
                db.add(models.InsulinReminderLog(
                    patient_id=patient.id, scheduled_time=now_str, sms_status=result["status"],
                ))
                db.commit()
    finally:
        db.close()


scheduler = BackgroundScheduler()
scheduler.add_job(send_insulin_reminders, "cron", minute="*")  # checks every minute for a matching HH:MM
scheduler.start()


@app.get("/health")
def health_check():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


@app.get("/")
def root():
    return {
        "service": "AfyaLink Backend",
        "endpoints": ["/ussd (POST)", "/health (GET)", "/docs (Swagger UI)"],
    }
