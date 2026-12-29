# Data licence

The charging session data in data/sessions.csv.gz and in the bundled copy
src/evgarage/data/sessions.csv.gz is derived from:

Sørensen, Å. L., Sartori, I., Lindberg, K. B., Andresen, I. "Electric vehicle
charging dataset with 35,000 charging sessions from 12 residential locations
in Norway", Data in Brief 57 (2024) 110883,
https://doi.org/10.1016/j.dib.2024.110883.

The derived data file is distributed under the Creative Commons Attribution
4.0 International licence (CC BY 4.0),
https://creativecommons.org/licenses/by/4.0/. See data/README.md for the
changes made to the source files.

## Buildings

`buildings.npz` holds the total electricity demand of 40 sample buildings for the year 2013, half-hourly, as unsigned integers in units of 0.01 kW: `homes21` (10 buildings of 21 homes), `homes40` (20 buildings of 40 homes) and `homes80` (10 buildings of 80 homes). Row `r` covers the half hour that starts `r / 2` hours after 2013-01-01 00:00 GMT. It is derived from:

Tindemans, S. "Low Carbon London smart meter data (refactored)", 4TU.ResearchData, 2023, https://doi.org/10.4121/fbbe775b-48d8-469f-a39b-b64488bfd6fd, licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), a refactored version of the [data published by UK Power Networks](https://data.london.gov.uk/dataset/smartmeter-energy-use-data-in-london-households).

Changes made: homes with gaps above 0.1 % or below 100 kWh a year removed (3,676 of 4,443 remain), small gaps interpolated, readings converted from kWh to kW, homes drawn at random and summed per building, so no single home can be read from the file. The derived file keeps the CC BY 4.0 licence.
