from __future__ import annotations

import re
from pathlib import Path


_ORDER_FOLDER_PATTERN = re.compile(
    r"^Pedido[\s_-]+([\d][\d.\- ]*)$",
    re.IGNORECASE,
)
_NUMERIC_ORDER_PATTERN = re.compile(r"[0-9][0-9.]*")


def format_order_number(value: str) -> str:
    """Group numeric order digits by thousands using the customary dot."""
    value = str(value).strip()
    if not _NUMERIC_ORDER_PATTERN.fullmatch(value):
        return value

    digits = value.replace(".", "")
    if len(digits) <= 3:
        return digits

    first_group_length = len(digits) % 3 or 3
    groups = [digits[:first_group_length]]
    groups.extend(
        digits[index:index + 3]
        for index in range(first_group_length, len(digits), 3)
    )
    return ".".join(groups)


def order_number_from_folder(folder: Path) -> str:
    """Find an order number in a ``Pedido <número>`` folder in this path."""
    for candidate in (folder, *folder.parents):
        match = _ORDER_FOLDER_PATTERN.fullmatch(candidate.name.strip())
        if match and re.sub(r"\D", "", match.group(1)):
            return match.group(1).strip()
    return ""
