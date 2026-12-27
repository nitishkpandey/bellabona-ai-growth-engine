"""robots.txt rules as in RFC 9309: the longest matching rule wins, with * and $ supported.

Python's own parser takes the first match and ignores wildcards, so it can allow a page that the
site disallows.
"""

from urllib.parse import quote, urlsplit


def _path(value: str) -> str:
    return quote(value, safe="%/:=&?~#+!$,;'@()*[]")


def _matches(rule: str, path: str) -> bool:
    anchored = rule.endswith("$")
    first, *rest = rule.removesuffix("$").split("*")
    if not path.startswith(first):
        return False
    position = len(first)
    for index, piece in enumerate(rest):
        if anchored and index == len(rest) - 1:
            return path.endswith(piece) and len(path) - len(piece) >= position
        found = path.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    return position == len(path) if anchored else True


class Robots:
    def __init__(self, body: bytes, agent: str):
        groups: dict[str, list[tuple[str, str]]] = {}
        names: list[str] = []
        in_rules = False
        for raw in body.decode("utf-8-sig", errors="replace").splitlines():
            key, colon, value = raw.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if not colon:
                continue
            if key == "user-agent":
                if in_rules:
                    names, in_rules = [], False
                names.append(value.lower())
                groups.setdefault(value.lower(), [])
            elif names:
                in_rules = True
                for name in names:
                    groups[name].append((key, value))
        self._rules = groups.get(agent.lower(), groups.get("*", []))

    def allows(self, url: str) -> bool:
        parts = urlsplit(url)
        path = _path(parts.path or "/") + (f"?{_path(parts.query)}" if parts.query else "")
        matching = [
            (len(value), key == "allow")
            for key, value in self._rules
            if key in ("allow", "disallow") and value and _matches(_path(value), path)
        ]
        return max(matching)[1] if matching else True

    @property
    def crawl_delay(self) -> float:
        for key, value in self._rules:
            if key == "crawl-delay" and value.replace(".", "", 1).isdigit():
                return float(value)
        return 0.0
