"""
Loads the trained risk model and computes a SUPPLEMENTARY risk tier.

This module's output is one INPUT to the rules-based decision table
(advice_engine.py) — it never generates advice text and never overrides the
deterministic rules engine. See train_ml_model.py for training details and
important caveats about the training data.
"""
import joblib
import os
import logging

_MODEL_PATH = os.path.join(os.path.dirname(__file__), "..", "model", "risk_model.joblib")
_model_bundle = None
MODEL_VERSION = "pima-v1-demo"
# The training data is the Pima dataset's 2-hour glucose test context. It is
# experimental: post_meal is the closest supported context; other reading
# types are explicitly labeled lower confidence in API/report responses.


def _load_model():
    global _model_bundle
    if _model_bundle is None:
        if not os.path.exists(_MODEL_PATH):
            raise FileNotFoundError(
                "Risk model not found. Run `python3 train_ml_model.py` first."
            )
        _model_bundle = joblib.load(_MODEL_PATH)
    return _model_bundle


def compute_risk(glucose: float, systolic: int, age: int, reading_type: str = "post_meal") -> dict:
    """
    Returns {"risk_tier": "Low"|"Moderate"|"High", "probability": float}

    Uses systolic BP as the model's 'blood_pressure' feature (closest match
    to the Pima dataset's diastolic-adjacent field — documented limitation).
    If BP wasn't measured this visit, falls back to a neutral value.
    """
    logger = logging.getLogger("afyalink.ml_risk")
    confidence = "high" if reading_type == "post_meal" else "lower"
    try:
        bundle = _load_model()
        model = bundle["model"]

        bp_value = systolic if systolic is not None else 120  # neutral fallback

        import pandas as pd
        X = pd.DataFrame([[glucose, bp_value, age]], columns=bundle["feature_cols"])
        probability = float(model.predict_proba(X)[0][1])

        if probability < 0.33:
            tier = "Low"
        elif probability < 0.66:
            tier = "Moderate"
        else:
            tier = "High"

        return {"risk_tier": tier, "probability": round(probability, 3), "confidence": confidence,
                "experimental": True}
    except Exception as e:
        # If the model fails to load or predict (e.g., missing custom module),
        # log the error and return a neutral "Moderate" risk so the pipeline
        # continues to send advice/SMS.
        logger.exception("ML model failure: %s", e)
        return {"risk_tier": "Moderate", "probability": 0.5, "confidence": confidence,
                "experimental": True}
