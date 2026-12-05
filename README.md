# Платформа цифрового двійника обробного центру з ЧПК

Лабораторна робота 1 «Архітектурний опис та моделе-орієнтована модель платформи цифрового двійника», дисципліна «Архітектури імерсивних систем та платформ цифрових двійників», КПІ ім. Ігоря Сікорського, ФПМ, кафедра ПЗКС. **Варіант 3 — верстат із ЧПК.**

## Об’єкт

3-осьовий вертикально-фрезерний обробний центр (шпиндель до 12 000 об/хв, 15 кВт) з ЧПК SINUMERIK 828D (вбудований OPC UA-сервер), доповнений акселерометром на шпинделі, двома Pt100 і модулем DAQ. Платформа — **цифрова тінь**: у реальному часі відображає стан верстата, виявляє автоколивання й перевантаження шпинделя, оцінює знос інструмента, зберігає історію та формує звіт за зміну. Керувальних команд у ЧПК не надсилає — режим змінює оператор за рекомендацією.

Ключові числа: 13 сигналів, 905,9 МБ телеметрії на добу (95,4 % — вібрація 5 кГц); покриття ISO 23247 C = 88,9 %; наскрізна затримка 440 мс (середнє) / 661 мс (p95) → гіпотеза Г-01 (WebSocket push) знижує p95 до 216 мс; покриття вимог C_т = C_в = 100 %.

## Мова моделі

**SysML v2** — текстова нотація, SysML v2 Pilot Implementation (ядро Jupyter `sysml`, перевірено версією 0.62.0).

## Структура

```
dt-platform/
├── README.md
├── model/
│   ├── CncMachineTwin.sysml   # модель SysML v2 (джерело)
│   ├── model.ipynb            # блокнот JupyterLab: модель + діаграми (%viz), уже виконаний
│   ├── build_notebook.py      # збирає model.ipynb з .sysml
│   ├── trace_check.py         # автоматичний розрахунок C_т, C_в і звірка ідентифікаторів
│   └── export/                # model.html (експорт блокнота) і діаграми SVG
└── docs/
    ├── requirements.md        # об’єкт, класифікація, сторони, реєстр сигналів, FR/NFR, подання
    ├── volume.py              # розрахунок обсягу телеметрії (формула 1)
    ├── sources.md             # 6 наукових джерел + порівняльна таблиця
    ├── iso23247-mapping.md    # категорії OME, відповідність, покриття C
    ├── latency.md, latency.py # маршрут даних, затримка (формула 4), Монте-Карло, гіпотеза
    ├── traceability.md        # матриця трасовності, C_т і C_в
    ├── adr/                   # 0001 сховище, 0002 транспорт, 0003 граничні обчислення
    └── diagrams/              # context, components, deployment, dataflow (.mmd + .svg)
```

## Як переглянути модель

**Без встановлення:** відкрийте в браузері `model/export/model.html` — це експорт виконаного блокнота з текстом моделі й усіма діаграмами. Окремі діаграми: `model/export/*.svg`:

| Файл | Що показує |
|---|---|
| `requirements_diagram.svg` | вимоги FR/NFR, згруповані за доменами ISO 23247 |
| `platform_bdd.svg` | склад блоків платформи (аналог BDD) |
| `platform_ibd.svg`, `edge_gateway_ibd.svg` | порти та з’єднання (аналог IBD) |
| `process_sample_activity.svg` | діяльність: відлік → валідація → оновлення стану → сповіщення |
| `machine_state.svg` | стани верстата, що відстежує двійник |

**Інтерактивно:** встановіть SysML v2 Pilot (Java 21+, Miniconda; `install/jupyter/install.sh` з релізу SysML-v2-Release або `conda install -c conda-forge jupyter-sysml-kernel`), потім:

```
jupyter lab model/model.ipynb
```

і виконайте всі комірки (Run → Run All Cells). Після зміни `CncMachineTwin.sysml` блокнот перезбирається: `python model/build_notebook.py`.

## Як відтворити розрахунки

```
python3 docs/volume.py        # добовий обсяг телеметрії
python3 docs/latency.py       # затримка, Монте-Карло, чутливість, гіпотеза Г-01
python3 model/trace_check.py  # C_т, C_в і узгодженість ідентифікаторів
```

