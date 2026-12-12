"""Seed AdventureWorks' source system: Microsoft's 14 tables as typed Oracle tables with Microsoft's keys.

    python platform/oracle_seed.py            run once from the project folder; safe to run again

It reads Microsoft's install script and files (data/raw when they are there, the pinned commit otherwise), creates the
schema ADVENTUREWORKS in the Autonomous Database named in platform/.env, loads the rows, adds the keys, and writes
EXTRACT_CONTROL: for every file its clustered-key order, row count and MD5, so each extract can be proved against it.
"""
from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

REPO = ("https://raw.githubusercontent.com/microsoft/sql-server-samples/26dc1258b431470f515775b8c98ae77e1d66e39a"
        "/samples/databases/adventure-works/oltp-install-script")       # Pinned commit: every seed reads the same data
SCRIPT = "instawdb.sql"                                                 # Microsoft's table definitions
SCHEMA = "ADVENTUREWORKS"
TABLES: list[str] = [
    # Production                                   Purchasing                                   Sales
    "Product", "ProductSubcategory", "ProductCategory", "BillOfMaterials", "ProductInventory", "Location",
    "WorkOrder", "WorkOrderRouting",
    "ProductVendor", "Vendor", "PurchaseOrderHeader", "PurchaseOrderDetail",
    "SalesOrderHeader", "SalesOrderDetail",
]
ORACLE_TYPES: dict[str, str] = {
    # SQL Server          Oracle
    "int":                "NUMBER(10)",
    "smallint":           "NUMBER(5)",
    "tinyint":            "NUMBER(3)",
    "bit":                "NUMBER(1)",
    "money":              "NUMBER(19,4)",
    "smallmoney":         "NUMBER(10,4)",
    "datetime":           "TIMESTAMP(3)",
    "uniqueidentifier":   "VARCHAR2(36)",
}
BATCH = 10_000                                                          # Rows per round trip while loading


@dataclass
class Column:
    name: str
    source_type: str            # Microsoft's type, e.g. money, nvarchar(50), computed
    oracle_type: str
    scale: int | None           # Decimals of a number (0 = whole number); None for text and timestamps
    required: bool              # NOT NULL in Microsoft's script


@dataclass
class Table:
    name: str
    columns: list[Column]
    primary_key: list[str]
    clustered_key: list[str]    # The order Microsoft's file is written in
    foreign_keys: list[tuple[list[str], str, list[str]]]   # (columns, parent table, parent columns), all among the 14


def quoted(*names: str) -> str:
    """Upper-case quoted names: Oracle's own style, and safe for words it reserves (SIZE, COMMENT)."""
    return ", ".join(f'"{name.upper()}"' for name in names)


def tables(script: str, raw: Path) -> dict[str, Table]:
    """The 14 tables as Microsoft's install script defines them, each column with the Oracle type that holds it."""
    alias = {name: f"{base}{size or ''}" for name, base, size in
             re.findall(r"CREATE TYPE \[(\w+)\] FROM (\w+)(\(\d+\))?", script)}
    found: dict[str, Table] = {}
    for table, body in re.findall(r"CREATE TABLE \[\w+\]\.\[(\w+)\]\s*\((.*?)\)\s*ON \[PRIMARY\]", script, re.S):
        if table not in TABLES:
            continue
        lines = (raw / f"{table}.csv").read_text(encoding="utf-8").split("\n")[:-1]
        columns = []
        for position, (name, rest) in enumerate(re.findall(r"^\s*\[(\w+)\]\s+(.+)$", body, re.M)):
            if rest.upper().startswith("AS "):                          # Computed: stored as delivered
                source_type = "computed"
                oracle_type = _type_of_values([line.split("\t")[position] for line in lines])
            else:
                base, size = re.match(r"\[?(\w+)\]?\s*(\([\d, ]+\))?", rest).groups()
                source_type = alias.get(base, f"{base}{(size or '').replace(' ', '')}")
                oracle_type = _oracle_type(source_type)
            decimals = re.fullmatch(r"NUMBER\((\d+)(?:,(\d+))?\)", oracle_type)
            columns.append(Column(name, source_type, oracle_type, int(decimals.group(2) or 0) if decimals else None,
                                  required="NOT NULL" in rest.upper() or source_type == "computed"))
        found[table] = Table(table, columns, [], [], [])

    for table, kind, key in re.findall(r"ALTER TABLE \[\w+\]\.\[(\w+)\] WITH CHECK ADD\s+CONSTRAINT \[PK_\w+\] "
                                       r"PRIMARY KEY (\w+)\s*\((.*?)\)", script, re.S):
        if table in found:
            found[table].primary_key = re.findall(r"\[(\w+)\]", key)
            if kind == "CLUSTERED":
                found[table].clustered_key = found[table].primary_key
    for table, key in re.findall(r"CREATE UNIQUE CLUSTERED INDEX \[\w+\] ON \[\w+\]\.\[(\w+)\]\((.*?)\)", script):
        if table in found:
            found[table].clustered_key = re.findall(r"\[(\w+)\]", key)
    for table, constraints in re.findall(r"ALTER TABLE \[\w+\]\.\[(\w+)\] ADD\s+(CONSTRAINT \[FK_.*?);", script, re.S):
        if table in found:
            for key, parent, parent_key in re.findall(
                    r"FOREIGN KEY\s*\((.*?)\)\s*REFERENCES \[\w+\]\.\[(\w+)\]\s*\((.*?)\)", constraints, re.S):
                if parent in found:
                    found[table].foreign_keys.append(
                        (re.findall(r"\[(\w+)\]", key), parent, re.findall(r"\[(\w+)\]", parent_key)))
    return {name: found[name] for name in TABLES}


