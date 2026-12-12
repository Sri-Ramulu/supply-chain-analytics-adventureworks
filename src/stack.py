"""AdventureWorks on its stack: Oracle keeps the sources, Snowflake keeps the warehouse, the notebook is the workbench.

    Stack(lake)
        .bring()             Oracle's 14 tables → data/raw, in Microsoft's own file layout          (Notebook 03)
        .bring(*layers)      Snowflake's layers → the local warehouse, when missing or different    (Notebooks 04, 05)
        .put_back(*layers)   the local warehouse's layers → Snowflake
        .count_back(*layers) Snowflake counts rows and control totals; the notebook holds them to its own

Settings live outside the notebooks: platform/.env (Oracle) and ~/.snowflake/connections.toml (Snowflake).
"""
from __future__ import annotations

import hashlib
import math
import tempfile
from collections.abc import Iterator, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd

SOURCE = "ADVENTUREWORKS"                               # Oracle schema holding Microsoft's 14 tables
WAREHOUSE_TYPES: dict[str, str] = {
    # DuckDB (the workbench)   Snowflake (the warehouse)
    "BOOLEAN":                 "BOOLEAN",
    "TINYINT":                 "NUMBER(38,0)",
    "SMALLINT":                "NUMBER(38,0)",
    "INTEGER":                 "NUMBER(38,0)",
    "BIGINT":                  "NUMBER(38,0)",
    "HUGEINT":                 "NUMBER(38,0)",
    "FLOAT":                   "FLOAT",
    "DOUBLE":                  "FLOAT",
    "VARCHAR":                 "VARCHAR",
    "DATE":                    "DATE",
    "TIMESTAMP":               "TIMESTAMP_NTZ",
}


def as_delivered(value: object, scale: int | None) -> str:
    """One field as Microsoft's files write it: fixed decimals with no zero before the point, milliseconds on every
    date and time, nothing at all for a missing value."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d %H:%M:%S}.{value.microsecond // 1000:03d}"
    if isinstance(value, str):
        return value
    if not scale:
        return str(int(value))
    text = f"{Decimal(str(value)):.{scale}f}"
    return text.replace("0.", ".", 1) if text.startswith(("0.", "-0.")) else text


def fingerprint(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()   # A file fingerprint, not a secret


def warehouse_type(duckdb_type: str) -> str:
    """The Snowflake type that holds a DuckDB type without changing a value."""
    if duckdb_type.startswith("DECIMAL("):
        return duckdb_type.replace("DECIMAL", "NUMBER")
    if duckdb_type not in WAREHOUSE_TYPES:
        raise TypeError(f"{duckdb_type} has no place in the warehouse yet")
    return WAREHOUSE_TYPES[duckdb_type]


def control_total(column: str, duckdb_type: str, warehouse: bool = False) -> str:
    """One control total per column, the same text in DuckDB and Snowflake except for text: numbers add up, true
    values are counted, dates and times add up as days or seconds since 1970, and text adds up as the first eight
    digits of each value's MD5, read as a number in each one's own SQL, so a changed letter changes the total."""
    name = f'"{column.upper()}"'
    if duckdb_type == "BOOLEAN":
        return f"SUM(CAST({name} AS INTEGER))"
    if duckdb_type == "DATE":
        return f"SUM(DATEDIFF('day', CAST('1970-01-01' AS DATE), {name}))"
    if duckdb_type == "TIMESTAMP":
        return f"SUM(DATEDIFF('second', CAST('1970-01-01' AS TIMESTAMP), {name}))"
    if duckdb_type == "VARCHAR":
        digits = f"SUBSTR(MD5({name}), 1, 8)"
        return f"SUM(TO_NUMBER({digits}, 'XXXXXXXX'))" if warehouse else f"SUM(CAST('0x' || {digits} AS BIGINT))"
    return f"SUM({name})"


def count_query(layer: str, tables: dict[str, list[tuple[str, str]]], warehouse: bool = False) -> str:
    """One statement that counts a layer: per table its name, its rows and its control totals (as text, | between
    them, so every table fits the same three columns). Written for DuckDB, or with warehouse=True for Snowflake."""
    def counted(table: str, columns: list[tuple[str, str]]) -> str:
        totals = " || '|' || ".join(f"COALESCE(CAST({control_total(column, kind, warehouse)} AS VARCHAR), '')"
                                    for column, kind in columns)
        return f"SELECT '{table}', COUNT(*), {totals} FROM \"{layer.upper()}\".\"{table.upper()}\""
    return "\nUNION ALL ".join(counted(table, columns) for table, columns in tables.items())


def same(here: str, there: str, duckdb_type: str) -> bool:
    """Do two control totals agree? Whole numbers and decimals exactly, floating-point sums to 9 significant digits."""
    if not here or not there:
        return here == there
    if duckdb_type in ("FLOAT", "DOUBLE"):
        return math.isclose(float(here), float(there), rel_tol=1e-9, abs_tol=1e-12)
    return Decimal(here) == Decimal(there)


class Oracle:
    """The source system: an Oracle Autonomous Database on OCI holding Microsoft's 14 tables with their keys."""

    def __init__(self, settings: Path = Path("platform/.env")) -> None:
        import oracledb                                 # Imported here: only a notebook that reaches Oracle needs it

        settings = Path(settings)
        kept = settings.read_text(encoding="utf-8").splitlines() if settings.exists() else []
        keys = dict(line.split("=", 1) for line in kept if "=" in line and not line.startswith("#"))
        missing = [key for key in ("ORACLE_USER", "ORACLE_PASSWORD", "ORACLE_DSN") if not keys.get(key)]
        if missing:
            raise FileNotFoundError(f"{settings} holds no {', '.join(missing)} yet. Open platform/connect.ipynb and "
                                    "run it once: it asks for the database password and writes this file.")
        oracledb.defaults.fetch_decimals = True         # Money arrives as exact decimals, never as floats
        oracledb.defaults.fetch_lobs = False            # The install script arrives as bytes
        try:
            self.connection = oracledb.connect(user=keys["ORACLE_USER"], password=keys["ORACLE_PASSWORD"],
                                               dsn=keys["ORACLE_DSN"])
        except oracledb.Error as error:
            if "ORA-01017" in str(error):               # The database answered: it is the sign-in it turns down
                raise PermissionError(
                    f"Oracle did not accept the user name and password in {settings}. Run platform/connect.ipynb "
                    "again: its first cell asks for the password once more.") from error
            raise RuntimeError(
                "Oracle cannot be reached. An Always Free database stops after 7 idle days: start the database in the "
                "Oracle Cloud console. It also answers only to addresses on its access list: add this computer's IP "
                "address there (platform/README.md shows both).") from error

    def control(self) -> list[tuple[str, str | None, str | None, int | None, str]]:
        """Per file: name, table, clustered-key order, rows and MD5, as the seed recorded them."""
        cursor = self.connection.cursor()
        cursor.execute("SELECT file_name, table_name, order_by, row_count, fingerprint "
                       f'FROM "{SOURCE}".extract_control ORDER BY position')
        return cursor.fetchall()

    def count(self, table: str) -> int:
        cursor = self.connection.cursor()
        cursor.execute(f'SELECT COUNT(*) FROM "{SOURCE}"."{table}"')
        return int(cursor.fetchone()[0])                # The driver counts in decimals once exact ones are asked for

    def rows(self, table: str, order_by: str) -> tuple[list[int | None], Iterator[tuple]]:
        """A table's rows in file order, with each column's number of decimals (None for text and timestamps)."""
        import oracledb

        cursor = self.connection.cursor()
        cursor.arraysize = 10_000                       # Rows per round trip
        cursor.execute(f'SELECT * FROM "{SOURCE}"."{table}" ORDER BY {order_by}')
        scales = [column.scale if column.type_code is oracledb.DB_TYPE_NUMBER else None
                  for column in cursor.description]
        return scales, cursor

    def script(self, file: str) -> bytes:
        cursor = self.connection.cursor()
        cursor.execute(f'SELECT body FROM "{SOURCE}".extract_control WHERE file_name = :1', [file])
        return cursor.fetchone()[0]

    def close(self) -> None:
        self.connection.close()


