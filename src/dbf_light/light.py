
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

        :param str|Path dbfile: Path to a .dbf file. Use Dbf(fileobj) for a file-like object.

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

        descriptors = []
        offset = 1  # The deletion marker precedes the first field.

        for _ in range(self.prolog.fields_count):
            field = field_from_file(fh)
            descriptors.append((field, slice(offset, offset + field.len)))
            offset += field.len

        self.prolog.read_header_end(fh, self.signature)

        if offset > self.prolog.data["len_rec"]:
            raise DbfException("DBF fields exceed the record length.")

        self._layout, self._null_flags = self.prolog.build_layout(descriptors)
        fields = []
        field_names = []

        for field, _, _ in self._layout:
            name = field.name

            while name in field_names:
                # Handle duplicates.
                name = name + '_'
                field.set_name(name)

            fields.append(field)
            field_names.append(name)

        cls_row = namedtuple('Row', field_names)

        return fields, cls_row


@contextmanager
def open_db(db, zipped=None, encoding=None, fieldnames_lower=True, case_sensitive=True):
    """Context manager. Allows reading DBF file (maybe even from zip).

    :param str|Path db: Path to a .dbf file, or its name inside the archive if zipped is provided.
        Use Dbf(fileobj) for a file-like object.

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
