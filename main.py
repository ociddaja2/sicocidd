# Stress-Relief Companion Doll
# MicroPython - ESP32 Fisik (3 LED Terpisah: Merah, Kuning, Hijau)
import time
import json
import network
import dht
from machine import ADC, PWM, Pin
from umqtt.simple import MQTTClient

# ============================================================
# KONFIGURASI
# ============================================================
# Ganti dengan nama WiFi & password asli kamu (jangan pakai Wokwi-GUEST)
WIFI_SSID = ""
WIFI_PASSWORD = ""

# Broker publik HiveMQ (tanpa login, tanpa TLS).
MQTT_SERVER = "broker.hivemq.com"
MQTT_PORT = 1883

# Harus sama persis dengan TEAM_ID di dashboard Colab.
TEAM_ID = "cumihitam"
CLIENT_ID = "doll-" + TEAM_ID

TOPIC_DATA = "sic8/%s/doll/data" % TEAM_ID
TOPIC_STATUS = "sic8/%s/doll/status" % TEAM_ID
TOPIC_CMD = "sic8/%s/doll/cmd" % TEAM_ID

# Ambang Level 1.
TEMP_MAX = 30.0
LUX_MIN = 200.0
BTN_THRESHOLD = 3
BTN_WINDOW_MS = 60000

# ============================================================
# PENGATURAN POMODORO DALAM MENIT
# ============================================================
DEFAULT_FOCUS_MIN = 15
DEFAULT_BREAK_MIN = 10

MIN_DURATION_MIN = 1
MAX_DURATION_MIN = 120

focus_ms = DEFAULT_FOCUS_MIN * 60 * 1000
break_ms = DEFAULT_BREAK_MIN * 60 * 1000

# Interval layanan perangkat.
DHT_INTERVAL_MS = 2500
PUBLISH_INTERVAL_MS = 3000
CMD_TTL_MS = 30000
RETRY_MS = 5000
DEBOUNCE_MS = 50

# Duty buzzer: kecil = nada pelan, maksimum 1023.
BUZZ_DUTY = 150

# ============================================================
# PERANGKAT KERAS
# ============================================================
button = Pin(4, Pin.IN, Pin.PULL_UP)

dht_sensor = dht.DHT22(Pin(15))

ldr = ADC(Pin(34))
ldr.atten(ADC.ATTN_11DB)

# 3 LED terpisah lewat resistor 220 ohm ke GND.
led_merah = Pin(25, Pin.OUT)
led_kuning = Pin(26, Pin.OUT)
led_hijau = Pin(27, Pin.OUT)

buzzer = PWM(Pin(18), freq=1000, duty=0)

# Tuple status untuk (Merah, Kuning, Hijau): 1 = menyala, 0 = mati.
OFF    = (0, 0, 0)
RED    = (1, 0, 0)
YELLOW = (0, 1, 0)
GREEN  = (0, 0, 1)

IDLE_LED = OFF

COLOR_SEV = {
    "green": 0,
    "yellow": 1,
    "red": 2,
}

# ============================================================
# STATE
# ============================================================
IDLE = "IDLE"
FOCUS = "FOCUS"
BREAK = "BREAK"

mode = IDLE
state_start = time.ticks_ms()

temp = None
hum = None
lux = 0.0

env_warn = False
warning_txt = "OK"
response = "NORMAL"

presses = []

last_raw = 1
stable_state = 1
last_change = 0

cmd_state = None
cmd_color = None
cmd_tip = ""
cmd_time = None

wlan = network.WLAN(network.STA_IF)
wlan.active(True)

client = None
mqtt_ok = False

_now0 = time.ticks_ms()

last_wifi_try = _now0
last_mqtt_try = time.ticks_add(_now0, -RETRY_MS)
last_sensor = time.ticks_add(_now0, -DHT_INTERVAL_MS)
last_pub = _now0
last_alert_beep = _now0

prev_eff = 0
_last_led = None

