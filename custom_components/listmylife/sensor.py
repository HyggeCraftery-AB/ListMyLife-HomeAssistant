"""Running costs from the planner of the app: what goes out every month and what is left."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ListMyLifeConfigEntry, ListMyLifeCoordinator, find_device

PARALLEL_UPDATES = 0

MONTHS = {"month": 1, "quarter": 3, "half_year": 6, "year": 12}


@dataclass(frozen=True, kw_only=True)
class CostSumDescription(SensorEntityDescription):
    """A sum per month."""

    value: Callable[[dict[str, Any]], float]
    # Kind of the entries behind the sum, listed as attributes.
    kind: str | None = None


SUMS = (
    CostSumDescription(key="left", value=lambda s: s["month"]["left"]),
    CostSumDescription(key="total", value=lambda s: s["month"]["costs"]),
    CostSumDescription(key="income", value=lambda s: s["month"]["income"], kind="income"),
    CostSumDescription(key="fixed", value=lambda s: s["groups"]["fixed"], kind="fixed"),
    CostSumDescription(key="cars", value=lambda s: s["groups"]["cars"], kind="car"),
    CostSumDescription(
        key="subscriptions", value=lambda s: s["groups"]["subscriptions"], kind="subscription"
    ),
    CostSumDescription(
        key="flat_rates", value=lambda s: s["groups"]["flat_rates"], kind="flat_rate"
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ListMyLifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One device with the sums and one sensor per car, as long as the app allows it."""
    coordinator = entry.runtime_data
    entities = er.async_get(hass)
    known: set[str] = set()

    @callback
    def sync_costs() -> None:
        data = coordinator.data
        if not data.account:
            # No answer yet (the free calls are used up): leave everything as it was.
            return
        found: list[CostSensor] = []
        if data.cost_summary is not None:
            found = [CostSum(coordinator, sum_) for sum_ in SUMS]
            found += [CostCar(coordinator, car["id"]) for car in data.costs_of("car")]
        wanted = {str(sensor.unique_id): sensor for sensor in found}
        new = [sensor for key, sensor in wanted.items() if key not in known]
        known.clear()
        known.update(wanted)
        if new:
            async_add_entities(new)
        # Switched off in the app, or the car is gone: drop what is left, also from an earlier run.
        for old in er.async_entries_for_config_entry(entities, entry.entry_id):
            if old.domain == Platform.SENSOR and old.unique_id not in wanted:
                entities.async_remove(old.entity_id)
        if not wanted and (device := find_device(hass, entry, costs_key(entry))):
            dr.async_get(hass).async_remove_device(device.id)

    sync_costs()
    entry.async_on_unload(coordinator.async_add_listener(sync_costs))


def costs_key(entry: ListMyLifeConfigEntry) -> str:
    """Identifier of the device that holds the costs of an account."""
    return f"{entry.unique_id}_costs"


class CostSensor(CoordinatorEntity[ListMyLifeCoordinator], SensorEntity):
    """An amount per month."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 0
    # Names of subscriptions and the like are for dashboards, not for the history.
    _unrecorded_attributes = frozenset({"entries"})

    def __init__(self, coordinator: ListMyLifeCoordinator, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        device = costs_key(coordinator.config_entry)
        self._attr_unique_id = f"{device}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device)},
            translation_key="costs",
            manufacturer="HyggeCraftery AB",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://listmylife.cloud.hyggecraftery.com",
        )

    @property
    def available(self) -> bool:
        """Gone when the app no longer allows it."""
        return super().available and self.coordinator.data.cost_summary is not None

    @property
    def native_unit_of_measurement(self) -> str:
        """Currency chosen in the app; until then the one of Home Assistant."""
        summary = self.coordinator.data.cost_summary or {}
        return summary.get("currency") or self.coordinator.hass.config.currency


class CostSum(CostSensor):
    """What is left, all costs, the income or one group."""

    entity_description: CostSumDescription

    def __init__(self, coordinator: ListMyLifeCoordinator, description: CostSumDescription) -> None:
        """Set up the entity."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def native_value(self) -> float | None:
        """Sum per month, the same number the app shows."""
        summary = self.coordinator.data.cost_summary
        return self.entity_description.value(summary) if summary else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The entries behind the sum with their share per month."""
        if (kind := self.entity_description.kind) is None:
            return None
        costs = self.coordinator.data.costs_of(kind)
        return {"entries": by_name((cost["name"], cost["per_month"]) for cost in costs)}


class CostCar(CostSensor):
    """A car with everything it costs per month."""

    _attr_translation_key = "car"

    def __init__(self, coordinator: ListMyLifeCoordinator, cost_id: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator, cost_id)
        self._cost_id = cost_id

    @property
    def _car(self) -> dict[str, Any]:
        return self.coordinator.data.costs.get(self._cost_id, {})

    @property
    def name(self) -> str | None:
        """Name of the car in the app."""
        return self._car.get("name")

    @property
    def native_value(self) -> float | None:
        """Rate and parts per month."""
        return self._car.get("per_month")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The rate (if there is one) and the parts with their share per month."""
        car = self._car
        entries = [(part["name"], share(part)) for part in car.get("parts") or []]
        if car.get("amount"):
            entries.insert(0, (car["deal"], share(car)))
        return {"deal": car.get("deal"), "entries": by_name(entries)}


def share(cost: dict[str, Any]) -> float:
    """Share per month of an amount."""
    return round(cost["amount"] / MONTHS[cost["every"]], 2)


def by_name(entries: Iterable[tuple[str, float]]) -> dict[str, float]:
    """Amounts by name. Two entries with the same name (two phone contracts) are added up."""
    found: dict[str, float] = {}
    for name, amount in entries:
        found[name] = round(found.get(name, 0) + amount, 2)
    return found
