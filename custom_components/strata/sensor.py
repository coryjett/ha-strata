"""Strata sensors: one entity per value in summarize()'s dict, minus
the two booleans (binary_sensor.py) and the values that would only
crowd the device page — those ride along as attributes of the sensor
named in ATTRIBUTE_KEYS — plus one set of per-GPU entities per GPU the
first poll reported.

The keys come from strata_client.summarize — the stable surface. A key
a Strata version stops reporting gives None, and the entity goes
unknown rather than zero.
"""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import StrataCoordinator, StrataEntity

TOKENS_PER_SECOND = "tok/s"
TOKENS = "tokens"
MEBIBYTES = "MiB"
REQUESTS = "requests"
EXPERTS = "experts"

# summarize() values shown as attributes of another sensor instead of
# entities of their own: {polled key: host sensor key}.
ATTRIBUTE_KEYS = {
    "max_tokens": "phase",
    "elapsed_s": "phase",
    "reused": "phase",
    "experts_total": "experts_in_vram",
    "expert_cache_gib": "experts_in_vram",
    "cache_budget_gib": "cache_used_gib",
    "gpu_mem_total_gib": "gpu_mem_used_gib",
    "ram_total_gib": "ram_used_gib",
    "gpu_power_limit_w": "gpu_power_w",
    "last_finish": "last_duration_s",
    "last_hit_rate_pct": "last_duration_s",
}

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
    # --- the in-flight request, as Strata's Monitor page shows it ----
    # (max_tokens, elapsed_s and reused are attributes of phase)
    SensorEntityDescription(
        key="phase",
        translation_key="phase",
        icon="mdi:run-fast",
    ),
    SensorEntityDescription(
        key="context_fill_pct",
        translation_key="context_fill_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gauge",
    ),
    # --- lifetime totals, reset when Strata restarts ------------------
    SensorEntityDescription(
        key="total_requests",
        translation_key="total_requests",
        native_unit_of_measurement=REQUESTS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="total_prompt_tokens",
        translation_key="total_prompt_tokens",
        native_unit_of_measurement=TOKENS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="total_output_tokens",
        translation_key="total_output_tokens",
        native_unit_of_measurement=TOKENS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="total_reused_tokens",
        translation_key="total_reused_tokens",
        native_unit_of_measurement=TOKENS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="reuse_pct",
        translation_key="reuse_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="draft_accept_pct",
        translation_key="draft_accept_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="avg_prompt_tokens",
        translation_key="avg_prompt_tokens",
        native_unit_of_measurement=TOKENS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="avg_output_tokens",
        translation_key="avg_output_tokens",
        native_unit_of_measurement=TOKENS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="since",
        translation_key="since",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # --- MoE experts resident in VRAM (experts_total and
    #     expert_cache_gib are attributes of experts_in_vram) ---------
    SensorEntityDescription(
        key="experts_in_vram",
        translation_key="experts_in_vram",
        native_unit_of_measurement=EXPERTS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:layers-triple",
    ),
    # --- conversation cache (cache_budget_gib is an attribute of
    #     cache_used_gib) ---------------------------------------------
    SensorEntityDescription(
        key="cache_used_gib",
        translation_key="cache_used_gib",
        native_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="cache_evictions",
        translation_key="cache_evictions",
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key="cache_parks",
        translation_key="cache_parks",
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key="cache_requests_reused_pct",
        translation_key="cache_requests_reused_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="cache_last_event",
        translation_key="cache_last_event",
    ),
    # --- the newest finished request (last_finish and last_hit_rate_pct
    #     are attributes of last_duration_s) ---------------------------
    SensorEntityDescription(
        key="last_duration_s",
        translation_key="last_duration_s",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="last_first_token_s",
        translation_key="last_first_token_s",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="last_decode_tok_s",
        translation_key="last_decode_tok_s",
        native_unit_of_measurement=TOKENS_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # --- host hardware (gpu_mem_total_gib rides on gpu_mem_used_gib,
    #     gpu_power_limit_w on gpu_power_w; GPU load/VRAM/temperature/
    #     power, CPU and RAM stay primary, PCIe and disk are diagnostic)
    SensorEntityDescription(
        key="gpu_util_pct",
        translation_key="gpu_util_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="gpu_mem_used_gib",
        translation_key="gpu_mem_used_gib",
        native_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="gpu_temp_c",
        translation_key="gpu_temp_c",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="gpu_power_w",
        translation_key="gpu_power_w",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pcie_mb_s",
        translation_key="pcie_mb_s",
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="pcie_link",
        translation_key="pcie_link",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="cpu_pct",
        translation_key="cpu_pct",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:chip",
    ),
    SensorEntityDescription(
        key="ram_used_gib",
        translation_key="ram_used_gib",
        native_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:memory",
    ),
    SensorEntityDescription(
        key="disk_read_mb_s",
        translation_key="disk_read_mb_s",
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="disk_write_mb_s",
        translation_key="disk_write_mb_s",
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

# One set of these per GPU index seen in the first poll, diagnostic so
# a multi-GPU box does not crowd the device page; the GPU's name and
# power limit ride along as attributes of each.
GPU_METRICS = (
    # (per-GPU field from summarize()'s gpus entry, name suffix,
    #  unit, device class — HA has no percentage device class)
    ("util", "load", PERCENTAGE, None),
    ("mem_used", "VRAM used", UnitOfInformation.GIBIBYTES,
     SensorDeviceClass.DATA_SIZE),
    ("temp", "temperature", UnitOfTemperature.CELSIUS,
     SensorDeviceClass.TEMPERATURE),
    ("power", "power", UnitOfPower.WATT, SensorDeviceClass.POWER),
)


def gpu_sensor_descriptions(gpus):
    """[(description, gpu entry, field)] — one description per GPU
    metric for every GPU index summarize() reported, none when it
    reported no GPU list (None or empty)."""
    plan = []
    for index in sorted(gpus or {}):
        gpu = gpus[index]
        for field, suffix, unit, device_class in GPU_METRICS:
            plan.append((
                SensorEntityDescription(
                    key=f"gpu{index}_{field}",
                    name=f"GPU {index} {suffix}",
                    native_unit_of_measurement=unit,
                    device_class=device_class,
                    state_class=SensorStateClass.MEASUREMENT,
                    entity_category=EntityCategory.DIAGNOSTIC,
                ),
                gpu,
                field,
            ))
    return plan


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """One sensor per summarize() key (the attribute-only keys aside),
    plus one set of per-GPU sensors per GPU the first poll reported."""
    coordinator: StrataCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [StrataSensor(coordinator, description)
         for description in SENSOR_DESCRIPTIONS]
        + [StrataGpuSensor(coordinator, description, gpu, field)
           for description, gpu, field
           in gpu_sensor_descriptions((coordinator.data or {}).get("gpus"))]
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

    @property
    def extra_state_attributes(self):
        """The summarize() values hung off this sensor instead of
        getting entities of their own (ATTRIBUTE_KEYS); None when none
        of them is known."""
        data = self.coordinator.data
        if data is None:
            return None
        attrs = {
            key: data[key]
            for key, host in ATTRIBUTE_KEYS.items()
            if host == self.entity_description.key
            and data.get(key) is not None
        }
        return attrs or None


class StrataGpuSensor(StrataEntity, SensorEntity):
    """One metric of one GPU. The gpu passed at setup is the first
    poll's entry — its index re-finds the GPU in the latest poll's
    dict for every value, and its name and power limit ride along as
    attributes."""

    def __init__(self, coordinator, description, gpu, field):
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._gpu = gpu
        self._field = field

    @property
    def native_value(self):
        gpus = (self.coordinator.data or {}).get("gpus") or {}
        gpu = gpus.get(self._gpu.get("index"))
        return None if gpu is None else gpu.get(self._field)

    @property
    def extra_state_attributes(self):
        attrs = {
            key: self._gpu[key]
            for key in ("name", "power_limit")
            if self._gpu.get(key) is not None
        }
        return attrs or None
