-- ─────────────────────────────────────────────────────────────────────────────
-- AdventureWorks · the warehouse in Snowflake
-- Run once in a Snowsight worksheet as ACCOUNTADMIN (Run All). Safe to run again: nothing is replaced.
-- Before running, put the public key of the notebook's key pair in the last statement (platform/README.md, step 2).
-- ─────────────────────────────────────────────────────────────────────────────
USE ROLE ACCOUNTADMIN;

-- ── Compute: the smallest warehouse; it suspends after 60 idle seconds and resumes by itself
CREATE WAREHOUSE IF NOT EXISTS AW_WH
    WAREHOUSE_SIZE      = 'XSMALL'
    AUTO_SUSPEND        = 60
    AUTO_RESUME         = TRUE
    INITIALLY_SUSPENDED = TRUE
    COMMENT             = 'AdventureWorks notebooks: load the layers and count them back';

-- ── Storage: one schema per layer, as the notebooks name them
CREATE DATABASE IF NOT EXISTS ADVENTUREWORKS
    COMMENT = 'AdventureWorks production planning: every layer the notebooks put back';
CREATE SCHEMA IF NOT EXISTS ADVENTUREWORKS.STAGING
    COMMENT = 'Layer 1 · Raw: the 14 source tables as delivered, 1:1';
CREATE SCHEMA IF NOT EXISTS ADVENTUREWORKS.TRANSFORM
    COMMENT = 'Layer 2 · Clean: typed tables, keys conformed';
CREATE SCHEMA IF NOT EXISTS ADVENTUREWORKS.PRESENTATION
    COMMENT = 'Layer 3 · Business: the snowflake-schema model and the KPI tables';
CREATE SCHEMA IF NOT EXISTS ADVENTUREWORKS.CATALOG
    COMMENT = 'Evidence, descriptions and tags from every step of Notebook 03';
CREATE SCHEMA IF NOT EXISTS ADVENTUREWORKS.FORECAST
    COMMENT = 'Predictions (Notebook 08) and the dated make-and-buy plan (Notebook 09)';

-- ── Access: one role that may use the warehouse and create tables in these five schemas, nothing else
CREATE ROLE IF NOT EXISTS AW_ETL
    COMMENT = 'Loads and reads the AdventureWorks layers';
GRANT USAGE ON WAREHOUSE AW_WH TO ROLE AW_ETL;
GRANT USAGE ON DATABASE ADVENTUREWORKS TO ROLE AW_ETL;
GRANT USAGE, CREATE TABLE ON SCHEMA ADVENTUREWORKS.STAGING      TO ROLE AW_ETL;
GRANT USAGE, CREATE TABLE ON SCHEMA ADVENTUREWORKS.TRANSFORM    TO ROLE AW_ETL;
GRANT USAGE, CREATE TABLE ON SCHEMA ADVENTUREWORKS.PRESENTATION TO ROLE AW_ETL;
GRANT USAGE, CREATE TABLE ON SCHEMA ADVENTUREWORKS.CATALOG      TO ROLE AW_ETL;
GRANT USAGE, CREATE TABLE ON SCHEMA ADVENTUREWORKS.FORECAST     TO ROLE AW_ETL;
GRANT ROLE AW_ETL TO ROLE SYSADMIN;                      -- Administrators see what the notebooks load

-- ── Login: a service user for the notebooks. It has no password; it signs in with a key pair
CREATE USER IF NOT EXISTS AW_NOTEBOOK
    TYPE              = SERVICE
    DEFAULT_ROLE      = AW_ETL
    DEFAULT_WAREHOUSE = AW_WH
    DEFAULT_NAMESPACE = ADVENTUREWORKS
    COMMENT           = 'The AdventureWorks notebooks';
GRANT ROLE AW_ETL TO USER AW_NOTEBOOK;
ALTER USER AW_NOTEBOOK SET RSA_PUBLIC_KEY = '<the public key: one line, without its BEGIN and END lines>';
