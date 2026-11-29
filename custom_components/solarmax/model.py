"""Irradiance and PV power model for SolarMax (no Home Assistant imports).

The pipeline for one reading of the weather-station GHI sensor:

1. Get the sun position and an Ineichen clear-sky estimate (constant Linke turbidity).
2. Correct the sensor: solve  measured = gain * visibility(az, el) * beam_h + diffuse_h
   for the true GHI. DIRINDEX splits each candidate GHI into beam and diffuse
   (bisection on GHI).
3. Transpose to each array's plane with Perez, apply incidence-angle losses
   (physical IAM for the beam, Marion-integrated IAM for diffuse), then a cell
   temperature and temperature-coefficient correction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math

import numpy as np
import pandas as pd
import pvlib

from . import calibration as cal

# Cell temperature rise above ambient, °C per W/m² of POA irradiance. Fitted 0.04
# (≈ NOCT 52 °C for these roof-mounted panels). The old fixed NOCT 45 gave 0.031.
TEMP_RISE_PER_WM2 = 0.04
STC_IRRADIANCE = 1000.0
STC_TEMPERATURE = 25.0
MAX_ZENITH = 87.0
GRID_COARSE = 61  # candidate GHI values, 0..3x measured
GRID_FINE = 41


@dataclass
class Irradiance:
    """Horizontal irradiance components after sensor correction."""

    ghi_measured: float
    ghi: float
    dni: float
    dhi: float
    ghi_clear: float
    zenith: float  # apparent zenith
    azimuth: float
    dni_extra: float
    airmass: float
    visibility: float


def _beam_visibility(elevation: float, azimuth: float) -> float:
    """Bilinear lookup of the sensor's beam visibility (azimuth wraps)."""
    els = cal.VIS_ELEVATIONS
    azs = (*cal.VIS_AZIMUTHS, 360.0)
    table = [(*row, row[0]) for row in cal.BEAM_VISIBILITY]
    el = min(max(elevation, els[0]), els[-1])
    az = azimuth % 360.0
    i = max(0, min(len(els) - 2, int(np.searchsorted(els, el)) - 1))
    j = max(0, min(len(azs) - 2, int(np.searchsorted(azs, az)) - 1))
    te = (el - els[i]) / (els[i + 1] - els[i])
    ta = (az - azs[j]) / (azs[j + 1] - azs[j])
    return (
        table[i][j] * (1 - te) * (1 - ta)
        + table[i + 1][j] * te * (1 - ta)
        + table[i][j + 1] * (1 - te) * ta
        + table[i + 1][j + 1] * te * ta
    )