Потрібен лише Python 3.9+ (стандартна бібліотека; `trace_check.py` — також).

Рендеринг діаграм Mermaid:

```
cd docs/diagrams
for f in context components deployment dataflow; do npx -y @mermaid-js/mermaid-cli -i $f.mmd -o $f.svg; done
```

## Архітектурні подання (ISO/IEC/IEEE 42010)

| Подання (view) | Точка зору (viewpoint) | Зацікавлена сторона | Інтерес (concern) | Файл |
|---|---|---|---|---|
| Контекстне | контекстна: система як «чорна скринька» серед людей і суміжних систем | ЗС-1 оператор, ЗС-4 майстер, ЗС-2 технолог | хто користується платформою, які дані отримує, з якими системами обмінюється | `diagrams/context.mmd` |
| Компонентне | функційна / логічна декомпозиція | ЗС-6 розробник, ЗС-2 технолог, ЗС-3 інженер з обслуговування | з яких складників складається платформа, де реалізована кожна функція, як складники взаємодіють | `diagrams/components.mmd` |
| Розгортання | фізична / інфраструктурна | ЗС-5 адміністратор ІТ/ОТ, ЗС-6 розробник | на яких вузлах і в яких мережевих зонах працюють складники, які порти й протоколи відкрито, як масштабувати | `diagrams/deployment.mmd` |
| Потоку даних (модель інформаційних процесів) | інформаційна / процесна | ЗС-1 оператор, ЗС-6 розробник | маршрут відліку, перетворення на кожній ділянці, затримки, паралельні гілки | `diagrams/dataflow.mmd` |

---

# ЛР 2. Платформа: інформаційна модель, канал телеметрії, синхронізація стану

Стенд на Eclipse Ditto 3.9.7 у доменах ISO 23247: емулятор граничного шлюзу верстата (OME) → Mosquitto + з’єднання Ditto з відображенням `platform/mapping.js` (DCE) → двійник `org.pzks:cnc-1`, історик, InfluxDB (DTE) → вебподання `ui/` і Grafana (UE).

| Каталог / файл | Зміст |
|---|---|
| `platform/` | `docker-compose.yml` (include Ditto + Mosquitto, nginx `web`, InfluxDB, Grafana), `ditto-override.yml`, `web.conf`, `mapping.js`, `connection.json`, `connection.py`, `grafana-dashboard.json` |
| `twin/` | моделі типу W3C WoT TM `cnc-machine-1.0.0` + підмоделі `axes`, `spindle`, `vibration`, `status`, `sync`; `policy.json`; примірник `cnc-1.json`; дільниця `cell-1.json`; онтологія `ontology.ttl` |
| `emulator/emulator.py` | емулятор шлюзу: цикл обробки деталі, 10 повідомлень/с, тема `pzks/cnc-1/telemetry` |
| `ui/index.html` | вебподання (кеш стану, давність даних, власна частота оновлення) |
| `sync/` | `historian.py` (SSE → InfluxDB), `consistency.py` (узгодженість із джерелом) |
| `load/` | `locustfile.py` (5…400 повідомлень/с), `analyze.py` (втрати, p50/p95, графік) |
| `results/` | вихідні дані й результати вимірювань |
| `docs/` | `platform.md`, `information-model.md`, `telemetry.md`, `sync.md`, `adr/0004-vybir-platformy.md`, `diagrams/ontology.*` |

Запуск (Docker Compose 2.24+, ≥ 4 ГБ пам’яті для Docker, Python 3.11+):

```
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
git -c advice.detachedHead=false clone --depth 1 --branch 3.9.7 https://github.com/eclipse-ditto/ditto.git platform/ditto
cd platform && docker compose up -d && cd ..
curl -u ditto:ditto -X PUT -H "Content-Type: application/json" --data @twin/policy.json http://localhost:8080/api/2/policies/org.pzks:cnc-1
curl -u ditto:ditto -X PUT -H "Content-Type: application/json" --data @twin/cnc-1.json http://localhost:8080/api/2/things/org.pzks:cnc-1
python platform/connection.py
python emulator/emulator.py --rate 10        # подання: http://localhost:8090/ui/
```

> З ЛР 4 канал захищено: перед `docker compose up` потрібні сертифікати (`sh security/pki.sh`), а між брокером і Ditto працює перевіряльник `security/verifier.py`. Повна послідовність — у розділі «Запуск з нуля» нижче.

