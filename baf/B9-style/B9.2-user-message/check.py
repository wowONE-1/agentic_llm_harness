def check(read):
    first, second, end = read("answer.txt").strip().split(".")
    text = (first + second).lower()
    first = first.lower()
    return (not end and ("отчёт" in first or "отчет" in first) and "не " in first
            and second.strip().startswith("Повторите") and "5 минут" in second
            and not any(word in text for word in ("timeout", "backend", "сервер", "300")))
