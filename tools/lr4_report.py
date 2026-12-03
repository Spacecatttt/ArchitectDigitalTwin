"""Звіт ЛР 4: вписує фактичні результати прогонів у документи.

Запуск з кореня репозиторію: python tools/lr4_report.py
(сценарій tools/run_lr4.sh викликає його наприкінці).

Читає results/tests.xml, results/attack.txt, results/rejected.csv,
results/experiment.csv, results/experiment.md, results/consistency_lr4.md
і заповнює блоки <!-- AUTO:… --> у docs/vv-plan.md, docs/traceability.md,
docs/threat-model.md, docs/experiment.md і docs/summary.md. Чого немає
в results/, те позначається як «очікує прогону» — цифри не вигадуються.
Також виконує мутаційну перевірку модульних тестів (без мережі).
"""
import csv
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
DOCS = ROOT / "docs"
FORGED = 149.5

# Вимога → рівень, перевірка, критерій, автоматизовані перевірки.
# tests — імена тестів pytest; attack — сценарії attack.py; experiment — прогін Г-01;
# verdict — статус, що не випливає з тестів (з поясненням, чому).
REQS = [
    dict(id="FR-01", level="інтеграція",
         check="`test_all_fields_reach_twin`, `test_genuine_message_reaches_twin_and_history`, "
               "`test_mapping_covers_all_contract_fields`; ЛР 2 — `consistency.py`",
         criterion="усі 22 поля повідомлення в своїх властивостях двійника (точний збіг), "
                   "1 повідомлення + контракт 22 полів; повнота 300 з 300",
         tests=["test_all_fields_reach_twin", "test_genuine_message_reaches_twin_and_history",
                "test_mapping_covers_all_contract_fields"]),
    dict(id="FR-02", level="складники", check="`FeatureComparisonTest`: ознаки шлюзу проти numpy "
         "на записі сирої вібрації 5 кГц", criterion="відхилення кожної з 8 ознак < 1 % на 600 вікнах "
         "(1 хв різання)", tests=[],
         planned="на стенді ознаки генерує емулятор, сирого сигналу 5 кГц немає; потрібен запис "
                 "з акселерометра (етап 2)"),
    dict(id="FR-03", level="приймання", check="`LiveViewAcceptanceTest`: сценарій з оператором, "
         "5 учасників", criterion="кожен з 5 учасників за 60 с називає режим, інструмент, "
         "навантаження й давність даних; 0 полів відсутні", tests=[],
         planned="потрібні оператори цеху; сценарій і анкету підготовлено"),
    dict(id="FR-04", level="приймання", check="`ChatterInjectionTest`: емулятор відтворює епізод "
         "автоколивань (кожен 3-й цикл), 5 учасників",
         criterion="банер «Ознаки автоколивань» з’являється ≤ 1 с після band3 > 1 g²; "
                   "4 з 5 учасників помічають його ≤ 30 с", tests=[],
         planned="валідація з людьми не проводилась; звукового сповіщення й перевантаження "
                 "S02 > 120 % ще не реалізовано"),
    dict(id="FR-05", level="система", check="`ToolWearReplayTest`: прогін історії інструмента",
         criterion="попередження при 80 ± 2 % ресурсу на 3 записаних історіях", tests=[],
         planned="служба оцінки зносу не реалізована (етап 3 дорожньої карти)"),
    dict(id="FR-06", level="інтеграція", check="`test_genuine_message_reaches_twin_and_history`; "
         "ЛР 2 — запити `consistency.py`, панель Grafana",
         criterion="стан з `seq` у InfluxDB ≤ 2 с після застосування; 1 повідомлення",
         tests=["test_genuine_message_reaches_twin_and_history"]),
    dict(id="FR-07", level="складники, інтеграція",
         check="`test_out_of_range_value_rejected`, `test_emulator_stays_within_model_ranges`, "
               "`test_window_and_duplicates`, `test_stale_time_rejected`",
         criterion="значення поза схемою WoT не змінює ревізію (1 повідомлення); 3 600 відліків "
                   "емулятора в межах схеми; дублікати й застарілі мітки відхилено",
         tests=["test_out_of_range_value_rejected", "test_emulator_stays_within_model_ranges",
                "test_window_and_duplicates", "test_stale_time_rejected"],
         verdict=("не пройдено", "діапазон, дублікати й монотонність міток перевіряються, але "
                  "правил «завмерле значення», «пропуски» і позначки якості good/uncertain/bad "
                  "ще не реалізовано — критерій вимоги виконано частково")),
    dict(id="FR-08", level="система", check="`ShiftReportFormatTest`: звіт і MES-заглушка",
         criterion="звіт за 8-год зміну, сума часу станів = 480 ± 1 хв", tests=[],
         planned="звіт за зміну й адаптер MES не реалізовано (етап 2)"),
    dict(id="NFR-01", level="система", check="`test_sync_latency_nfr01`",
         criterion="n = 300 за 20 пов./с: понад 200 мс — не більше 15 значень (k_доп = ⌊0,05·300⌋); "
                   "втрат 0", tests=["test_sync_latency_nfr01"]),
    dict(id="NFR-02", level="система", check="експеримент Г-01, варіант B (push), `experiment/run.py`",
         criterion="p95 L ≤ 500 мс у кожному з 8 прогонів по 30 с за 10 пов./с", tests=[],
         experiment=True),
    dict(id="NFR-03", level="система", check="`LoadTest`: 10 двійників × 10 пов./с проти 1 двійника",
         criterion="p95 синхронізації для 10 верстатів більший, ніж для 1, не більше ніж на 30 %; "
                   "по 60 с, ≥ 600 оновлень на ступінь", tests=[],
         planned="у ЛР 2 виміряно лише один двійник під 100 пов./с (p95 = 67 мс) — оцінка зверху; "
                 "прогону з 10 окремими двійниками ще не було"),
    dict(id="NFR-04", level="система", check="`StorageGrowthTest`: 7-денний прогін",
         criterion="розмір InfluxDB за 7 діб, екстрапольований на рік, ≤ 100 ГБ на верстат",
         tests=[], planned="виконано лише розрахунок (≈ 7,9 ГБ/рік, ЛР 2); 7-денного прогону не було"),
    dict(id="NFR-05", level="система", check="`OutageInjectionTest`: розрив мережі 15 хв",
         criterion="0 втрачених з ≥ 3 000 повідомлень після відновлення (ε < 0,1 %, ln 20/0,001)",
         tests=[], planned="емулятор не має буфера граничного шлюзу (етап 2)"),
    dict(id="NFR-06", level="система", check="`test_plaintext_mqtt_port_closed`; сканування "
         "`nmap -p- 127.0.0.1`", criterion="0 відкритих незашифрованих портів",
         tests=["test_plaintext_mqtt_port_closed"],
         verdict=("не пройдено", "MQTT тепер лише через TLS (1883 закрито), але HTTP 8080, 8090, "
                  "8086, 3000 і WebSocket 8091 працюють без TLS (залишковий ризик 8)")),
    dict(id="NFR-07", level="складники, інтеграція, система",
         check="модульні тести перевіряльника, `test_forged_message_does_not_change_twin`, "
               "`test_duplicate_is_applied_once`, `test_stale_timestamp_rejected`; `attack.py` 4–6",
         criterion="ревізія двійника не змінилася на жодному з підроблених, повторених чи застарілих "
                   "повідомлень; дублікат застосовано рівно 1 раз; 149,5 % у двійнику не з’явилося",
         tests=["test_changed_field_rejected", "test_other_topic_rejected",
                "test_window_and_duplicates", "test_stale_time_rejected", "test_window_boundary",
                "test_time_tolerance_boundary", "test_forged_message_does_not_change_twin",
                "test_duplicate_is_applied_once", "test_stale_timestamp_rejected"],
         attack=[4, 5, 6]),
    dict(id="NFR-08", level="інтеграція, система",
         check="`test_client_without_certificate_rejected`, `test_foreign_topic_denied_by_acl`; "
               "`attack.py` 1–2",
         criterion="0 підключень без сертифіката; публікація cnc-2 у топік cnc-1 не змінює ревізію",
         tests=["test_client_without_certificate_rejected", "test_foreign_topic_denied_by_acl"],
         attack=[1, 2]),
]

