"""The launch plan in German.

Its English texts stand in assumptions.json, report.py and the template. This finds the German
ones in german.json. They have their own file because short words such as "base" mean something
else on other pages. A text of somebody's own settings without German wording stays as it is.
"""

import json
from functools import lru_cache
from pathlib import Path

from crm.language import is_german


@lru_cache
def german() -> dict[str, str]:
    return json.loads((Path(__file__).parent / "german.json").read_text(encoding="utf-8"))


def say(text: str, **values: object) -> str:
    """This text in the language of the page, with its values filled in."""
    wording = german().get(text, text) if is_german() else text
    return wording.format(**values) if values else wording
