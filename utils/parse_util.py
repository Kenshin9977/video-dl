from typing import Any
from urllib.parse import urlparse


def simple_traverse(obj: Any, path: tuple, default: Any = None) -> Any:
    """
    Traverse a nested dictionary or list using the given path.

    :param obj: The object to traverse (dict or list).
    :param path: A tuple representing the path to traverse.
    :param default: The value to return if the path does not exist.
    :return: The value at the end of the path, or the default if the path does not exist.
    """
    for key in path:
        if isinstance(obj, dict):
            obj = obj.get(key, default)
        elif isinstance(obj, list) and isinstance(key, int) and 0 <= key < len(obj):
            obj = obj[key]
        else:
            return default
    return obj


def validate_url(url: str) -> bool:
    try:
        result = urlparse(url)
        return bool(result.scheme and result.netloc)
    except ValueError:
        return False


def link_from_clipboard(text: str | None, already_offered: str = "") -> str | None:
    """The link to fill the empty link field with, from what the clipboard holds.

    Only one web link, alone on its line: anything else (a sentence, several links,
    a file path, a custom scheme) is not something the user meant to download. And
    never the link already offered or downloaded: clearing the field must stick.
    """
    if not text:
        return None
    candidate = text.strip()
    if not candidate or any(c.isspace() for c in candidate) or candidate == already_offered:
        return None
    if not validate_url(candidate) or urlparse(candidate).scheme.lower() not in ("http", "https"):
        return None
    return candidate
