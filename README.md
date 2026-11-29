# SolarMax Integration

Estimates solar panel power output based on solar radiation, panel specifications, and orientation using the pvlib library.

## Features

- Configure multiple solar arrays with different orientations
- Individual power sensors for each array plus total output
- Real-time calculations using solar position and angle-of-incidence
- Configurable inverter efficiency and capacity
- Updates automatically when solar radiation changes


## Requirements

- Solar radiation sensor providing W/m²
- pvlib library (auto-installed)

## Irradiance model (v0.2.0)

Each update runs one reading of the radiation sensor through:

1. **Sensor correction** (`calibration.py`). A cheap weather-station pyranometer
   is rarely a true horizontal GHI sensor. This one reads a few percent high at
   high sun, and its view of a low sun is partly blocked by things around it.
   The model solves
   `measured = BEAM_GAIN × visibility(sun azimuth, elevation) × beam + diffuse`
   for the true GHI. The visibility table is **site-specific**: refit it for
   your own sensor, or set `SENSOR_CORRECTION_ENABLED = False`.
2. **Decomposition** into direct and diffuse light with DIRINDEX, against an
   Ineichen clear sky (constant Linke turbidity, so no h5py is needed).
3. **Transposition** onto each array's plane with the Perez model.
4. **Incidence-angle losses**: physical IAM for the direct beam, Marion-integrated
   IAM for diffuse light.
5. **Cell temperature**: air temperature + 0.04 °C per W/m² of plane-of-array
   irradiance, then each array's temperature coefficient.

"Inverter efficiency" is applied as the whole-system derate on the DC estimate.

The total sensor exposes `ghi_measured`, `ghi_corrected`, `dni`, `dhi`,
`ghi_clear_sky`, `sun_elevation`, `sun_azimuth` and `sensor_beam_visibility`
as attributes.

`tests/test_model_replay.py` replays recorded statistics through `model.py`
without Home Assistant.