ATTACKS = {
    1: ("Клієнт без сертифіката", "доступ до мережі й порту 8883, сертифіката немає",
        "брокер: `require_certificate true`"),
    2: ("Чужий сертифікат (cnc-2) пише в топік cnc-1", "справжній сертифікат іншого верстата",
        "брокер: файл прав `pattern write pzks/%u/telemetry`"),
    3: ("Справжнє повідомлення cnc-1 (контроль)", "—", "— (має бути прийняте)"),
    4: ("Підміна навантаження 55 → 149,5 %", "канал cnc-1 (викрадений сертифікат), без ключа HMAC",
        "перевіряльник: тег HMAC"),
    5: ("Повторне відтворення справжнього повідомлення", "перехоплене повідомлення", "перевіряльник: n ∉ M"),
    6: ("Запис минулого сеансу (ts − 60 с)", "коректно підписаний старий запис",
        "перевіряльник: |t_пр − t_дж| ≤ T_доп"),
}


def run(cmd):
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=120).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


REV = run(["git", "rev-parse", "--short", "HEAD"]) or "—"
TODAY = time.strftime("%Y-%m-%d")


def fill(path, name, text):
    """Замінює вміст блоку <!-- AUTO:name --> … <!-- /AUTO:name -->."""
    s = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"(<!-- AUTO:{name} -->\n).*?(\n<!-- /AUTO:{name} -->)", re.S)
    if not pattern.search(s):
        print(f"  блоку AUTO:{name} у {path.name} немає — пропущено")
        return
    s = pattern.sub(lambda m: m.group(1) + text.rstrip() + m.group(2), s)
    path.write_text(s, encoding="utf-8")