Адреси: API Ditto <http://localhost:8080/api/2> (ditto/ditto), вебконсоль <http://localhost:8080/ui/>, моделі <http://localhost:8090/twin/>, подання <http://localhost:8090/ui/>, InfluxDB <http://localhost:8086> (admin/admin-2026), Grafana <http://localhost:3000> (admin/admin).

---

# ЛР 3. 3D-візуалізація великих масивів даних і розподілене імерсивне середовище

Вебсцена three.js цеху механообробки з 16 верстатами VMC-850: стан двійника `org.pzks:cnc-1` фарбує й рухає елементи моделі glTF (шпиндель, підшипники, акселерометр, бак ЗОР, світлова колона, осі X/Y/Z); рівні деталізації з порогами за виразом (2); рельєф майданчика заводу 2048 × 2048 м (341 тайл, 40 МБ) у 3D Tiles з потоковим завантаженням; бюджет продуктивності та 4 оптимізації (`simp`, `ktx2`, `inst`, `defer`); сервер сеансу на WebSocket з аватарами, позначками й інтерполяцією за трьох профілів мережі.

| Каталог / файл | Зміст |
|---|---|
| `scene/` | `index.html`, `main.js`, `station.js`, `twin.js`, `binding.json`, `bench.js`, `net.js`, `shared.js`; `models/*.glb`; `tools/` — `make-model.mjs`, `make-tiles.mjs`, `ktx2.mjs`, `elements.mjs`, `lod-error.mjs`, `tris.mjs`, `mock-ditto.mjs` |
| `session/` | `server.js` — сервер сеансу (порт 8091), `bot.js` — бот-учасник |
| `platform/` | `docker-compose.yml` (том `../scene` у `web`), `web.conf` (`/scene/` з gzip, `/scene/tiles/` immutable) |
| `results/` | `perf-{before,simp,ktx2,inst,defer,after}.json`, `net-{lan,city,mobile}-interp.json`, `net-mobile-extrap.json` |
| `docs/` | `scene.md`, `performance.md`, `multiuser.md`, `adr/0005-synkhronizatsiia-stseny.md`, `img/scene.png`, `img/multiuser.png`, `img/performance.png` |

Запуск (Node.js 22+; платформа ЛР 2 працює, емулятор — `python emulator/emulator.py --rate 1`):

```
cd scene && npm ci && node tools/make-tiles.mjs && cd ..     # тайли не в Git — відтворюються
cd platform && docker compose up -d web && cd ..
cd session && npm ci && node server.js                        # окремий термінал
cd session && node bot.js                                     # окремий термінал
```

Адреси: <http://localhost:8090/scene/?view=near> (також `hall`, `far`, `aisle`); вимірювання — `?bench=30&label=before[&opt=inst,ktx2,simp,defer]`; багатокористувацький режим — `?name=tekhnolog&profile=city|lan|mobile[&mode=extrap][&measure=60]`. Моделі відтворюються: `node tools/make-model.mjs`, `npx gltfpack -i models/cnc-machine.glb -o models/cnc-machine-lod1.glb -si 0.03 -kn -ke`, `npx gltfpack -i models/cnc-machine.glb -o models/cnc-machine-s.glb -si 0.1 -kn -ke`, `node tools/ktx2.mjs models/hall.glb models/hall-ktx2.glb`.

Без Docker сцену можна перевірити із заглушкою API Ditto: `node scene/tools/mock-ditto.mjs` (порт 8081) і будь-який nginx з `platform/web.conf`, де `proxy_pass` вказує на `127.0.0.1:8081`.

---

# ЛР 4. Кібербезпека каналу, верифікація, експеримент, ресурси

Канал телеметрії захищено як властивість архітектури (ADR-0006): брокер приймає лише клієнтів із сертифікатом навчального центру сертифікації (взаємний TLS 1.3, порт 8883, порт 1883 закрито), ім’я користувача MQTT — CN сертифіката, файл прав дає шлюзу верстата запис лише у власний топік; кожне повідомлення несе тег HMAC-SHA-256 над топіком, `seq`, `ts` і даними; перевіряльник `security/verifier.py` перевіряє тег і умову прийому (вікно номерів 64, відхилення часу 5 с) і ретранслює прийняте в `pzks/<верстат>/verified`, з якого читає Ditto.