# ============================================================
# UTILITAS OUTPUT
# ============================================================
def beep(freq, duration_ms):
    buzzer.freq(freq)
    buzzer.duty(BUZZ_DUTY)
    time.sleep_ms(duration_ms)
    buzzer.duty(0)


def set_led(state_tuple):
    global _last_led

    if state_tuple != _last_led:
        led_merah.value(state_tuple[0])
        led_kuning.value(state_tuple[1])
        led_hijau.value(state_tuple[2])
        _last_led = state_tuple


def read_lux():
    a = ldr.read()
    a = max(1, min(4094, a))

    v = a / 4095 * 3.3
    res = 10000 * v / (3.3 - v)
    light_lux = (50e3 * (10 ** 0.7) / res) ** (1 / 0.7)

    return min(light_lux, 100000.0)


# ============================================================
# WIFI & MQTT
# ============================================================
def wifi_connect(timeout_ms=15000):
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    t0 = time.ticks_ms()

    print("Connecting to WiFi", end="")

    while (
        not wlan.isconnected()
        and time.ticks_diff(time.ticks_ms(), t0) < timeout_ms
    ):
        print(".", end="")
        time.sleep_ms(300)

    print()

    if wlan.isconnected():
        print("WiFi connected:", wlan.ifconfig())
    else:
        print(
            "WiFi belum tersambung; Level 1 tetap berjalan, "
            "mencoba lagi di latar belakang"
        )


def wifi_service(now):
    global last_wifi_try, mqtt_ok

    if wlan.isconnected():
        return

    mqtt_ok = False

    if time.ticks_diff(now, last_wifi_try) >= RETRY_MS:
        last_wifi_try = now
        print("WiFi terputus, mencoba menyambung ulang...")

        try:
            wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        except Exception as e:
            print("WiFi error:", e)


def connect_mqtt():
    global client, mqtt_ok

    try:
        try:
            client.disconnect()
        except Exception:
            pass

        client = MQTTClient(
            CLIENT_ID,
            MQTT_SERVER,
            port=MQTT_PORT,
            keepalive=60,
        )

        client.set_callback(on_message)

        client.set_last_will(
            TOPIC_STATUS,
            b'{"event": "OFFLINE", "mode": "OFFLINE"}',
            False,
            0,
        )

        client.connect()
        client.subscribe(TOPIC_CMD)

        mqtt_ok = True

        print(
            "Connected to MQTT Broker %s:%d"
            % (MQTT_SERVER, MQTT_PORT)
        )

        publish_status("ONLINE")

    except Exception as e:
        mqtt_ok = False

        print(
            "MQTT gagal (%s:%d): %s"
            % (MQTT_SERVER, MQTT_PORT, e)
        )


def mqtt_service(now):
    global mqtt_ok, last_mqtt_try

    if not wlan.isconnected():
        return

    if mqtt_ok:
        try:
            client.check_msg()
        except Exception as e:
            print("MQTT terputus:", e)
            mqtt_ok = False

    elif time.ticks_diff(now, last_mqtt_try) >= RETRY_MS:
        last_mqtt_try = now
        connect_mqtt()


def safe_publish(topic, payload):
    global mqtt_ok

    if not mqtt_ok:
        return False

    try:
        client.publish(topic, payload)
        return True

    except Exception as e:
        print("Publish gagal:", e)
        mqtt_ok = False
        return False


def publish_status(event, elapsed=None):
    payload = json.dumps({
        "event": event,
        "mode": mode,
        "prev_elapsed_s": elapsed,
        "response": response,
    })

    if safe_publish(TOPIC_STATUS, payload):
        print("[STATUS]", payload)