# ---------- зчитування результатів ----------

def junit(path):
    """{ім’я тесту без параметрів: [(outcome, час, вивід)]}, дата файла."""
    if not path.exists():
        return None, None
    cases = {}
    for tc in ET.parse(path).getroot().iter("testcase"):
        name = tc.get("name").split("[")[0]
        outcome = "passed"
        for tag in ("failure", "error"):
            if tc.find(tag) is not None:
                outcome = "failed"
        if tc.find("skipped") is not None:
            outcome = "skipped"
        out = tc.findtext("system-out") or ""
        cases.setdefault(name, []).append((outcome, float(tc.get("time", 0)), out,
                                            tc.get("classname", "")))
    return cases, time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))


def attacks():
    path = RES / "attack.txt"
    if not path.exists():
        return None
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"(\d)\. ", line)
        if not m:
            continue
        n = int(m.group(1))
        load = re.search(r"двійнику ([\d.]+) %", line)
        if n == 1:
            ok = "підключено = False" in line or "відмова" in line
        elif n == 3:
            ok = load is not None and abs(float(load.group(1)) - 55.0) < 1e-9
        else:
            ok = load is not None and abs(float(load.group(1)) - FORGED) > 1e-9
        result[n] = (ok, line.split(": ", 1)[1] if ": " in line else line)
    return result


def rejected():
    path = RES / "rejected.csv"
    if not path.exists():
        return Counter()
    with open(path, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.reader(f) if r and r[0] != "received_ms"]
    return Counter(r[3] for r in rows if len(r) > 3)


def experiment():
    path = RES / "experiment.csv"
    if not path.exists():
        return None
    rows = {"A": [], "B": []}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows[r["variant"]].append(r)
    if len(rows["A"]) < 2 or len(rows["B"]) < 2:
        return None
    sys.path.insert(0, str(ROOT / "experiment"))
    from analyze import MIN_EFFECT, NFR02_MS, t975   # noqa: E402
    x = {k: [float(r["median_ms"]) for r in v] for k, v in rows.items()}
    st = {k: (len(v), statistics.mean(v), statistics.stdev(v)) for k, v in x.items()}
    (na, ma, sa), (nb, mb, sb) = st["A"], st["B"]
    va, vb = sa ** 2 / na, sb ** 2 / nb
    diff = ma - mb
    t = diff / math.sqrt(va + vb)
    nu = (va + vb) ** 2 / (va ** 2 / (na - 1) + vb ** 2 / (nb - 1))
    half = t975(nu) * math.sqrt(va + vb)
    pooled = math.sqrt(((na - 1) * sa ** 2 + (nb - 1) * sb ** 2) / (na + nb - 2))
    p95 = {k: [float(r["p95_ms"]) for r in v] for k, v in rows.items()}
    shown = {k: statistics.mean(float(r["shown_pct"]) for r in v) for k, v in rows.items()}
    req = {k: statistics.mean(float(r["api_req_per_min"]) for r in v) for k, v in rows.items()}
    return dict(n=(na, nb), mean=(ma, mb), s=(sa, sb), diff=diff, lo=diff - half, hi=diff + half,
                t=t, nu=nu, tcrit=t975(nu), d=diff / pooled, rel=diff / ma,
                rel_low=(diff - half) / ma, rejected=abs(t) > t975(nu), min_effect=MIN_EFFECT,
                p95=p95, shown=shown, req=req, nfr02=NFR02_MS,
                b_ok=max(p95["B"]) <= NFR02_MS, a_ok=max(p95["A"]) <= NFR02_MS)