def _oracle_type(source_type: str) -> str:
    """The Oracle type for one of Microsoft's types."""
    base, _, size = source_type.partition("(")
    if base in ORACLE_TYPES:
        return ORACLE_TYPES[base]
    if base in ("decimal", "numeric"):
        return f"NUMBER({size}"
    if base in ("nvarchar", "varchar", "nchar", "char"):
        return f"VARCHAR2({size[:-1]} CHAR)"                            # Text exactly as delivered, in characters
    raise TypeError(f"Microsoft's type {source_type} has no Oracle type here yet")


def _type_of_values(values: list[str]) -> str:
    """The type a computed column's delivered values have: whole number, fixed decimals, or text."""
    if all(re.fullmatch(r"-?\d+", value) for value in values):
        return "NUMBER(10)"
    decimals = {len(value.partition(".")[2]) for value in values}
    if all(re.fullmatch(r"-?\d*\.\d+", value) for value in values) and len(decimals) == 1:
        return f"NUMBER(38,{decimals.pop()})"
    return f"VARCHAR2({max(map(len, values))} CHAR)"


def typed(table: Table, line: str) -> tuple:
    """One line of Microsoft's file as typed values: whole number, Decimal, datetime, text, or None when empty."""
    def value(column: Column, text: str) -> object:
        if text == "":
            return None
        if column.oracle_type.startswith("TIMESTAMP"):
            return datetime.fromisoformat(text)
        if column.scale is None:
            return text
        return int(text) if column.scale == 0 else Decimal(text)
    return tuple(value(column, text) for column, text in zip(table.columns, line.split("\t")))


def ddl(table: Table) -> list[str]:
    """CREATE TABLE, then the keys as Microsoft declares them: primary key, clustered key, foreign keys."""
    name = f'"{SCHEMA}".{quoted(table.name)}'
    columns = ", ".join(f"{quoted(c.name)} {c.oracle_type}{' NOT NULL' if c.required else ''}" for c in table.columns)
    keys = [f"ALTER TABLE {name} ADD CONSTRAINT {quoted('PK_' + table.name)} "
            f"PRIMARY KEY ({quoted(*table.primary_key)})"]
    if table.clustered_key != table.primary_key:
        keys.append(f"ALTER TABLE {name} ADD CONSTRAINT {quoted('AK_' + table.name)} "
                    f"UNIQUE ({quoted(*table.clustered_key)})")
    keys += [f"ALTER TABLE {name} ADD CONSTRAINT {quoted(f'FK_{table.name}_{number}')} FOREIGN KEY ({quoted(*key)}) "
             f'REFERENCES "{SCHEMA}".{quoted(parent)} ({quoted(*parent_key)})'
             for number, (key, parent, parent_key) in enumerate(table.foreign_keys, 1)]
    return [f"CREATE TABLE {name} ({columns})", *keys]


def order_by(table: Table) -> str:
    """The clustered key as an ORDER BY: the order Microsoft's file is written in (missing values first)."""
    required = {column.name for column in table.columns if column.required}
    return ", ".join(quoted(key) + ("" if key in required else " NULLS FIRST") for key in table.clustered_key)


