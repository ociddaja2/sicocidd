import json
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

import joblib
import pandas as pd
import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
import streamlit as st

from ml.config import MQTT_HOST, MQTT_PORT
from ml.schema import (
    FEATURES,
    TEAM_ID,
    features_from_payload,
    topics_for,
)
from ml.train_model import DEFAULT_MODEL


@st.cache_resource
def create_mqtt_state():
    topics = topics_for()
    state = {
        "connected": False,
        "error": None,
        "readings": deque(maxlen=120),
        "prediction": None,
        "prediction_received_at": None,
        "lock": threading.Lock(),
    }

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            with state["lock"]:
                state["error"] = "MQTT connection gagal: {}".format(reason_code)
                state["connected"] = False
            return
        client.subscribe([(topics["data"], 0), (topics["cmd"], 0)])
        with state["lock"]:
            state["connected"] = True
            state["error"] = None

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        with state["lock"]:
            state["connected"] = False
            if reason_code.is_failure:
                state["error"] = "MQTT terputus: {}".format(reason_code)

    def on_message(client, userdata, message):
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            with state["lock"]:
                state["error"] = "Pesan MQTT tidak valid: {}".format(exc)
            return

        with state["lock"]:
            if message.topic == topics["data"]:
                try:
                    values = dict(zip(FEATURES, features_from_payload(payload)))
                except ValueError as exc:
                    state["error"] = str(exc)
                    return
                received_at = datetime.now()
                state["readings"].append({
                    "timestamp": received_at.timestamp(),
                    "time": received_at.strftime("%H:%M:%S"),
                    **values,
                })
            elif message.topic == topics["cmd"]:
                state["prediction"] = payload
                state["prediction_received_at"] = time.time()

    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id="sic8-dashboard-{}".format(uuid.uuid4().hex[:8]),
    )
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    try:
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
        client.loop_start()
        state["client"] = client
    except (OSError, ValueError) as exc:
        state["error"] = "Tidak dapat menghubungi broker MQTT: {}".format(exc)
    return state


def load_model():
    model_path = Path(DEFAULT_MODEL)
    if not model_path.is_file():
        return None
    return joblib.load(model_path)["model"]


st.set_page_config(page_title="SIC 8 — Environment Classifier", layout="wide")
st.title("Environment Classifier")
st.caption("Klasifikasi kondisi sensor lingkungan — prediksi bukan pengukuran stres.")

mode = st.radio("Sumber data", ["MQTT live", "Uji model manual"], horizontal=True)

if mode == "Uji model manual":
    st.info("Mode ini hanya menguji model dengan nilai yang dimasukkan; tidak mengirim perintah ke ESP32.")
    with st.form("manual_prediction"):
        temp = st.number_input("Suhu (°C)", value=27.0, step=0.5)
        hum = st.number_input("Kelembapan (%)", value=60.0, step=1.0)
        light_level = st.number_input(
            "Level cahaya relatif (ADC 0–4095)",
            value=1500.0,
            min_value=0.0,
            max_value=4095.0,
            step=50.0,
        )
        submitted = st.form_submit_button("Prediksi")

    if submitted:
        model = load_model()
        if model is None:
            st.error("Model belum tersedia. Jalankan `python -m ml.train_model` terlebih dahulu.")
        else:
            features = features_from_payload({
                "temp": temp,
                "hum": hum,
                "light_level": light_level,
            })
            label = str(model.predict([features])[0])
            probabilities = model.predict_proba([features])[0]
            confidence = float(max(probabilities))
            st.metric("Hasil prediksi", label, "confidence {:.1%}".format(confidence))
else:
    mqtt_state = create_mqtt_state()

    @st.fragment(run_every="2s")
    def render_live_dashboard():
        with mqtt_state["lock"]:
            connected = mqtt_state["connected"]
            error = mqtt_state["error"]
            readings = list(mqtt_state["readings"])
            prediction = mqtt_state["prediction"]
            prediction_received_at = mqtt_state["prediction_received_at"]

        if connected:
            st.success("MQTT terhubung ke {} — team {}".format(MQTT_HOST, TEAM_ID))
        else:
            st.warning("MQTT belum terhubung. Periksa jaringan, broker, dan TEAM_ID.")
        if error:
            st.error(error)

        latest_reading = readings[-1] if readings else None
        prediction_is_fresh = (
            isinstance(prediction_received_at, (int, float))
            and time.time() - prediction_received_at <= 30
        )
        prediction_label = "Belum ada prediksi terbaru"
        if prediction_is_fresh and isinstance(prediction, dict):
            prediction_label = prediction.get("class", "Belum ada")
        confidence = (
            prediction.get("confidence")
            if prediction_is_fresh and isinstance(prediction, dict)
            else None
        )
        confidence_text = (
            "{:.1%}".format(confidence)
            if isinstance(confidence, (int, float))
            else "tidak tersedia"
        )

        left, right = st.columns(2)
        left.metric("Prediksi model", prediction_label)
        right.metric("Confidence", confidence_text)

        if latest_reading:
            st.subheader("Pembacaan sensor terbaru")
            columns = st.columns(3)
            columns[0].metric("Suhu", "{:.1f} °C".format(latest_reading["temp"]))
            columns[1].metric("Kelembapan", "{:.1f} %".format(latest_reading["hum"]))
            columns[2].metric(
                "Level cahaya relatif",
                "{:.0f} / 4095 ADC".format(latest_reading["light_level"]),
            )
            st.caption("Waktu diterima: {}".format(latest_reading["time"]))
        else:
            st.info("Menunggu data sensor ESP32.")

        if readings:
            chart_data = pd.DataFrame(readings)
            chart_data["time"] = pd.to_datetime(chart_data["timestamp"], unit="s")
            chart_data = chart_data.set_index("time")
            st.subheader("Riwayat sensor")
            st.line_chart(chart_data[["temp", "hum", "light_level"]])

    render_live_dashboard()
