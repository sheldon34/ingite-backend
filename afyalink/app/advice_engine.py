"""
Rules-based advice engine — the SAFETY-CRITICAL core of AfyaLink.

Deliberately deterministic and auditable:
- Every possible output is a pre-written, human-approved template.
- No AI/ML call happens live in this module.
- The ML risk tier (computed separately in ml_risk.py) is just ONE MORE lookup
  key here — it changes WHICH pre-approved template is picked, never generates
  new text.

Why rules-based instead of ML/LLM for the decision itself:
1. Auditable — a clinician/nutritionist can review every possible message
   before it ever reaches a patient.
2. Consistent — same inputs always produce the same output.
3. Safe failure mode — worst case is a slightly wrong PRE-APPROVED message,
   never a hallucinated or dangerous one.
"""
from sqlalchemy.orm import Session
from .models import AdviceTemplate, ApprovedContent, GlucoseThreshold, LocalFood


def _food_tokens(food_text):
    if isinstance(food_text, str):
        return [part.strip().lower() for part in food_text.split(",") if part.strip()]
    return [str(part).strip().lower() for part in (food_text or []) if str(part).strip()]


def _localize_rural_swahili(text: str) -> str:
    if not text:
        return text

    replacements = {
        "Take:": "Kula:",
        "Limit portions of:": "Punguza kiasi cha:",
        "Pair with vegetables or protein.": "Chukua na mboga au protini.",
        "Avoid or limit:": "Epuka au punguza:",
        "Not recognized:": "Hilo chakula halijatambuliwa:",
        "Ask a health worker before relying on it.": "Uliza mhudumu wa afya kabla ya kukitumia.",
        "Choose vegetables and beans, fish, or lean meat if available.": "Chagua mboga, maharagwe, samaki au nyama nyepesi ikiwa zinapatikana.",
        "Limit sugary drinks and large starch portions.": "Punguza vinywaji vyenye sukari na ugali mwingi.",
        "Food guidance:": "Ushauri wa chakula:",
        "contact your health worker": "wasiliana na mhudumu wako wa afya",
        "blood pressure": "shinikizo la damu",
        "sugar": "sukari",
        "high": "kiko juu",
        "low": "kiko chini",
        "normal": "sawa",
        "vegetables": "mboga",
        "protein": "protini",
        "starch": "ugali / vyakula vya wanga",
        "water": "maji",
        "avoid": "epuka",
        "limit": "punguza",
    }

    localized = text
    for source, target in replacements.items():
        localized = localized.replace(source, target)
    return localized


def build_food_advice(db: Session, available_foods, food_zone: str, preferred_language: str = "sw") -> dict:
    """Match reported foods to the reviewed catalog and produce bounded guidance."""
    tokens = _food_tokens(available_foods)
    langs = []
    if preferred_language:
        langs.append(str(preferred_language).lower())
    langs.extend(["en", "sw"])
    foods = db.query(LocalFood).filter(
        LocalFood.language.in_(list(dict.fromkeys(langs))),
        LocalFood.food_zone.in_([food_zone, "generic"]),
    ).all()

    matched = []
    unknown = []
    for token in tokens:
        matches = [food for food in foods if token in food.local_name.lower()]
        if matches:
            best = next((food for food in matches if food.food_zone == food_zone), matches[0])
            if best not in matched:
                matched.append(best)
        else:
            unknown.append(token)

    take = [food.local_name for food in matched if food.category in ("vegetable", "protein")]
    starch = [food.local_name for food in matched if food.category == "starch"]
    avoid_words = ("soda", "juice", "sugar", "candy", "cake", "biscuit", "mandazi", "mahamri", "sweetened")
    limit = [food for food in matched if food.category == "starch"]
    limit.extend(token for token in unknown if any(word in token for word in avoid_words))

    parts = []
    if take:
        parts.append("Kula: " + "; ".join(take) + ".")
    if starch:
        parts.append("Punguza kiasi cha: " + "; ".join(starch) + ". Chukua na mboga au protini.")
    if limit and not starch:
        parts.append("Epuka au punguza: " + "; ".join(limit) + ".")
    if unknown:
        parts.append("Hilo chakula halijatambuliwa: " + "; ".join(unknown) + ". Uliza mhudumu wa afya kabla ya kukitumia.")
    if not parts:
        parts.append("Chagua mboga, maharagwe, samaki au nyama nyepesi ikiwa zinapatikana. Punguza vinywaji vyenye sukari na ugali mwingi.")

    guidance = "Ushauri wa chakula: " + " ".join(parts)
    return {
        "matched_foods": [food.local_name for food in matched],
        "unknown_foods": unknown,
        "message": _localize_rural_swahili(guidance),
    }


def classify_glucose(db: Session, value: float, reading_type: str = "random") -> str:
    """Classify using clinician-reviewable persisted draft thresholds."""
    thresholds = db.query(GlucoseThreshold).filter(
        GlucoseThreshold.reading_type == reading_type,
        GlucoseThreshold.review_status.in_(("pending_review", "approved")),
    ).order_by(GlucoseThreshold.min_value).all()
    for threshold in thresholds:
        if value >= threshold.min_value and (
            threshold.max_value is None or value < threshold.max_value
        ):
            return threshold.class_name
    return "High" if value >= 126 else "Normal"


