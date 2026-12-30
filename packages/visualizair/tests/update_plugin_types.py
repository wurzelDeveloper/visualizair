"""Copy the types of the page into the template for ``visualizair plugin new --typescript``. A test compares them.

python tests/update_plugin_types.py
"""

from pathlib import Path

REPOSITORY = Path(__file__).parents[3]
TYPES = REPOSITORY / "packages/visualizair/src/visualizair/templates/typescript/types"
#: File in the template: file in the repository.
COPIES = {
    "types.ts": "web/sdk/src/types.ts",
    "tracks.ts": "web/tracks/src/chunk.ts",
    "aero/types.ts": "web/sdk/src/aero/types.ts",
    "flightLabels/types.ts": "web/sdk/src/flightLabels/types.ts",
    "plugin/types.ts": "web/sdk/src/plugin/types.ts",
    "plugin/entry.ts": "web/sdk/src/plugin/entry.ts",
}

if __name__ == "__main__":
    for copy, original in COPIES.items():
        (TYPES / copy).parent.mkdir(exist_ok=True)
        (TYPES / copy).write_bytes((REPOSITORY / original).read_bytes())
