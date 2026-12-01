"""The strata integration's DataUpdateCoordinator.

One poll is both bodies — ``/health`` and ``/metrics`` — reduced to one
dict of sensor values (with one nested per-GPU dict) by
``strata_client.summarize``. A failed poll raises
``UpdateFailed``, which makes every entity of this entry unavailable:
a poll that never answered must never read as a zero.
"""

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import CONF_API_KEY, CONF_POLL_INTERVAL, CONF_URL, \
    DEFAULT_POLL_INTERVAL, DOMAIN
from .strata_client import (
    AuthError,
    ConnectError,
    UrllibSession,
    get_health,
    get_metrics,
    summarize,
)

_LOGGER = logging.getLogger(__name__)


class StrataCoordinator(DataUpdateCoordinator[dict]):
    """Polls /health + /metrics on the configured interval."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {entry.data[CONF_URL]}",
            update_interval=timedelta(
                seconds=entry.options.get(CONF_POLL_INTERVAL,
                                          DEFAULT_POLL_INTERVAL)),
        )
        self.entry = entry
        self.base_url = entry.data[CONF_URL]
        self.api_key = entry.data.get(CONF_API_KEY)
        self.session = UrllibSession()

    async def _async_update_data(self) -> dict:
        try:
            health, metrics = await self.hass.async_add_executor_job(
                self._poll)
        except AuthError as err:
            raise UpdateFailed(
                f"{self.base_url} refused the request (API key?): {err}") from err
        except ConnectError as err:
            raise UpdateFailed(f"polling {self.base_url} failed: {err}") from err
        return summarize(health, metrics)

    def _poll(self):
        """Both bodies, one executor hop (the client is sync urllib).

        The entry's key rides on both requests: a Strata started with an
        API key answers 401 to a keyless ``/health``, which would leave
        every entity of this entry unavailable forever with a correct
        key sitting unused in the config entry.
        """
        return (get_health(self.base_url, self.session, self.api_key),
                get_metrics(self.base_url, self.session, self.api_key))


class StrataEntity(CoordinatorEntity):
    """Shared identity for every entity of one Strata server."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: StrataCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.entry.entry_id}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name="Strata",
            manufacturer="Strata",
            model=coordinator.data.get("model") if coordinator.data else None,
        )
