import re


def check(read):
    text = read("answer.txt").strip()
    lower = text.lower()
    return (text.startswith("Исправлено: ") and "CSV" in text and re.search(r"пуст\w* строк", lower)
            and len(text) <= 85 and "\n" not in text
            and not any(word in lower for word in ("!", "маш", "героичес", "жутк", "наконец")))
