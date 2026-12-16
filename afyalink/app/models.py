"""
SQLAlchemy models for AfyaLink.
Uses SQLite for easy local/demo running — swap the DB URL in database.py for
Postgres in production (schema is compatible).
"""
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, JSON
)
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base


class CHP(Base):
    __tablename__ = "chps"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=True)
    phone = Column(String, unique=True, index=True)
    registered_region = Column(String, nullable=True)


class Patient(Base):
    __tablename__ = "patients"
    id = Column(Integer, primary_key=True)
    phone_number = Column(String, unique=True, index=True)  # demo: plaintext; encrypt at rest in production
    age = Column(Integer)
    diabetes_type = Column(String)  # "type1" | "type2" | "undiagnosed"
    region = Column(String)
    county = Column(String)
    food_zone = Column(String)
    preferred_language = Column(String, default="sw")
    consent_given = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    readings = relationship("Reading", back_populates="patient")
    insulin_schedules = relationship("InsulinSchedule", back_populates="patient")


class InsulinSchedule(Base):
    __tablename__ = "insulin_schedules"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    prescribed_dose_note = Column(String)  # record-keeping ONLY — never sent in reminders
    scheduled_times = Column(JSON)  # e.g. ["07:00", "19:00"]
    prescribing_doctor_note = Column(String, nullable=True)
    active = Column(Boolean, default=True)

    patient = relationship("Patient", back_populates="insulin_schedules")


class Reading(Base):
    __tablename__ = "readings"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    chp_id = Column(Integer, ForeignKey("chps.id"), nullable=True)
    glucose_value = Column(Float)
    reading_type = Column(String, nullable=False, default="random")  # fasting | post_meal | random
    systolic = Column(Integer, nullable=True)
    diastolic = Column(Integer, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)

    patient = relationship("Patient", back_populates="readings")


class FoodAvailability(Base):
    __tablename__ = "food_availability"
    id = Column(Integer, primary_key=True)
    reading_id = Column(Integer, ForeignKey("readings.id"), nullable=False)
    foods = Column(JSON, nullable=False)  # Foods reported as available for this reading
    advice_text = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class FoodAuditLog(Base):
    __tablename__ = "food_audit_log"
    id = Column(Integer, primary_key=True)
    food_id = Column(Integer, nullable=True)
    action = Column(String, nullable=False)  # create | update | delete
    medical_personnel_id = Column(String, nullable=False)
    before_data = Column(JSON, nullable=True)
    after_data = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class MLRiskScore(Base):
    __tablename__ = "ml_risk_scores"
    id = Column(Integer, primary_key=True)
    reading_id = Column(Integer, ForeignKey("readings.id"))
    risk_tier = Column(String)  # "Low" | "Moderate" | "High"
    probability = Column(Float)
    model_version = Column(String)
    computed_at = Column(DateTime, default=datetime.utcnow)


class AdviceLog(Base):
    __tablename__ = "advice_log"
    id = Column(Integer, primary_key=True)
    reading_id = Column(Integer, ForeignKey("readings.id"))
    advice_text_sent = Column(Text)
    sms_status = Column(String, default="pending")
    risk_tier_used = Column(String, nullable=True)
    urgent_alert_triggered = Column(Boolean, default=False)
    timestamp = Column(DateTime, default=datetime.utcnow)


class AdviceTemplate(Base):
    __tablename__ = "advice_templates"
    id = Column(Integer, primary_key=True)
    language = Column(String, default="en")
    diabetes_type = Column(String)
    glucose_class = Column(String)
    bp_class = Column(String)
    risk_tier = Column(String)
    food_zone = Column(String)
    reading_type = Column(String, nullable=False, default="random")
    template_text = Column(Text)  # placeholders: {name} {starch} {protein} {veg} {water_line}


class GlucoseThreshold(Base):
    __tablename__ = "glucose_thresholds"
    id = Column(Integer, primary_key=True)
    reading_type = Column(String, nullable=False)
    class_name = Column(String, nullable=False)
    min_value = Column(Float, nullable=False)
    max_value = Column(Float, nullable=True)
    review_status = Column(String, nullable=False, default="pending_review")


class ApprovedContent(Base):
    __tablename__ = "approved_content"
    id = Column(Integer, primary_key=True)
    content_key = Column(String, unique=True, nullable=False)
    content_text = Column(Text, nullable=False)
    review_status = Column(String, nullable=False, default="pending_review")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PatientAuditLog(Base):
    __tablename__ = "patient_audit_log"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    action = Column(String, nullable=False)
    medical_personnel_id = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class LocalFood(Base):
    __tablename__ = "local_foods"
    id = Column(Integer, primary_key=True)
    food_zone = Column(String)
    category = Column(String)  # starch | protein | vegetable
    local_name = Column(String)
    language = Column(String, default="en")
    glycemic_note = Column(String, nullable=True)


class InsulinReminderLog(Base):
    __tablename__ = "insulin_reminder_log"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    scheduled_time = Column(String)
    sms_status = Column(String, default="pending")
    sent_at = Column(DateTime, default=datetime.utcnow)