class IrradianceModel:
    """Turns a GHI sensor reading into corrected horizontal components."""

    def __init__(self, latitude: float, longitude: float, altitude: float = 0.0) -> None:
        self.location = pvlib.location.Location(latitude, longitude, tz="UTC", altitude=altitude)

    @staticmethod
    def _split(ghi: np.ndarray, when: pd.Timestamp, zenith: float, cs) -> tuple[np.ndarray, np.ndarray]:
        """DIRINDEX decomposition of candidate GHI values (same instant) into (dni, dhi)."""
        ghi = np.atleast_1d(np.asarray(ghi, dtype=float))
        cos_z = math.cos(math.radians(zenith))
        if zenith >= MAX_ZENITH or cos_z <= 0:
            return np.zeros_like(ghi), np.clip(ghi, 0, None)
        n = len(ghi)
        times = pd.DatetimeIndex([when] * n)
        with np.errstate(all="ignore"):
            dni = pvlib.irradiance.dirindex(
                pd.Series(ghi, index=times),
                pd.Series(float(cs["ghi"].iloc[0]), index=times),
                pd.Series(float(cs["dni"].iloc[0]), index=times),
                pd.Series(zenith, index=times),
                times,
                use_delta_kt_prime=False,
                max_zenith=MAX_ZENITH,
            )
        dni = np.nan_to_num(np.asarray(dni, dtype=float), nan=0.0, posinf=0.0, neginf=0.0)
        dni = np.clip(dni, 0, None)
        dni = np.minimum(dni, np.clip(ghi, 0, None) / max(cos_z, 0.065))
        dhi = np.clip(ghi - dni * cos_z, 0, None)
        return dni, dhi

    def solve(self, when: datetime, ghi_measured: float) -> Irradiance:
        times = pd.DatetimeIndex([pd.Timestamp(when).tz_convert("UTC")])
        sp = self.location.get_solarposition(times)
        zenith = sp["apparent_zenith"]
        zen = float(zenith.iloc[0])
        saz = float(sp["azimuth"].iloc[0])
        cs = self.location.get_clearsky(
            times, model="ineichen", solar_position=sp, linke_turbidity=cal.LINKE_TURBIDITY
        )
        dni_extra = float(pvlib.irradiance.get_extra_radiation(times).iloc[0])
        airmass = pvlib.atmosphere.get_relative_airmass(zen)
        airmass = float(airmass) if np.isfinite(airmass) else float("nan")
        cos_z = max(math.cos(math.radians(zen)), 0.0)

        when = times[0]
        vis = 1.0
        ghi = max(ghi_measured, 0.0)
        if cal.SENSOR_CORRECTION_ENABLED and ghi > 0 and zen < MAX_ZENITH:
            vis = _beam_visibility(90.0 - zen, saz)
            weight = cal.BEAM_GAIN * vis

            def sensor_reading(candidates: np.ndarray) -> np.ndarray:
                dni_c, dhi_c = self._split(candidates, when, zen, cs)
                return weight * dni_c * cos_z + dhi_c

            # Coarse grid then a fine grid around the first crossing: two
            # vectorised DIRINDEX calls instead of a scalar bisection.
            lo, hi = 0.0, max(ghi * 3.0, 1.0)
            for steps in (GRID_COARSE, GRID_FINE):
                grid = np.linspace(lo, hi, steps)
                above = np.nonzero(sensor_reading(grid) > ghi)[0]
                if len(above) == 0:
                    lo = hi = grid[-1]
                    break
                k = int(above[0])
                lo, hi = grid[max(k - 1, 0)], grid[k]
            ghi = (lo + hi) / 2

        dni_a, dhi_a = self._split(np.array([ghi]), when, zen, cs)
        dni, dhi = float(dni_a[0]), float(dhi_a[0])
        return Irradiance(
            ghi_measured=ghi_measured,
            ghi=ghi,
            dni=dni,
            dhi=dhi,
            ghi_clear=float(cs["ghi"].iloc[0]),
            zenith=zen,
            azimuth=saz,
            dni_extra=dni_extra,
            airmass=airmass,
            visibility=vis,
        )


def plane_of_array(irr: Irradiance, tilt: float, azimuth: float) -> float:
    """Effective POA irradiance (W/m²) after incidence-angle losses."""
    if irr.ghi <= 0:
        return 0.0
    # Perez divides by DHI and needs a finite airmass; fall back to isotropic
    # when either is degenerate (sun at the horizon, or an all-beam split).
    model = "perez" if irr.dhi > 0.5 and math.isfinite(irr.airmass) else "isotropic"
    with np.errstate(all="ignore"):
        poa = pvlib.irradiance.get_total_irradiance(
            surface_tilt=tilt,
            surface_azimuth=azimuth,
            solar_zenith=irr.zenith,
            solar_azimuth=irr.azimuth,
            dni=irr.dni,
            ghi=irr.ghi,
            dhi=irr.dhi,
            dni_extra=irr.dni_extra,
            airmass=irr.airmass,
            model=model,
        )
    aoi = float(pvlib.irradiance.aoi(tilt, azimuth, irr.zenith, irr.azimuth))
    beam = _num(poa["poa_direct"]) * (_num(pvlib.iam.physical(aoi)) if aoi < 90 else 0.0)
    diffuse_iam = pvlib.iam.marion_diffuse("physical", tilt)
    sky = _num(poa["poa_sky_diffuse"]) * _num(diffuse_iam["sky"])
    ground = _num(poa["poa_ground_diffuse"]) * _num(diffuse_iam["ground"])
    return max(beam + sky + ground, 0.0)


def array_power(
    poa: float,
    panel_wattage: float,
    panel_count: float,
    derate: float,
    temperature_coefficient: float,
    air_temperature: float | None,
) -> tuple[float, float | None]:
    """DC power estimate (W) and cell temperature for one array."""
    power = poa / STC_IRRADIANCE * panel_wattage * panel_count * derate
    cell = None
    if air_temperature is not None:
        cell = air_temperature + TEMP_RISE_PER_WM2 * poa
        power *= 1.0 + temperature_coefficient / 100.0 * (cell - STC_TEMPERATURE)
    return max(power, 0.0), cell


def _num(value) -> float:
    """Scalar from a pvlib result (float, numpy scalar, Series or array)."""
    if hasattr(value, "iloc"):
        value = value.iloc[0]
    value = float(np.asarray(value).ravel()[0]) if np.ndim(value) else float(value)
    return value if math.isfinite(value) else 0.0