class Snowflake:
    """The warehouse: database ADVENTUREWORKS in Snowflake, one schema per layer, upper-case names."""

    def __init__(self, connection: str = "adventureworks") -> None:
        import snowflake.connector                      # Imported here: only a notebook that reaches Snowflake needs it

        settings = Path.home() / ".snowflake" / "connections.toml"
        if not settings.exists():
            raise FileNotFoundError(f"{settings} is missing. Open platform/connect.ipynb and run it once: it writes "
                                    f"the connection named {connection}.")
        try:
            self.connection = snowflake.connector.connect(      # No query here outlives the notebook, so the choice
                connection_name=connection,                     # the connector would warn about is made: sign out
                enable_server_session_keep_alive_auto_detection=False)
        except snowflake.connector.errors.Error as error:
            raise RuntimeError(
                f"Snowflake did not accept the connection {connection}: {str(error).splitlines()[0]} "
                "A trial account closes when its 30 days or its credits run out (platform/README.md).") from error
        self.connection.arrow_number_to_decimal = True   # Decimals come back exact, never by way of a float
        self.run("ALTER SESSION SET TIMEZONE = 'UTC'")   # Times go in and come out as written, never shifted

    def run(self, sql: str) -> list[tuple]:
        return self.connection.cursor().execute(sql).fetchall()

    def load(self, layer: str, table: str, columns: list[tuple[str, str]], comment: str | None, parquet: Path) -> None:
        """Replace one table with a Parquet file's rows. Every column carries its original name and DuckDB type as a
        comment, so a layer can be brought back exactly; the table carries its catalog description."""
        schema, name = layer.upper(), table.upper()
        defined = ", ".join(f'"{column.upper()}" {warehouse_type(kind)} COMMENT \'{column} · {kind}\''
                            for column, kind in columns)
        described = f" COMMENT = '{comment.replace(chr(39), chr(39) * 2)}'" if comment else ""
        self.run(f'CREATE OR REPLACE TABLE "{schema}"."{name}" ({defined}){described}')
        self.run(f"PUT 'file://{parquet}' @{schema}.%{name} AUTO_COMPRESS = FALSE OVERWRITE = TRUE")
        self.run(f'COPY INTO "{schema}"."{name}" FROM @{schema}.%{name} '       # Without the logical type, a time in
                 "FILE_FORMAT = (TYPE = PARQUET USE_LOGICAL_TYPE = TRUE) "      # the file is read as a bare number
                 "MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE PURGE = TRUE")

    def columns(self, layer: str, table: str) -> list[tuple[str, str]]:
        """Each column's original name and DuckDB type, read back from its comment."""
        noted = self.run("SELECT comment FROM information_schema.columns "
                         f"WHERE table_schema = '{layer.upper()}' AND table_name = '{table.upper()}' "
                         "ORDER BY ordinal_position")
        return [tuple(comment.split(" · ")) for (comment,) in noted]

    def fetch(self, layer: str, table: str) -> object:
        cursor = self.connection.cursor().execute(f'SELECT * FROM "{layer.upper()}"."{table.upper()}"')
        return cursor.fetch_arrow_all(force_return_table=True)

    def close(self) -> None:
        self.connection.close()


