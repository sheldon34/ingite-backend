"""
Seeds the database with:
- A starter set of local foods for a couple of food zones (demo scope)
- Pre-approved advice templates covering the key decision-table combinations

IMPORTANT: these templates are DEMO/PLACEHOLDER content written for
illustration. Before any real patient receives these messages, they must be
reviewed and approved by an actual nutritionist/clinician familiar with
Kenyan dietary guidance for diabetes — see README.md.

Run: python3 seed_data.py
"""
from app.database import SessionLocal, engine, Base
from app.models import AdviceTemplate, LocalFood

Base.metadata.create_all(bind=engine)
db = SessionLocal()


def clear_existing():
    db.query(AdviceTemplate).delete()
    db.query(LocalFood).delete()
    db.commit()


def seed_local_foods():
    foods = [
        # Rift Valley zone
        ("rift_valley", "starch", "ugali", "en", "high glycemic — recommend smaller portion"),
        ("rift_valley", "protein", "maziwa/milk & beans", "en", "good option"),
        ("rift_valley", "vegetable", "sukuma wiki", "en", "good option, low glycemic"),
        # Nyanza zone
        ("nyanza", "starch", "ugali", "en", "high glycemic — recommend smaller portion"),
        ("nyanza", "protein", "fish (samaki)", "en", "good option"),
        ("nyanza", "vegetable", "managu / omena greens", "en", "good option"),
        # Coast zone
        ("coast", "starch", "wali (rice) / mahamri", "en", "moderate-high glycemic — smaller portion"),
        ("coast", "protein", "samaki wa nazi (fish)", "en", "good option, watch coconut milk quantity"),
        ("coast", "vegetable", "mchicha", "en", "good option"),
        # Generic fallback zone (used when a specific zone isn't seeded yet)
        ("generic", "starch", "ugali/rice/chapati", "en", "moderate portion recommended"),
        ("generic", "protein", "beans, fish, or lean meat", "en", "good option"),
        ("generic", "vegetable", "sukuma wiki or other greens", "en", "good option"),
    ]
    for zone, cat, name, lang, note in foods:
        db.add(LocalFood(food_zone=zone, category=cat, local_name=name, language=lang, glycemic_note=note))
    db.commit()


def seed_templates():
    """
    Covers: diabetes_type x glucose_class x risk_tier, with bp_class largely
    generalized to keep this starter set manageable. Real deployment should
    expand this significantly, with clinician review.
    """
    templates = []

    # ---------- TYPE 2 ----------
    t2_rows = [
        # (glucose_class, bp_class, risk_tier, food_zone, text)
        ("Normal", "Normal", "Low", "generic",
         "Habari {name}! Sukari yako iko sawa leo. Endelea na mlo wako wa kawaida wenye {veg} na {protein}. "
         "Keep it up — your levels look good today."),
        ("Elevated", "Normal", "Low", "generic",
         "Habari {name}, sukari yako iko juu kidogo. Punguza {starch}, ongeza {veg} na {protein}. Kunywa maji mengi."),
        ("Elevated", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu kidogo na tunapendekeza uwe makini zaidi. Punguza {starch} kwa kiasi kikubwa, "
         "ongeza {veg}. Fikiria kumtembelea daktari wiki hii."),
        ("High", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu. Punguza {starch} sana, ongeza {veg} na {protein}. "
         "Tafadhali panga kumuona mhudumu wa afya hivi karibuni."),
        ("High", "High", "High", "generic",
         "Habari {name}, sukari na shinikizo la damu vyako viko juu. Hii ni muhimu — tafadhali wasiliana na "
         "mhudumu wako wa afya HARAKA. Punguza chumvi na {starch}."),
        ("Critical_High", "Normal", "High", "generic",
         "TAHADHARI {name}: sukari yako iko juu SANA. Tafadhali muone daktari/mhudumu wa afya HARAKA SANA leo."),
        ("Critical_Low", "Normal", "High", "generic",
         "TAHADHARI {name}: sukari yako iko CHINI SANA. Kula/kunywa kitu chenye sukari sasa hivi na wasiliana na "
         "mhudumu wako wa afya haraka."),
    ]
    for glucose_class, bp_class, risk_tier, zone, text in t2_rows:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type2", glucose_class=glucose_class,
            bp_class=bp_class, risk_tier=risk_tier, food_zone=zone, template_text=text,
        ))

    # Zone-specific Type 2 examples (Rift Valley, Nyanza, Coast) for the most
    # common case (Elevated/Normal/Low) to demonstrate localization —
    # expand this pattern across all zones/combinations for full coverage.
    zone_specific = [
        ("rift_valley", "Habari {name}, sukari yako iko juu kidogo. Badala ya ugali mwingi, jaribu kiasi kidogo "
                         "pamoja na {veg} nyingi na {protein}. Kunywa maji mengi."),
        ("nyanza", "Habari {name}, sukari yako iko juu kidogo. Punguza ugali, ongeza {protein} na {veg}. "
                    "Kunywa maji mengi."),
        ("coast", "Habari {name}, sukari yako iko juu kidogo. Punguza wali, chagua {protein} na {veg} zaidi. "
                   "Punguza nazi nyingi."),
    ]
    for zone, text in zone_specific:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type2", glucose_class="Elevated",
            bp_class="Normal", risk_tier="Low", food_zone=zone, template_text=text,
        ))

    # ---------- TYPE 1 (insulin-timing focus, NEVER a dose amount) ----------
    t1_rows = [
        ("Normal", "Normal", "Low", "generic",
         "Habari {name}, sukari yako iko sawa. Endelea kufuata ratiba yako ya insulini kama daktari alivyoagiza."),
        ("Elevated", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu kidogo. Hakikisha unafuata ratiba yako ya insulini. Ikiwa hii inaendelea, "
         "muone daktari wako kupitia upya mpango wako."),
        ("High", "Normal", "High", "generic",
         "Habari {name}, sukari yako iko juu. Fuata ratiba yako ya insulini na wasiliana na daktari wako HARAKA "
         "kupitia upya mpango wako wa matibabu."),
        ("Critical_High", "Normal", "High", "generic",
         "TAHADHARI {name}: sukari yako iko juu SANA. Wasiliana na mhudumu wa afya/daktari wako HARAKA SANA."),
        ("Critical_Low", "Normal", "High", "generic",
         "TAHADHARI {name}: sukari yako iko CHINI SANA. Kula/kunywa kitu chenye sukari sasa hivi na wasiliana na "
         "mhudumu wa afya HARAKA."),
    ]
    for glucose_class, bp_class, risk_tier, zone, text in t1_rows:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type1", glucose_class=glucose_class,
            bp_class=bp_class, risk_tier=risk_tier, food_zone=zone, template_text=text,
        ))

    # ---------- UNDIAGNOSED (always the same safe default) ----------
    for glucose_class in ["Low", "Normal", "Elevated", "High", "Critical_High", "Critical_Low"]:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="undiagnosed", glucose_class=glucose_class,
            bp_class="Normal", risk_tier="Low", food_zone="generic",
            template_text=(
                "Habari {name}, matokeo yako yanaonyesha unahitaji kuonana na mhudumu wa afya kwa uchunguzi zaidi "
                "wa kisukari. Tafadhali panga ziara kwenye kituo cha afya kilicho karibu nawe."
            ),
        ))

    for t in templates:
        db.add(t)
    db.commit()
    print(f"Seeded {len(templates)} advice templates and local foods.")


if __name__ == "__main__":
    clear_existing()
    seed_local_foods()
    seed_templates()
    db.close()
    print("Seeding complete.")
