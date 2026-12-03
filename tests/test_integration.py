"""Інтеграційні тести каналу даних і синхронізації стану двійника cnc-1.

Відлік проходить усю ланку «шлюз — брокер — перевіряльник — Ditto — історик».
Оракул — надіслане повідомлення й ревізія двійника: кожне застосоване
оновлення збільшує її на 1. Контракт — схема повідомлення docs/telemetry.md
(IEEE 2888.1).

Потребують запущених платформи, перевіряльника (security/verifier.py) та
історика (sync/historian.py); емулятор і навантаження мають бути зупинені.
Запуск: pytest tests/test_integration.py -v -rP
"""
import itertools
import json
import math
import socket
import time

import paho.mqtt.client as mqtt
import pytest
import requests
from influxdb_client import InfluxDBClient

from secure import BROKER, CERTS, PORT, connect, first_seq, load_key, sign

TOPIC = "pzks/cnc-1/telemetry"
THING_ID = "org.pzks:cnc-1"
THING = f"http://127.0.0.1:8090/api/2/things/{THING_ID}"
INFLUX = {"url": "http://127.0.0.1:8086", "token": "dt-lab-token", "org": "pzks"}
TARGET_MS, GAMMA, N = 200, 0.95, 300        # NFR-01 ЛР 1 і обсяг вибірки

# валідний стан верстата під час різання (усі значення в діапазонах моделі TM)
STATE = {"x": 412.5, "y": 210.0, "z": 150.0, "f": 1200.0, "ix": 8.6,
         "s": 8000.0, "ld": 55.0, "tb": 38.4, "md": "RUN", "tl": 7, "al": 0,
         "pg": "HOUSING_A.MPF", "pc": 41, "tc": 23.1,
         "vr": 0.92, "vp": 2.95, "vc": 3.2, "vk": 3.1,
         "b1": 0.02, "b2": 0.51, "b3": 0.07, "b4": 0.03}
