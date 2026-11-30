"""Strata sensors (#903): one entity per value in summarize()'s dict,
minus the two booleans, which live in binary_sensor.py.

The keys come from strata_client.summarize — the stable surface. A key
a Strata version stops reporting gives None, and the entity goes
unknown rather than zero.
"""

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import StrataCoordinator, StrataEntity

TOKENS_PER_SECOND = "tok/s"
TOKENS = "tokens"
MEBIBYTES = "MiB"

SENSOR_DESCRIPTIONS = (
    SensorEntityDescription(
        key="model",
        translation_key="model",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:brain",
    ),
    SensorEntityDescription(
        key="engine_version",
        translation_key="engine_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:tag",
    ),
    SensorEntityDescription(
        key="state",
        translation_key="state",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:state-machine",
    ),
    SensorEntityDescription(
        key="drafting",
        translation_key="drafting",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:speedometer-medium",
    ),
    SensorEntityDescription(
        key="queued",
        translation_key="queued",
        native_unit_of_measurement="requests",
        icon="mdi:queue-text",
    ),
    SensorEntityDescription(
        key="tok_s",
        translation_key="tok_s",
        native_unit_of_measurement=TOKENS_PER_SECOND,
    ),
    SensorEntityDescription(
        key="tok_s_mean",
        translation_key="tok_s_mean",
        native_unit_of_measurement=TOKENS_PER_SECOND,
    ),
    SensorEntityDescription(
        key="prefill_tok_s_mean",
        translation_key="prefill_tok_s_mean",
        native_unit_of_measurement=TOKENS_PER_SECOND,
    ),
    SensorEntityDescription(
        key="prompt_tokens",
        translation_key="prompt_tokens",
        native_unit_of_measurement=TOKENS,
    ),
    SensorEntityDescription(
        key="generated",
        translation_key="generated",
        native_unit_of_measurement=TOKENS,
    ),
    SensorEntityDescription(
        key="max_context",
        translation_key="max_context",
        native_unit_of_measurement=TOKENS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="vram_free_mib",
        translation_key="vram_free_mib",
        native_unit_of_measurement=MEBIBYTES,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="cache_parked",
        translation_key="cache_parked",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="cache_slots",
        translation_key="cache_slots",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="cache_restores",
        translation_key="cache_restores",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """One sensor per summarize() key, all on the coordinator."""
    coordinator: StrataCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        StrataSensor(coordinator, description)
        for description in SENSOR_DESCRIPTIONS
    )


class StrataSensor(StrataEntity, SensorEntity):
    """native_value is just the coordinator dict lookup by key."""

    def __init__(self, coordinator, description):
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self):
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.key)
