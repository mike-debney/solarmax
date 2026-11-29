"""Site calibration for the SolarMax irradiance model.

These numbers describe the *weather-station pyranometer*, not the panels. They
were fitted on 2026-11-29 from a year of hourly and two weeks of 5-minute
recorder data, against the Powerwall MPPT channels (see ~/solarmax/analysis).

The Ambient Weather solar sensor has two problems:

* It reads about 5.5 % high when the sun is high (BEAM_GAIN).
* Its view of the sun is partly blocked or attenuated at low elevations, and how
  much depends on the sun's azimuth (BEAM_VISIBILITY). East and west low sun is
  cut to 55-75 %; north sun is barely affected down to about 25° elevation.

Both apply only to the direct-beam part of the reading. The sensor's diffuse
(sky) response is taken as 1.0.

The model inverts:  measured = BEAM_GAIN * visibility(az, el) * beam_h + diffuse_h
to recover the true horizontal irradiance.

If the weather station is moved, or a different sensor is used, set
SENSOR_CORRECTION_ENABLED to False (or refit the table).
"""

from __future__ import annotations

SENSOR_CORRECTION_ENABLED = True

# Direct-beam gain of the sensor relative to the Ineichen clear-sky model.
BEAM_GAIN = 1.055

# Linke turbidity used for the clear-sky model that drives the DIRINDEX
# decomposition. 2.5 fitted the panels best (the pvlib climatology, ~3.3 for
# Nov, under-predicts low-sun beam here). A constant also avoids needing h5py.
LINKE_TURBIDITY = 2.5

# Sun elevation (degrees) rows and sun azimuth (degrees, 0 = north, clockwise)
# columns for BEAM_VISIBILITY. Values are bilinearly interpolated; azimuth wraps.
VIS_ELEVATIONS = (5.0, 9.0, 13.0, 17.0, 21.0, 25.0, 30.0, 37.0, 47.0, 65.0)
VIS_AZIMUTHS = (0.0, 30.0, 60.0, 90.0, 120.0, 150.0, 180.0, 210.0, 240.0, 270.0, 300.0, 330.0)

BEAM_VISIBILITY = (
    (0.612, 0.730, 0.734, 0.578, 0.685, 0.657, 0.612, 0.567, 0.539, 0.715, 0.924, 0.590),  # el 5,
    (0.612, 0.730, 0.734, 0.578, 0.685, 0.657, 0.612, 0.567, 0.539, 0.715, 0.924, 0.590),  # el 9,
    (0.655, 0.773, 0.734, 0.578, 0.685, 0.657, 0.612, 0.567, 0.559, 0.715, 0.924, 0.715),  # el 13,
    (0.684, 0.773, 0.739, 0.653, 0.685, 0.661, 0.634, 0.624, 0.622, 0.715, 0.924, 0.734),  # el 17,
    (0.776, 0.898, 0.865, 0.719, 0.720, 0.712, 0.703, 0.694, 0.686, 0.730, 0.924, 0.876),  # el 21,
    (0.904, 0.925, 0.881, 0.719, 0.790, 0.784, 0.778, 0.773, 0.767, 0.758, 0.924, 0.972),  # el 25,
    (0.965, 0.925, 0.917, 0.790, 0.848, 0.844, 0.840, 0.836, 0.831, 0.760, 0.924, 0.998),  # el 30,
    (1.007, 0.961, 0.917, 0.909, 0.930, 0.922, 0.915, 0.907, 0.899, 0.904, 0.924, 1.021),  # el 37,
    (1.007, 0.987, 0.949, 0.971, 0.960, 0.956, 0.953, 0.950, 0.947, 0.951, 0.924, 1.021),  # el 47,
    (1.050, 1.050, 1.027, 0.992, 0.989, 0.989, 0.988, 0.987, 0.986, 0.985, 0.988, 1.050),  # el 65,
)
