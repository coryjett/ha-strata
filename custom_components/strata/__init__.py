"""The strata integration: server sensors, an Assist agent, an AI Task.

Thin glue. One DataUpdateCoordinator per config entry polls
``/health`` + ``/metrics``; sensor, binary_sensor, conversation and
ai_task platforms read it or the entry's options. Reloading the entry
on an options change is what makes a new polling interval or endpoint
take effect.
"""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import StrataCoordinator

PLATFORMS = ["ai_task", "binary_sensor", "conversation", "sensor"]

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """One coordinator per Strata server, then the four platforms."""
    coordinator = StrataCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant,
                                 entry: ConfigEntry) -> None:
    """Options changed (interval, endpoint, model): reload the entry."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the platforms and forget the coordinator."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok
