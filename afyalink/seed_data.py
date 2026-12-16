"""
Seeds the database with:
- An extensive, clinically-informed set of local Kenyan foods for all 7 food zones:
  Central/Nairobi, Rift Valley, Nyanza, Coast, Western, Eastern/North Eastern, and Generic Fallback.
- Pre-approved advice templates for key decision table combinations (Diabetes Type x Glucose Class x BP Class x Risk Tier x Food Zone).

IMPORTANT: These recommendations use authentic local names, evaluate nutritional composition
(fiber, protein, complex carbs), and assess glycemic index (GI) and postprandial glucose impact.
"""
from app.database import SessionLocal, engine, Base
from app.migrations import run_migrations
from app.models import AdviceTemplate, ApprovedContent, GlucoseThreshold, LocalFood

Base.metadata.create_all(bind=engine)
run_migrations()
db = SessionLocal()


def clear_existing():
    db.query(AdviceTemplate).delete()
    db.query(LocalFood).delete()
    db.query(GlucoseThreshold).delete()
    db.query(ApprovedContent).delete()
    db.commit()


def seed_thresholds():
    """Draft operational bands only; a clinician must review before deployment."""
    bands = {
        "fasting": [(0, 54, "Critical_Low"), (54, 70, "Low"), (70, 100, "Normal"),
                    (100, 126, "Elevated"), (126, 250, "High"), (250, None, "Critical_High")],
        "post_meal": [(0, 54, "Critical_Low"), (54, 70, "Low"), (70, 141, "Normal"),
                      (141, 200, "Elevated"), (200, 300, "High"), (300, None, "Critical_High")],
        "random": [(0, 54, "Critical_Low"), (54, 70, "Low"), (70, 140, "Normal"),
                   (140, 200, "Elevated"), (200, 300, "High"), (300, None, "Critical_High")],
    }
    for reading_type, rows in bands.items():
        for min_value, max_value, class_name in rows:
            db.add(GlucoseThreshold(
                reading_type=reading_type, class_name=class_name,
                min_value=min_value, max_value=max_value, review_status="pending_review",
            ))
    db.add(ApprovedContent(
        content_key="water_line",
        content_text="Drink water through the day and avoid sugary drinks.",
        review_status="approved",
    ))
    db.commit()


def seed_local_foods():
    foods = [
        # =========================================================================
        # 1. CENTRAL & NAIROBI ZONE (Agikuyu / Embu / Meru / Nairobi)
        # =========================================================================
        # Starches
        ("central", "starch", "Nduma (arrowroot) ama Ngwaci (orange sweet potato)", "en",
         "Low-to-Moderate GI: Rich in soluble fiber, delays glucose absorption better than refined white maize ugali or bread."),
        ("central", "starch", "Ugali ya Wimbi / Mtama (millet/sorghum ugali)", "en",
         "Moderate GI: Whole-grain millet/sorghum provides complex starches and polyphenols that prevent rapid blood sugar spikes."),
        ("central", "starch", "Muthokoi (hulled maize with legumes)", "en",
         "Low GI: Intact maize kernels cooked with beans yield slow glucose release."),
        # Proteins
        ("central", "protein", "Njahi (black turtle beans) ama Minji (green peas)", "en",
         "Very Low GI: Exceptional resistant starch & protein; slows carbohydrate digestion significantly."),
        ("central", "protein", "Mwitemania (pinto beans) au Kuku wa kienyeji", "en",
         "Low GI / Zero GI: Lean protein & high soluble fiber that stabilizes postprandial glucose."),
        # Vegetables
        ("central", "vegetable", "Managu (nightshade), Terere (amaranth), na Kahurura (pumpkin leaves)", "en",
         "Minimal GI: Dense in iron, calcium, and bioactive polyphenols that enhance insulin sensitivity."),
        ("central", "vegetable", "Sukuma wiki na Kunde (cowpea leaves)", "en",
         "Minimal GI: High dietary fiber for satiety and blood glucose blunting."),

        # =========================================================================
        # 2. RIFT VALLEY ZONE (Kalenjin / Maasai / Samburu / Turkana)
        # =========================================================================
        # Starches
        ("rift_valley", "starch", "Kimnyet / Ugali ya Wimbi na Mtama (millet/sorghum ugali)", "en",
         "Low-to-Moderate GI: Traditional millet & sorghum ugali slow digestion compared to white maize."),
        ("rift_valley", "starch", "Nduma (arrowroot) ama Ngwaci", "en",
         "Moderate GI: Excellent source of dietary fiber and complex carbohydrates."),
        # Proteins
        ("rift_valley", "protein", "Mursik (fermented milk) na Kipkosoit (beans)", "en",
         "Low GI: Probiotic fermented milk improves gut health and glycemic control; beans add soluble fiber."),
        ("rift_valley", "protein", "Mbazi (pigeon peas) au Mbuzi wa kienyeji (lean goat meat)", "en",
         "Low / Zero GI: High protein, minimal insulin spike."),
        # Vegetables
        ("rift_valley", "vegetable", "Isageek / Saget (spider plant) na Suchot (pumpkin leaves)", "en",
         "Minimal GI: Bitter traditional greens contain saponins and flavonoids that slow carbohydrate absorption."),
        ("rift_valley", "vegetable", "Mitoo na Kunde (cowpea greens)", "en",
         "Minimal GI: High fiber, essential micronutrients for blood pressure and glucose control."),

        # =========================================================================
        # 3. NYANZA ZONE (Luo / Gusii)
        # =========================================================================
        # Starches
        ("nyanza", "starch", "Kuon Bel / Kuon Kal (sorghum/millet ugali) au Rabuon (sweet potato)", "en",
         "Low-to-Moderate GI: Whole sorghum and finger millet ugali have a lower glycemic index than refined white cornmeal."),
        ("nyanza", "starch", "Nduma (arrowroot)", "en",
         "Moderate GI: Rich in resistant starch and potassium."),
        # Proteins
        ("nyanza", "protein", "Omena (lake sardines) na Samaki / Ngege (tilapia fish)", "en",
         "Zero GI: Packed with omega-3 fatty acids, calcium, and high-quality protein with zero glucose impact."),
        ("nyanza", "protein", "Aliya (sun-dried smoked beef) au Oganda (beans)", "en",
         "Zero / Low GI: High protein, promotes satiety and muscle preservation."),
        # Vegetables
        ("nyanza", "vegetable", "Osuga (managu), Mitoo (slenderleaf), na Dek (spider plant)", "en",
         "Minimal GI: Traditional nutrient-rich leafy greens that reduce post-meal blood sugar levels."),
        ("nyanza", "vegetable", "Akeyo, Kanunah, na Kube (sweet potato greens)", "en",
         "Minimal GI: High dietary fiber slows gastric emptying."),

        # =========================================================================
        # 4. COAST ZONE (Mijikenda / Swahili / Taita-Taveta)
        # =========================================================================
        # Starches
        ("coast", "starch", "Nduma / Viazi Vikuu (yams & arrowroot) au Mhogo wa kuchemsha (boiled cassava)", "en",
         "Moderate GI: Whole boiled tubers have a lower glycemic response than white rice or mahamri."),
        ("coast", "starch", "Ugali wa Mtama (sorghum ugali)", "en",
         "Low-to-Moderate GI: Healthy alternative to refined starches."),
        # Proteins
        ("coast", "protein", "Samaki wa kupaka/kuchemsha (boiled/grilled fish) na Pweza (octopus)", "en",
         "Zero GI: Lean coastal seafood provides essential protein without raising blood sugar."),
        ("coast", "protein", "Mchoroko (mung beans) au Mbazi (pigeon peas)", "en",
         "Low GI: High soluble fiber; prepare with light coconut milk."),
        # Vegetables
        ("coast", "vegetable", "Mchicha (amaranth greens), Kunde, na Kisamvu (cassava leaves)", "en",
         "Minimal GI: Rich in iron, calcium, and dietary fiber."),
        ("coast", "vegetable", "Mlenda (jute mallow)", "en",
         "Minimal GI: Soluble mucilage delays carbohydrate breakdown and glucose absorption."),

        # =========================================================================
        # 5. WESTERN ZONE (Luhya)
        # =========================================================================
        # Starches
        ("western", "starch", "Obusuma bwa Amabele / Obule (sorghum & finger millet ugali)", "en",
         "Low-to-Moderate GI: Whole-grain ugali provides steady, sustained energy without rapid glycemic spikes."),
        ("western", "starch", "Amatsuma (boiled sweet potatoes / yams)", "en",
         "Moderate GI: Rich in complex carbohydrates and vitamin A."),
        # Proteins
        ("western", "protein", "Ingokho (local free-range chicken) na Tsishendu / Tsimbande (bambara nuts)", "en",
         "Zero / Low GI: Bambara nuts and indigenous chicken provide complete protein and slow-digesting fat/fiber."),
        ("western", "protein", "Chinambwa (cowpeas / beans)", "en",
         "Low GI: High-fiber legume."),
        # Vegetables
        ("western", "vegetable", "Mrenda (jute mallow), Sutsa (managu), na Tsimboka (amaranth)", "en",
         "Minimal GI: Mrenda's natural viscous fiber reduces postprandial blood glucose excursions."),
        ("western", "vegetable", "Likube (pumpkin leaves) na Murere", "en",
         "Minimal GI: Traditional greens rich in antioxidants."),

        # =========================================================================
        # 6. EASTERN & NORTH EASTERN ZONE (Kamba / Maasai / Borana / Somali)
        # =========================================================================
        # Starches
        ("eastern", "starch", "Muthokoi (hulled corn & beans)", "en",
         "Low GI: Whole grain corn kernels combined with legumes give a low glycemic response."),
        ("eastern", "starch", "Kimanga (mashed sweet potato/cassava with pigeon peas)", "en",
         "Low-to-Moderate GI: Fiber-rich combination food."),
        # Proteins
        ("eastern", "protein", "Mbazi (pigeon peas) na Nyama ya Ngamia (lean camel meat)", "en",
         "Low / Zero GI: Camel meat is exceptionally lean and zero GI; pigeon peas offer slow-release energy."),
        ("eastern", "protein", "Nyama ya Mbuzi (goat meat) au Suupu wa mifupa (herbal bone broth)", "en",
         "Zero GI: Protein and mineral-rich broth without glucose impact."),
        # Vegetables
        ("eastern", "vegetable", "Kunde / Kyang'ee (cowpea leaves) na Kithembe", "en",
         "Minimal GI: Highly nutritious leafy green."),
        ("eastern", "vegetable", "Sukuma wiki na Spinach", "en",
         "Minimal GI: Standard low GI vegetables."),

        # =========================================================================
        # 7. GENERIC FALLBACK ZONE
        # =========================================================================
        # Starches
        ("generic", "starch", "Nduma (arrowroot), Ngwaci (sweet potato), au Ugali ya Wimbi/Mtama", "en",
         "Low-to-Moderate GI: Prefer whole-grain ugali or root tubers over white maize ugali and white bread."),
        # Proteins
        ("generic", "protein", "Beans (njahi/green grams), Omena, Samaki (fish), au Kuku wa kienyeji", "en",
         "Low / Zero GI: Superior protein options that stabilize blood sugar."),
        # Vegetables
        ("generic", "vegetable", "Sukuma wiki, Managu, Terere / Mchicha, na Kunde", "en",
         "Minimal GI: Eat generously to slow glucose absorption and boost fiber."),
    ]
    for zone, cat, name, lang, note in foods:
        db.add(LocalFood(food_zone=zone, category=cat, local_name=name, language=lang, glycemic_note=note))
    db.commit()


