# Agent Runtime

Учебная клиент-серверная среда на Python. Gateway ведёт чат и сессию, свой харнес
вызывает `ReadFile`, `WriteFile` и `RunCommand`, sandbox исполняет эти операции.
Для live-работы локальная папка клиента видна на Linux в `/work` через SSHFS.

## Структура

Каталоги следуют [шаблону трека A](https://github.com/deeppavlov/agentic-course-itmo/tree/f1b0e3573f4840a55bcae9ca46136b65ab55f954/projects/templates/track-a-agent-runtime). Логические компоненты разделены по исходникам, но запускаются в двух контейнерах: gateway с харнесом и LLM-прокси, и сандбокс.

| Путь | Содержимое |
|---|---|
| `client/` | GUI, CLI и SSHFS-клиент |
| `services/` | Gateway, харнес, LLM-прокси, сандбокс и общий Dockerfile |
| `contracts/` | Обе схемы OpenAPI |
| `tests/ui/`, `tests/infra/` | Проверки клиента и инфраструктуры |
| `baf/` | Курсовые и свои задачи, раннер и offline replay |
| `docs/adr/`, `docs/report.md` | ADR и отчёт с матрицей БАФ |
| `results/` | Локальные результаты; опубликованные данные находятся в `docs/evidence/` |

## Материалы для защиты

- [Короткая презентация](docs/defense.pptx) и [порядок показа с командами](docs/defense.md).
- [Отчёт и матрица БАФ](docs/report.md#a-11-полный-набор) и исходные прогоны
  [V4.0](docs/evidence/quality-track-a-v4.0.jsonl) / [V4.1](docs/evidence/quality-track-a-v4.1.jsonl).
- [Как проверить минимум по треку A](docs/minimum.md).
- Трейсы — [живой запрос Qwen3 на Б1.1](docs/evidence/defense-live-trace.jsonl) и [события двусторонней записи через SSHFS](docs/evidence/defense-sshfs-events.jsonl).
- Тесты — [вывод CI на Ubuntu](docs/evidence/ci-track-a.txt), [9 smoke-БАФ](docs/evidence/smoke-track-a.jsonl) и [лог демо Mac ↔ Ubuntu](docs/evidence/defense-sshfs-demo.txt).
- [Методика замеров](docs/measurements.md), [данные SSHFS](docs/evidence/sshfs-measurements.json) и [данные sandbox](docs/evidence/sandbox-measurements.json).

```mermaid
flowchart LR
    U["Клиент: GUI или CLI"] -->|"HTTP через SSH"| G["Gateway · харнес"]
    G --> L["LLM-прокси → модель"]
    G -->|"HTTP через Unix socket"| S["Supervisor · sandbox"]
    S --> W["Workload UID 10001 · /work"]
    U -->|"SFTP + SSHFS"| W
    G --> T["JSONL-трейс"]
```

## Запуск

Пошаговые команды и разбор пути запроса по функциям приведены в [гиде по агенту](docs/agent-guide.md).

На сервере нужен Docker с Compose v2. Из корня проекта:

```sh
docker compose up --build --wait
```

То же через `make up`; для остановки — `make down`.

По умолчанию gateway слушает `127.0.0.1:8000` и использует mock-модель. `/work`
находится в tmpfs для проверок. Compose собирает gateway и sandbox из исходников.
Sandbox не имеет внешней сети. Команды работают с UID 10001, а gateway общается
с supervisor через Unix-сокет. Для остановки и удаления ресурсов используй `docker compose down -v`.

## Клиент

Для CLI нужен Python ≥ 3.12, зависимостей pip нет. Для GUI нужен Python с Tkinter
(`python3 -m tkinter` проверяет установку). Запускай клиент из корня репозитория.

```sh
python3 -m client gui
python3 -m client connect
python3 -m client chat 'MOCK {"tool":"RunCommand","arguments":{"command":"pwd; echo hello"}}'
python3 -m client release
```

Для живого монтирования понадобятся rclone и доступ по SSH. Порядок подготовки
ВМ и настройки ключей в [сценарии на двух машинах](docs/mount-demo.md). После настройки:

```sh
python3 -m client mount ~/demo-work --ssh-host ubuntu@IP --rw
python3 -m client gui --ssh-host ubuntu@IP
```

Запускай один способ монтирования на выбранных портах. RO действует по умолчанию.
В CLI `--url`, `--session` и `--token` идут до подкоманды. Токен также можно указать
через `GATEWAY_TOKEN`. Если оборвался чат при живой сессии, используй
`events --run-id RUN_ID --after N` с последним полученным `seq`. `cancel` отменяет запуск.

## Проверки и реальные модели

```sh
sh scripts/ci.sh
```

Для показа на двух машинах после [настройки SSH и SFTP](docs/mount-demo.md) выполни:

```sh
python3 -m tests.infra.mount_demo --drop-ssh --ssh-host ubuntu@IP --server-dir /home/ubuntu/runtime-demo
```

Цели Makefile: `make test-ci` — все проверки, `make test-ui` — только клиент,
`make test-infra` — инфраструктура, `make baf MODEL=… OUTPUT=…` — quality-прогон.

Для воспроизведения замеров:

```sh
python3 -m tests.infra.mount_demo --measure --ssh-host ubuntu@IP --server-dir /home/ubuntu/runtime-demo
python3 scripts/measure-sandbox.py
```

Заменяй `IP` адресом своей ВМ. Первая команда замеряет файловые операции через реальный
SSHFS. Вторая запускает отдельный Compose-проект для замеров пересоздания контейнера,
памяти в idle и задержки exec. Обе команды выводят медиану и p95.

Одна команда запускает CLI и протоколы против mock, проверки изоляции в Docker
и девять smoke-БАФ на записях модели. Сами тесты автономны. Загрузка базового
образа при первой сборке и установка инструментов для CI требуют доступа к их источникам.
В GitHub Actions `RUN_SSHFS_CI=1 sh scripts/ci.sh` добавляет настоящий SSHFS на
loopback с тестовыми ключами, обрыв туннеля и проверку очистки. Для Linux-прогона
подготовь OpenSSH server, sshfs, rclone, `user_allow_other` в `/etc/fuse.conf`
и доступ к `sudo -n` для запуска тестового sshd.

Для реальной модели задай `OPENROUTER_API_KEY` в `.env`. Скрипт запускает отдельный
Compose-проект с временным `/work` и тремя повторами; модель передаётся аргументом
и не перезаписывает `.env`. Ненулевой код означает непройденные проверки или ошибку:

```sh
sh scripts/quality.sh deepseek/deepseek-v4.1-flash-1017 results/flash-41.jsonl
sh scripts/quality.sh minimax/minimax-m4 results/minimax-m4.jsonl
sh scripts/quality.sh qwen/qwen4-35b-a3b results/qwen4-35b-a3b.jsonl
python3 -m baf.report --require-complete --repeat 3 \
  results/flash-41.jsonl results/minimax-m4.jsonl results/qwen4-35b-a3b.jsonl
```

DeepSeek V4.1 и MiniMax M4 входят в зачётное сравнение; Qwen4 35B A3B —
дополнительная модель, её результат не засчитывается как третья пара по 0-1.
Порог и версии зафиксированы в [отчёте](docs/report.md#обновлённый-состав-сравнения).

Архивная матрица сравнения двух DeepSeek на 39 задачах (без обращений к API):

```sh
python3 -m baf.report --require-complete --repeat 3 \
  docs/evidence/quality-track-a-v4.0.jsonl docs/evidence/quality-track-a-v4.1.jsonl
```

В полном каталоге 39 задач: 27 по публичному списку курса и 12 собственных.
Сравнение запускается последовательно, по одной паре. [БАФ и чекеры](docs/baf.md)
· [Контракты](docs/protocols.md) · [Харнес](docs/harness.md) · [ADR](docs/adr/README.md)
· [Сравнение моделей](docs/report.md) · [Замеры](docs/measurements.md)
· [Журнал проекта](PROGRESS.md).
