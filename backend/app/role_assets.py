"""Published immutable icon registry; legacy keys remain valid."""

import json
from pathlib import Path

ROLE_ICONS: dict[str, dict] = json.loads(
    (Path(__file__).parent / 'data/role-icons.json').read_text()
)
ALLOWED_ICON_KEYS = frozenset([*ROLE_ICONS, 'upload'])
