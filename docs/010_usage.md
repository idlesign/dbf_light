# Usage

## API

```python
from dbf_light import Dbf


with Dbf.open('some.dbf') as dbf:

    for field in dbf.fields:
        print('Field: %s' % field)

    print('Rows (%s):' % dbf.prolog.records_count)

    for row in dbf:
        print(row)

# Read `some.dbf` from zip (ignoring filename case):
with Dbf.open_zip('some.dbf', 'here/myarch.zip', case_sensitive=False) as dbf:
    ...
```

## Visual FoxPro

The reader supports fixed-width Visual FoxPro tables with signatures `0x30` and
`0x31`, including auto-increment fields. Use the same API for files and ZIP archives.

Currency values are returned as `Decimal`, date-time values as `datetime`, and
binary character fields as `bytes`. A database NULL becomes `None`. System
columns such as `_NullFlags` are hidden from `dbf.fields` and the result rows.

Memo, general and picture fields return the block number or `None` for an empty
pointer. The reader does not open an external `.fpt` file.

## CLI

Requires `click` package (can be installed with: `pip install dbf_light[cli]`).

```shell
$ dbf_light describe myfile.dbf
$ dbf_light show myfile.dbf
```
