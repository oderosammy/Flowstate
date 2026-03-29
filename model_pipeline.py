"""Lightweight model pipeline for edge traffic classification.

Usage:
  python3 model_pipeline.py --input training.csv --output model.joblib
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
from typing import Optional, Tuple

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


FEATURES_NUMERIC = [
    "pps",
    "bps",
    "pkt_size_p50",
    "pkt_size_p95",
    "iat_ms_p95",
    "syn_ratio",
    "ack_ratio",
    "flow_duration_s",
]
FEATURES_CATEGORICAL = ["proto", "direction"]
LABEL = "app_class"


def load_dataset(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    required = set(FEATURES_NUMERIC + FEATURES_CATEGORICAL + [LABEL])
    missing = required.difference(df.columns)
    if missing:
        raise ValueError(f"Dataset missing columns: {sorted(missing)}")
    return df


def build_pipeline() -> Pipeline:
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", "passthrough", FEATURES_NUMERIC),
            ("cat", OneHotEncoder(handle_unknown="ignore"), FEATURES_CATEGORICAL),
        ]
    )
    model = RandomForestClassifier(
        n_estimators=120,
        max_depth=14,
        min_samples_leaf=2,
        n_jobs=-1,
        random_state=42,
        class_weight="balanced_subsample",
    )
    return Pipeline([("prep", preprocessor), ("model", model)])


def train_eval(df: pd.DataFrame) -> Tuple[Pipeline, dict]:
    X = df[FEATURES_NUMERIC + FEATURES_CATEGORICAL]
    y = df[LABEL]

    x_train, x_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    pipe = build_pipeline()
    pipe.fit(x_train, y_train)
    preds = pipe.predict(x_test)
    report = classification_report(y_test, preds, output_dict=True, zero_division=0)
    return pipe, report


def sign_manifest(payload: bytes, private_key_b64: Optional[str]) -> Optional[str]:
    if not private_key_b64:
        return None
    key_bytes = base64.b64decode(private_key_b64)
    key = Ed25519PrivateKey.from_private_bytes(key_bytes)
    signature = key.sign(payload)
    return base64.b64encode(signature).decode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", type=Path, default=Path("model-report.json"))
    parser.add_argument("--manifest", type=Path, default=Path("model-manifest.json"))
    parser.add_argument(
        "--private-key-b64",
        type=str,
        default=None,
        help="Base64-encoded Ed25519 32-byte private key for signing manifest",
    )
    parser.add_argument("--artifact-name", type=str, default="traffic-classifier-model")
    parser.add_argument("--artifact-version", type=str, default="v1")
    args = parser.parse_args()

    df = load_dataset(args.input)
    model, report = train_eval(df)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, args.output)
    args.report.write_text(json.dumps(report, indent=2))

    artifact_sha = hashlib.sha256(args.output.read_bytes()).hexdigest()
    manifest_payload = {
        "name": args.artifact_name,
        "version": args.artifact_version,
        "sha256": artifact_sha,
    }
    payload_bytes = json.dumps(manifest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature_b64 = sign_manifest(payload_bytes, args.private_key_b64)
    if signature_b64:
        manifest_payload["signature_b64"] = signature_b64
    args.manifest.write_text(json.dumps(manifest_payload, indent=2))

    macro = report.get("macro avg", {})
    print(
        json.dumps(
            {
                "model_path": str(args.output),
                "report_path": str(args.report),
                "manifest_path": str(args.manifest),
                "macro_f1": round(macro.get("f1-score", 0.0), 4),
            }
        )
    )


if __name__ == "__main__":
    main()