class Stack:
    """The three verbs. Each takes whole layers by name and, by keyword, the tables of a layer that one notebook
    writes or reads:  put_back("staging", "transform")  ·  put_back(forecast=("work_order", "steps")).
    Adapters are made on first use, so a notebook connects only to what it calls."""

    def __init__(self, lake, source: Oracle | None = None, warehouse: Snowflake | None = None) -> None:
        self.lake = lake
        self._source, self._warehouse = source, warehouse

    @property
    def source(self) -> Oracle:
        if self._source is None:
            self._source = Oracle(self.lake.raw.parents[1] / "platform" / ".env")
        return self._source

    @property
    def warehouse(self) -> Snowflake:
        if self._warehouse is None:
            self._warehouse = Snowflake()
        return self._warehouse

    # --- bring ---
    def bring(self, *layers: str, **tables: Sequence[str]) -> pd.DataFrame:
        """With nothing named: land the source's files in data/raw. A file whose fingerprint already equals the
        source's is kept; any other is extracted again, in the order of its clustered key, and must then carry the
        source's fingerprint.
        With layers or tables named: make the local warehouse hold them as Snowflake does. What already agrees in
        rows and control totals is kept; anything else is fetched, under its original column names and types."""
        if layers or tables:
            scope = {**dict.fromkeys(layers), **tables}
            compared = {layer: self._compare(layer, only) for layer, only in scope.items()}
            for layer, only in scope.items():
                if compared[layer][0]:
                    self._fetch(layer, only)
                    compared[layer] = self._compare(layer, only)
            return self._table(compared, "Brought")
        landed = []
        for file, table, order_by, _, recorded in self.source.control():
            path = self.lake.raw / file
            if not (path.exists() and fingerprint(path) == recorded):
                if table is None:
                    content = self.source.script(file)
                else:
                    scales, rows = self.source.rows(table, order_by)
                    content = "".join("\t".join(as_delivered(value, scale) for value, scale in zip(row, scales)) + "\n"
                                      for row in rows).encode("utf-8")
                path.unlink(missing_ok=True)            # A landed file is read-only: replace it, never edit it
                path.write_bytes(content)
                if fingerprint(path) != recorded:
                    raise RuntimeError(f"{file} was extracted, but it is not the file the source recorded: its "
                                       f"fingerprint is {fingerprint(path)}, the source's is {recorded}.")
            if table is not None:
                landed.append((f"{SOURCE}.{table}", self.source.count(table), file,
                               path.read_bytes().count(b"\n"), "✅"))
        return pd.DataFrame(landed, columns=["Source Table", "Rows in Oracle", "File Landed", "Rows Landed", "Intact"])

    def _fetch(self, layer: str, only: Sequence[str] | None) -> None:
        """Replace local tables with Snowflake's, each column back under its own name and type."""
        con = self.lake.con
        con.execute(f'CREATE SCHEMA IF NOT EXISTS "{layer}"')
        for table in self._held(layer, only):
            columns = self.warehouse.columns(layer, table)
            brought = self.warehouse.fetch(layer, table)     # noqa: F841 - DuckDB reads this variable by its name
            select = ", ".join(f'CAST("{column.upper()}" AS {kind}) AS "{column}"' for column, kind in columns)
            con.execute(f'CREATE OR REPLACE TABLE "{layer}"."{table}" AS SELECT {select} FROM brought')

    # --- put back ---
    def put_back(self, *layers: str, **tables: Sequence[str]) -> None:
        """Replace in Snowflake what the notebook holds: every table of a layer named whole (for layer 1 every view),
        after which Snowflake keeps no table the notebook no longer builds; or only the tables named by keyword.
        Nothing is loaded unless every column has a place in the warehouse."""
        scope = {**dict.fromkeys(layers), **tables}
        plan = []
        for layer, only in scope.items():
            local = self._local(layer, only)
            if only is None and not local:              # Mirroring nothing would empty the layer in the store
                raise RuntimeError(f"{layer} holds nothing in the notebook: build it first")
            for name in only or ():
                if name not in local:
                    raise RuntimeError(f"{layer}.{name} is not in the notebook's warehouse")
            plan += [(layer, table, columns, comment) for table, (columns, comment) in local.items()]
        for layer, table, columns, _ in plan:
            for column, kind in columns:
                if not (kind in WAREHOUSE_TYPES or kind.startswith("DECIMAL(")):
                    raise TypeError(f"{layer}.{table}.{column}: {kind} has no place in the warehouse yet")
        with tempfile.TemporaryDirectory() as folder:
            for layer, table, columns, comment in plan:
                parquet = Path(folder) / f"{layer}.{table}.parquet"
                select = ", ".join(f'CAST("{column}" AS DECIMAL(38,0)) AS "{column}"' if kind == "HUGEINT" else
                                   f'"{column}"' for column, kind in columns)   # Parquet has no 128-bit whole number
                self.lake.con.execute(f"COPY (SELECT {select} FROM \"{layer}\".\"{table}\") TO '{parquet}' "
                                      "(FORMAT parquet)")
                self.warehouse.load(layer, table, columns, comment, parquet)
        for layer in layers:                            # A layer named whole is mirrored, not only added to
            built = {table.lower() for table in self._local(layer)}
            for table in self._held(layer):
                if table not in built:
                    self.warehouse.run(f'DROP TABLE "{layer.upper()}"."{table.upper()}"')

    # --- count back ---
    def count_back(self, *layers: str, **tables: Sequence[str]) -> pd.DataFrame:
        """Snowflake counts what was put back: rows and one control total per column, by the same statement the
        notebook runs on its own copy. Any difference stops the notebook and names the table and column."""
        scope = {**dict.fromkeys(layers), **tables}
        return self._table({layer: self._compare(layer, only) for layer, only in scope.items()}, "Counted Back")

    def _table(self, compared: dict[str, tuple[list[str], int, int, int]], verb: str) -> pd.DataFrame:
        """One line per layer, shown only when nothing differs."""
        differences = [difference for found, *_ in compared.values() for difference in found]
        if differences:
            raise RuntimeError("Snowflake and the notebook do not hold the same:\n  " + "\n  ".join(differences))
        counted = []
        for layer, (_, tables, rows, totals) in compared.items():
            position = self.lake.layers.index(layer) + 1 if layer in self.lake.layers else None
            counted.append((f"{position} · {layer.title()}" if position else layer.title(), layer.upper(), tables,
                            rows, f"{totals:,} of {totals:,}", "✅"))
        return pd.DataFrame(counted, columns=["Layer", "Snowflake Schema", "Tables", "Rows", "Control Totals", verb])

    def _local(self, layer: str,
               only: Sequence[str] | None = None) -> dict[str, tuple[list[tuple[str, str]], str | None]]:
        """The notebook's own objects in a layer: {name: ([(column, DuckDB type)], catalog description)}."""
        con = self.lake.con
        objects = con.execute("""
            SELECT table_name, comment FROM duckdb_tables() WHERE schema_name = $1
            UNION ALL SELECT view_name, comment FROM duckdb_views() WHERE schema_name = $1 AND NOT internal
            ORDER BY 1""", [layer]).fetchall()
        columns = con.execute("SELECT table_name, column_name, data_type FROM duckdb_columns() "
                              "WHERE schema_name = $1 ORDER BY table_name, column_index", [layer]).fetchall()
        return {name: ([(column, kind) for table, column, kind in columns if table == name], comment)
                for name, comment in objects if only is None or name in only}

    def _held(self, layer: str, only: Sequence[str] | None = None) -> list[str]:
        """The tables Snowflake holds in a layer, by their lower-case names."""
        held = self.warehouse.run(f"SELECT table_name FROM information_schema.tables "
                                  f"WHERE table_schema = '{layer.upper()}' ORDER BY table_name")
        return [name.lower() for (name,) in held if only is None or name.lower() in only]

    def _compare(self, layer: str, only: Sequence[str] | None) -> tuple[list[str], int, int, int]:
        """A layer in the notebook against the same layer in Snowflake: every difference (a table on one side only,
        rows, a control total), then the number of tables, rows and control totals compared."""
        local, held = self._local(layer, only), self._held(layer, only)
        names = {name.lower(): name for name in local}
        found = [f"{layer}.{names[name]}: in the notebook, not in Snowflake" for name in names if name not in held]
        found += [f"{layer}.{name}: in Snowflake, not in the notebook" for name in held if name not in names]
        found += [f"{layer}.{name}: named, but in neither place" for name in only or () if name not in names
                  and name not in held]
        both = {names[name]: local[names[name]][0] for name in names if name in held}
        if not both:
            return found, 0, 0, 0
        here = {table: (rows, totals)
                for table, rows, totals in self.lake.con.execute(count_query(layer, both)).fetchall()}
        there = {table: (rows, totals)
                 for table, rows, totals in self.warehouse.run(count_query(layer, both, warehouse=True))}
        for table, columns in both.items():
            (ours, our_totals), (theirs, their_totals) = here[table], there[table]
            if ours != theirs:
                found.append(f"{layer}.{table}: {ours:,} rows in the notebook, {theirs:,} in Snowflake")
            found += [f"{layer}.{table}.{column}: control total {a or 'none'} in the notebook, "
                      f"{b or 'none'} in Snowflake"
                      for (column, kind), a, b in zip(columns, our_totals.split("|"), their_totals.split("|"))
                      if not same(a, b, kind)]
        return (found, len(both), sum(rows for rows, _ in there.values()),
                sum(len(columns) for columns in both.values()))

    def close(self) -> None:
        for adapter in (self._source, self._warehouse):
            if adapter is not None:
                adapter.close()
        self._source = self._warehouse = None
