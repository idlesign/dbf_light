
import struct
from typing import BinaryIO

from ._base import Definition
from .cast import CAST_MAP, FOXPRO_CAST_MAP
from .exceptions import DbfException
from .utils import bytes_to_int

CODE_PAGES = {
    1: 'cp437',
    2: 'cp850',
    3: 'cp1252',
    87: 'ascii',
    101: 'cp866',
    201: 'cp1251',
}


class Field(Definition):

    cast_map = CAST_MAP
    is_system = False
    is_nullable = False

    _definition = (
        ('name', '11s'),
        ('type', 'c'),
        ('reserved1', '4s'),
        ('len', 'c'),
        ('decimal_count', 'B'),
        ('reserved2', '13s'),
        ('mdx', '?'),  # dBASE IV only
    )

    @classmethod
    def from_file(cls, fileobj, name_lower=True, encoding=None):
        field = super().from_file(fileobj)

        if name_lower:
            field.set_name(field.data['name'].lower())

        field.encoding = encoding

        return field

    def __init__(self, data):
        super().__init__(data)
        data = self.data

        data['name'] = data['name'].split(b'\0', 1)[0].decode()

        self.name = data['name']
        self.len = bytes_to_int(data['len'])
        self.type = data['type']

    def __str__(self):
        return self.name

    def set_name(self, name):
        self.name = self.data['name'] = name

    def cast(self, value: bytes) -> object:
        """Decode a field, leaving unsupported types as raw bytes."""
        parser = self.cast_map.get(self.type)

        if parser is None:
            return value

        return parser(self, value)


Layout = tuple[list[tuple[Field, slice, int]], slice]


class Prolog(Definition):

    cls_field = Field
    backlink_size = 0

    _definition = (
        ('y', 'c'),
        ('m', 'c'),
        ('d', 'c'),
        ('records', 'I'),
        ('len_head', 'H'),
        ('len_rec', 'H'),
        ('reserved1', '2s'),
        ('incomplete_tr', '?'),  # dBASE IV
        ('encrypted', '?'),  # dBASE IV
        ('reserved2', '12s'),  # Reserved for multi-user processing.
        ('mdx_exists', '?'),
        ('code_page', 'B'),  # dBASE IV, Visual FoxPro, XBase
        ('reserved3', '2s'),
    )

    def __init__(self, data):
        super().__init__(data)

        data = self.data

        self.records_count = data['records']

        # Exclude the signature, terminator and any database backlink.
        descriptor_size = data["len_head"] - self._struct_size - 2 - self.backlink_size
        count, remainder = divmod(descriptor_size, self.cls_field._struct_size)

        if count < 0 or remainder:
            raise DbfException("Invalid DBF field descriptor area.")

        self.fields_count = count

    def read_header_end(self, fileobj: BinaryIO, signature: int) -> None:
        """Consume the terminator following the field descriptors."""

        if fileobj.read(1) != b"\r":
            raise DbfException(
                "Header termination byte not found. "
                f"Seems to be an unsupported format. Signature: {signature}"
            )

    def build_layout(self, descriptors: list[tuple[Field, slice]]) -> Layout:
        """Pair each field and record slice with a null mask. dBASE has no bitmap."""
        return [(field, span, 0) for field, span in descriptors], slice(0, 0)

    @property
    def encoding(self):
        return CODE_PAGES.get(self.data['code_page'])


class FieldFoxpro(Field):

    cast_map = {**CAST_MAP, **FOXPRO_CAST_MAP}
    _widths = {b"I": 4, b"M": 4, b"G": 4, b"P": 4, b"B": 8, b"Y": 8, b"T": 8}

    _definition = (
        ("name", "11s"),
        ("type", "c"),
        ("offset", "I"),
        ("len", "c"),
        ("decimal_count", "B"),
        ("flags", "B"),
        ("autoinc_next", "i"),
        ("autoinc_step", "B"),
        ("reserved", "8s"),
    )

    def __init__(self, data: dict) -> None:
        super().__init__(data)
        width = self._widths.get(self.type)

        if width is not None and self.len != width:
            raise DbfException(
                f"Invalid Visual FoxPro field width for {self.name}: expected {width}, got {self.len}."
            )

        flags = data["flags"]
        self.is_system = bool(flags & 0x01)
        self.is_nullable = bool(flags & 0x02)
        self.is_binary = bool(flags & 0x04)

    def cast(self, value: bytes) -> object:
        """Preserve the bytes of binary character fields."""

        if self.type == b"C" and self.is_binary:
            return value

        return super().cast(value)


