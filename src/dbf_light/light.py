
import struct
from pathlib import Path
from collections import namedtuple
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from zipfile import ZipFile

from .utils import string_types, pick_name
from .definitions import Field, get_format_description
from .exceptions import DbfException


class Dbf:
    """Represents data from .dbf file."""

    def __init__(self, fileobj, encoding=None, fieldnames_lower=True):
        """
        :param fileobj: Python file-like object containing .dbf file data.

        :param str|unicode encoding: Encoding used by DB.
            This will be used if there's no encoding information in the DB itself.

        :param bool fieldnames_lower: Lowercase field names.

        """
        self._fileobj = fileobj
        self._lower = fieldnames_lower

        cls_prolog, self.signature = get_format_description(fileobj)

        self.cls_prolog = cls_prolog
        self.cls_field = cls_prolog.cls_field

        prolog = self.cls_prolog.from_file(fileobj)
        self.prolog = prolog

        if encoding is None:
            encoding = prolog.encoding

        self._encoding = encoding or 'cp866'

        self.fields, self.cls_row = self._read_fields()

    def __iter__(self):
        return iter(self.iter_rows())

    @classmethod
    @contextmanager
    def open(cls, dbfile, encoding=None, fieldnames_lower=True, case_sensitive=True):
        """Context manager. Allows opening a .dbf file.

        .. code-block::

            with Dbf.open('some.dbf') as dbf:
                ...

        :param str|unicode|file dbfile: .dbf filepath or a file-like object.

        :param str|unicode encoding: Encoding used by DB.
            This will be used if there's no encoding information in the DB itself.

        :param bool fieldnames_lower: Lowercase field names.

        :param bool case_sensitive: Whether DB filename is case sensitive.

        :rtype: Dbf
        """
        if not case_sensitive:
            if isinstance(dbfile, string_types):
                dbfile = pick_name(dbfile, Path(dbfile).parent.iterdir())

        with Path(dbfile).open('rb') as f:
            yield cls(f, encoding=encoding, fieldnames_lower=fieldnames_lower)

    @classmethod
    @contextmanager
    def open_zip(cls, dbname, zipped, encoding=None, fieldnames_lower=True, case_sensitive=True):
        """Context manager. Allows opening a .dbf file from zip archive.

        .. code-block::

            with Dbf.open_zip('some.dbf', 'myarch.zip') as dbf:
                ...

        :param str|unicode dbname: .dbf file name

        :param str|unicode|file zipped: .zip file path or a file-like object.

        :param str|unicode encoding: Encoding used by DB.
            This will be used if there's no encoding information in the DB itself.

        :param bool fieldnames_lower: Lowercase field names.

        :param bool case_sensitive: Whether DB filename is case sensitive.

        :rtype: Dbf
        """
        with ZipFile(zipped, 'r') as zip_:

            if not case_sensitive:
                dbname = pick_name(dbname, zip_.namelist())

            with zip_.open(dbname) as f:
                yield cls(f, encoding=encoding, fieldnames_lower=fieldnames_lower)

    def iter_rows(self) -> Iterator[tuple]:
        """Generator reading .dbf row one by one.

        Yields named tuple Row object.

        :rtype: Row
        """
        fileobj = self._fileobj
        cls_row = self.cls_row
        record_len = self.prolog.data["len_rec"]

        for _ in range(self.prolog.records_count):
            # Null flags can follow the values they describe. Buffer just one record.
            record = fileobj.read(record_len)

            if len(record) != record_len:
                raise DbfException("Incomplete DBF record.")

            if record[:1] == b"*":
                continue

            flags = int.from_bytes(record[self._null_flags], "little")
            values = [
                None if flags & mask else field.cast(record[span])
                for field, span, mask in self._layout
            ]

            yield cls_row(*values)

    def _read_fields(self) -> tuple[list[Field], type[tuple]]:
        fh = self._fileobj
        field_from_file = partial(self.cls_field.from_file, name_lower=self._lower, encoding=self._encoding)

        fields = []
        field_names = []
        self._layout = []
        self._null_flags = slice(0, 0)
        offset = 1  # The deletion marker precedes the first field.
        nullable_count = 0

        for _ in range(self.prolog.fields_count):
            field = field_from_file(fh)
            span = slice(offset, offset + field.len)
            offset += field.len

            if field.is_system:

                if field.type == b"0":
                    self._null_flags = span

                continue

            mask = 0

            if field.is_nullable:
                mask = 1 << nullable_count
                nullable_count += 1

            self._layout.append((field, span, mask))
            name = field.name

            if name in field_names:
                # Handle duplicates.
                name = name + '_'
                field.set_name(name)

            fields.append(field)
            field_names.append(name)

        terminator = struct.unpack('<c', fh.read(1))[0]

        if terminator != b'\r':
            raise DbfException(
                'Header termination byte not found. '
                f'Seems to be an unsupported format. Signature: {self.signature}')

        backlink_size = self.prolog.backlink_size

        if len(fh.read(backlink_size)) != backlink_size:
            raise DbfException("Incomplete Visual FoxPro backlink.")

        if offset > self.prolog.data["len_rec"]:
            raise DbfException("DBF fields exceed the record length.")

        if nullable_count > 8 * (self._null_flags.stop - self._null_flags.start):
            raise DbfException("Missing or incomplete Visual FoxPro null flags.")

        cls_row = namedtuple('Row', field_names)

        return fields, cls_row


@contextmanager
def open_db(db, zipped=None, encoding=None, fieldnames_lower=True, case_sensitive=True):
    """Context manager. Allows reading DBF file (maybe even from zip).

    :param str|unicode|file db: .dbf file name or a file-like object.

    :param str|unicode zipped: .zip file path or a file-like object.

    :param str|unicode encoding: Encoding used by DB.
        This will be used if there's no encoding information in the DB itself.

    :param bool fieldnames_lower: Lowercase field names.

    :param bool case_sensitive: Whether DB filename is case sensitive.

    :rtype: Dbf
    """
    kwargs = {
        'encoding': encoding,
        'fieldnames_lower': fieldnames_lower,
        'case_sensitive': case_sensitive,
    }

    if zipped:
        with Dbf.open_zip(db, zipped, **kwargs) as dbf:
            yield dbf

    else:
        with Dbf.open(db, **kwargs) as dbf:
            yield dbf
