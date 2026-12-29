
from datetime import datetime, timedelta
from decimal import Decimal
from struct import unpack
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .definitions import Field


def parse_string(field, val):
    return val.decode(field.encoding).strip()


def parse_date(field, val):
    val = parse_string(field, val)

    if not val:
        return None

    return datetime.strptime(val, '%Y%m%d').date()


def parse_numeric(field, val):

    val = parse_string(field, val)

    if not val:
        return None

    if field.data['decimal_count']:
        val = Decimal(val)
    else:
        val = int(val)

    return val


def parse_float(field, val):
    val = parse_string(field, val)

    if not val:
        return None

    return float(val)


def parse_bool(field, val):
    val = parse_string(field, val).lower()

    if not val or val == '?':
        return None

    return val in {'t', 'y'}


def parse_memo(field, val):
    val = parse_string(field, val).lower()

    if not val:
        return None

    return int(val)


def parse_integer(field: "Field", value: bytes) -> int:
    return int.from_bytes(value, "little", signed=True)


def parse_double(field: "Field", value: bytes) -> float:
    return unpack("<d", value)[0]


def parse_currency(field: "Field", value: bytes) -> Decimal:
    # Use the stored scale without rounding through float or the decimal context.
    return Decimal(f"{parse_integer(field, value)}e-4")


def parse_datetime(field: "Field", value: bytes) -> datetime | None:
    julian_day, milliseconds = unpack("<II", value)

    if not julian_day:
        return None

    # Python's ordinal 1 is Julian day 1721426.
    return datetime.fromordinal(julian_day - 1_721_425) + timedelta(milliseconds=milliseconds)


def parse_memo_pointer(field: "Field", value: bytes) -> int | None:
    return int.from_bytes(value, "little") or None


FOXPRO_CAST_MAP = {
    b"I": parse_integer,
    b"B": parse_double,
    b"Y": parse_currency,
    b"T": parse_datetime,
    b"M": parse_memo_pointer,
    b"G": parse_memo_pointer,
    b"P": parse_memo_pointer,
}


CAST_MAP = {
    b'C': parse_string,
    b'D': parse_date,
    b'N': parse_numeric,
    b'F': parse_float,
    b'L': parse_bool,
    b'M': parse_memo,
}
