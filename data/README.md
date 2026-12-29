# Data

`sessions.csv.gz` is derived from:

Sørensen, Å. L., Sartori, I., Lindberg, K. B., Andresen, I. "Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway", Data in Brief 57 (2024) 110883, https://doi.org/10.1016/j.dib.2024.110883. Files: https://doi.org/10.5281/zenodo.13896176, licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Changes made: Dataset 1 (charging reports) joined with the predicted charging power per user from Dataset 2; sessions without a leaving time or without a predicted power removed (34,499 of 35,377 remain); user names replaced by a car number per site; columns renamed. The derived file keeps the CC BY 4.0 licence. The code in this repository is MIT.

Columns: `site`, `car`, `arrive`, `leave` (local time), `energy_kwh` (measured), `power_kw` (predicted by the authors of the dataset, not measured).
