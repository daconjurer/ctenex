The database schema
====================

There are 2 Postgres schemas: `metadata` and `book`.

- **Metadata** holds the configuration: the contracts the exchange lists, and the countries, units and currencies they refer to.

- **Book** holds the exchange's journal: `commands`, every accepted command with the version of the matching rules that applied it, and `orders` and `trades`, what those commands did.
  See the [architecture](./architecture.md), and its section on the command journal.

The `history` schema, meant to offload old orders out of `book`, was dropped in migration 0006; moving old rows out of `book` is an open question (VS-297).

![Database schema](./assets/schema.png)