def classify_bp(systolic: int, diastolic: int) -> str:
    if systolic is None or diastolic is None:
        return "NotMeasured"
    if systolic >= 180 or diastolic >= 120:
        return "Critical"
    elif systolic >= 140 or diastolic >= 90:
        return "High"
    elif systolic >= 130 or diastolic >= 85:
        return "Elevated"
    else:
        return "Normal"


def is_urgent(glucose_class: str, bp_class: str, risk_tier: str) -> bool:
    """Determines whether this reading should trigger an urgent CHP follow-up
    alert, IN ADDITION TO (not instead of) the patient SMS."""
    if glucose_class in ("Critical_Low", "Critical_High"):
        return True
    if bp_class == "Critical":
        return True
    if risk_tier == "High":
        return True
    return False


def select_template(
    db: Session,
    diabetes_type: str,
    glucose_class: str,
    bp_class: str,
    risk_tier: str,
    food_zone: str,
    language: str,
    reading_type: str = "random",
) -> AdviceTemplate:
    """
    Looks up the best-matching pre-approved template.
    Falls back progressively (exact match -> ignore bp -> ignore risk tier ->
    generic safe default) so the system ALWAYS returns something sensible,
    never crashes or sends nothing.
    """
    dt = (diabetes_type or "").strip().lower().replace(" ", "").replace("-", "")
    if "undiagnosed" in dt or "notsure" in dt:
        diabetes_type_lookup = "undiagnosed"
    else:
        diabetes_type_lookup = dt

    fz = food_zone if food_zone and food_zone != "Unknown" else "generic"

    query = db.query(AdviceTemplate).filter(
        AdviceTemplate.diabetes_type == diabetes_type_lookup,
        AdviceTemplate.glucose_class == glucose_class,
        AdviceTemplate.language == language,
    )

    # Exact match, then relax food_zone, risk_tier, bp_class, and reading_type.
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.risk_tier == risk_tier,
        AdviceTemplate.food_zone == fz,
        AdviceTemplate.reading_type == reading_type,
    ).first()
    if match:
        return match

    # Relax food_zone (use a generic zone template)
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.risk_tier == risk_tier,
        AdviceTemplate.food_zone == "generic",
        AdviceTemplate.reading_type == reading_type,
    ).first()
    if match:
        return match

    # Relax risk_tier
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.food_zone == "generic",
        AdviceTemplate.reading_type == reading_type,
    ).first()
    if match:
        return match

    # Relax bp_class too — glucose class + diabetes type is the bare minimum
    match = query.filter(
        AdviceTemplate.food_zone == "generic",
        AdviceTemplate.reading_type == reading_type,
    ).first()
    if match:
        return match

    match = query.filter(AdviceTemplate.food_zone == "generic").first()
    if match:
        return match

    # Absolute fallback — should not normally happen if seed data is complete
    return AdviceTemplate(
        template_text=(
            "Habari {name}, tafadhali wasiliana na mhudumu wako wa afya "
            "kuhusu matokeo yako ya hivi karibuni. / Hello {name}, please "
            "contact your health worker about your recent reading."
        ),
        language=language,
    )


def build_advice(
    db: Session,
    name: str,
    diabetes_type: str,
    glucose_value: float,
    systolic: int,
    diastolic: int,
    risk_tier: str,
    food_zone: str,
    language: str,
    local_foods: dict,
    reading_type: str = "random",
) -> dict:
    """
    Main entry point: classify -> lookup -> fill template.
    Returns a dict with everything the caller (main.py) needs to log and send.
    """
    glucose_class = classify_glucose(db, glucose_value, reading_type)
    bp_class = classify_bp(systolic, diastolic)
    urgent = is_urgent(glucose_class, bp_class, risk_tier)

    template = select_template(
        db, diabetes_type, glucose_class, bp_class, risk_tier, food_zone, language,
        reading_type,
    )

    water = db.query(ApprovedContent).filter_by(
        content_key="water_line", review_status="approved"
    ).first()
    water_line = water.content_text if water else "Drink water through the day and avoid sugary drinks."
    template_includes_food = any(
        placeholder in template.template_text
        for placeholder in ("{starch}", "{protein}", "{veg}")
    )
    filled_text = template.template_text.format(
        name=name or "mwenyewe",
        starch=local_foods.get("starch", "ugali wa kawaida"),
        protein=local_foods.get("protein", "maharagwe au samaki"),
        veg=local_foods.get("vegetable", "mboga"),
        water_line=water_line,
    )
    if glucose_class not in {"Critical_Low", "Critical_High"} and water_line not in filled_text:
        filled_text = f"{filled_text} {water_line}"

    if language and str(language).lower() in {"sw", "swa", "ki_sw", "swahili"}:
        filled_text = _localize_rural_swahili(filled_text)

    return {
        "glucose_class": glucose_class,
        "bp_class": bp_class,
        "urgent": urgent,
        "template_id": template.id,
        "reading_type": reading_type,
        "message": filled_text,
        "_template_includes_food": template_includes_food,
    }
