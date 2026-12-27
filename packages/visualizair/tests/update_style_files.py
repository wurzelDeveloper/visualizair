"""Writes the two files that are made from the style, after a change of it:

    .venv/bin/python tests/update_style_files.py

test_style.py checks that they are up to date.
"""

import json
from pathlib import Path

from visualizair import style
from visualizair.style.schema import json_schema

SCHEMA = Path(style.__file__).parent / "style.schema.json"
#: ``StyleAnswer`` of the built-in style, for the tests in web/.
DEFAULT = Path(__file__).parent / "style_default.json"


def contents() -> dict[Path, str]:
    answer = style.load(Path(__file__).parent / "no-such-file.toml").answer()
    answer |= {"file": None, "version": "built-in", "problems": []}
    return {
        SCHEMA: json.dumps(json_schema(), indent=2) + "\n",
        DEFAULT: json.dumps(answer, separators=(",", ":")) + "\n",
    }


if __name__ == "__main__":
    for path, text in contents().items():
        path.write_text(text)
        print(path)
