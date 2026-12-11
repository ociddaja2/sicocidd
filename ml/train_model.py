import argparse
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path

import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_score,
    recall_score,
    f1_score,
)
from sklearn.model_selection import StratifiedGroupKFold

from ml.schema import FEATURES, LABELS


DEFAULT_CSV = Path("data/raw/sensor_samples.csv")
DEFAULT_MODEL = Path("artifacts/environment_classifier.joblib")


def load_dataset(path):
    rows = []
    labels = []
    groups = []
    with path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        required = set(FEATURES) | {"label", "session_id"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(
                "CSV wajib memiliki kolom: {}".format(", ".join(sorted(required)))
            )

        for line_number, row in enumerate(reader, start=2):
            row = {
                str(key): str(value)
                for key, value in row.items()
            }
            label = row["label"].strip()
            if label not in LABELS:
                raise ValueError(
                    "Label tidak valid pada baris {}: {}".format(line_number, label)
                )
            try:
                values = [float(row[name]) for name in FEATURES]
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "Nilai fitur tidak valid pada baris {}".format(line_number)
                ) from exc
            if not all(math.isfinite(value) for value in values):
                raise ValueError(
                    "Nilai fitur harus finite pada baris {}".format(line_number)
                )
            session_id = row["session_id"].strip()
            if not session_id:
                raise ValueError(
                    "session_id kosong pada baris {}".format(line_number)
                )
            rows.append(values)
            labels.append(label)
            groups.append(session_id)
    return rows, labels, groups


def split_by_session(features, labels, groups):
    class_sessions = defaultdict(set)
    for label, session_id in zip(labels, groups):
        class_sessions[label].add(session_id)
    insufficient = [
        label for label in LABELS if len(class_sessions[label]) < 2
    ]
    if insufficient:
        raise ValueError(
            "Perlu minimal 2 sesi pengambilan terpisah untuk setiap kelas: {}".format(
                ", ".join(insufficient)
            )
        )

    splitter = StratifiedGroupKFold(
        n_splits=2,
        shuffle=True,
        random_state=42,
    )
    train_indices, test_indices = next(
        splitter.split(features, labels, groups)
    )
    x_train = [features[index] for index in train_indices]
    x_test = [features[index] for index in test_indices]
    y_train = [labels[index] for index in train_indices]
    y_test = [labels[index] for index in test_indices]
    if set(y_train) != set(LABELS) or set(y_test) != set(LABELS):
        raise ValueError(
            "Train/test tidak memuat semua kelas; kumpulkan lebih banyak sesi per kelas"
        )
    return x_train, x_test, y_train, y_test


def main():
    parser = argparse.ArgumentParser(description="Latih classifier kondisi lingkungan.")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()

    if not args.csv.is_file():
        raise FileNotFoundError("Dataset tidak ditemukan: {}".format(args.csv))

    features, labels, groups = load_dataset(args.csv)
    counts = Counter(labels)
    if len(features) < 150:
        raise ValueError("Dataset harus berisi minimal 150 baris; ditemukan {}".format(len(features)))
    if set(counts) != set(LABELS):
        raise ValueError("Dataset harus memuat ketiga label: {}".format(", ".join(LABELS)))

    x_train, x_test, y_train, y_test = split_by_session(
        features, labels, groups
    )
    model = RandomForestClassifier(
        n_estimators=150,
        class_weight="balanced",
        random_state=42,
    )
    model.fit(x_train, y_train)
    predictions = model.predict(x_test)

    print("Jumlah sampel: {}".format(len(features)))
    print("Jumlah per kelas: {}".format(dict(counts)))
    print("Accuracy : {:.3f}".format(accuracy_score(y_test, predictions)))
    print("Precision: {:.3f}".format(
        precision_score(y_test, predictions, labels=LABELS, average="macro", zero_division=0)
    ))
    print("Recall   : {:.3f}".format(
        recall_score(y_test, predictions, labels=LABELS, average="macro", zero_division=0)
    ))
    print("F1-score : {:.3f}".format(
        f1_score(y_test, predictions, labels=LABELS, average="macro", zero_division=0)
    ))
    print("\nLaporan per kelas:")
    print(classification_report(
        y_test,
        predictions,
        labels=LABELS,
        target_names=LABELS,
        zero_division=0,
    ))
    print("Confusion matrix (baris=aktual, kolom=prediksi):")
    print(confusion_matrix(y_test, predictions, labels=LABELS))

    args.model.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({
        "model": model,
        "features": list(FEATURES),
        "labels": list(LABELS),
    }, args.model)
    print("\nModel tersimpan: {}".format(args.model))


if __name__ == "__main__":
    main()
