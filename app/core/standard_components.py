"""
Standard components: ready-made DEFINE COMPONENT definitions for the solar
chimney / hybrid renewable-energy work, available in every query without
having to be defined first.

They are written in the language itself (the SOURCE below is ordinary
DEFINE COMPONENT text) and are compiled once, when the compiler package is
loaded (app/compiler/__init__.py), by the same parser that compiles user
queries. A query may still define a component of the same name itself; the
query's own definition then replaces the standard one for that query.

Units: temperatures in degrees Celsius (ERA5 reports kelvin: pass
`era5.temp_2m - 273.15`), irradiance in W/m2 (ERA5's daily solar radiation is
J/m2 per day: divide by 86400), wind components in m/s, powers in kW. Each
site or design constant is a parameter, so nothing is hidden in the formula
apart from the physical constants named in the comments below.

PV_OUTPUT(irradiance, temp_c, aerosol_index, area_m2)
    Net PV output (kW) of area_m2 of panels:
      P = A * G * efficiency * temperature_derating * dust_factor / 1000
    * efficiency 0.18 (typical crystalline silicon module)
    * cell temperature = air temperature + 0.03125 * G  (NOCT 45 C), and the
      output falls 0.45 % per degree above 25 C (the 0.4 - 0.5 % per degree
      range for crystalline silicon)
    * dust_factor = EXP(-0.1 * absorbing aerosol index): airborne dust
      (Sentinel-5P absorbing_aerosol_index, ignored when negative) scatters
      sunlight and soils the panels

WIND_SPEED_AT(u10, v10, z0, height_m)
    Wind speed (m/s) at height_m, from the 10 m wind components and the
    surface roughness length z0 (m), with the logarithmic wind profile
      v(h) = v10 * LN(h / z0) / LN(10 / z0)

WIND_15M(u10, v10, z0, rotor_area_m2, cp)
    Output (kW) of a small turbine with a hub at 15 m:
      P = 0.5 * air_density * rotor_area * cp * v15^3 / 1000
    * air_density 1.225 kg/m3 (sea level, 15 C)
    * cp is the turbine's power coefficient (at most 0.593, the Betz limit;
      typically 0.35 - 0.45); z0 must be below 10 m.
"""

SOURCE = """
DEFINE COMPONENT PV_OUTPUT(irradiance, temp_c, aerosol_index, area_m2) RETURNS FLOAT
AS area_m2 * irradiance * 0.18
   * (1.0 - 0.0045 * (temp_c + 0.03125 * irradiance - 25.0))
   * EXP(-0.1 * MAX(0.0, aerosol_index)) / 1000.0;

DEFINE COMPONENT WIND_SPEED_AT(u10, v10, z0, height_m) RETURNS FLOAT
AS SQRT(u10 * u10 + v10 * v10) * LN(height_m / z0) / LN(10.0 / z0);

DEFINE COMPONENT WIND_15M(u10, v10, z0, rotor_area_m2, cp) RETURNS FLOAT
AS 0.5 * 1.225 * rotor_area_m2 * cp
   * WIND_SPEED_AT(u10, v10, z0, 15.0)
   * WIND_SPEED_AT(u10, v10, z0, 15.0)
   * WIND_SPEED_AT(u10, v10, z0, 15.0) / 1000.0;

SELECT x FROM {csv:none};
"""

NAMES = ("PV_OUTPUT", "WIND_SPEED_AT", "WIND_15M")
