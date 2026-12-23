# Changes since our runs

Our results were recorded from 16 to 23 December 2026. After that we changed only the parts below, to make the scripts work in this folder layout. The code that builds indexes, runs operations and measures time is unchanged.

| File | Change |
|---|---|
| `inventory-benchmark/summarise.py` | New folder paths. It can read either `results` or `our-results`, and skips the base paper comparison if those files are missing. |
| `jesica-reproduction/jesica_server_topup.py` | Removed the check that waited for the inventory benchmark to finish. Creates the `results` folder if it is missing. |

These files are the same as the versions we ran: `benchmark.py`, `generate.py`, `jesica_benchmark.py`, `load_kaggle_csv.py` and `access_control_test.py`.

In the MongoDB explain files (`inventory-benchmark/our-results/validation`), the laptop's computer name was replaced with `redacted`.
