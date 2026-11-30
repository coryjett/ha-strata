"""Strata binary sensors (#903): ``up`` and ``busy``.

Both read the coordinator dict; a failed poll leaves the entities
unavailable (CoordinatorEntity), never off. ``up`` is a RUNNING binary
sensor; ``busy`` is a plain on/off one — Home Assistant 2026.11 has no
ACTIVITY device class, and naming a class the enum does not have raises
at platform import, which fails the load and leaves the entry in
setup_error with no entities at all (#927).
"""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import StrataCoordinator, StrataEntity

BINARY_SENSOR_DESCRIPTIONS = (
    BinarySensorEntityDescription(
        key="up",
        translation_key="up",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BinarySensorEntityDescription(
        key="busy",
        translation_key="busy",
        icon="mdi:progress-clock",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """up and busy, on the shared coordinator."""
    coordinator: StrataCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        StrataBinarySensor(coordinator, description)
        for description in BINARY_SENSOR_DESCRIPTIONS
    )


class StrataBinarySensor(StrataEntity, BinarySensorEntity):
    """is_on is just the coordinator dict lookup by key."""

    def __init__(self, coordinator, description):
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self):
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.key)
