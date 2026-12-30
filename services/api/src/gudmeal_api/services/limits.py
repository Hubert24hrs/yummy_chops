"""The limits the team sets for running orders (domain/operations.py). Every step of an order reads them, so they are kept
for some seconds; a change counts everywhere once that time is over."""

from __future__ import annotations

import time
from typing import Any

from ..domain.operations import OperationsConfig, with_defaults
from ..errors import VersionConflict
from ..ledger.audit import AuditLog, what_changed
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, require

OPERATIONS_PATH = "platform_configuration/operations"  # the document Repositories.get_operations_config reads


class OperationsLimits:
    def __init__(
        self,
        repos: Repositories,
        audit: AuditLog,
        *,
        accept_seconds: int,
        call_lead_minutes: int,
        keep_seconds: float = 30,
    ) -> None:
        self.repos = repos
        self.audit = audit
        self._own = {"accept_seconds": accept_seconds, "call_lead_minutes": call_lead_minutes}
        self._keep = keep_seconds
        self._kept: tuple[float, OperationsConfig] | None = None

    async def get(self) -> OperationsConfig:
        """The limits that count now, without gaps."""
        if self._kept is not None and time.monotonic() - self._kept[0] < self._keep:
            return self._kept[1]
        cfg = (await self.repos.get_operations_config()).filled(**self._own)
        self._kept = (time.monotonic(), cfg)
        return cfg

    async def document(self, principal: Principal) -> dict[str, Any]:
        require(principal, Permission.CONFIG_READ)
        return self._shown(await self.repos.get_operations_config())

    async def save(self, principal: Principal, data: OperationsConfig) -> dict[str, Any]:
        """Publish new limits. The page sends back the version it loaded, so that nobody undoes a colleague's change."""
        require(principal, Permission.CONFIG_WRITE)

        async def fn(tx: Transaction) -> tuple[OperationsConfig, OperationsConfig]:
            doc = await tx.get(OPERATIONS_PATH)
            current = OperationsConfig.model_validate(doc) if doc else OperationsConfig()
            if data.version != current.version:
                raise VersionConflict(
                    "Someone else changed these settings. Load them again.",
                    details={"your_version": data.version, "current_version": current.version},
                )
            new = data.model_copy(update={"version": current.version + 1})
            tx.set(OPERATIONS_PATH, to_doc(new))
            return current, new

        before, new = await self.repos.store.run_transaction(fn)
        self._kept = None
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="config.operations_published",
            resource_type="config",
            resource_id="operations",
            details={
                "from_version": new.version - 1,
                "to_version": new.version,
                "changes": what_changed(before.filled(**self._own), new.filled(**self._own)),
                "config": new.model_dump(mode="json"),
            },
        )
        return self._shown(new)

    def _shown(self, saved: OperationsConfig) -> dict[str, Any]:
        return with_defaults(saved, saved.filled(**self._own))