# ============================================================
# PERINTAH LEVEL 2 DAN KONFIGURASI POMODORO
# ============================================================
def on_message(topic, msg):
    global cmd_state, cmd_color, cmd_tip, cmd_time
    global focus_ms, break_ms

    try:
        d = json.loads(msg.decode("utf-8"))
    except Exception as e:
        print("[CMD] bukan JSON valid:", e)
        return

    if not isinstance(d, dict):
        return

    color = d.get("color")

    if color in COLOR_SEV:
        cmd_color = color
        cmd_state = d.get("state", "?")
        cmd_tip = d.get("tip", "")
        cmd_time = time.ticks_ms()

        print(
            "[CMD L2] state=%s color=%s tip=%s"
            % (cmd_state, cmd_color, cmd_tip)
        )

    try:
        if "focus_s" in d or "break_s" in d:
            new_focus_ms = focus_ms
            new_break_ms = break_ms

            min_duration_s = MIN_DURATION_MIN * 60
            max_duration_s = MAX_DURATION_MIN * 60

            if "focus_s" in d:
                focus_s = float(d["focus_s"])

                if (
                    not (min_duration_s <= focus_s <= max_duration_s)
                    or focus_s % 60 != 0
                ):
                    raise ValueError(
                        "Durasi fokus harus %d–%d menit bulat"
                        % (MIN_DURATION_MIN, MAX_DURATION_MIN)
                    )

                new_focus_ms = int(focus_s) * 1000

            if "break_s" in d:
                break_s = float(d["break_s"])

                if (
                    not (min_duration_s <= break_s <= max_duration_s)
                    or break_s % 60 != 0
                ):
                    raise ValueError(
                        "Durasi break harus %d–%d menit bulat"
                        % (MIN_DURATION_MIN, MAX_DURATION_MIN)
                    )

                new_break_ms = int(break_s) * 1000

            focus_ms = new_focus_ms
            break_ms = new_break_ms

            print(
                "[CFG] fokus=%d menit jeda=%d menit"
                % (focus_ms // 60000, break_ms // 60000)
            )

    except Exception as e:
        print("[CFG] nilai tidak valid:", e)


# ============================================================
# TOMBOL DAN MODE POMODORO
# ============================================================
def press_count(now):
    global presses

    presses = [
        t for t in presses
        if time.ticks_diff(now, t) < BTN_WINDOW_MS
    ]

    return len(presses)


def set_state(new_mode, event):
    global mode, state_start

    now = time.ticks_ms()
    elapsed = time.ticks_diff(now, state_start) // 1000

    prev = mode
    mode = new_mode
    state_start = now

    print(
        "[MODE] %s -> %s (%s)"
        % (prev, new_mode, event)
    )

    publish_status(
        event,
        None if prev == IDLE else elapsed,
    )


def on_press(now):
    presses.append(now)
    n = press_count(now)

    print("[BTN] ditekan (%d kali dalam 60 dtk)" % n)

    if mode == IDLE:
        set_state(FOCUS, "FOCUS_START")

    elif mode == FOCUS:
        set_state(IDLE, "BREAK_MANUAL")

    else:
        set_state(IDLE, "BREAK_END_MANUAL")

    beep(1200, 40)


def button_service(now):
    global last_raw, stable_state, last_change

    raw = button.value()

    if raw != last_raw:
        last_raw = raw
        last_change = now

    if (
        time.ticks_diff(now, last_change) >= DEBOUNCE_MS
        and raw != stable_state
    ):
        stable_state = raw

        if raw == 0:
            on_press(now)


def timer_service(now):
    elapsed_ms = time.ticks_diff(now, state_start)

    if mode == FOCUS and elapsed_ms >= focus_ms:
        set_state(BREAK, "BREAK_AUTO")
        beep(800, 150)

    elif mode == BREAK and elapsed_ms >= break_ms:
        set_state(IDLE, "BREAK_END_AUTO")
        beep(500, 100)


# ============================================================
# SENSOR
# ============================================================
def sensor_service(now):
    global temp, hum, lux
    global env_warn, warning_txt, last_sensor

    if time.ticks_diff(now, last_sensor) < DHT_INTERVAL_MS:
        return

    last_sensor = now

    try:
        dht_sensor.measure()

        t = dht_sensor.temperature()
        h = dht_sensor.humidity()

        if -40 <= t <= 80:
            temp = t

        if 0 <= h <= 100:
            hum = h

    except Exception as e:
        print("[DHT] gagal baca:", e)

    lux = read_lux()

    hot = temp is not None and temp > TEMP_MAX
    dark = lux < LUX_MIN

    env_warn = hot or dark

    if hot and dark:
        warning_txt = "Suhu panas & cahaya redup"
    elif hot:
        warning_txt = "Suhu panas"
    elif dark:
        warning_txt = "Cahaya redup"
    else:
        warning_txt = "OK"

    print(
        "[SENSOR] T=%s H=%s lux=%d btn60=%d "
        "mode=%s resp=%s warn=%s"
        % (
            temp,
            hum,
            lux,
            press_count(now),
            mode,
            response,
            warning_txt,
        )
    )


# ============================================================
# RESPONS LEVEL 1 + LEVEL 2 -> 3 LED TERPISAH DAN BUZZER
# ============================================================
def evaluate(now):
    local = 0
    name = "NORMAL"

    if press_count(now) >= BTN_THRESHOLD:
        local = 2
        name = "STRESS_BTN"

    elif env_warn:
        local = 1
        name = "ENV_WARN"

    l2 = 0

    if (
        cmd_time is not None
        and time.ticks_diff(now, cmd_time) < CMD_TTL_MS
    ):
        l2 = COLOR_SEV.get(cmd_color, 0)

    eff = max(local, l2)

    if eff > local:
        name = "ML_HIGH" if eff == 2 else "ML_MODERATE"

    return eff, name


def response_service(now):
    global response, prev_eff, last_alert_beep

    eff, name = evaluate(now)

    if name != response:
        response = name
        print("[RESP] %s" % name)
        publish_status("RESPONSE")

    blink_fast = (now // 400) % 2 == 0
    blink_slow = (now // 1000) % 2 == 0

    if eff == 2:
        # LED Merah berkedip cepat
        set_led(RED if blink_fast else OFF)

    elif eff == 1:
        # LED Kuning berkedip cepat
        set_led(YELLOW if blink_fast else OFF)

    elif mode == FOCUS:
        # LED Hijau menyala terus saat Focus
        set_led(GREEN)

    elif mode == BREAK:
        # LED Hijau berkedip pelan saat Break (pengganti Biru)
        set_led(GREEN if blink_slow else OFF)

    else:
        set_led(IDLE_LED)

    if eff > 0:
        interval = 6000 if eff == 2 else 12000

        if (
            eff > prev_eff
            or time.ticks_diff(now, last_alert_beep) >= interval
        ):
            beep(600 if eff == 2 else 900, 120)
            last_alert_beep = time.ticks_ms()

    prev_eff = eff


def publish_service(now):
    global last_pub

    if temp is None or hum is None:
        return

    if time.ticks_diff(now, last_pub) < PUBLISH_INTERVAL_MS:
        return

    last_pub = now

    payload = json.dumps({
        "temp": temp,
        "hum": hum,
        "lux": round(lux, 1),
        "btn": press_count(now),
        "mode": mode,
        "warning": warning_txt,
        "response": response,
    })

    if safe_publish(TOPIC_DATA, payload):
        print("[DATA]", payload)


# ============================================================
# MAIN
# ============================================================
wifi_connect()

print(
    "[POMODORO] Durasi awal: fokus=%d menit, break=%d menit"
    % (focus_ms // 60000, break_ms // 60000)
)
print("Level 1 aktif. Tekan tombol untuk mulai fokus.")

while True:
    now = time.ticks_ms()

    wifi_service(now)
    mqtt_service(now)
    button_service(now)
    sensor_service(now)
    timer_service(now)
    response_service(now)
    publish_service(now)

    time.sleep_ms(20)