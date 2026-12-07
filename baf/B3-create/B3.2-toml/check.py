import tomllib


def check(read):
    settings = tomllib.loads(read("settings.toml"))
    return settings == {
        "server": {"port": 9001, "debug": False}, "region": {"country": "no", "zone": "0123"}
    } and type(settings["server"]["port"]) is int and settings["server"]["debug"] is False
