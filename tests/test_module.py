from io import BytesIO
from itertools import islice
from pathlib import Path
from struct import pack
from decimal import Decimal

from contextlib import contextmanager

import pytest

from dbf_light import Dbf, open_db
from dbf_light.exceptions import DbfException

try:
    sting_types = basestring
except NameError:
    sting_types = str


@pytest.fixture
def dir_fixtures(request):
    return Path(request.module.__file__).resolve().parent / 'fixtures'


@pytest.fixture
def read_db(dir_fixtures):

    @contextmanager
    def read_db_(name):
        with Dbf.open(dir_fixtures / name) as dbf:
            yield dbf

    return read_db_


def test_basic(read_db):

    fnames = [
        'bik_swif.dbf',
        'dbase_03.dbf',  # dBase III without memo file
        "dbase_30.dbf",  # Visual FoxPro
        "dbase_31.dbf",  # Visual FoxPro with AutoIncrement field
        'dbase_83.dbf',  # dBase III with memo file
        'dbase_8b.dbf',  # dBase IV with memo file
        'dbase_f5.dbf',  # FoxPro with memo file
    ]

    for fname in fnames:
        with read_db(fname) as dbf:
            for _row in dbf:
                pass  # check no exception on iteration


def test_cast(read_db):
    with read_db('dbase_83.dbf') as dbf:

        assert len(dbf.fields) == 15
        assert f'{dbf.fields[-1]}' == 'active'

        for row in dbf:
            assert isinstance(row.id, int)
            assert isinstance(row.desc, int)
            assert isinstance(row.cost, Decimal)
            assert isinstance(row.image, sting_types)
            break


def test_cyrillic(read_db):

    with read_db('bik_swif.dbf') as dbf:
        for row in dbf:
            assert row.name_srus == '"СИБСОЦБАНК" ООО'
            break


def test_archive(dir_fixtures):

    with Dbf.open_zip('bik_swif.dbf', dir_fixtures / 'bik_swift-bik.zip', case_sensitive=False) as dbf:

        assert dbf.prolog.records_count == 369

        for row in dbf:
            assert row.name_srus == '"СИБСОЦБАНК" ООО'
            break


def test_open_db(dir_fixtures):

    with open_db('bik_swif.dbf', dir_fixtures / 'bik_swift-bik.zip', case_sensitive=False) as dbf:
        assert dbf.prolog.records_count == 369

    with open_db( dir_fixtures / 'bik_swif.dbf', case_sensitive=False) as dbf:
        assert dbf.prolog.records_count == 369


def test_foxpro_memos_and_datetimes(dir_fixtures: Path) -> None:

    with Dbf.open(dir_fixtures / "dbase_30.dbf", fieldnames_lower=False) as dbf:
        rows = list(dbf)

    assert len(rows) == 34
    assert len(dbf.fields) == 145
    assert rows[0].APPNOTES is None
    assert rows[0].CLASSES == 8
    assert rows[0].FLAGDATE is None
    assert rows[0].UPDATED.isoformat() == "2006-04-20T17:13:04.999000"


def test_foxpro_autoincrement_and_currency(dir_fixtures: Path) -> None:

    with Dbf.open(dir_fixtures / "dbase_31.dbf") as dbf:
        rows = list(dbf)

    assert len(rows) == 77
    assert len(dbf.fields) == len(rows[0]) == 10
    assert rows[0].productid == 1
    assert rows[-1].productid == 77
    assert rows[0].unitprice == Decimal("18.0000")
    assert isinstance(rows[0].unitprice, Decimal)


def test_foxpro_null_flags(dir_fixtures: Path) -> None:
    data = bytearray((dir_fixtures / "dbase_31.dbf").read_bytes())
    header_len = int.from_bytes(data[8:10], "little")
    record_len = int.from_bytes(data[10:12], "little")
    # Only nullable columns take a bit. Retain the stored values underneath.
    data[header_len + record_len - 1] = 0b01001001

    first, second = islice(Dbf(BytesIO(data)), 2)

    assert first.supplierid is None
    assert first.categoryid == 1
    assert first.unitprice is None
    assert first.reorderlev is None
    assert second.supplierid == 1
    assert second.unitprice == Decimal("19.0000")


@pytest.mark.parametrize(
    ("signature", "header_len"),
    [
        pytest.param(0x03, 1, id="dbase-negative-count"),
        pytest.param(0x03, 34, id="dbase-misaligned"),
        pytest.param(0x30, 264, id="foxpro-negative-count"),
        pytest.param(0x31, 297, id="foxpro-misaligned"),
    ],
)
def test_invalid_descriptor_area(signature: int, header_len: int) -> None:
    header = pack("<B3xIHH20x", signature, 0, header_len, 1)

    with pytest.raises(DbfException, match="Invalid DBF field descriptor area"):
        Dbf(BytesIO(header))


def test_foxpro_memo_only_table() -> None:
    header = pack("<B3xIHH16xB3x", 0x30, 0, 328, 5, 0x02)
    descriptor = pack("<11scIB15x", b"notes", b"M", 1, 4)

    dbf = Dbf(BytesIO(header + descriptor + b"\r" + bytes(263)))

    assert dbf.prolog.data["table_flags"] == 0x02
    assert "mdx_exists" not in dbf.prolog.data
    assert dbf.fields[0].data["offset"] == 1


