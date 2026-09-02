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
from .models import AdviceTemplate, LocalFood


def _food_tokens(food_text):
    if isinstance(food_text, str):
        return [part.strip().lower() for part in food_text.split(",") if part.strip()]
    return [str(part).strip().lower() for part in (food_text or []) if str(part).strip()]


def build_food_advice(db: Session, available_foods, food_zone: str) -> dict:
    """Match reported foods to the reviewed catalog and produce bounded guidance."""
    tokens = _food_tokens(available_foods)
    foods = db.query(LocalFood).filter(
        LocalFood.language == "en",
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
        parts.append("Take: " + "; ".join(take) + ".")
    if starch:
        parts.append("Limit portions of: " + "; ".join(starch) + ". Pair with vegetables or protein.")
    if limit and not starch:
        parts.append("Avoid or limit: " + "; ".join(limit) + ".")
    if unknown:
        parts.append("Not recognized: " + "; ".join(unknown) + ". Ask a health worker before relying on it.")
    if not parts:
        parts.append("Choose vegetables and beans, fish, or lean meat if available. Limit sugary drinks and large starch portions.")

    return {
        "matched_foods": [food.local_name for food in matched],
        "unknown_foods": unknown,
        "message": "Food guidance: " + " ".join(parts),
    }


def classify_glucose(value: float) -> str:
    if value < 54:
        return "Critical_Low"
    elif value < 70:
        return "Low"
    elif value <= 99:
        return "Normal"
    elif value <= 125:
        return "Elevated"
    elif value <= 250:
        return "High"
    else:
        return "Critical_High"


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

    # Try exact match including bp + risk_tier + food_zone
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.risk_tier == risk_tier,
        AdviceTemplate.food_zone == fz,
    ).first()
    if match:
        return match

    # Relax food_zone (use a generic zone template)
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.risk_tier == risk_tier,
        AdviceTemplate.food_zone == "generic",
    ).first()
    if match:
        return match

    # Relax risk_tier
    match = query.filter(
        AdviceTemplate.bp_class == bp_class,
        AdviceTemplate.food_zone == "generic",
    ).first()
    if match:
        return match

    # Relax bp_class too — glucose class + diabetes type is the bare minimum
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
) -> dict:
    """
    Main entry point: classify -> lookup -> fill template.
    Returns a dict with everything the caller (main.py) needs to log and send.
    """
    glucose_class = classify_glucose(glucose_value)
    bp_class = classify_bp(systolic, diastolic)
    urgent = is_urgent(glucose_class, bp_class, risk_tier)

    template = select_template(
        db, diabetes_type, glucose_class, bp_class, risk_tier, food_zone, language
    )

    filled_text = template.template_text.format(
        name=name or "there",
        starch=local_foods.get("starch", "your usual starch"),
        protein=local_foods.get("protein", "beans or fish"),
        veg=local_foods.get("vegetable", "vegetables"),
    )

    return {
        "glucose_class": glucose_class,
        "bp_class": bp_class,
        "urgent": urgent,
        "template_id": template.id,
        "message": filled_text,
    }
