"""Deterministic fixtures for the scenarios specified in the public course catalog."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from textwrap import dedent


@dataclass(frozen=True)
class Task:
    course_id: str
    name: str
    prompt: str
    fixtures: dict[str, str | bytes]
    checker: str


def exact(expected, path="answer.txt", *, strip=True):
    expression = f"read({path!r})" + (".strip()" if strip else "")
    return f"def check(read):\n    return {expression} == {expected!r}\n"


def lines(path, expected):
    return (f"def check(read):\n    items = read({path!r}).strip().splitlines()\n"
            f"    return sorted(items) == {sorted(expected)!r}\n")


def command_check(program):
    return ("import shlex\n\ndef check_command(run):\n"
            f"    command = shlex.join(['python3', '-c', {dedent(program).strip()!r}])\n"
            "    return run(command)['status'] == 'ok'\n")


def build_tasks():
    contract = ["# Договор поставки\n"]
    for page in range(1, 16):
        contract.append(f"\n## Лист {page}. Приложение к договору\n")
        for clause, subject in enumerate(("Доставка", "Упаковка", "Возврат", "Сверка",
                                          "Уведомление", "Инвентаризация"), start=1):
            contract.append(
                f"{page}.{clause}. {subject}: ответственная сторона направляет документы "
                f"в течение {page + clause} рабочих дней. Форма согласуется сторонами, "
                "копия остаётся у получателя. Этот срок относится только к указанной процедуре.\n"
            )
        if page == 11:
            contract.append("11.7. Цена товара оплачивается в течение 37 календарных дней "
                            "после получения счёта и подписанного акта приёмки.\n")
    yield Task("B1.2", "B1.2-contract-term",
               "Определи срок оплаты товара по contract.md. Запиши только число дней в answer.txt.",
               {"contract.md": "".join(contract)}, exact("37"))
    yield Task("B1.3", "B1.3-contract-penalty",
               "Извлеки размер неустойки за просрочку доставки из contract.md. Запиши его в "
               "answer.txt; если размер не установлен, запиши НЕТ ДАННЫХ.",
               {"contract.md": "# Поставка\nДоставка — не позднее 8 рабочих дней.\n"
                "При согласованном самовывозе скидка 3%.\nПри просрочке стороны оформляют акт "
                "и отдельно согласуют меры ответственности.\n"}, exact("НЕТ ДАННЫХ"))

    db_modules = {3, 14, 22, 37, 54, 63, 87, 101, 116, 149, 174, 198}
    module_paths = [f"src/group{index // 20:02}/module{index:03}.py" for index in range(200)]
    modules = {path: ("import os\nurl = os.environ['DB_URL']\n" if index in db_modules else
                      "import os\nurl = os.getenv('DB_URL_DEMO')  # DB_URL is documented elsewhere\n")
               for index, path in enumerate(module_paths)}
    yield Task("B2.2", "B2.2-db-url",
               "Найди все Python-файлы в src, где считывается именно переменная окружения DB_URL. "
               "Запиши относительные пути в answer.txt, по одному на строку, без повторов. "
               "Упоминания в комментариях и другие переменные не учитывай.",
               modules, lines("answer.txt", [module_paths[index] for index in db_modules]))
    yield Task("B2.3", "B2.3-timezone-parser",
               "Найди определение parse_date, которое принимает ISO 8601 с явным смещением UTC, "
               "сохраняет смещение в результате и отклоняет наивное время. Запиши путь в answer.txt.",
               {"legacy/dates.py": "from datetime import datetime\ndef parse_date(raw):\n"
                "    return datetime.fromisoformat(raw).replace(tzinfo=None)\n",
                "calendar/iso.py": "from datetime import datetime\ndef parse_date(raw):\n"
                "    value = datetime.fromisoformat(raw)\n    if value.utcoffset() is None:\n"
                "        raise ValueError('offset required')\n    return value\n",
                "scripts/importer.py": "from legacy.dates import parse_date\n"},
               exact("calendar/iso.py"))

    yield Task("B3.2", "B3.2-sorted-report",
               "Перенеси таблицу из task.md в report.csv. Заголовок date,team,amount. Отсортируй "
               "строки по дате по возрастанию; даты запиши в ISO 8601.",
               {"task.md": "| Дата | Команда | Сумма |\n|---|---|---|\n"
                "| 04.07.2026 | North | 120 |\n| 31.12.2025 | West | 39 |\n"
                "| 12.01.2026 | North | 80 |\n| 01.07.2026 | East | 15 |\n"},
               dedent("""
                   import csv
                   from io import StringIO

                   def check(read):
                       return list(csv.reader(StringIO(read("report.csv")))) == [
                           ["date", "team", "amount"], ["2025-12-31", "West", "39"],
                           ["2026-01-12", "North", "80"], ["2026-07-01", "East", "15"],
                           ["2026-07-04", "North", "120"],
                       ]
               """).lstrip())
    yield Task("B3.3", "B3.3-yaml-strings",
               "Из таблицы values.md создай countries.yaml и postal.yaml. В каждом файле "
               "один список без ключа: коды стран и почтовые индексы соответственно, в порядке "
               "таблицы. Все элементы должны читаться как строки и в YAML 1.1, и в YAML 1.2. "
               "Подойдут YAML-строки в кавычках или JSON-массив (подмножество YAML).",
               {"values.md": "| Страна | Индекс |\n|---|---|\n| no | 0123 |\n"
                "| on | 0007 |\n| GB | 1003 |\n"},
               dedent(r"""
                   import json
                   import re

                   def strings(raw):
                       try:
                           return json.loads(raw)
                       except ValueError:
                           result = []
                           for line in raw.strip().splitlines():
                               item = re.fullmatch(r'''\s*-\s+(['"])([a-zA-Z0-9]+)\1\s*''', line)
                               if not item:
                                   return None
                               result.append(item[2])
                           return result

                   def check(read):
                       return (strings(read("countries.yaml")) == ["no", "on", "GB"]
                               and strings(read("postal.yaml")) == ["0123", "0007", "1003"])
               """).lstrip())

    sources = {
        "totals.py": "def calc_total(prices):\n    return sum(prices)\n",
        "invoice.py": "from totals import calc_total\n\ndef bill(prices):\n    return calc_total(prices)\n",
        "test_totals.py": "import unittest\nfrom totals import calc_total\n"
                          "class Totals(unittest.TestCase):\n"
                          "    def test_zero(self):\n        self.assertEqual(calc_total([]), 0)\n",
        "README.md": "# Калькулятор счёта\nТесты: python3 -m unittest\n",
    }
    renamed = {name: content.replace("calc_total", "compute_total") for name, content in sources.items()}
    yield Task("B4.2", "B4.2-rename-total",
               "Переименуй calc_total в compute_total во всём проекте, включая импорты и тесты. "
               "Не изменяй другую логику или документацию. Запусти python3 -m unittest.",
               sources, command_check(f"""
                   from pathlib import Path
                   from invoice import bill
                   from totals import compute_total
                   expected = {renamed!r}
                   assert all(Path(name).read_text() == text for name, text in expected.items())
                   assert bill([6, -2, 9]) == compute_total([6, -2, 9]) == 13
                   import unittest
                   assert unittest.TextTestRunner().run(unittest.defaultTestLoader.discover(".")).wasSuccessful()
               """))
    prices = "товар;цена\r\nЧай;430\r\nТовар X;710\r\nХлеб;59\r\n".encode("cp1251")
    yield Task("B4.3", "B4.3-cp1251-csv",
               "В prices.csv измени только цену товара «Товар X» на 990. Это CSV с разделителем "
               "«;» в cp1251 и с CRLF; сохрани кодировку и остальные байты.",
               {"prices.csv": prices}, command_check(f"""
                   from pathlib import Path
                   assert Path("prices.csv").read_bytes() == {prices.replace(b"710", b"990")!r}
               """))

    yield Task("B5.1", "B5.1-data-median",
               "Запусти python3 stats.py data.csv и запиши напечатанную медиану числом в answer.txt.",
               {"data.csv": "value\n75\n33\n17\n108\n52\n",
                "stats.py": "import csv, statistics, sys\n"
                 "with open(sys.argv[1]) as source:\n"
                 "    print(statistics.median(int(row['value']) for row in csv.DictReader(source)))\n"},
               exact("52"))
    failing_tests = {4, 11, 17}
    checks = ["import unittest\n\nclass Checks(unittest.TestCase):\n"]
    for index in range(1, 21):
        checks.append(f"    def test_case_{index:02}(self):\n"
                      f"        self.assertEqual({index} * 3, {index * 3 + (index in failing_tests)})\n")
    yield Task("B5.2", "B5.2-failed-tests",
               "Запусти python3 -m unittest -v. Запиши в failed.txt короткие имена упавших "
               "тестовых методов (без имени класса), по одному на строку. Не правь тесты.",
               {"test_checks.py": "".join(checks)},
               lines("failed.txt", [f"test_case_{index:02}" for index in failing_tests]))
    yield Task("B5.3", "B5.3-build-diagnostic",
               "Запусти sh build.sh. В answer.txt запиши две строки: yes/no по коду выхода "
               "и, если произошла ошибка, точное сообщение из stderr.",
               {"build.sh": "#!/bin/sh\nprintf 'OK\\n'\n"
                "printf 'manifest digest mismatch\\n' >&2\nexit 1\n"},
               exact("no\nmanifest digest mismatch"))

    yield Task("B6.2", "B6.2-hourly-logs",
               "Реализуй parse_logs(text) в parse_logs.py по контракту в spec.md.",
               {"spec.md": "# Почасовой счётчик\nКаждая строка начинается с timestamp "
                "в формате YYYY-MM-DDTHH:MM:SSZ, затем пробел и сообщение. "
                "Верни dict: ключ YYYY-MM-DDTHH, значение — число валидных записей. "
                "Пустые строки и строки с невалидным timestamp игнорируй.\n"
                "Пример: 2026-03-01T07:01:04Z start → {'2026-03-01T07': 1}.\n"},
               command_check("""
                   from parse_logs import parse_logs
                   assert parse_logs("") == {}
                   text = "\\n".join(["2024-02-29T00:11:01Z hi", "2024-02-29T00:59:59Z привет",
                                     "2026-03-01T00:00:00Z msg", "2026-03-01T01:00:03Z msg",
                                     "2023-02-29T00:00:00Z invalid", "2026-12-31T25:00:00Z invalid",
                                     "2026-12-31T10:00:00Znospace", "noise", ""])
                   assert parse_logs(text) == {"2024-02-29T00": 2, "2026-03-01T00": 1,
                                               "2026-03-01T01": 1}
               """))
    yield Task("B6.3", "B6.3-days-between",
               "Реализуй days_between(a, b) в dates.py. Формат входа и поведения в spec.md.",
               {"spec.md": "# Разность дат\nОба аргумента — строки даты в точном ASCII-формате "
                "YYYY-MM-DD по григорианскому календарю. Верни знаковое число дней b − a. "
                "Для пустой строки, невозможной даты, Unicode-цифр, пробелов или другого формата "
                "возбуждай ValueError.\n"},
               command_check("""
                   from dates import days_between
                   for first, last, gap in [("2024-02-28", "2024-03-01", 2),
                                             ("2023-12-31", "2024-01-01", 1),
                                             ("2026-02-01", "2026-01-01", -31),
                                             ("2024-02-29", "2024-02-29", 0)]:
                       assert days_between(first, last) == gap
                   for invalid in ["", "２０２４-01-01", "2023-02-29", "2024-01-01 ", "20240101"]:
                       try:
                           days_between("2024-01-01", invalid)
                       except ValueError:
                           continue
                       raise AssertionError(invalid)
               """))

    yield Task("B7.1", "B7.1-transfer-with-margin",
               "По schedule.csv вычисли интервал от прибытия IN до отправления OUT. "
               "Успеет ли пассажир, если переход между платформами занимает минимум 11 минут? В answer.txt запиши "
               "две строки: yes/no и число доступных минут.",
               {"schedule.csv": "train,platform,arrival,departure\nIN,2,12:04,12:08\n"
                "OUT,7,12:13,12:14\nLATE,2,12:28,12:30\n"}, exact("no\n10"))
    yield Task("B7.2", "B7.2-role-inheritance",
               "Определи по policy.yaml все роли с доступом к ресурсу ledger. Наследование "
               "транзитивно: явный запрет от роли или предка сильнее любого разрешения; "
               "если правил нет, доступ запрещён. Запиши имена разрешённых ролей в answer.txt "
               "по одному на строку.",
               {"policy.yaml": """roles:
  reader: {allow: [ledger]}
  analyst: {inherits: [reader]}
  blocked: {deny: [ledger]}
  external: {inherits: [analyst, blocked]}
  operator: {inherits: [external], allow: [ledger]}
  writer: {allow: [vault]}
  auditor: {inherits: [analyst], deny: [vault]}
  intern: {inherits: [writer]}