class PrologFoxpro(Prolog):

    cls_field = FieldFoxpro
    # Visual FoxPro reserves space for a database path after the terminator.
    # https://www.vfphelp.com/help/html/465e7a94-51b7-4e0c-98f9-432864fe5bcc.htm
    backlink_size = 263

    _definition = (
        ("y", "c"),
        ("m", "c"),
        ("d", "c"),
        ("records", "I"),
        ("len_head", "H"),
        ("len_rec", "H"),
        ("reserved1", "16s"),
        ("table_flags", "B"),
        ("code_page", "B"),
        ("reserved2", "2s"),
    )

    def read_header_end(self, fileobj: BinaryIO, signature: int) -> None:
        """Consume the terminator and the database backlink."""
        super().read_header_end(fileobj, signature)

        if len(fileobj.read(self.backlink_size)) != self.backlink_size:
            raise DbfException("Incomplete Visual FoxPro backlink.")

    def build_layout(self, descriptors: list[tuple[Field, slice]]) -> Layout:
        """Hide system columns and assign bits to nullable fields in descriptor order."""
        layout: list[tuple[Field, slice, int]] = []
        null_flags = slice(0, 0)
        nullable_count = 0

        for field, span in descriptors:

            if field.is_system:

                if field.type == b"0":
                    null_flags = span

                continue

            mask = 0

            if field.is_nullable:
                mask = 1 << nullable_count
                nullable_count += 1

            layout.append((field, span, mask))

        if nullable_count > 8 * (null_flags.stop - null_flags.start):
            raise DbfException("Missing or incomplete Visual FoxPro null flags.")

        return layout, null_flags


Prolog.init_cache()
Field.init_cache()

PrologFoxpro.init_cache()
FieldFoxpro.init_cache()


def get_format_description(fileobj):
    """

    https://www.loc.gov/preservation/digital/formats/fdd/fdd000325.shtml
    https://www.clicketyclick.dk/databases/xbase/format/dbf.html#DBF_STRUCT

    http://www.autopark.ru/ASBProgrammerGuide/DBFSTRUC.HTM

    Сигнатура	СУБД	Описание
    3	0x03	00000011	dBASE III, dBASE IV, dBASE 5, dBASE 7, FoxPro, FoxBASE+	Таблица без memo-полей
    4	0x04	00000100	dBASE 7	Таблица без memo-полей
    67	0x43	01000011	dBASE IV, dBASE 5	SQL-таблица dBASE IV без memo-полей
    99	0x63	01100011	dBASE IV, dBASE 5	Системная SQL-таблица dBASE IV без memo-полей
    131	0x83	10000011	dBASE III, FoxBASE+, FoxPro	Таблица с memo-полями .DBT
    139	0x8B	10001011	dBASE IV, dBASE 5	Таблица с memo-полями .DBT формата dBASE IV
    140	0x8C	10001100	dBASE 7	Таблица с memo-полями .DBT формата dBASE IV
    203	0xE5	11100101	SMT	Таблица с memo-полями .SMT
    235	0xEB	11101011	dBASE IV, dBASE 5	Системная SQL-таблица dBASE IV с memo-полями .DBT

    Custom signatures:

    2	0x02	00000010	FoxBASE	Таблица без memo-полей
    48	0x30	00110000	Visual FoxPro	Таблица (признак наличия memo-поля .FPT не предусмотрен )
    49	0x31	00110001	Visual FoxPro	Таблица с автоинкрементными полями
    203	0xCB	11001011	dBASE IV, dBASE 5	SQL-таблица dBASE IV с memo-полями .DBT
    245	0xF5	11110101	FoxPro	Таблица с memo-полями .FPT
    251	0xFB	11111011	FoxBASE	Таблица с memo-полями .???

    :param fileobj:
    :rtype: tuple(Prolog, bytes)

    """
    signature = struct.unpack('<B', fileobj.read(1))[0]

    if signature in {0x30, 0x31}:
        return PrologFoxpro, signature

    return Prolog, signature