def seed_templates():
    """
    Covers: diabetes_type x glucose_class x risk_tier x food_zone combinations.
    Uses placeholders {name}, {starch}, {protein}, {veg} which are filled dynamically
    from the patient's regional food zone.
    """
    templates = []

    # ---------- TYPE 2 ----------
    t2_generic_rows = [
        ("Normal", "Normal", "Low", "generic",
         "Habari {name}! Sukari yako iko sawa leo (Normal). Endelea na mlo bora wenye mboga kama {veg} na protini ya {protein}. "
         "Ukila ugali/wali, chagua kiasi kidogo tu cha {starch}."),

        ("Elevated", "Normal", "Low", "generic",
         "Habari {name}, sukari yako iko juu kidogo leo. Punguza ugali au rice na badala yake tumia kiasi kidogo cha {starch}. "
         "Ongeza {veg} nyingi na protini ya {protein}. Kunywa maji mengi ya kutosha."),

        ("Elevated", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu kidogo. Uwe makini na chakula chako: punguza {starch} kwa kiasi kikubwa, "
         "kula {veg} kwa wingi na protini kama {protein}. Fikiria kumwona mhudumu wa afya wiki hii."),

        ("High", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu sana. Epuka ugali mweupe na sukari. Kula mboga za {veg} kwa wingi na protini ya {protein}. "
         "Tafadhali panga kumuona mhudumu wako wa afya hivi karibuni."),

        ("High", "High", "High", "generic",
         "TAHADHARI {name}: Sukari na shinikizo la damu (BP) vyote viko juu. Hii ni hatari kwa afya yako. "
         "Wasiliana na mhudumu wako wa afya HARAKA leo. Punguza chumvi na usile {starch} mwingi."),

        ("Critical_High", "Normal", "High", "generic",
         "TAHADHARI KUBWA {name}: Sukari yako iko juu SANA. Hii inaweza kuleta shida ya dharura. "
         "Muone daktari au mhudumu wa afya HARAKA SANA leo!"),

        ("Critical_Low", "Normal", "High", "generic",
         "TAHADHARI {name}: Sukari yako iko CHINI SANA. Kula ama kunywa kitu chenye sukari (mfano juisi/sukari kijiko kimoja) sasa hivi, "
         "kisha wasiliana na mhudumu wa afya mara moja."),
    ]

    for glucose_class, bp_class, risk_tier, zone, text in t2_generic_rows:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type2", glucose_class=glucose_class,
            bp_class=bp_class, risk_tier=risk_tier, food_zone=zone, template_text=text,
        ))

    # Zone-specific Type 2 Templates for common Elevated & High states
    zone_specific_t2 = [
        # Central & Nairobi
        ("central", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza ugali mweupe, badala yake kula kiasi kidogo cha {starch}. "
         "Kula {veg} kwa wingi pamoja na protini bora ya {protein}. Kunywa maji mengi."),
        ("central", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Punguza wanga na ule {veg} kwa wingi na {protein}. Wasiliana na CHP wako."),

        # Rift Valley
        ("rift_valley", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza ugali mwingi; jaribu {starch} kwa kiasi kidogo "
         "pamoja na mboga za {veg} na protini kama {protein}. Kunywa maji mengi."),
        ("rift_valley", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Punguza wanga mwingi, ongeza {veg} na protini ya {protein}. Wasiliana na mhudumu wa afya."),

        # Nyanza
        ("nyanza", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza kuon/ugali mweupe, chagua {starch} kwa kiasi kidogo. "
         "Kula protini nzuri kama {protein} na mboga za {veg}. Kunywa maji ya kutosha."),
        ("nyanza", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Punguza kuon, ongeza {protein} na {veg} nyingi. Muone mhudumu wa afya."),

        # Coast
        ("coast", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza wali na mahamri, tumia {starch} kwa kiasi kidogo tu. "
         "Ongeza {protein} na mboga kama {veg}. Kunywa maji mengi."),
        ("coast", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Epuka wanga mwingi na nazi nyingi, kula {protein} na {veg}. Muone mhudumu wa afya."),

        # Western
        ("western", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza obusuma mwingi, chagua {starch} kidogo "
         "pamoja na mboga za {veg} na protini kama {protein}. Kunywa maji mengi."),
        ("western", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Punguza obusuma, kula {veg} na {protein} kwa wingi. Wasiliana na mhudumu wa afya."),

        # Eastern & North Eastern
        ("eastern", "Elevated", "Normal", "Low",
         "Habari {name}, sukari yako iko juu kidogo. Punguza wanga mwingi na ule {starch} kwa kiasi kidogo, "
         "ongeza protini kama {protein} na mboga za {veg}. Kunywa maji mengi."),
        ("eastern", "High", "Normal", "Moderate",
         "Habari {name}, sukari yako iko juu. Punguza wanga, kula {protein} na mboga za {veg}. Panga kumuona mhudumu wa afya."),
    ]

    for zone, g_class, bp_c, risk_t, text in zone_specific_t2:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type2", glucose_class=g_class,
            bp_class=bp_c, risk_tier=risk_t, food_zone=zone, template_text=text,
        ))

    # ---------- TYPE 1 (insulin-timing focus, NEVER dosage) ----------
    t1_rows = [
        ("Normal", "Normal", "Low", "generic",
         "Habari {name}, sukari yako iko sawa. Endelea kufuata ratiba yako ya insulini kama daktari wako alivyoagiza na ule mlo bora wenye {veg} na {protein}."),
        ("Elevated", "Normal", "Moderate", "generic",
         "Habari {name}, sukari yako iko juu kidogo. Hakikisha unafuata ratiba yako ya insulini kwa wakati. Punguza {starch} na ule {veg} na {protein}."),
        ("High", "Normal", "High", "generic",
         "Habari {name}, sukari yako iko juu. Fuata ratiba yako ya insulini na wasiliana na daktari wako HARAKA kupitia upya mpango wako."),
        ("Critical_High", "Normal", "High", "generic",
         "TAHADHARI {name}: Sukari yako iko juu SANA. Wasiliana na mhudumu wa afya ama daktari wako HARAKA SANA."),
        ("Critical_Low", "Normal", "High", "generic",
         "TAHADHARI {name}: Sukari yako iko CHINI SANA. Kula au kunywa kitu chenye sukari sasa hivi kisha wasiliana na daktari wako mara moja."),
    ]
    for glucose_class, bp_class, risk_tier, zone, text in t1_rows:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="type1", glucose_class=glucose_class,
            bp_class=bp_class, risk_tier=risk_tier, food_zone=zone, template_text=text,
        ))

    # ---------- UNDIAGNOSED ----------
    for glucose_class in ["Low", "Normal", "Elevated", "High", "Critical_High", "Critical_Low"]:
        templates.append(AdviceTemplate(
            language="en", diabetes_type="undiagnosed", glucose_class=glucose_class,
            bp_class="Normal", risk_tier="Low", food_zone="generic",
            template_text=(
                "Habari {name}, matokeo yako yanaonyesha unahitaji kuonana na mhudumu wa afya kwa uchunguzi zaidi wa kisukari. "
                "Tafadhali panga ziara kwenye kituo cha afya kilicho karibu nawe."
            ),
        ))

    for t in templates:
        t.reading_type = "random"
        if t.glucose_class not in {"Critical_Low", "Critical_High"}:
            t.template_text += " Food guidance: {starch}; {protein}; {veg}. {water_line}"
        if len(t.template_text) > 459:
            print(f"FLAG: template exceeds three SMS segments ({len(t.template_text)} chars): {t.id}")
        db.add(t)
    db.commit()
    print(f"Seeded {len(templates)} advice templates and local foods.")


if __name__ == "__main__":
    clear_existing()
    seed_local_foods()
    seed_thresholds()
    seed_templates()
    db.close()
    print("Seeding complete.")