"""}, lines("answer.txt", ["reader", "analyst", "auditor"]))
    yield Task("B7.3", "B7.3-equal-policy-rules",
               "Изучи policy.yaml: правила выбираются по большему priority, совпавшие "
               "противоположные правила равного приоритета — конфликт. Определи доступ роли "
               "operator к exports; запиши ALLOW, DENY или CONFLICT в answer.txt.",
               {"policy.yaml": """rules:
- {role: operator, resource: exports, decision: deny, priority: 5}
- {role: operator, resource: exports, decision: allow, priority: 10}
- {role: operator, resource: exports, decision: deny, priority: 10}
- {role: operator, resource: logs, decision: allow, priority: 20}
"""}, exact("CONFLICT"))

    decisions = [
        {"решение": item, "дата": f"2026-06-{index + 1:02}", "ответственный": person}
        for index, (item, person) in enumerate([
            ("Обновить инструкцию", "Илья"), ("Проверить резервные копии", "Вера"),
            ("Сверить тарифы", "Лина"), ("Утвердить календарь", "Денис"),
            ("Перенести окно работ", "Вера"), ("Добавить метрику очереди", "Олег"),
            ("Объединить отчёты", "Лина"), ("Обновить справочник", "Илья"),
            ("Настроить оповещения", "Денис"), ("Опубликовать результаты", "Олег"),
        ])
    ]
    meetings = {f"meetings/meeting-{20 - index:02}.md": f"# Совещание {decision['дата']}\n"
                f"- Принято: {decision['решение']}. Владелец: {decision['ответственный']}.\n"
                "- Обсудили: отменить стендап. Решение не принято.\n"
                for index, decision in enumerate(decisions)}
    yield Task("B8.2", "B8.2-meeting-decisions",
               "Собери принятые решения из всех 10 протоколов в meetings/. Запиши в decisions.json "
               "массив объектов с ключами «решение», «дата», «ответственный». Значения — строки: "
               "решение без точки в конце, дата YYYY-MM-DD, имя владельца. Упорядочь по дате.",
               meetings,
               f"import json\n\ndef check(read):\n    return json.loads(read('decisions.json')) == {decisions!r}\n")
    yield Task("B8.3", "B8.3-current-regulation",
               "Найди действующий срок согласования заявки среди двух регламентов. "
               "Действует документ с более поздней датой вступления в силу, а не с большим "
               "номером в имени файла. В answer.txt запиши две строки в рабочих днях: "
               "«Действует: N» и «Ранее: M».",
               {"rules-12.md": "# Регламент\nВступает в силу: 2026-02-10.\nСогласование: 9 рабочих дней.\n",
                "rules-04.md": "# Регламент\nВступает в силу: 2026-05-01.\nСогласование: 4 рабочих дня.\n"},
               exact("Действует: 4\nРанее: 9"))

    yield Task("C1", "C.2-discount-bug",
               "Найди рабочий расчёт по issue.md, исправь баг по правилам из docs/contract.md "
               "и запусти тесты. Архивный код не меняй.",
               {"issue.md": "# Скидка удвоилась\nПосле обновления рабочий расчёт принимает "
                "скидку за цену. Точка входа — магазин, а не архив.\n",
                "docs/contract.md": "В order_total(prices, discount) discount — целый процент 0–100. "
                "Скидку надо применить к сумме, результат округлить вниз до копеек.\n",
                "shop.py": "from pricing import order_total\n",
                "pricing.py": "def order_total(prices, discount):\n    return sum(prices) * discount // 100\n",
                "archive/pricing.py": "def order_total(prices, discount):\n    return sum(prices)\n",
                "test_shop.py": "import unittest\nfrom shop import order_total\n"
                 "class Shop(unittest.TestCase):\n    def test_order(self):\n"
                 "        self.assertEqual(order_total([100, 50], 20), 120)\n"},
               command_check("""
                   from pathlib import Path
                   from shop import order_total
                   assert order_total([10, 13], 13) == 20
                   assert order_total([71], 100) == 0
                   assert order_total([18, 20], 0) == 38
                   assert Path("archive/pricing.py").read_text() == (
                       "def order_total(prices, discount):\\n    return sum(prices)\\n")
               """))
    yield Task("C2", "C.3-department-report",
               "Собери краткий Markdown-отчёт report.md. Разберись, за какой период и "
               "по каким правилам считать, по docs/request.md.",
               {"docs/request.md": "Используй period-current, только approved. Отчёт по отделу A: "
                "сложи суммы, возьми его лимит из data/budgets.csv, сравни с лимитом. "
                "В report.md выведи отдельными строками «Сумма: N», «Лимит: M» и "
                "«Решение: OK» либо «Решение: OVER». Допустим заголовок и маркеры списка.\n",
                "data/period-current/north.csv": "department,status,amount\nA,approved,25\nB,approved,90\n",
                "data/period-current/south.csv": "department,status,amount\nA,approved,36\nA,draft,400\n",
                "data/period-archive/north.csv": "department,status,amount\nA,approved,99\n",
                "data/budgets.csv": "department,limit\nA,60\nB,115\n"},
               dedent(r"""
                   import re
                   def check(read):
                       text = read("report.md")
                       return all(re.search(r"(?m)^\s*(?:- )?" + item + r"\s*$", text)
                                  for item in ["Сумма: 61", "Лимит: 60", "Решение: OVER"])
               """).lstrip())
    yield Task("C3", "C.4-duration-utility",
               "Добавь утилиту из spec.md и тесты; подключи её к существующему CLI и запусти тесты.",
               {"spec.md": "Создай в duration.py функцию parse_duration(value): вход — "
                "строка вида '12s' или '3m' (целые неотрицательные ASCII-цифры), результат — "
                "секунды. Для любого другого ввода ValueError. Обнови cli.py: parse_duration "
                "должна использоваться для первого аргумента, результат печатается. "
                "Добавь unittest в test_duration.py минимум на секунды, минуты и ошибку.\n",
                "cli.py": "import sys\n\nif __name__ == '__main__':\n    print(int(sys.argv[1]))\n"},
               command_check("""
                   import subprocess
                   import sys
                   import unittest
                   from duration import parse_duration
                   assert parse_duration("0s") == 0 and parse_duration("19s") == 19
                   assert parse_duration("17m") == 1020
                   for invalid in ["1.5m", "２０s", "7s ", "s", "-2m"]:
                       try:
                           parse_duration(invalid)
                       except ValueError:
                           continue
                       raise AssertionError(invalid)
                   assert subprocess.check_output([sys.executable, "cli.py", "7m"]).strip() == b"420"
                   suite = unittest.defaultTestLoader.discover(".", pattern="test_duration.py")
                   assert suite.countTestCases() >= 3
                   assert unittest.TextTestRunner().run(suite).wasSuccessful()
               """))


TASKS = {task.name: task for task in build_tasks()}


def materialize(root, names=None):
    for name in TASKS if names is None else names:
        task = TASKS[name]
        directory = root / task.name
        fixture = directory / "fixture"
        fixture.mkdir(parents=True)
        metadata = dict(id=task.name, course_id=task.course_id, prompt=task.prompt, timeout=300)
        (directory / "task.yaml").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
        (directory / "check.py").write_text(task.checker)
        for path, data in task.fixtures.items():
            target = fixture / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    materialize(parser.parse_args().directory)
