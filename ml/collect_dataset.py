import argparse
import csv
import json
import uuid
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from ml.config import MQTT_HOST, MQTT_PORT
from ml.schema import (
    FEATURES,
    LABELS,
    features_from_payload,
    topics_for,
)


DEFAULT_CSV = Path("data/raw/sensor_samples.csv")


def main():
    parser = argparse.ArgumentParser(
        description="Simpan pembacaan sensor ESP32 sebagai CSV berlabel."
    )
    parser.add_argument("--label", choices=LABELS, required=True)
    parser.add_argument(
        "--count",
        type=int,
        default=50,
        help="Jumlah sampel untuk label ini (default: 50)",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_CSV)
    args = parser.parse_args()

    if args.count < 1:
        parser.error("--count harus lebih besar dari 0")

    topics = topics_for()
    session_id = uuid.uuid4().hex[:8]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_header = not args.output.exists() or args.output.stat().st_size == 0
    written = 0

    with args.output.open("a", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(
            csv_file,
            fieldnames=["timestamp", "session_id"] + list(FEATURES) + ["label"],
        )
        if write_header:
            writer.writeheader()

        def on_connect(client, userdata, flags, reason_code, properties):
            if reason_code.is_failure:
                print("MQTT connection gagal: {}".format(reason_code))
                client.disconnect()
                return
            client.subscribe(topics["data"])
            print(
                "Mendengarkan {} untuk label {} (sesi {})".format(
                    topics["data"], args.label, session_id
                )
            )

        def on_message(client, userdata, message):
            nonlocal written
            try:
                payload = json.loads(message.payload.decode("utf-8"))
                values = dict(zip(FEATURES, features_from_payload(payload)))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                print("Data sensor diabaikan: {}".format(exc))
                return

            writer.writerow({
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "session_id": session_id,
                **values,
                "label": args.label,
            })
            csv_file.flush()
            written += 1
            print("Sampel {}/{}: {}".format(written, args.count, values))
            if written >= args.count:
                client.disconnect()

        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id="sic8-collector-" + uuid.uuid4().hex[:8],
        )
        client.on_connect = on_connect
        client.on_message = on_message

        print("Menghubungkan ke {}:{} ...".format(MQTT_HOST, MQTT_PORT))
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
        client.loop_forever()

    if written < args.count:
        raise RuntimeError(
            "Collector berhenti sebelum cukup data: {}/{} sampel".format(
                written, args.count
            )
        )

    print(
        "Selesai: {} sampel sesi {} ditambahkan ke {}".format(
            written, session_id, args.output
        )
    )


if __name__ == "__main__":
    main()
