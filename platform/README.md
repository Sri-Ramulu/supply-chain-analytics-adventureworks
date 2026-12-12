# AdventureWorks · The Stack Around the Notebooks

Oracle keeps the sources, the notebooks do the work, Snowflake keeps the warehouse.

| Where | What it holds | Written by |
|---|---|---|
| Oracle Autonomous Database on OCI · schema `ADVENTUREWORKS` | Microsoft's 14 tables with their primary, unique and foreign keys, and `EXTRACT_CONTROL`: per table its key order, row count and MD5 | `platform/oracle_seed.py`, once |
| The notebooks · `data/raw/` and `data/warehouse/adventureworks.duckdb` | The 14 extracts, and every layer while it is built (DuckDB) | Notebooks 01 to 05 |
| Snowflake · database `ADVENTUREWORKS` | `STAGING` · `TRANSFORM` · `PRESENTATION` · `CATALOG` · `FORECAST`: every layer the notebooks put back | Notebooks 01 to 05 |

## Three verbs · `src/stack.py`

| Verb | What it does | What stops it |
|---|---|---|
| `bring()` | Writes each Oracle table to `data/raw/` in Microsoft's own file layout, in the order of its clustered key. A file whose MD5 already equals Oracle's is kept. | A landed file that is not the one Oracle recorded |
| `put_back(…)` | Loads each table into Snowflake as Parquet (`PUT`, then `COPY INTO`). Names go in upper case; each column's comment keeps its original name and type. | A column type with no place in Snowflake, before anything is loaded |
| `count_back(…)` | Snowflake counts the rows and one control total per column; the notebook runs the same statement on its own copy. | Any difference, named by table and column |
| `bring("presentation", …)` | Notebooks 02 to 05 fetch what they read from Snowflake when the local warehouse lacks it or differs. | The same comparison as `count_back` |

## Bring-up, once per account and computer

1. **Oracle.** In the Oracle Cloud console, create an Autonomous Database: Always Free, transaction processing, secure access from your IP address only (access control list), mutual TLS not required. Open **Database connection**, choose TLS and copy the connection string.
2. **Key pair for Snowflake.** The private key stays in your home folder; the last command prints the public key for step 3.
   ```bash
   mkdir -p ~/.snowflake && chmod 700 ~/.snowflake
   openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -nocrypt -out ~/.snowflake/adventureworks_rsa_key.p8
   chmod 600 ~/.snowflake/adventureworks_rsa_key.p8
   openssl rsa -in ~/.snowflake/adventureworks_rsa_key.p8 -pubout
   ```
3. **Snowflake.** Put the public key (one line, without its BEGIN and END lines) into the last statement of `platform/snowflake_setup.sql`, and run the file in a worksheet as ACCOUNTADMIN.
4. **Connect and seed.** `pip install oracledb snowflake-connector-python`, then run `platform/connect.ipynb`: it asks for the connection string, the Oracle password (never shown) and the Snowflake account identifier, and checks that both answer. Then `python platform/oracle_seed.py` loads 14 tables, 310,232 rows and 15 control rows.
5. **Run** Notebooks 01 to 05, in that order.

## What stops by itself

| What | When | To start it again |
|---|---|---|
| The Oracle database | After 7 days without use; an Always Free database stopped for 90 days is deleted | Oracle Cloud console → the database → **Start** |
| Oracle's access list | When this computer's IP address changes | Console → the database → **Network** → access control list → add the new address |
| The Snowflake warehouse `AW_WH` | After 60 idle seconds | Nothing to do: it resumes on the next query |
| A Snowflake trial account | After 30 days, or when its credits are used | Add a payment method; or run `snowflake_setup.sql` in a new trial, add its account identifier to `~/.snowflake/connections.toml`, and run Notebooks 01 to 05 |

**Cost:** $0. The database is Always Free, and the trial's credits cover an extra-small warehouse that suspends after a minute.

## Simplified here

| Here | In production |
|---|---|
| The notebooks sign in to Oracle as `ADMIN` | A read-only account that can select the 14 tables and nothing else |
| A whole table is extracted when its file is missing or not intact | Incremental extracts by modified date |
| One person's key pair and password file | A secrets manager, and a network path that needs no public access list |
