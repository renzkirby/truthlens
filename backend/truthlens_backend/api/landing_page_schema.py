"""Fixed, plain-text content contract for the public Landing Page."""
from copy import deepcopy
import json
from pathlib import Path

from django.core.exceptions import ValidationError

SCHEMA_VERSION = 2
_DEFAULT_CONTENT = json.loads(
    Path(__file__).with_name("landing_page_defaults.json").read_text(encoding="utf-8")
)


def default_landing_page_content():
    return deepcopy(_DEFAULT_CONTENT)


def _text_limit(path):
    field = path.rsplit(".", 1)[-1]
    if field in {"description", "lead", "principle"}:
        return 800
    if field.endswith("_cta") or field in {"label", "badge"} or "[" in field:
        return 80
    return 180


def _normalize(value, template, path):
    if isinstance(template, dict):
        if not isinstance(value, dict) or set(value) != set(template):
            raise ValidationError({path: "Supply exactly the supported content fields."})
        return {
            key: _normalize(value[key], item, f"{path}.{key}")
            for key, item in template.items()
        }
    if isinstance(template, list):
        if not isinstance(value, list) or len(value) != len(template):
            raise ValidationError({path: f"Supply exactly {len(template)} entries."})
        return [
            _normalize(item, expected, f"{path}[{index}]")
            for index, (item, expected) in enumerate(zip(value, template))
        ]
    if isinstance(template, bool):
        if type(value) is not bool:
            raise ValidationError({path: "Choose whether to show this section."})
        return value
    if path == "content.showcase.image_position":
        if value not in ("LEFT", "RIGHT"):
            raise ValidationError({path: "Choose left or right."})
        return value
    if not isinstance(value, str):
        raise ValidationError({path: "Enter plain text."})
    # Normalize surrounding and repeated whitespace; the layout owns line breaks.
    value = " ".join(value.split())
    limit = _text_limit(path)
    if not value or len(value) > limit or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValidationError({path: f"Enter valid text between 1 and {limit} characters."})
    return value


def normalize_landing_page_content(content):
    """Reject unknown fields, arbitrary layout changes and malformed values."""
    return _normalize(content, _DEFAULT_CONTENT, "content")

def content_for_current_schema(content, schema_version):
    """Upgrade the read projection, never the stored historical snapshot."""
    if schema_version == 1 and isinstance(content, dict) and "showcase" not in content:
        content = {**content, "showcase": deepcopy(_DEFAULT_CONTENT["showcase"])}
    elif schema_version != SCHEMA_VERSION:
        raise ValidationError("Unsupported Landing Page content schema.")
    return normalize_landing_page_content(content)
