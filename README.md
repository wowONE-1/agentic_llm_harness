# Среда исполнения агента

**К защите ЧП2** · [что я сделал после ЧП1](docs/checkpoint-2.md#что-я-сделал-после-первого-чекпоинта) · [блок-схема стенда](docs/checkpoint-2/architecture.svg) · [ответы на вопросы курса, трейсы и результаты](docs/checkpoint-2.md) · [демо монтирования Mac ↔ ВМ](docs/mount-demo.md).

Свой харнес на Python, без LangChain, базы данных и очереди. Три инструмента:
`ReadFile`, `WriteFile`, `RunCommand`. Память — последние **два полных хода**
user → tool calls/results → assistant, вставленные в следующий запрос.
Сервер — gateway + отдельный контейнер sandbox. LLM-прокси — модуль gateway.

## Запуск сервера

Нужны Docker Engine на Linux или Docker Desktop на Mac, Compose v2 с `--wait`.
Из чистого клона достаточно:

```sh
docker compose up --build --wait
```

В проекте один `Dockerfile` для сборки Python-кода и один `compose.yaml` для запуска.
Обычный запуск поднимает `gateway` и `sandbox` с временным `/work`.
Для демо в Ubuntu уже смонтированную SSHFS-папку подключает
`sudo env WORKDIR_MODE=client docker compose up --build --wait`.
Для офлайн-проверки запусти `sh scripts/ci.sh`: скрипт сам выберет профиль `smoke`.
Шаги подготовки папки описаны в [инструкции по монтированию](docs/mount-demo.md).

По умолчанию используется **скриптовый mock**, API и платных запросов нет.
Образ закреплён `python:3.12.8-slim-bookworm`; оба сервиса собираются из исходников.
Первый build скачивает базовый образ. Порт опубликован только на localhost.
Для доступа с другой машины в ЧП1 используй SSH-туннель:
`ssh -L 8000:127.0.0.1:8000 user@server`.

## Клиент и демонстрация

Python ≥3.12, только стандартная библиотека; установки зависимостей и сборки нет.
На ЧП2 используется CLI. Оператор выбирает папку при запуске SFTP на Mac. Выбор папки из самого клиента и GUI остаются в планах.

```sh
python3 -m runtime.client connect
python3 -m runtime.client chat 'MOCK {"tool":"RunCommand","arguments":{"command":"pwd; echo hello > hello.txt; cat hello.txt"}}'
python3 -m runtime.client chat 'MOCK {"tool":"ReadFile","arguments":{"path":"hello.txt"}}'
python3 -m runtime.client release
```

Клиент печатает `run_id`, затем JSONL-события и финальный `result`.
Ctrl+C в `chat` отправляет cancel. Из другого терминала:

```sh
python3 -m runtime.client cancel
python3 -m runtime.client events --after 0 --run-id RUN_ID
```

Адрес и сессия: `--url http://localhost:8000 --session demo` **до** подкоманды.
Токен задаётся через `GATEWAY_TOKEN` в окружении клиента или `--token`.
Повтор `chat --request-id ID` с тем же текстом возвращает тот же run, без повторного исполнения.
При переподключении `events --after N` продолжает чтение после последнего `seq`.
Состояние сессии переживает обрыв клиента, но не рестарт gateway.

## Реальная LLM через OpenRouter

Скопируй `.env.example` в `.env` и укажи:

```dotenv
LLM_BACKEND=openrouter
LLM_MODEL=идентификатор-разрешённой-модели
OPENROUTER_API_KEY=свой-ключ
```

Затем `docker compose up --build --wait` и обычный запрос:
`python3 -m runtime.client chat 'Создай hello.py, который печатает hello, и запусти его'`.
Ключ остаётся в gateway, в env команд sandbox не передаётся.
Используется [Chat Completions API](https://openrouter.ai/docs/api_reference/overview)
с [tool calling](https://openrouter.ai/docs/guides/features/tool-calling).
Выбирать нужно модель с поддержкой tools. **Допуск модели и OpenRouter по курсу
требует сверки с разделом 0-1: общие правила пока не предоставлены.**

## CI и smoke-БАФ Б1–Б8

Из корня репозитория на машине с Python 3.12+ и Docker Compose 2.24.4+:

```sh
sh scripts/ci.sh
```

Скрипт запускает тесты CLI и протоколов, поднимает отдельный Compose-проект
и выполняет восемь простых БАФ с replay в закрытой сети. Нужен локальный образ
`python:3.12.8-slim-bookworm` для архитектуры хоста. При первой сборке Docker
может скачать образ. Каждая задача получает чистую сессию с временным `/work`.
Отчёт — `results/smoke.jsonl`. В GitHub Actions он доступен как артефакт `smoke-baf`.

Для проверки качества на сервере с `LLM_BACKEND=openrouter` и свободным временным sandbox:

```sh
python3 -m baf.runner --mode quality --repeat 1 --output results/quality.jsonl
```

Состав задач, различия между режимами и обновление записей описаны в [docs/baf.md](docs/baf.md).

## Что готово и что остаётся

| Ориентир ЧП1 | Состояние |
|---|---|
| Compose, отдельный sandbox | Сборка и healthcheck проверены в Docker Desktop на Mac |
| Свой агентный цикл и инструменты | Проверены с mock и реальной моделью OpenRouter |
| Протоколы v0 | HTTP/JSON, OpenAPI, polling событий gateway; sandbox пока синхронный |
| Подключение клиента | CLI, события, cancel, переподключение |
| Первые ADR | 8 коротких записей, будущие решения отмечены proposed |
| Раннер, Б1–Б5 | Итоговый quality-прогон: 5/5 на настроенной модели; [отчёт](docs/checkpoint-1.md) |

Результат проверки ЧП1 и ограничения — в [отчёте](docs/checkpoint-1.md).
Ручной RW-mount проверен между Mac и Ubuntu-ВМ. Остаются сверка модели по разделу 0-1, GUI,
автоматизация mount, проверка RO и обрыва, защита `.git` от shell-команд, network allowlist,
отдельный безопасный sandbox supervisor, тесты контейнерных лимитов/сбоев,
стрим sandbox, полный каталог курса и свои БАФ.
Передача fixtures раннером — тестовая подготовка, **не замена монтированию**.

Снять JSONL-трейс до остановки:

```sh
mkdir -p results
docker compose exec -T gateway sh -c 'cat /traces/*.jsonl' > results/traces.jsonl
docker compose down -v
```

В базовом Compose `/work`, `/tmp`, `/traces` находятся в ограниченных tmpfs.
В режиме `ephemeral` операция `release` очищает временный `/work`. Для клиентской
папки предусмотрен режим `client`, в котором файлы сохраняются. Ручной запуск
описан в [инструкции для Mac и Linux-ВМ](docs/mount-demo.md).
`down -v` уничтожает ресурсы Compose. В trace остаются метаданные и финальный
ответ до остановки контейнера; ответы могут содержать пользовательские данные.

Подробности: [харнес](docs/harness.md), [протоколы](docs/protocols.md),
[БАФ](docs/baf.md), [ADR](docs/adr/README.md), [демо](docs/checkpoint-1.md).
