
import struct

from ._base import Definition
from .cast import CAST_MAP, FOXPRO_CAST_MAP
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

        data['name'] = data['name'].decode().rstrip('\0')

        self.name = data['name']
        self.len = bytes_to_int(data['len'])
        self.type = data['type']

    def __str__(self):
        return self.name

    def set_name(self, name):
        self.name = self.data['name'] = name

    def cast(self, value):
        return CAST_MAP.get(self.data['type'], lambda field, val: val)(self, value)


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
        count = descriptor_size / self.cls_field._struct_size

        assert count.is_integer(), 'Unexpected records count. It seems that file format is misinterpreted.'

        self.fields_count = int(count)

    @property
    def encoding(self):
        return CODE_PAGES.get(self.data['code_page'])


class FieldFoxpro(Field):

    _definition = (
        *Field._definition[:5],
        ("flags", "B"),
        ("autoinc_next", "i"),
        ("autoinc_step", "B"),
        ("reserved2", "8s"),
    )

    def __init__(self, data: dict) -> None:
        super().__init__(data)
        flags = data["flags"]
        self.is_system = bool(flags & 0x01)
        self.is_nullable = bool(flags & 0x02)
        self.is_binary = bool(flags & 0x04)

    def cast(self, value: bytes) -> object:
        """Decode binary Visual FoxPro values and preserve binary character data."""

        if self.type == b"C" and self.is_binary:
            return value

        if parser := FOXPRO_CAST_MAP.get(self.type):
            return parser(value)

        return super().cast(value)


class PrologFoxpro(Prolog):

    cls_field = FieldFoxpro
    # Visual FoxPro reserves space for a database path after the terminator.
    # https://www.vfphelp.com/help/html/465e7a94-51b7-4e0c-98f9-432864fe5bcc.htm
    backlink_size = 263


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