def fingerprint(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()                   # A file fingerprint, not a secret


def seed(connection, raw: Path) -> None:
    """Create and load the schema, or leave it alone when its control table already matches Microsoft's files."""
    import oracledb

    cursor = connection.cursor()
    files = [(f"{name}.csv", name) for name in TABLES] + [(SCRIPT, None)]
    wanted = {file: fingerprint(raw / file) for file, _ in files}
    try:
        cursor.execute(f'SELECT file_name, fingerprint FROM "{SCHEMA}".extract_control')
        if dict(cursor.fetchall()) == wanted:
            print(f"{SCHEMA} is already seeded: {len(wanted)} control rows match Microsoft's files")
            return
    except oracledb.DatabaseError:
        pass                                                            # No control table yet: seed from nothing

    defined = tables((raw / SCRIPT).read_text(encoding="utf-8-sig"), raw)
    cursor.execute("SELECT COUNT(*) FROM all_users WHERE username = :1", [SCHEMA])
    if cursor.fetchone()[0]:
        cursor.execute(f'DROP USER "{SCHEMA}" CASCADE')
    cursor.execute(f'CREATE USER "{SCHEMA}" NO AUTHENTICATION')        # A schema, not a login: nobody signs in as it
    cursor.execute(f'ALTER USER "{SCHEMA}" QUOTA UNLIMITED ON DATA')

    statements = {table.name: ddl(table) for table in defined.values()}
    control = []
    for position, table in enumerate(defined.values(), 1):
        cursor.execute(statements[table.name][0])
        lines = (raw / f"{table.name}.csv").read_text(encoding="utf-8").split("\n")[:-1]
        sizes = [oracledb.DB_TYPE_TIMESTAMP if c.oracle_type.startswith("TIMESTAMP") else
                 oracledb.DB_TYPE_NUMBER if c.scale is not None else
                 int(re.search(r"\d+", c.oracle_type).group()) for c in table.columns]
        insert = (f'INSERT INTO "{SCHEMA}".{quoted(table.name)} '
                  f"VALUES ({', '.join(f':{n}' for n in range(1, len(table.columns) + 1))})")
        for start in range(0, len(lines), BATCH):
            cursor.setinputsizes(*sizes)
            cursor.executemany(insert, [typed(table, line) for line in lines[start:start + BATCH]])
        control.append((position, f"{table.name}.csv", table.name.upper(), order_by(table), len(lines),
                        wanted[f"{table.name}.csv"], None))
        print(f"{table.name:22s} {len(lines):>8,} rows")
    for kind in ("PRIMARY KEY", "UNIQUE", "FOREIGN KEY"):               # Parents get keys before children use them
        for keys in statements.values():
            for statement in keys[1:]:
                if f" {kind} " in statement:
                    cursor.execute(statement)

    cursor.execute(f"""
        CREATE TABLE "{SCHEMA}".extract_control (
            position     NUMBER(3) PRIMARY KEY,
            file_name    VARCHAR2(60) NOT NULL UNIQUE,
            table_name   VARCHAR2(60),
            order_by     VARCHAR2(200),
            row_count    NUMBER(9),
            fingerprint  CHAR(32) NOT NULL,
            body         BLOB
        )""")
    control.append((len(control) + 1, SCRIPT, None, None, None, wanted[SCRIPT], (raw / SCRIPT).read_bytes()))
    cursor.setinputsizes(None, None, None, None, None, None, oracledb.DB_TYPE_BLOB)
    cursor.executemany(f'INSERT INTO "{SCHEMA}".extract_control VALUES (:1, :2, :3, :4, :5, :6, :7)', control)
    connection.commit()
    print(f"{SCHEMA}: {len(defined)} tables, {sum(row[4] or 0 for row in control):,} rows, {len(control)} control rows")


def main() -> None:
    root = Path(__file__).resolve().parents[1]                          # The project folder, so `src` resolves
    sys.path.insert(0, str(root))
    from src.stack import Oracle

    raw = root / "data" / "raw"
    with tempfile.TemporaryDirectory() as fetched:
        if not all((raw / file).exists() for file in [f"{name}.csv" for name in TABLES] + [SCRIPT]):
            raw = Path(fetched)                                         # Not landed yet: read the pinned commit
            for file in [f"{name}.csv" for name in TABLES] + [SCRIPT]:
                urllib.request.urlretrieve(f"{REPO}/{file}", raw / file)
        source = Oracle(root / "platform" / ".env")
        try:
            seed(source.connection, raw)
        finally:
            source.close()


if __name__ == "__main__":
    main()
