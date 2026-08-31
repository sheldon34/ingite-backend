"""
Trains the SUPPLEMENTARY ML risk-scoring model used by AfyaLink.

IMPORTANT — read before treating this model's numbers as clinical fact:
- Trained on the public Pima Indians Diabetes dataset (768 records, women of
  Pima Indian heritage, USA, 1988). This is NOT Kenyan patient data.
- This model is a v1 placeholder / hackathon-demo-grade risk indicator, not a
  clinically validated tool.
- It is used only to compute a supplementary risk_tier (Low/Moderate/High)
  that becomes one INPUT to the rules-based decision table
  (see app/advice_engine.py) — it never writes advice text itself, and never
  overrides the deterministic rules engine.
- Retrain this on real, consented Kenyan patient data once the platform has
  collected enough history — the pipeline below is written so that's a drop-in
  swap (same feature columns), not a rewrite.

Run: python3 train_ml_model.py
Produces: model/risk_model.joblib
"""
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import classification_report, roc_auc_score
import joblib
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "data", "pima.csv")
MODEL_DIR = os.path.join(BASE_DIR, "model")
MODEL_PATH = os.path.join(MODEL_DIR, "risk_model.joblib")

COLUMNS = [
    "pregnancies", "glucose", "blood_pressure", "skin_thickness",
    "insulin", "bmi", "diabetes_pedigree", "age", "outcome",
]

def main():
    df = pd.read_csv(CSV_PATH, names=COLUMNS)

    # Features we can realistically get from our USSD flow: glucose, BP, age.
    # (We don't collect BMI/skin_thickness/insulin/pregnancies via USSD, so we
    # train primarily on the fields we'll actually have at inference time.)
    feature_cols = ["glucose", "blood_pressure", "age"]
    X = df[feature_cols]
    y = df["outcome"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    model = GradientBoostingClassifier(
        n_estimators=100, max_depth=3, learning_rate=0.1, random_state=42
    )
    model.fit(X_train, y_train)

    preds = model.predict(X_test)
    proba = model.predict_proba(X_test)[:, 1]

    print("=== AfyaLink ML Risk Model — Training Report ===")
    print(f"Trained on {len(X_train)} records, tested on {len(X_test)}")
    print(f"Features used: {feature_cols}")
    print(classification_report(y_test, preds))
    print(f"ROC-AUC: {roc_auc_score(y_test, proba):.3f}")
    print(
        "\nNOTE: this is a demo-grade model trained on a public, non-Kenyan "
        "dataset. Treat its accuracy numbers as illustrative, not clinically "
        "validated. It feeds a SUPPLEMENTARY risk tier only — the rules "
        "engine remains the safety-critical decision-maker."
    )

    os.makedirs(MODEL_DIR, exist_ok=True)
    joblib.dump({"model": model, "feature_cols": feature_cols}, MODEL_PATH)
    print(f"\nSaved model to {MODEL_PATH}")


if __name__ == "__main__":
    main()
