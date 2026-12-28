"""Validated construction settings for the process-level runtime coordinator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class RuntimeConfigurationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CoordinationSettings:
    lease_ttl_seconds: int = 30
    renew_interval_seconds: int = 10
    recovery_interval_seconds: int = 10

    @classmethod
    def from_runtime_settings(
        cls,
        system: dict[str, Any],
        integrations: dict[str, Any],
    ) -> "CoordinationSettings":
        del system
        raw = integrations.get("turn_coordination")
        coordination = raw if isinstance(raw, dict) else {}
        settings = cls(
            lease_ttl_seconds=int(coordination.get("lease_ttl_seconds") or 30),
            renew_interval_seconds=int(coordination.get("renew_interval_seconds") or 10),
            recovery_interval_seconds=int(coordination.get("recovery_interval_seconds") or 10),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.lease_ttl_seconds < 10:
            raise RuntimeConfigurationError("lease_ttl_seconds must be at least 10")
        if not 0 < self.renew_interval_seconds < self.lease_ttl_seconds:
            raise RuntimeConfigurationError(
                "renew_interval_seconds must be positive and less than lease_ttl_seconds"
            )

    def runtime_report(self) -> dict[str, Any]:
        return {
            "worker_count": 1,
            "coordination_mode": "memory",
            "lease_ttl_seconds": self.lease_ttl_seconds,
            "renew_interval_seconds": self.renew_interval_seconds,
            "recovery_interval_seconds": self.recovery_interval_seconds,
        }


__all__ = ["CoordinationSettings", "RuntimeConfigurationError"]
