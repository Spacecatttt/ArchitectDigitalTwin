"""Модульні тести: тег, умова прийому (1), відображення формату, контракт схеми.

Працюють без мережі й платформи. Запуск: pytest tests/test_unit.py -v
"""
import json
import subprocess
import time
from pathlib import Path

import pytest

from secure import sign
from verifier import T_MAX_MS, WINDOW, Checker

ROOT = Path(__file__).resolve().parent.parent
KEY, TOPIC, NOW = b"k" * 32, "pzks/cnc-1/telemetry", 1_800_000_000_000

# контракт «поле пристрою → (підмодель, властивість)», docs/telemetry.md (IEEE 2888.1)
CONTRACT = {
    "x": ("axes", "positionX"), "y": ("axes", "positionY"), "z": ("axes", "positionZ"),
    "f": ("axes", "feedRate"), "ix": ("axes", "currentX"),
    "s": ("spindle", "speed"), "ld": ("spindle", "load"),
    "tb": ("spindle", "bearingTemperature"),
    "md": ("status", "mode"), "tl": ("status", "toolNumber"), "al": ("status", "alarmCode"),
    "pg": ("status", "program"), "pc": ("status", "partCount"),
    "tc": ("status", "coolantTemperature"),
    "vr": ("vibration", "rms"), "vp": ("vibration", "peak"),
    "vc": ("vibration", "crestFactor"), "vk": ("vibration", "kurtosis"),
    "b1": ("vibration", "band1"), "b2": ("vibration", "band2"),
    "b3": ("vibration", "band3"), "b4": ("vibration", "band4"),
}
DEVICE = {"seq": 7, "ts": 1, "x": 412.5, "y": 210.0, "z": 150.0, "f": 1200.0, "ix": 8.6,
          "s": 8000.0, "ld": 55.0, "tb": 38.4, "md": "RUN", "tl": 7, "al": 0,
          "pg": "HOUSING_A.MPF", "pc": 41, "tc": 23.1, "vr": 0.92, "vp": 2.95,
          "vc": 3.2, "vk": 3.1, "b1": 0.02, "b2": 0.51, "b3": 0.07, "b4": 0.03}


def msg(seq, ts=NOW, ld=55.0):
    return sign(KEY, TOPIC, {"seq": seq, "ts": ts, "ld": ld})


def test_genuine_message_accepted():
    assert Checker(KEY).check(TOPIC, msg(1), NOW) is None


@pytest.mark.parametrize("change", [{"ld": 149.5}, {"seq": 2}, {"ts": NOW + 1},
                                    {"mac": ""}])
def test_changed_field_rejected(change):
    assert Checker(KEY).check(TOPIC, {**msg(1), **change}, NOW) == "тег"


def test_other_topic_rejected():          # повідомлення cnc-1 у топіку cnc-2
    assert Checker(KEY).check("pzks/cnc-2/telemetry", msg(1), NOW) == "тег"


def test_window_and_duplicates():
    c = Checker(KEY)
    assert c.check(TOPIC, msg(100), NOW) is None
    assert c.check(TOPIC, msg(100), NOW) == "дублікат"
    assert c.check(TOPIC, msg(99), NOW) is None                # у межах вікна
    assert c.check(TOPIC, msg(100 - WINDOW), NOW) == "застарілий номер"


def test_stale_time_rejected():           # відтворення після перезапуску
    old = msg(5, ts=NOW - T_MAX_MS - 1)
    assert Checker(KEY).check(TOPIC, old, NOW) == "час"


def test_mapping_to_twin_model():         # контракт «пристрій → модель двійника»
    script = (ROOT / "platform" / "mapping.js").read_text(encoding="utf-8")
    script += f"""
var Ditto = {{ buildDittoProtocolMsg: function () {{
  return Array.prototype.slice.call(arguments); }} }};
console.log(JSON.stringify(mapToDittoProtocolMsg(
  {{ "mqtt.topic": "pzks/cnc-1/verified" }}, '{json.dumps(DEVICE)}')));"""
    out = json.loads(subprocess.run(["node", "-e", script], check=True,
                                    capture_output=True, text=True).stdout)
    assert out[1] == "cnc-1" and out[6] == "/features"
    assert out[8]["spindle"]["properties"]["load"] == 55.0
    assert out[8]["sync"]["properties"] == {"seq": 7, "ts": 1}


# ---- власні тести (ЛР 4, об’єкт — верстат із ЧПК) ----

def test_mapping_covers_all_contract_fields():
    """Усі 22 поля схеми docs/telemetry.md потрапляють у свою властивість (FR-01)."""
    script = (ROOT / "platform" / "mapping.js").read_text(encoding="utf-8")
    script += f"""
var Ditto = {{ buildDittoProtocolMsg: function () {{
  return Array.prototype.slice.call(arguments); }} }};
console.log(JSON.stringify(mapToDittoProtocolMsg(
  {{ "mqtt.topic": "pzks/cnc-1/verified" }}, '{json.dumps(DEVICE)}')[8]));"""
    features = json.loads(subprocess.run(["node", "-e", script], check=True,
                                         capture_output=True, text=True).stdout)
    for field, (feature, prop) in CONTRACT.items():
        assert features[feature]["properties"][prop] == DEVICE[field], field


def model_limits():
    """Діапазони й переліки властивостей з моделей WoT TM (twin/*.tm.jsonld)."""
    limits = {}
    for path in (ROOT / "twin").glob("*-1.0.0.tm.jsonld"):
        model = json.loads(path.read_text(encoding="utf-8"))
        for name, spec in model.get("properties", {}).items():
            limits[name] = spec
    return limits


def test_emulator_stays_within_model_ranges():
    """Контракт: три цикли обробки (з автоколиваннями) не виходять за схему WoT."""
    import emulator
    limits = model_limits()
    state, t0 = {"tb": 31.0, "tc": 22.5, "t0": 0.0}, 0.0
    for i in range(3600):                                   # 360 с за 10 Гц
        sample = emulator.sample(t0 + i * 0.1, state)
        for field, (feature, prop) in CONTRACT.items():
            spec, value = limits[prop], sample[field]
            if "enum" in spec:
                assert value in spec["enum"], (prop, value)
            if "minimum" in spec:
                assert value >= spec["minimum"], (prop, value)
            if "maximum" in spec:
                assert value <= spec["maximum"], (prop, value)


def test_window_boundary():
    """Межа вікна: n_max − N_в + 1 ще приймається, n_max − N_в — уже ні."""
    c = Checker(KEY)
    assert c.check(TOPIC, msg(1000), NOW) is None
    assert c.check(TOPIC, msg(1000 - WINDOW + 1), NOW) is None
    assert c.check(TOPIC, msg(1000 - WINDOW), NOW) == "застарілий номер"


def test_time_tolerance_boundary():
    """|t_пр − t_дж| = T_доп ще приймається (годинник шлюзу трохи попереду)."""
    assert Checker(KEY).check(TOPIC, msg(1, ts=NOW + T_MAX_MS), NOW) is None


def test_check_is_fast_enough_for_10_machines():
    """Перевірка не є вузьким місцем: 10 верстатів × 10 Гц = 100 пов./с."""
    c, n = Checker(KEY), 2000
    messages = [msg(i) for i in range(1, n + 1)]
    start = time.perf_counter()
    for m in messages:
        assert c.check(TOPIC, m, NOW) is None
    per_msg_ms = (time.perf_counter() - start) * 1000 / n
    assert per_msg_ms < 1.0          # < 1 мс на повідомлення → запас понад 10×
