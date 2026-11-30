"""drop ai gateway — the AI gateway's tables, key-set triggers, keys and setting

The AI gateway is no longer part of Ertir, so its side of the control plane goes:

- the key-set triggers (on ``api_key``, ``user_account`` and ``ai_gateway_developer``) and the
  function they call, first: they write to ``ai_gateway_state``, so an account disabled after
  the table is gone would otherwise fail;
- the API keys that opened only a gateway (``api_key.kind`` ``gateway`` and ``gateway_service``),
  then the ``kind`` column itself. The keys go before the column: without it, every key left in
  the table opens the management API;
- the stored value of the ``ai_gateway.request_retention_days`` setting, which no longer exists;
- the eight ``ai_gateway_*`` tables and everything they held: request records, daily usage, the
  request archive, instances, configs, the fingerprint catalog, credential profiles and state.

The data does not come back. The downgrade restores the schema as ``0027`` left it, empty, by
replaying the upgrades of ``0020`` to ``0027``, which are frozen. Every API key it finds becomes
``personal``.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0028_drop_ai_gateway"
down_revision: str | None = "0027_ai_gateway_shadow_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Trigger → the table it is on, as ``0021_ai_gateway_key_set`` created them.
_TRIGGERS = {
    "ai_gateway_key_inserted": "api_key",
    "ai_gateway_key_deleted": "api_key",
    "ai_gateway_key_updated": "api_key",
    "ai_gateway_owner_enabled_changed": "user_account",
    "ai_gateway_profile_changed": "ai_gateway_developer",
}
_BUMP = "ai_gateway_key_set_changed"

_TABLES = (
    "ai_gateway_request_archive",
    "ai_gateway_state",
    "ai_gateway_developer",
    "ai_gateway_fingerprint",
    "ai_gateway_config",
    "ai_gateway_instance",
    "ai_gateway_daily_usage",
    "ai_gateway_request",
)

#: The revisions the downgrade replays, in order.
_REPLAYED = (
    "0020_ai_gateway",
    "0021_ai_gateway_key_set",
    "0022_ai_gateway_catalog_stats",
    "0023_ai_gateway_router",
    "0024_ai_gateway_shadows",
    "0025_ai_gateway_retention",
    "0026_ai_gateway_shadow_agreement",
    "0027_ai_gateway_shadow_model",
)


def upgrade() -> None:
    for name, table in _TRIGGERS.items():
        op.execute(f"DROP TRIGGER {name} ON {table}")
    op.execute(f"DROP FUNCTION {_BUMP}()")
    op.execute("DELETE FROM api_key WHERE kind <> 'personal'")
    op.drop_column("api_key", "kind")
    op.execute("DELETE FROM platform_setting WHERE key = 'ai_gateway.request_retention_days'")
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    here = Path(__file__).resolve().parent
    for name in _REPLAYED:
        spec = importlib.util.spec_from_file_location(f"_replayed_{name}", here / f"{name}.py")
        assert spec is not None and spec.loader is not None, name
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.upgrade()
