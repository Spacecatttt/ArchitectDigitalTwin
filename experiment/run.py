"""Експеримент Г-01 (ЛР 1): опитування API (варіант A) проти push-сповіщень (B).

Запуск з кореня репозиторію: python experiment/run.py
Перевіряльник має працювати, емулятор — ні (навантаження дає Locust).

Фактор — спосіб оновлення інтерфейсу:
  A — веб-панель опитує REST API Ditto з періодом 500 мс (базова архітектура ЛР 1);
  B — платформа сама надсилає зміни потоком подій SSE (push).
Сталі — навантаження 10 повідомлень/с (робоча частота шлюзу верстата,
Locust STEPS=2 × 5 пов./с), версії служб, комп’ютер.

У кожному прогоні спостерігач на місці інтерфейсу фіксує вік стану в момент,
коли вперше його отримав: L = t_показу − t_дж (обидві мітки — годинник хоста).
Метрика прогону — медіана L, мс; допоміжні — p95 L, частка станів, які
інтерфейс побачив, і кількість запитів до API за хвилину.
Результат: results/experiment.csv, середовище — results/experiment_env.txt.
"""
import csv
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time

import requests

API = "http://127.0.0.1:8090/api/2/things"
THING = "org.pzks:cnc-1"
RUNS = 8                 # прогонів на кожен варіант
WARMUP, RUN_TIME = 5, 30  # прогрів і вимірювання в одному прогоні, с
POLL_S = 0.5             # період опитування у варіанті A, с (ЛР 1, latency.md)
SEED = 2026              # початкове значення для порядку прогонів
GATEWAYS = 2             # шлюзи Locust × 5 пов./с = 10 пов./с


def observe_poll(stop):
    """Варіант A: інтерфейс опитує стан з періодом POLL_S."""
    seen, samples, requests_made = None, [], 0
    url = f"{API}/{THING}/features/sync/properties"
    while time.time() < stop:
        tick = time.time()
        sync = requests.get(url, timeout=5).json()
        requests_made += 1
        now = time.time()
        if sync["seq"] != seen:
            seen = sync["seq"]
            samples.append((now, sync["seq"], now * 1000 - sync["ts"]))
        time.sleep(max(0.0, POLL_S - (time.time() - tick)))
    return samples, requests_made


def observe_push(stop):
    """Варіант B: платформа сама надсилає зміни потоком подій SSE."""
    samples = []
    params = {"ids": THING, "fields": "features/sync"}
    headers = {"Accept": "text/event-stream"}
    with requests.get(API, params=params, headers=headers, stream=True,
                      timeout=(5, 10)) as r:
        r.raise_for_status()
        r.encoding = "utf-8"
        for line in r.iter_lines(chunk_size=None, decode_unicode=True):
            now = time.time()
            if now >= stop:
                break
            if line.startswith("data:") and len(line) > 5:
                sync = json.loads(line[5:])["features"]["sync"]["properties"]
                samples.append((now, sync["seq"], now * 1000 - sync["ts"]))
    return samples, 1                          # один запит на весь прогін


def environment():
    """Версії середовища для розділу «Середовище» docs/experiment.md."""
    def run(cmd, cwd=None):
        try:
            return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                  timeout=60).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "недоступно"
    lines = [f"Дата: {time.strftime('%Y-%m-%d %H:%M')}",
             f"Редакція коду: {run(['git', 'rev-parse', '--short', 'HEAD'])}",
             f"ОС: {platform.platform()}",
             f"Процесор: {platform.processor() or platform.machine()}, "
             f"логічних ядер {os.cpu_count()}",
             f"Python: {sys.version.split()[0]}",
             "", "docker compose images:", run(["docker", "compose", "images"], "platform"),
             "", "pip freeze:", run([sys.executable, "-m", "pip", "freeze"])]
    with open("results/experiment_env.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    environment()
    order = ["A"] * RUNS + ["B"] * RUNS
    random.Random(SEED).shuffle(order)          # рандомізований порядок
    print("Порядок прогонів:", "".join(order), f"(seed {SEED})", flush=True)
    env = {**os.environ, "STEPS": str(GATEWAYS),
           "STEP_TIME": str(WARMUP + RUN_TIME + 5)}
    command = [sys.executable, "-m", "locust", "-f", "load/locustfile.py",
               "--headless", "--only-summary"]
    with open("results/experiment.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["run", "variant", "n", "shown_pct", "median_ms",
                      "p95_ms", "api_req_per_min"])
        for run, variant in enumerate(order, 1):
            load = subprocess.Popen(command, env=env,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            start = time.time() + WARMUP
            observe = observe_poll if variant == "A" else observe_push
            samples, req = observe(start + RUN_TIME)
            samples = [s for s in samples if s[0] >= start]
            load.wait()
            if len(samples) < 2:
                raise SystemExit(f"Прогін {run}: немає даних — чи працюють "
                                 "перевіряльник і Locust?")
            ages = sorted(s[2] for s in samples)
            passed = samples[-1][1] - samples[0][1] + 1    # станів пройшло
            row = [run, variant, len(ages),
                   round(100 * len(ages) / passed, 1),
                   round(statistics.median(ages), 1),
                   round(ages[max(0, round(0.95 * len(ages)) - 1)], 1),
                   round(req * 60 / (WARMUP + RUN_TIME))]
            out.writerow(row)
            f.flush()
            print(row, flush=True)


if __name__ == "__main__":
    main()
