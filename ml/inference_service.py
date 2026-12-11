import json
import uuid
from datetime import datetime
from pathlib import Path

import joblib
import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from ml.config import MQTT_HOST, MQTT_PORT
from ml.schema import features_from_payload, topics_for
from ml.train_model import DEFAULT_MODEL


def main():
    model_path = Path(DEFAULT_MODEL)
    if not model_path.is_file():
        raise FileNotFoundError(
            "Model belum ada. Jalankan python -m ml.train_model terlebih dahulu."
        )

    bundle = joblib.load(model_path)
    model = bundle["model"]
    topics = topics_for()

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print("MQTT connection gagal: {}".format(reason_code))
            client.disconnect()
            return
        client.subscribe(topics["data"])
        print("Inference aktif pada {}".format(topics["data"]))

    def on_message(client, userdata, message):
        try:
            sensor_data = json.loads(message.payload.decode("utf-8"))
            features = features_from_payload(sensor_data)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            print("Pesan sensor diabaikan: {}".format(exc))
            return

        label = str(model.predict([features])[0])
        class_index = list(model.classes_).index(label)
        confidence = float(model.predict_proba([features])[0][class_index])
        result = {
            "class": label,
            "confidence": round(confidence, 4),
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
        client.publish(topics["cmd"], json.dumps(result), qos=0)
        print("Prediksi: {}".format(result))

    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id="sic8-inference-" + uuid.uuid4().hex[:8],
    )
    client.on_connect = on_connect
    client.on_message = on_message
    print("Menghubungkan ke {}:{} ...".format(MQTT_HOST, MQTT_PORT))
    client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.loop_forever()


if __name__ == "__main__":
    main()
