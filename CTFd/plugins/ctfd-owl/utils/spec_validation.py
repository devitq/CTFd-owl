import re
from decimal import Decimal, InvalidOperation


MAX_INT = 2 ** 63 - 1


def reject_unknown(value, allowed, field):
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{field} must be a mapping with string keys")
    unknown = {key for key in value if key not in allowed and not key.startswith("x-")}
    if unknown:
        raise ValueError(f"Unsupported {field} fields: {', '.join(sorted(unknown))}")


def mapping(value, field):
    if value is None:
        return {}
    if isinstance(value, list):
        result = {}
        for entry in value:
            if not isinstance(entry, str):
                raise ValueError(f"{field} list entries must be strings")
            key, separator, item = entry.partition("=")
            if not key:
                raise ValueError(f"{field} keys must not be empty")
            result[key] = item if separator else None
        return result
    if isinstance(value, dict) and all(isinstance(key, str) and key for key in value):
        return value
    raise ValueError(f"{field} must be a mapping or list with string keys")


def text(value, field):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError(f"{field} must be a nonempty string")
    return value


def boolean(value, field):
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value


def string_list(value, field, scalar=False):
    if scalar and isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of strings")
    return [text(item, field) for item in value]


def number(value, field):
    try:
        if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
            raise ValueError()
        result = Decimal(str(value).strip())
        if not result.is_finite():
            raise ValueError()
        return result
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a finite number") from None


def integer(value, field, minimum=0, maximum=MAX_INT):
    result = number(value, field)
    if not minimum <= result <= maximum or result != result.to_integral_value():
        raise ValueError(f"{field} must be an integer between {minimum} and {maximum}")
    return int(result)


def byte_size(value, field, minimum=0):
    if isinstance(value, str):
        match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([bkmg]b?)?", value.strip(), re.IGNORECASE)
        if not match:
            raise ValueError(f"{field} must be bytes or a size such as 256m or 1g")
        amount, unit = match.groups()
        value = number(amount, field) * 1024 ** {"b": 0, "k": 1, "m": 2, "g": 3}[(unit or "b")[0].lower()]
    return integer(value, field, minimum)


def string_mapping(value, field, lists=False):
    if not lists and not isinstance(value, dict):
        raise ValueError(f"{field} must be a mapping")
    result = {}
    for key, item in mapping(value, field).items():
        if isinstance(item, bool):
            item = str(item).lower()
        elif isinstance(item, (int, float)):
            number(item, field)
            item = str(item)
        if not isinstance(item, str) or "\0" in item:
            raise ValueError(f"{field} values must be strings, numbers or booleans")
        result[text(key, field)] = item
    return result


def source_path(root, value):
    path = (root / text(value, "Task file path")).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Task files must stay within the task directory")
    return path


def absolute_path(value, field):
    if not text(value, field).startswith("/"):
        raise ValueError(f"{field} must be an absolute path on the Docker host")
    return value


def duration_ns(value, field="healthcheck duration"):
    if isinstance(value, int) and not isinstance(value, bool):
        return integer(value, field)
    units = {"ns": 1, "us": 1000, "µs": 1000, "ms": 1000000, "s": 1000000000, "m": 60000000000, "h": 3600000000000}
    parts = re.findall(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h)", str(value))
    if not parts or "".join(amount + unit for amount, unit in parts) != str(value):
        raise ValueError(f"Invalid {field}")
    return integer(sum(Decimal(amount) * units[unit] for amount, unit in parts), field)
