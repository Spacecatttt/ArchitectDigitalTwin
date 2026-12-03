"""Аналіз експерименту Г-01: інтервали, критерій Велча, розмір ефекту.

Запуск з кореня репозиторію: python experiment/analyze.py
Вхід: results/experiment.csv. Вихід: results/experiment.md.

Одиниця аналізу — прогін: метрика прогону (медіана L) — одне число,
n у виразах (3)–(5) — кількість прогонів, а не кількість станів.
"""
import csv
import math
import statistics

MIN_EFFECT = 0.40     # поріг практичної значущості з гіпотези Г-01 ЛР 1: 40 %
NFR02_MS = 500        # NFR-02: p95 наскрізної затримки ≤ 500 мс

# Квантилі t(0,975; ν) розподілу Стьюдента для ν = 1…30
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262,
        2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101,
        2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052,
        2.048, 2.045, 2.042]


def t975(nu):         # ν заокруглюємо вниз: інтервал виходить не вужчим
    return T975[min(30, max(1, math.floor(nu))) - 1]


def main():
    rows = {"A": [], "B": []}
    with open("results/experiment.csv", newline="") as f:
        for row in csv.DictReader(f):
            rows[row["variant"]].append(row)
    runs = {k: [float(r["median_ms"]) for r in v] for k, v in rows.items()}

    lines = ["| Варіант | n | Середнє медіан, мс | s, мс | Інтервал 95 %, мс "
             "| p95 L (середнє / найбільше), мс | Показано станів, % | Запитів API/хв |",
             "|---|---|---|---|---|---|---|---|"]
    stat = {}
    for name, x in runs.items():
        n, mean, s = len(x), statistics.mean(x), statistics.stdev(x)
        half = t975(n - 1) * s / math.sqrt(n)          # (3)
        stat[name] = (n, mean, s)
        p95 = [float(r["p95_ms"]) for r in rows[name]]
        shown = statistics.mean(float(r["shown_pct"]) for r in rows[name])
        req = statistics.mean(float(r["api_req_per_min"]) for r in rows[name])
        lines.append(f"| {name} | {n} | {mean:.1f} | {s:.2f} | "
                     f"{mean - half:.1f} … {mean + half:.1f} | "
                     f"{statistics.mean(p95):.1f} / {max(p95):.1f} | {shown:.1f} | {req:.0f} |")

    (na, ma, sa), (nb, mb, sb) = stat["A"], stat["B"]
    va, vb = sa ** 2 / na, sb ** 2 / nb
    diff = ma - mb
    t = diff / math.sqrt(va + vb)                       # (4)
    nu = (va + vb) ** 2 / (va ** 2 / (na - 1) + vb ** 2 / (nb - 1))
    half = t975(nu) * math.sqrt(va + vb)
    pooled = math.sqrt(((na - 1) * sa ** 2 + (nb - 1) * sb ** 2) / (na + nb - 2))
    d = diff / pooled                                   # (5)
    low = (diff - half) / ma            # нижня межа відносного зменшення
    rejected = abs(t) > t975(nu)
    verdict = "досягнуто" if rejected and low >= MIN_EFFECT else "не досягнуто"
    b_p95_max = max(float(r["p95_ms"]) for r in rows["B"])
    a_p95_max = max(float(r["p95_ms"]) for r in rows["A"])

    lines += [
        "",
        f"- Різниця A − B: {diff:.1f} мс, інтервал 95 %: "
        f"{diff - half:.1f} … {diff + half:.1f} мс",
        f"- Велч: t = {t:.2f}, ν = {nu:.1f}, критичне значення "
        f"{t975(nu):.3f} — H0 {'відхилено' if rejected else 'не відхилено'}",
        f"- Розмір ефекту d = {d:.2f}",
        f"- Зменшення: {diff / ma:.0%}, нижня межа {low:.0%}; "
        f"поріг {MIN_EFFECT:.0%} {verdict}",
        f"- NFR-02 (p95 ≤ {NFR02_MS} мс у кожному прогоні): B — найбільше "
        f"{b_p95_max:.0f} мс ({'виконано' if b_p95_max <= NFR02_MS else 'НЕ виконано'}); "
        f"A — найбільше {a_p95_max:.0f} мс "
        f"({'виконано' if a_p95_max <= NFR02_MS else 'НЕ виконано'})",
    ]
    print("\n".join(lines))
    with open("results/experiment.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
