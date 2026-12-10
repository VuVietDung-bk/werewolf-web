"""Bounded, per-process database pools; deployment totals are budgeted separately."""
from dataclasses import dataclass
import math
import os
from collections.abc import Mapping


@dataclass(frozen=True)
class PoolSettings:
    size: int = 10
    max_overflow: int = 10
    timeout_seconds: float = 30.0

    def __post_init__(self):
        if type(self.size) is not int or not 1 <= self.size <= 50:
            raise ValueError('DB_POOL_SIZE must be an integer from 1 to 50')
        if type(self.max_overflow) is not int or not 0 <= self.max_overflow <= 50:
            raise ValueError('DB_POOL_MAX_OVERFLOW must be an integer from 0 to 50')
        if isinstance(self.timeout_seconds, bool) or not math.isfinite(self.timeout_seconds) or not 1 <= self.timeout_seconds <= 120:
            raise ValueError('DB_POOL_TIMEOUT_SECONDS must be finite and from 1 to 120')

    @property
    def ceiling(self):
        return self.size + self.max_overflow

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None):
        source = os.environ if env is None else env
        defaults = cls()
        def number(key, default, converter):
            try:return converter(source.get(key, str(default)))
            except (ValueError, TypeError):raise ValueError(f'{key} has an invalid numeric value') from None
        return cls(number('DB_POOL_SIZE', defaults.size, int),
                   number('DB_POOL_MAX_OVERFLOW', defaults.max_overflow, int),
                   number('DB_POOL_TIMEOUT_SECONDS', defaults.timeout_seconds, float))

    def engine_options(self):
        return dict(pool_size=self.size, max_overflow=self.max_overflow,
                    pool_timeout=self.timeout_seconds, pool_pre_ping=True, hide_parameters=True)

    def environment(self):
        return {'DB_POOL_SIZE': str(self.size), 'DB_POOL_MAX_OVERFLOW': str(self.max_overflow),
                'DB_POOL_TIMEOUT_SECONDS': str(self.timeout_seconds)}

    def report(self):
        return dict(size=self.size, max_overflow=self.max_overflow,
                    timeout_seconds=self.timeout_seconds, ceiling=self.ceiling, pre_ping=True)


def connection_budget(limits: dict, components: list[dict], *, headroom: int = 10, other_connections: int = 0):
    """Conservative ceiling for one database/role, including non-pooled clients."""
    for value in (headroom, other_connections):
        if type(value) is not int or value < 0:raise ValueError('Connection reservations must be nonnegative integers')
    ordinary = max(0, limits['max_connections'] - limits['superuser_reserved_connections'] - limits.get('reserved_connections', 0))
    caps = {'ordinary_server_slots': ordinary}
    for key in ('role_connection_limit', 'database_connection_limit'):
        if limits[key] >= 0:caps[key] = limits[key]
    ceiling = 0
    for component in components:
        for key in ('processes', 'pool_size', 'max_overflow'):
            if type(component[key]) is not int or component[key] < 0:raise ValueError('Invalid component connection ceiling')
        ceiling += component['processes'] * (component['pool_size'] + component['max_overflow'])
    required = ceiling + headroom + other_connections
    available = min(caps.values())
    return {'result': 'pass' if required <= available else 'fail', 'limits': limits,
            'capacity_constraints': caps, 'effective_capacity': available,
            'components': components, 'configured_connection_ceiling': ceiling,
            'headroom': headroom, 'other_allocated_connections': other_connections,
            'required_total': required, 'unallocated_slots': available - required,
            'limits_of_estimate': ['Ceilings include size +overflow for every process, not only observed checkouts.',
                'All clients are conservatively charged to the same database/role; privileged reserved slots are not used.',
                'Other services sharing PostgreSQL need an explicit allocation; live occupancy is not a substitute for a budget.']}