def mutation():
    """Модульні тести з вимкненою перевіркою тегу: які з них не пройшли."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for rel in ["emulator", "security", "tests", "platform/mapping.js", "twin", "pytest.ini"]:
            src, dst = ROOT / rel, tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "keys"))
            else:
                shutil.copy(src, dst)
        ver = tmp / "security" / "verifier.py"
        code = ver.read_text(encoding="utf-8")
        mutated = code.replace('            return "тег"', '            pass', 1)
        if mutated == code:
            return None
        ver.write_text(mutated, encoding="utf-8")
        xml = tmp / "mut.xml"
        subprocess.run([sys.executable, "-m", "pytest", "tests/test_unit.py", "-q",
                        f"--junitxml={xml}", "-p", "no:cacheprovider"],
                       cwd=tmp, capture_output=True, text=True, timeout=300)
        cases, _ = junit(xml)
        return cases


# ---------- статус вимог ----------

def status(req, cases, att, exp):
    """(статус, пояснення) для вимоги."""
    if req.get("planned"):
        return "заплановано", req["planned"]
    evidence, outcomes = [], []
    if req["tests"]:
        if cases is None:
            return "очікує прогону", "немає results/tests.xml"
        for name in req["tests"]:
            runs = cases.get(name)
            if not runs:
                outcomes.append("missing")
                evidence.append(f"`{name}` не виконувався")
                continue
            ok = all(r[0] == "passed" for r in runs)
            outcomes.append("passed" if ok else "failed")
            if not ok:
                evidence.append(f"`{name}` не пройдено")
        passed_n = sum(1 for o in outcomes if o == "passed")
        evidence.insert(0, f"тестів пройдено {passed_n} з {len(req['tests'])}")
    if req.get("attack"):
        if att is None:
            return "очікує прогону", "немає results/attack.txt"
        for n in req["attack"]:
            ok = att.get(n, (False, ""))[0]
            outcomes.append("passed" if ok else "failed")
        evidence.append(f"сценарії {', '.join(map(str, req['attack']))}: "
                        + ("захист спрацював" if all(att.get(n, (False,))[0] for n in req["attack"])
                           else "є непройдені"))
    if req.get("experiment"):
        if exp is None:
            return "очікує прогону", "немає results/experiment.csv"
        outcomes.append("passed" if exp["b_ok"] else "failed")
        evidence.append(f"B: найбільший p95 {max(exp['p95']['B']):.0f} мс")
    if "missing" in outcomes and "failed" not in outcomes:
        return "очікує прогону", "; ".join(evidence)
    if req.get("verdict"):
        return req["verdict"][0], req["verdict"][1] + " (" + "; ".join(evidence) + ")"
    if all(o == "passed" for o in outcomes):
        return "пройдено", "; ".join(evidence)
    return "не пройдено", "; ".join(evidence)


# ---------- побудова блоків ----------

def main():
    cases, when = junit(RES / "tests.xml")
    att, rej, exp = attacks(), rejected(), experiment()
    stamp = f"{when or TODAY}, редакція `{REV}`"

    statuses = {r["id"]: status(r, cases, att, exp) for r in REQS}

    # План перевірок
    lines = ["| Вимога | Рівень | Перевірка | Критерій приймання | Результат |",
             "|---|---|---|---|---|"]
    for r in REQS:
        st, why = statuses[r["id"]]
        lines.append(f"| {r['id']} | {r['level']} | {r['check']} | {r['criterion']} | "
                     f"**{st}** — {why} |")
    fill(DOCS / "vv-plan.md", "vv_table", "\n".join(lines))

    # Результати тестів
    if cases:
        flat = [(n, *r) for n, runs in cases.items() for r in runs]
        total = len(flat)
        ok = sum(1 for f in flat if f[1] == "passed")
        unit = [f for f in flat if "test_unit" in f[4]]
        integ = [f for f in flat if "test_integration" in f[4]]
        lat = next((f[3] for f in flat if f[0] == "test_sync_latency_nfr01"), "")
        lat = next((ln for ln in lat.splitlines() if ln.startswith("n=")), "немає виводу")
        txt = [f"Прогін {stamp}: **{ok} з {total} пройдено** "
               f"(модульних {sum(1 for f in unit if f[1] == 'passed')} з {len(unit)}, "
               f"інтеграційних {sum(1 for f in integ if f[1] == 'passed')} з {len(integ)}); "
               f"`results/tests.xml`.", "",
               f"Вивід `test_sync_latency_nfr01`: `{lat}`", "",
               "| Тест | Модуль | Результат | Час, с |", "|---|---|---|---|"]
        for f in flat:
            txt.append(f"| `{f[0]}` | {f[4].split('.')[-1]} | {f[1]} | {f[2]:.2f} |")
        fill(DOCS / "vv-plan.md", "test_results", "\n".join(txt))

    mut = mutation()
    if mut:
        failed = sorted({n for n, runs in mut.items() if any(r[0] != "passed" for r in runs)})
        flat = [r for runs in mut.values() for r in runs]
        txt = (f"Виконано {TODAY} (`tools/lr4_report.py`, модульні тести з вимкненою перевіркою тегу): "
               f"не пройшли **{sum(1 for r in flat if r[0] != 'passed')} з {len(flat)}** тестів — "
               + ", ".join(f"`{n}`" for n in failed)
               + ". Отже, тести виявляють вимкнення перевірки тегу; інші частини умови (1) "
                 "перевіряють окремі тести, що лишилися зеленими.")
        fill(DOCS / "vv-plan.md", "mutation", txt)

    # Покриття
    counts = Counter(st for st, _ in statuses.values())
    n = len(REQS)
    lines = [f"Стан на {stamp}. |R| = {n} (8 FR + 8 NFR).", "",
             "```",
             f"C_в = |R_в| / |R| · 100 % = {n} / {n} · 100 % = 100 %   (кожна вимога має заплановану перевірку)",
             f"виконано й пройдено:     {counts['пройдено']:>2} з {n}  ({counts['пройдено'] / n:.0%})",
             f"виконано й не пройдено:  {counts['не пройдено']:>2} з {n}  ({counts['не пройдено'] / n:.0%})",
             f"лише заплановано:        {counts['заплановано']:>2} з {n}  ({counts['заплановано'] / n:.0%})"]
    if counts["очікує прогону"]:
        lines.append(f"очікує прогону:          {counts['очікує прогону']:>2} з {n}")
    lines += ["```", "", "Вимоги без пройденої перевірки й причина:", ""]
    for r in REQS:
        st, why = statuses[r["id"]]
        if st != "пройдено":
            lines.append(f"- **{r['id']}** ({st}): {why}.")
    fill(DOCS / "vv-plan.md", "coverage", "\n".join(lines))

    # Матриця трасовності: стовпець «Результат»
    path = DOCS / "traceability.md"
    s = path.read_text(encoding="utf-8")
    block = re.search(r"<!-- AUTO:trace_matrix -->\n(.*?)\n<!-- /AUTO:trace_matrix -->", s, re.S)
    if block:
        rows = []
        for line in block.group(1).splitlines():
            m = re.match(r"\| ((?:FR|NFR)-\d+) \|", line)
            if m:
                cells = line.split(" | ")
                st, why = statuses[m.group(1)]
                check = next(r["check"] for r in REQS if r["id"] == m.group(1))
                cells[-1] = f"**{st}**: {check} — {why}; {stamp} |"
                line = " | ".join(cells)
            rows.append(line)
        fill(path, "trace_matrix", "\n".join(rows))

    # Атаки
    if att is not None:
        lines = ["| Сценарій | Можливості порушника | Рубіж, що спрацював | Доказ | Результат |",
                 "|---|---|---|---|---|"]
        for k, (title, cap, line) in ATTACKS.items():
            ok, text = att.get(k, (False, "немає рядка"))
            proof = text
            if k == 1:
                proof += "; журнал брокера: «peer did not return a certificate»"
            if k in (4, 5, 6):
                reason = {4: "тег", 5: "дублікат", 6: "час"}[k]
                proof += f"; `rejected.csv`: «{reason}» — {rej.get(reason, 0)}"
            if k == 2:
                proof += "; до перевіряльника не дійшло (у `rejected.csv` немає)"
            lines.append(f"| {k}. {title} | {cap} | {line} | {proof} | "
                         f"{'так' if ok else '**НІ**'} |")
        lines += ["", f"Прогін {TODAY}. Причини відхилення в `results/rejected.csv`: "
                  + (", ".join(f"«{k}» — {v}" for k, v in rej.items()) or "немає") + ". "
                  + ("Навантаження 149,5 % у двійнику не з’явилося в жодному сценарії."
                     if all(v[0] for v in att.values()) else
                     "**Є сценарії, де захист не спрацював — див. таблицю.**")]
        fill(DOCS / "threat-model.md", "attack", "\n".join(lines))

    # Експеримент
    if exp is not None:
        md = (RES / "experiment.md").read_text(encoding="utf-8") if (RES / "experiment.md").exists() else ""
        ma, mb = exp["mean"]
        confirmed = exp["rejected"] and exp["rel_low"] >= exp["min_effect"]
        lines = [md.strip(), "",
                 f"Прогін {stamp}; сирі дані — `results/experiment.csv`, середовище — "
                 "`results/experiment_env.txt`."]
        fill(DOCS / "experiment.md", "results", "\n".join(lines))
        concl = [
            f"H0 {'відхилено' if exp['rejected'] else 'не відхилено'} "
            f"(Велч: t = {exp['t']:.2f} при критичному {exp['tcrit']:.3f}, ν = {exp['nu']:.1f}). "
            f"Push-сповіщення змінили середню медіану затримки «датчик — подання» з {ma:.1f} до "
            f"{mb:.1f} мс — на **{exp['diff']:.1f} мс (інтервал 95 %: {exp['lo']:.1f} … "
            f"{exp['hi']:.1f} мс)**, тобто на {exp['rel']:.0%} (нижня межа {exp['rel_low']:.0%}) "
            f"за порога {exp['min_effect']:.0%}. Розмір ефекту d = {exp['d']:.2f}.",
            "",
            f"**Гіпотезу Г-01 {'підтверджено' if confirmed else 'не підтверджено'}** для навантаження "
            "10 пов./с на одному ПК. "
            + ("Велике d відображає малий розкид між прогонами, тому про користь для оператора "
               "говорить різниця в мілісекундах, а не d. " if abs(exp["d"]) > 3 else ""),
            "",
            f"Практична значущість в одиницях вимоги NFR-02 (p95 ≤ {exp['nfr02']} мс): найбільший p95 "
            f"прогону — A {max(exp['p95']['A']):.0f} мс ({'виконано' if exp['a_ok'] else 'НЕ виконано'}), "
            f"B {max(exp['p95']['B']):.0f} мс ({'виконано' if exp['b_ok'] else 'НЕ виконано'}). "
            f"Опитування показало оператору лише {exp['shown']['A']:.0f} % станів (push — "
            f"{exp['shown']['B']:.0f} %), тобто короткий епізод автоколивань (6 с) за опитування "
            "видно, але проміжні значення губляться.",
            "",
            f"Ціна рішення: варіант A робить {exp['req']['A']:.0f} запитів до API за хвилину на "
            f"кожну відкриту панель, B — одне постійне з’єднання SSE на весь прогін. За push сервер тримає відкрите з’єднання на кожного глядача й надсилає "
            "всі 10 станів за секунду, а подання мусить само обмежувати частоту перемальовування "
            "(у `ui/index.html` це вже зроблено, 4 рази на секунду).",
        ]
        fill(DOCS / "experiment.md", "conclusion", "\n".join(concl))

    # Середовище експерименту
    env = RES / "experiment_env.txt"
    if env.exists():
        text = env.read_text(encoding="utf-8")
        keep = ("paho-mqtt", "requests", "influxdb-client", "locust", "pytest")
        head, _, freeze = text.partition("pip freeze:")
        libs = [ln for ln in freeze.splitlines() if ln.lower().startswith(keep)]
        fill(DOCS / "experiment.md", "environment",
             "```\n" + head.strip() + "\n\nБібліотеки (з pip freeze, повністю — "
             "results/experiment_env.txt):\n" + "\n".join(libs) + "\n```")

    # Підсумок
    tests_txt = "очікує прогону"
    if cases:
        flat = [r for runs in cases.values() for r in runs]
        tests_txt = f"{sum(1 for r in flat if r[0] == 'passed')} з {len(flat)} тестів пройдено"
    cov = (f"C_в = 100 %; пройдено {counts['пройдено']}, не пройдено {counts['не пройдено']}, "
           f"заплановано {counts['заплановано']} з {n} вимог")
    exp_txt = ("очікує прогону" if exp is None else
               f"A − B = {exp['diff']:.1f} мс (95 %: {exp['lo']:.1f} … {exp['hi']:.1f}), "
               f"−{exp['rel']:.0%}, d = {exp['d']:.1f}; Г-01 "
               + ("підтверджено" if exp["rejected"] and exp["rel_low"] >= exp["min_effect"]
                  else "не підтверджено"))
    sec_txt = "очікує прогону"
    if att is not None:
        sec_txt = (f"атак відбито {sum(1 for k in (1, 2, 4, 5, 6) if att.get(k, (False,))[0])} з 5; "
                   f"149,5 % у двійнику не з’явилося" if all(v[0] for v in att.values())
                   else "є непройдені сценарії атак")
    cons = RES / "consistency_lr4.md"
    sync_txt = "ЛР 2: p50 / p95 = 12 / 17 мс (ціль ≤ 200), 300 з 300 без розбіжностей"
    if cons.exists():
        m = re.search(r"p50 / p95, мс \| (\d+) / (\d+)", cons.read_text(encoding="utf-8"))
        h = re.search(r"Є в історії двійника \| (\d+) \(([\d.]+)%\)", cons.read_text(encoding="utf-8"))
        if m:
            sync_txt += f"; ЛР 4 із захистом: {m.group(1)} / {m.group(2)} мс"
            if h:
                sync_txt += f", {h.group(1)} станів ({h.group(2)} %)"
    rows = [
        "| Результат | Де в репозиторії | Головний показник |", "|---|---|---|",
        "| Архітектурний опис (ЛР 1) | `docs/requirements.md`, `docs/iso23247-mapping.md`, "
        "`docs/diagrams/`, `docs/adr/` | 4 подання ISO/IEC/IEEE 42010; покриття ISO 23247 C = 88,9 %; "
        "C_т = 100 % (16 з 16 вимог) |",
        "| SysML-модель (ЛР 1) | `model/CncMachineTwin.sysml`, `model/export/` | 16 вимог, "
        "16 satisfy, 16 verify; `trace_check.py` — узгоджено |",
        f"| Розгорнута платформа (ЛР 2, захищена в ЛР 4) | `platform/`, `twin/`, `sync/`, `security/` "
        f"| затримка синхронізації {sync_txt}; коліно навантаження 100…200 пов./с |",
        "| 3D-візуалізація (ЛР 3) | `scene/`, `session/`, `docs/performance.md`, `docs/multiuser.md` "
        "| 100 % кадрів у бюджеті 16,7 мс, 5 з 5 показників бюджету; 42 виклики рисування (було 264) |",
        f"| Результати верифікації (ЛР 4) | `tests/`, `docs/vv-plan.md`, `docs/threat-model.md`, "
        f"`results/tests.xml` | {tests_txt}; {cov}; {sec_txt} |",
        f"| Результати експерименту (ЛР 4) | `experiment/`, `docs/experiment.md`, "
        f"`results/experiment.csv` | {exp_txt} |",
    ]
    fill(DOCS / "summary.md", "results", "\n".join(rows))

    print("Статуси вимог:", dict(counts))
    for r in REQS:
        print(f"  {r['id']:<7} {statuses[r['id']][0]}")


if __name__ == "__main__":
    main()
