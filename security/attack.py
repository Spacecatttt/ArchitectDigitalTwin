"""Моделювання атак на канал телеметрії верстата cnc-1.

Запуск з кореня репозиторію: python security/attack.py
Перевіряльник (security/verifier.py) має працювати, емулятор — ні.

Порушник має різні можливості: без сертифіката; із сертифікатом іншого
верстата (cnc-2); із доступом до каналу cnc-1, але без ключа HMAC (викрадений
сертифікат шлюзу або скомпрометований проміжний вузол). Справжнє повідомлення
сценарій підписує сам — це модель повідомлення, перехопленого раніше.

Підроблене значення — навантаження шпинделя 149.5 %: воно лежить у діапазоні
моделі WoT (0…150 %), тож модель двійника його НЕ відкине, а подання показало б
хибне перевантаження (FR-04). Захищає лише перевірка тегу й умови прийому.
Після кожної атаки сценарій виводить стан двійника; 149.5 % у ньому з’явитися
не повинно. Вивід дублюється в results/attack.txt.
"""
import json
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "emulator"))
from secure import (BROKER, CERTS, PORT, connect, first_seq,  # noqa: E402
                    load_key, sign)

TOPIC = "pzks/cnc-1/telemetry"
TWIN = "http://127.0.0.1:8090/api/2/things/org.pzks:cnc-1/features"
FORGED_LOAD = 149.5
LINES = []

# валідний стан верстата під час різання (усі значення в діапазонах моделі TM)
STATE = {"x": 412.5, "y": 210.0, "z": 150.0, "f": 1200.0, "ix": 8.6,
         "s": 8000.0, "ld": 55.0, "tb": 38.4, "md": "RUN", "tl": 7, "al": 0,
         "pg": "HOUSING_A.MPF", "pc": 41, "tc": 23.1,
         "vr": 0.92, "vp": 2.95, "vc": 3.2, "vk": 3.1,
         "b1": 0.02, "b2": 0.51, "b3": 0.07, "b4": 0.03}


def say(text):
    print(text, flush=True)
    LINES.append(text)


def message(seq, load, ts=None):
    return {"seq": seq, "ts": ts or int(time.time() * 1000), **STATE, "ld": load}


def send(client, msg, title):
    client.publish(TOPIC, json.dumps(msg), qos=1).wait_for_publish(5)
    time.sleep(1.5)
    features = requests.get(TWIN, timeout=10).json()
    load = features["spindle"]["properties"]["load"]
    number = features["sync"]["properties"]["seq"]
    say(f"{title}: навантаження шпинделя в двійнику {load} %, seq {number}")
    return load


def main():
    seq, key = first_seq(), load_key("cnc-1")
    say(f"Атаки на {TOPIC}, підроблене навантаження {FORGED_LOAD} %")

    # 1. Клієнт без сертифіката: брокер розриває з’єднання на рукостисканні TLS
    anon = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    anon.tls_set(ca_certs=str(CERTS / "ca.crt"))
    try:
        anon.connect(BROKER, PORT)
        anon.loop_start()
        time.sleep(2)
        say(f"1. Без сертифіката: підключено = {anon.is_connected()}")
        anon.loop_stop()
    except OSError as error:
        say(f"1. Без сертифіката: відмова — {error}")

    # 2. Інший верстат (cnc-2) пише в чужий топік: забороняє файл прав acl
    other = connect("cnc-2")
    loads = [send(other, message(seq + 1, FORGED_LOAD), "2. Чужий сертифікат (cnc-2)")]

    # 3. Справжнє повідомлення cnc-1 (у моделі атаки — перехоплене раніше)
    device = connect("cnc-1")
    genuine = sign(key, TOPIC, message(seq + 2, 55.0))
    loads.append(send(device, genuine, "3. Справжнє повідомлення"))

    # 4. Підміна: навантаження змінено, тег лишився від справжнього повідомлення
    forged = {**genuine, "seq": seq + 3, "ld": FORGED_LOAD}
    loads.append(send(device, forged, "4. Підміна навантаження"))

    # 5. Повторне відтворення справжнього повідомлення
    loads.append(send(device, genuine, "5. Повторне відтворення"))

    # 6. Відтворення запису минулого сеансу: після перезапуску перевіряльник
    #    не пам’ятає прийнятих номерів (M порожня), тож рятує лише умова часу.
    #    Модель: справжнє (коректно підписане) повідомлення, записане 60 с тому
    stale = sign(key, TOPIC, message(seq + 4, FORGED_LOAD,
                                     ts=int(time.time() * 1000) - 60_000))
    loads.append(send(device, stale, "6. Застарілий запис (ts − 60 с)"))

    for c in (other, device):
        c.loop_stop()
        c.disconnect()
    ok = FORGED_LOAD not in loads
    say(f"Підсумок: {FORGED_LOAD} % у двійнику {'НЕ з’явилося' if not ok else 'З’ЯВИЛОСЯ'} "
        f"— захист {'спрацював' if ok else 'НЕ спрацював'}")
    Path("results/attack.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
