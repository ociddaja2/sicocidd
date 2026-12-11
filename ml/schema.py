import math
import re

from ml.config import TEAM_ID


FEATURES = ("temp", "hum", "lux")
LABELS = ("COOL", "COMFORTABLE", "WARM")


def topics_for(team_id=TEAM_ID):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", team_id):
        raise ValueError("TEAM_ID hanya boleh berisi huruf, angka, _ atau -")

    root = "sic8/{}/doll".format(team_id)
    return {
        "data": root + "/data",
        "status": root + "/status",
        "cmd": root + "/cmd",
    }


def features_from_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("Payload sensor harus berupa JSON object")

    values = []
    for name in FEATURES:
        value = payload.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Fitur sensor '{}' harus berupa angka".format(name))
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("Fitur sensor '{}' harus bernilai finite".format(name))
        values.append(value)
    return values
