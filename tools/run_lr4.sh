#!/bin/sh
# ЛР 4: повний прогін вимірювань на стенді і заповнення документів.
# Запуск з кореня репозиторію (Git Bash у Windows, термінал у macOS/Linux):
#     sh tools/run_lr4.sh            # усе: ≈ 20 хв (з них експеримент ≈ 12 хв)
#     SKIP_EXPERIMENT=1 sh tools/run_lr4.sh   # без експерименту
# Передумови: платформа ЛР 2 запущена (cd platform && docker compose up -d),
# двійник і політика створені, venv активовано (source .venv/bin/activate),
# емулятор і Locust НЕ запущені. Перевіряльник та історик сценарій запускає сам.
set -e
PY=${PY:-python}
LOGS=.lr4-logs && mkdir -p "$LOGS" results

echo "== 0. Сертифікати, брокер, з’єднання Ditto"
[ -f platform/certs/ca.crt ] && [ -f security/keys/cnc-1.key ] || sh security/pki.sh
(cd platform && docker compose up -d mosquitto >/dev/null)
sleep 2
curl -sf http://127.0.0.1:8080/health >/dev/null || { echo "Ditto не відповідає на :8080/health"; exit 1; }
$PY platform/connection.py

echo "== 1. Перевіряльник та історик у фоні (журнали: $LOGS/)"
rm -f results/rejected.csv
$PY -u security/verifier.py > "$LOGS/verifier.log" 2>&1 &
VERIFIER=$!
$PY -u sync/historian.py > "$LOGS/historian.log" 2>&1 &
HISTORIAN=$!
cleanup() { kill $VERIFIER $HISTORIAN 2>/dev/null || true; }
trap cleanup EXIT INT TERM
sleep 4

echo "== 2. Емулятор: 300 повідомлень за 10 пов./с і узгодженість"
$PY emulator/emulator.py --rate 10 --count 300
sleep 3
$PY sync/consistency.py
cp results/consistency.md results/consistency_lr4.md

echo "== 3. Атаки"
$PY security/attack.py
(cd platform && docker compose logs mosquitto 2>/dev/null | grep -i certificate | tail -3) || true

echo "== 4. Тести"
$PY -m pytest tests/test_unit.py -v
$PY -m pytest -v -rP --junitxml=results/tests.xml || echo "!! є непройдені тести — див. results/tests.xml"

if [ -z "$SKIP_EXPERIMENT" ]; then
  echo "== 5. Експеримент Г-01 (≈ 12 хв)"
  $PY experiment/run.py
  $PY experiment/analyze.py
fi

echo "== 6. Документи"
$PY tools/lr4_report.py

echo "== 7. Повернути результати ЛР 2, які перезаписали емулятор і Locust"
git checkout results/source.csv results/sent.csv results/consistency.md 2>/dev/null || true
echo "Готово. Перевірте: git status; git ls-files | grep -c '\\.key\$' має дати 0"