@pytest.mark.parametrize(
    ("field_type", "width"),
    [
        pytest.param(b"I", 3, id="integer"),
        pytest.param(b"M", 5, id="memo"),
        pytest.param(b"G", 3, id="general"),
        pytest.param(b"P", 5, id="picture"),
        pytest.param(b"B", 7, id="double"),
        pytest.param(b"Y", 9, id="currency"),
        pytest.param(b"T", 7, id="datetime"),
    ],
)
def test_foxpro_invalid_width_in_empty_table(field_type: bytes, width: int) -> None:
    header = pack("<B3xIHH20x", 0x30, 0, 328, 1 + width)
    descriptor = pack("<11scIB15x", b"value", field_type, 1, width)

    with pytest.raises(DbfException, match="Invalid Visual FoxPro field width"):
        Dbf(BytesIO(header + descriptor + b"\r" + bytes(263)))


def test_foxpro_multibyte_null_flags() -> None:
    descriptors = b"".join(
        pack("<11scIBxB13x", f"col{index}".encode(), b"C", index, 1, 0x02)
        for index in range(1, 10)
    )
    descriptors += pack("<11scIBxB13x", b"_NullFlags", b"0", 10, 2, 0x05)
    record = b" 123456789\x00\x01"
    header = pack("<B3xIHH20x", 0x30, 1, 296 + len(descriptors), len(record))
    data = header + descriptors + b"\r" + bytes(263) + record

    row = next(iter(Dbf(BytesIO(data))))

    assert row.col8 == "8"
    assert row.col9 is None
    assert len(row) == 9


def test_foxpro_binary_fields() -> None:
    # A free table with one row. Binary character data must bypass text decoding.
    columns = [
        (b"raw", b"C", 1, 3, 0x04),
        (b"reading", b"B", 4, 8, 0),
        (b"money", b"Y", 12, 8, 0),
        (b"count", b"I", 20, 4, 0),
    ]
    descriptors = b"".join(pack("<11scIBxB13x", *column) for column in columns)
    record = pack("<c3sdqi", b" ", b"\x81\x00 ", -1.25, -(2**63), -7)
    header = pack("<B3xIHH20x", 0x30, 1, 296 + len(descriptors), len(record))
    data = header + descriptors + b"\r" + bytes(263) + record

    row = next(iter(Dbf(BytesIO(data))))

    assert row.raw == b"\x81\x00 "
    assert row.reading == -1.25
    assert row.money == Decimal("-922337203685477.5808")
    assert row.count == -7


def test_foxpro_incomplete_table(dir_fixtures: Path) -> None:
    data = (dir_fixtures / "dbase_31.dbf").read_bytes()
    header_len = int.from_bytes(data[8:10], "little")

    with pytest.raises(DbfException, match="Incomplete Visual FoxPro backlink"):
        Dbf(BytesIO(data[:header_len - 1]))

    with pytest.raises(DbfException, match="Incomplete DBF record"):
        list(Dbf(BytesIO(data[:header_len + 1])))

    short_record = bytearray(data)
    short_record[10:12] = (1).to_bytes(2, "little")

    with pytest.raises(DbfException, match="fields exceed the record length"):
        Dbf(BytesIO(short_record))

    missing_flags = bytearray(data)
    missing_flags[missing_flags.index(b"_NullFlags") + 16] = 0

    with pytest.raises(DbfException, match="incomplete Visual FoxPro null flags"):
        Dbf(BytesIO(missing_flags))


@pytest.mark.parametrize("filename", ["dbase_03.dbf", "dbase_31.dbf"])
def test_deleted_rows(dir_fixtures: Path, tmp_path: Path, filename: str) -> None:
    # A copy of the fixture with the second record marked as deleted.
    src = dir_fixtures / filename
    data = bytearray(src.read_bytes())

    header_len = int.from_bytes(data[8:10], "little")
    record_len = int.from_bytes(data[10:12], "little")

    data[header_len + record_len] = ord("*")  # Marker of the second record.

    modified = tmp_path / "modified.dbf"
    modified.write_bytes(data)

    with Dbf.open(src) as dbf:
        rows_expected = [tuple(row) for row in dbf]

    with Dbf.open(modified) as dbf:
        rows_actual = [tuple(row) for row in dbf]

    # The second record is skipped, and the following records stay in sync.
    assert rows_actual == rows_expected[:1] + rows_expected[2:]


def test_field_name_ends_at_first_nul() -> None:
    header = pack("<B3xIHH20x", 0x03, 0, 65, 2)
    descriptor = pack("<11scIB15x", "café".encode() + b"\0\xff", b"C", 1, 1)

    dbf = Dbf(BytesIO(header + descriptor + b"\r\x1a"))

    assert dbf.fields[0].name == "café"


def test_repeated_field_names_preserve_all_values() -> None:
    header = pack("<B3xIHH20x", 0x03, 1, 129, 4)
    descriptors = b"".join(pack("<11scIB15x", b"col", b"C", offset, 1) for offset in range(1, 4))

    dbf = Dbf(BytesIO(header + descriptors + b"\r abc\x1a"))

    assert next(iter(dbf))._asdict() == {"col": "a", "col_": "b", "col__": "c"}
