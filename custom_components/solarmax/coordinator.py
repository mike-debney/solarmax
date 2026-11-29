"""Data update coordinator for SolarMax integration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, UPDATE_INTERVAL
from .model import IrradianceModel, array_power, plane_of_array
from .models import ArrayConfig

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)

# Keys in coordinator.data that are not array names.
KEY_TOTAL = "total"
KEY_DIAGNOSTICS = "_diagnostics"


class SolarMaxCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage solar power calculations."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        arrays: list[ArrayConfig],
        solar_radiation_entity: str,
        temperature_entity: str | None,
        latitude: float,
        longitude: float,
        inverter_efficiency: float,
        inverter_capacity: int,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            logger=_LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL),
            config_entry=config_entry,
        )
        self.solar_radiation_entity = solar_radiation_entity
        self.temperature_entity = temperature_entity
        self.arrays = arrays
        self.latitude = latitude
        self.longitude = longitude
        # Despite the name this is the whole-system derate (soiling, wiring,
        # mismatch, inverter) applied to the plane-of-array DC estimate.
        self.inverter_efficiency = inverter_efficiency / 100
        self.inverter_capacity = inverter_capacity
        self._model: IrradianceModel | None = None

    @property
    def model(self) -> IrradianceModel:
        """Lazily build the irradiance model (pvlib Location is cheap but needs config)."""
        if self._model is None:
            self._model = IrradianceModel(
                self.latitude, self.longitude, altitude=self.hass.config.elevation or 0
            )
        return self._model

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from solar radiation sensor and calculate power output."""
        radiation_state = self.hass.states.get(self.solar_radiation_entity)

        if radiation_state is None or radiation_state.state in (
            "unknown",
            "unavailable",
        ):
            raise UpdateFailed(
                f"Solar radiation sensor {self.solar_radiation_entity} is unavailable"
            )

        try:
            solar_radiation = float(radiation_state.state)
        except (ValueError, TypeError) as err:
            raise UpdateFailed(
                f"Invalid solar radiation value: {radiation_state.state}"
            ) from err

        temperature: float | None = None
        if self.temperature_entity:
            temp_state = self.hass.states.get(self.temperature_entity)
            if temp_state and temp_state.state not in ("unknown", "unavailable"):
                try:
                    temperature = float(temp_state.state)
                except (ValueError, TypeError):
                    _LOGGER.warning(
                        "Invalid temperature value from %s: %s",
                        self.temperature_entity,
                        temp_state.state,
                    )

        return await self.hass.async_add_executor_job(
            self._calculate, datetime.now(tz=UTC), solar_radiation, temperature
        )

    def _calculate(
        self, now: datetime, solar_radiation: float, temperature: float | None
    ) -> dict[str, Any]:
        """Run the irradiance model once, then estimate each array (executor)."""
        results: dict[str, Any] = {}
        if solar_radiation <= 0:
            for array in self.arrays:
                results[array.name] = 0.0
            results[KEY_TOTAL] = 0.0
            results[KEY_DIAGNOSTICS] = {}
            return results

        try:
            irr = self.model.solve(now, solar_radiation)
        except (ValueError, ArithmeticError) as err:
            _LOGGER.error("Irradiance model failed for GHI=%s: %s", solar_radiation, err)
            raise UpdateFailed(f"Irradiance model failed: {err}") from err

        total = 0.0
        for array in self.arrays:
            try:
                poa = plane_of_array(irr, array.tilt, array.azimuth)
                power, cell = array_power(
                    poa,
                    array.panel_wattage,
                    array.panel_count,
                    self.inverter_efficiency,
                    array.temperature_coefficient,
                    temperature,
                )
            except (ValueError, ArithmeticError) as err:
                _LOGGER.error("Error calculating power for array %s: %s", array.name, err)
                power, poa, cell = 0.0, 0.0, None
            _LOGGER.debug(
                "Array %s: POA=%.1f W/m², cell=%s °C, power=%.1f W",
                array.name,
                poa,
                None if cell is None else round(cell, 1),
                power,
            )
            results[array.name] = power
            total += power

        results[KEY_TOTAL] = min(total, self.inverter_capacity)
        results[KEY_DIAGNOSTICS] = {
            "ghi_measured": round(irr.ghi_measured, 1),
            "ghi_corrected": round(irr.ghi, 1),
            "dni": round(irr.dni, 1),
            "dhi": round(irr.dhi, 1),
            "ghi_clear_sky": round(irr.ghi_clear, 1),
            "sun_elevation": round(90 - irr.zenith, 2),
            "sun_azimuth": round(irr.azimuth, 2),
            "sensor_beam_visibility": round(irr.visibility, 3),
        }
        _LOGGER.debug("Irradiance: %s", results[KEY_DIAGNOSTICS])
        return results
