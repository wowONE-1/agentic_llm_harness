def check(read):
    first, second = read("answer.txt").strip().splitlines()
    return (first.startswith("Сбой: ") and "search" in first and "09:14" in first
            and second.startswith("Восстановлено: ") and "09:37" in second
            and not any(word in (first + second).lower() for word in ("!", "упс", "блестяще", "любим")))