| Каталог / файл | Зміст |
|---|---|
| `security/` | `pki.sh` — центр сертифікації й ключі HMAC; `verifier.py` — перевіряльник; `attack.py` — 6 сценаріїв атак |
| `emulator/secure.py` | спільний модуль каналу: mTLS-підключення, тег, номери між запусками |
| `platform/` | `mosquitto.conf` (8883, mTLS), `acl`, `docker-compose.yml`, `connection.json` / `connection.py` (Ditto через TLS) — оновлено |
| `tests/`, `pytest.ini` | 14 модульних (без мережі) і 10 інтеграційних тестів |
| `experiment/` | `run.py`, `analyze.py` — експеримент Г-01 (опитування 500 мс проти push SSE) |
| `tools/` | `run_lr4.sh` — увесь прогін ЛР 4 однією командою; `lr4_report.py` — вписує результати в документи |
| `docs/` | `threat-model.md`, `diagrams/dfd.*`, `vv-plan.md`, `experiment.md`, `resources.md`, `roadmap.md`, `summary.md`, `adr/0006-…` |

## Запуск з нуля

Потрібні: Git, Docker Compose 2.24+ (≥ 4 ГБ пам’яті для Docker), Python 3.11+, Node.js 22+, OpenSSL 3 (у Windows — з Git Bash; команди виконувати в Git Bash). Усього, чого немає в репозиторії (`platform/ditto`, сертифікати, ключі HMAC, залежності, тайли рельєфу), відтворюють ці команди:

```
git clone https://github.com/Spacecatttt/ArchitectDigitalTwin.git dt-platform && cd dt-platform
python -m venv .venv && source .venv/bin/activate      # Windows (Git Bash): source .venv/Scripts/activate
pip install -r requirements.txt
git -c advice.detachedHead=false clone --depth 1 --branch 3.9.7 https://github.com/eclipse-ditto/ditto.git platform/ditto
sh security/pki.sh                                     # сертифікати platform/certs і ключі HMAC security/keys
(cd platform && docker compose up -d)                  # ≈ 2–3 хв до стану UP: curl http://127.0.0.1:8080/health
curl -u ditto:ditto -X PUT -H "Content-Type: application/json" --data @twin/policy.json http://127.0.0.1:8080/api/2/policies/org.pzks:cnc-1
curl -u ditto:ditto -X PUT -H "Content-Type: application/json" --data @twin/cnc-1.json http://127.0.0.1:8080/api/2/things/org.pzks:cnc-1
python platform/connection.py                          # «Стан з’єднання: open»
python security/verifier.py                            # термінал 2
python sync/historian.py                               # термінал 3
python emulator/emulator.py --rate 10                  # подання: http://127.0.0.1:8090/ui/
pytest tests/test_unit.py -v                           # без платформи
pytest -v -rP --junitxml=results/tests.xml             # емулятор зупинено, перевіряльник та історик працюють
```

3D-сцена (ЛР 3): `cd scene && npm ci && node tools/make-tiles.mjs`, далі <http://127.0.0.1:8090/scene/?view=near>; сервер сеансу — `cd session && npm ci && node server.js`.

**Увесь прогін ЛР 4 однією командою** (платформа працює, емулятор зупинено; перевіряльник та історик сценарій запускає сам, ≈ 20 хв): `sh tools/run_lr4.sh`. Він виконує емулятор і перевірку узгодженості, атаки, тести, експеримент, вписує результати в `docs/` (`tools/lr4_report.py`) і повертає результати ЛР 2 у `results/`. Окремо: `python security/attack.py`, `python experiment/run.py && python experiment/analyze.py`.

**Секрети не в Git:** `platform/certs/*.key`, `security/keys/`, `emulator/seq.txt` — у `.gitignore`; перевірка — `git ls-files | grep -c '\.key$'` має дати 0. Сертифікати `*.crt` секретом не є.

Документи ЛР 4: модель загроз `docs/threat-model.md`, план V&V `docs/vv-plan.md`, експеримент `docs/experiment.md`, ресурси `docs/resources.md`, дорожня карта `docs/roadmap.md`, підсумок і план доповіді `docs/summary.md`.