FIELDS = {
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


@pytest.fixture(scope="module")
def device():
    client = connect("cnc-1")
    yield client
    client.loop_stop()
    client.disconnect()


@pytest.fixture(scope="module")
def numbers():
    return itertools.count(first_seq() + 1)


def signed(seq, ts=None, **changes):
    msg = {"seq": seq, "ts": ts or int(time.time() * 1000), **STATE, **changes}
    return sign(load_key("cnc-1"), TOPIC, msg)


def publish(client, msg, topic=TOPIC):
    client.publish(topic, json.dumps(msg), qos=1).wait_for_publish(5)


def twin():
    params = {"fields": "features,_revision"}
    return requests.get(THING, params=params, timeout=10).json()


def wait_seq(seq, timeout=5.0):
    """Стан двійника, коли в ньому з’явився номер seq; інакше None."""
    end = time.time() + timeout
    while time.time() < end:
        state = twin()
        if state["features"]["sync"]["properties"]["seq"] == seq:
            return state
        time.sleep(0.1)
    return None


def history():
    """Історія за останні 5 хв: {seq: затримка синхронізації, мс}."""
    query = f'''from(bucket: "twin") |> range(start: -5m)
  |> filter(fn: (r) => r._measurement == "twin_state" and r.thing == "{THING_ID}")
  |> filter(fn: (r) => r._field == "seq" or r._field == "sync_ms")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")'''
    with InfluxDBClient(**INFLUX) as client:
        tables = client.query_api().query(query)
    return {int(r["seq"]): r["sync_ms"] for t in tables for r in t.records}


def test_genuine_message_reaches_twin_and_history(device, numbers):
    seq = next(numbers)
    publish(device, signed(seq, ld=61.5))
    state = wait_seq(seq)
    assert state is not None, "стан двійника не оновився за 5 с"
    assert state["features"]["spindle"]["properties"]["load"] == 61.5
    time.sleep(2)                       # історик записує пакетами
    assert seq in history()


def test_forged_message_does_not_change_twin(device, numbers):
    before, seq = twin(), next(numbers)
    publish(device, {**signed(seq), "ld": 149.5})      # тег не відповідає
    assert wait_seq(seq, timeout=2) is None
    assert twin()["_revision"] == before["_revision"]


def test_duplicate_is_applied_once(device, numbers):
    before, msg = twin(), signed(next(numbers))
    publish(device, msg)
    publish(device, msg)                # повторна доставка, як за QoS 1
    assert wait_seq(msg["seq"]) is not None
    time.sleep(1)
    assert twin()["_revision"] == before["_revision"] + 1


def test_sync_latency_nfr01(device, numbers):
    sent = [next(numbers) for _ in range(N)]
    for seq in sent:                    # 20 повідомлень за секунду
        publish(device, signed(seq))
        time.sleep(0.05)
    time.sleep(3)
    delays = history()
    lost = [seq for seq in sent if seq not in delays]
    over = sum(1 for seq in sent if delays.get(seq, 0) > TARGET_MS)
    k_max = math.floor((1 - GAMMA) * N)                # критерій (2)
    ordered = sorted(delays[s] for s in sent if s in delays)
    p95 = ordered[max(0, round(0.95 * len(ordered)) - 1)] if ordered else None
    print(f"n={N} втрачено={len(lost)} понад {TARGET_MS} мс: {over}, "
          f"допустимо {k_max}; p95={p95:.0f} мс" if p95 is not None else "немає даних")
    assert not lost
    assert over <= k_max


# ---- власні тести (ЛР 4, верстат із ЧПК) ----

def test_all_fields_reach_twin(device, numbers):
    """FR-01: усі 22 значення повідомлення з’являються у своїх властивостях."""
    seq = next(numbers)
    msg = signed(seq, md="TOOL_CHANGE", tl=12, pc=42, vr=0.1234, b3=0.0567)
    publish(device, msg)
    state = wait_seq(seq)
    assert state is not None
    for field, (feature, prop) in FIELDS.items():
        assert state["features"][feature]["properties"][prop] == msg[field], field


def test_out_of_range_value_rejected(device, numbers):
    """FR-07, контракт: справжнє (підписане) повідомлення з навантаженням 500 %
    поза схемою 0…150 % проходить перевіряльник, але модель WoT його відхиляє."""
    before, seq = twin(), next(numbers)
    publish(device, signed(seq, ld=500.0))
    assert wait_seq(seq, timeout=3) is None
    assert twin()["_revision"] == before["_revision"]


def test_stale_timestamp_rejected(device, numbers):
    """NFR-07: коректно підписаний запис з часом 60 с тому відхиляє умова часу."""
    before, seq = twin(), next(numbers)
    publish(device, signed(seq, ts=int(time.time() * 1000) - 60_000))
    assert wait_seq(seq, timeout=2) is None
    assert twin()["_revision"] == before["_revision"]


def test_foreign_topic_denied_by_acl(numbers):
    """NFR-08: cnc-2 пише в топік cnc-1. Повідомлення підписане ключем cnc-1,
    тож перевіряльник його прийняв би — відкинути має саме файл прав брокера."""
    other = connect("cnc-2")
    try:
        before, seq = twin(), next(numbers)
        publish(other, signed(seq))
        assert wait_seq(seq, timeout=2) is None
        assert twin()["_revision"] == before["_revision"]
    finally:
        other.loop_stop()
        other.disconnect()


def test_client_without_certificate_rejected():
    """NFR-08: клієнт без сертифіката не підключається до брокера."""
    anon = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    anon.tls_set(ca_certs=str(CERTS / "ca.crt"))
    try:
        anon.connect(BROKER, PORT)
        anon.loop_start()
        time.sleep(2)
        connected = anon.is_connected()
        anon.loop_stop()
    except OSError:
        connected = False
    assert not connected


def test_plaintext_mqtt_port_closed():
    """NFR-06 (частина): відкритого порту MQTT 1883 без TLS більше немає."""
    with socket.socket() as s:
        s.settimeout(2)
        assert s.connect_ex(("127.0.0.1", 1883)) != 0
