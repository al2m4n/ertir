# The name change: TheYgent is now Ertir

Ertir is the new name of TheYgent. It is the same project: the same code, the same maintainer and the same license ([Sustainable Use License](https://github.com/al2m4n/ertir/blob/main/LICENSE.md)). Version 2.0.0 was the first release under the new name, and version 4.0.0 renamed the technical names as well.

## What changed in version 2.0.0

- **The name.** The app, these docs and the website say Ertir.
- **The website and docs addresses.** The website is [ertir.dev](https://ertir.dev) and the docs are at [docs.ertir.dev](https://docs.ertir.dev). Links to `theygent.ai` and `docs.theygent.ai` redirect to the matching page on the new addresses.
- **The GitHub repository.** It is [github.com/al2m4n/ertir](https://github.com/al2m4n/ertir). GitHub redirects the old `al2m4n/TheYgent` URLs, so existing clones, issues and pull requests keep working.

## What changed in version 4.0.0

Every technical name now says Ertir. The old names are not read any more, so an install upgraded from version 3 needs the steps below.

| What | Before 4.0.0 | From 4.0.0 |
|------|--------------|------------|
| Environment variables | `THEYGENT_*` | `ERTIR_*` (see [environment variables](reference/environment.md)) |
| Data folder | `~/.theygent` | `~/.ertir` |
| Webhook signature header | `X-TheYgent-Signature` | `X-Ertir-Signature` |
| Session and API key prefixes | `tys_…`, `tyk_…` | `ers_…`, `erk_…` |
| MCP server command and env var | `theygent-mcp`, `THEYGENT_API_KEY` | `ertir-mcp`, `ERTIR_API_KEY` |
| Default Postgres user and database | `theygent` | `ertir` |
| Docker Compose project, Kubernetes namespace, images | `theygent` | `ertir` |
| Python packages and modules, npm packages | `theygent…`, `@theygent/…` | `ertir…`, `@ertir/…` |

## Upgrading from version 3

1. **Finish or cancel durable runs** that are waiting or in progress. Durable runs are recovered by name after a restart, and the names changed.
2. **Rename your environment variables.** In a `.env` file:

    ```bash
    sed -i.bak 's/^THEYGENT_/ERTIR_/' .env
    ```

3. **Move the data folder**, which holds the model registry, downloaded weights and local credentials:

    ```bash
    mv ~/.theygent ~/.ertir
    ```

4. **Keep pointing at your database.** An existing database keeps its old user and database name. Keep your current `DATABASE_URL`, or rename the user and database in Postgres to match the new default.
    - With `make up`, the dev database container and volume are now `ertir-pg` and `ertir-pgdata`. To keep using the old ones, set `PG_CONTAINER=theygent-pg PG_VOLUME=theygent-pgdata`.
    - With Docker Compose, the project is now `ertir`, so its volumes are new and start empty. Copy the old `theygent_*` volumes into the `ertir_*` ones before starting the stack.
5. **Sign in again and create new API keys.** Session tokens and API keys from version 3 stop working. Update every script and coding-agent setup that uses a key.
6. **Update webhook senders** to sign with the `X-Ertir-Signature` header.
7. **Re-add the MCP server** in your coding agents with the `ertir-mcp` command and `ERTIR_API_KEY` (see [coding agents](coding-agents/index.md)).

## What stays the same

Your agents, versions, runs, conversations, models, credentials and settings carry over once the steps above are done. Saved agents keep their content hashes.
