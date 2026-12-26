# MongoDB index benchmark for low-stock searches

This project measures which index makes low-stock searches (`stock_quantity < 10`) fast in MongoDB without slowing down stock updates or wasting disk space. It is the code and data for a group assessment in SEG2102 Database Management Systems.

It has three parts:

| Folder | What it does |
|---|---|
| `jesica-reproduction` | Repeats the experiment in our base paper [1] on 1, 5, 10 and 13 million order lines |
| `inventory-benchmark` | Compares four index setups on 100,000, 500,000 and 1,000,000 products, with searches and updates mixed |
| `access-control-test` | Checks that a restricted app user can't create or drop an index |

Each folder has an `our-results` folder with the results used in our report. When you run a script, it writes to a new `results` folder, so our results are never overwritten.

## The four index setups

| Setup | Index | Role |
|---|---|---|
| A | None, except MongoDB's automatic `_id` index | Baseline |
| B | `stock_quantity` | Single-field index, as in [1] |
| C | `category`, then `stock_quantity` | Compound index, as in [1] |
| D | `stock_quantity`, only for products below 10 | Partial index, our proposed method |

## Main results

Inventory benchmark at 1,000,000 products, half searches and half updates. Each value is the median of 5 repeats.

| Setup | Mean search time | Mean update time | Size of added index |
|---|---|---|---|
| A, no index | 2,049 ms | 0.54 ms | 0 MB |
| B, single | 273 ms | 0.60 ms | 9.84 MB |
| C, compound | 2,065 ms | 0.61 ms | 9.49 MB |
| D, partial | 277 ms | 0.54 ms | 0.45 MB |

- D searched about as fast as B, and its index was about 22 times smaller. Updates were about 9% faster than with B, which is only about 0.05 ms each.
- C didn't help, because its index is sorted by category first and the search doesn't mention category. In the base paper the compound index matched the query, so this doesn't show that compound indexes are bad in general.
- D only helps searches inside its filter. A search for stock below 30 scans the whole collection.

In the base paper reproduction, our no-index times were within 4% of the published times at 5, 10 and 13 million documents, and about twice as slow at 1 million. The full comparison is in `jesica-reproduction/our-results/jesica_server_vs_paper.csv`.

## What you need

- Windows 10 or 11. The full inventory benchmark (`benchmark.py run`) uses Windows-only functions to record the hardware and check that the laptop is plugged in. The other commands don't need Windows.
- [MongoDB Community Server 8.2](https://www.mongodb.com/try/download/community), installed as a service with the default settings
- [Python 3.12](https://www.python.org/downloads/)

Our runs used MongoDB 8.2.12, Python 3.12.0 and PyMongo 4.20.3 on an Intel Core i5-14450HX laptop with 32 GB of memory and an NVMe SSD. Your times will differ on other hardware. Full details are in `inventory-benchmark/our-results/environment.md`.

## Install

Open PowerShell in the main folder of this repository and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope Process RemoteSigned` first. It applies to that window only.

The scripts connect to MongoDB at `mongodb://localhost:27017/`. They create their own databases, `inventory_bench` and `jesica_db`, so you don't need to set up any tables or collections by hand.

## Run the inventory benchmark

The scripts generate the product data, so there is nothing to download. The generator uses a fixed seed (42), so everyone gets the same products.

```powershell
cd inventory-benchmark
python benchmark.py load
python benchmark.py validate
python benchmark.py run --ops 1000 --limit 3
```

1. `load` creates the three product collections. Expect 4,949, 24,979 and 49,932 low-stock products.
2. `validate` checks that all four setups return the same products, and which setups use their index. It must end with `VALIDATION PASSED`.
3. `run --limit 3` does the first 3 of the 180 runs, as a quick check.

To do the full benchmark, leave out the limit:

```powershell
python benchmark.py run --ops 1000
python summarise.py
```

The full benchmark took about 18 hours on our laptop. If it stops, run the same command again and it continues where it left off. Keep the laptop plugged in and awake.

## Run the base paper reproduction

1. Download the [Synthetic E-Commerce Dataset (Very Large)](https://www.kaggle.com/datasets/swainproject/synthetic-e-commerce-dataset-very-large) from Kaggle. The zip is about 317 MB.
2. Unzip `orderline.csv` into the `jesica-reproduction` folder. The other files aren't needed.
3. From the main folder, run:

```powershell
cd jesica-reproduction
python load_kaggle_csv.py orderline.csv orderlines
python jesica_benchmark.py --make-subsets
python jesica_benchmark.py --quick
python jesica_benchmark.py
python jesica_server_topup.py
```

- The loader should report 13,000,000 documents.
- `--make-subsets` copies the first 1, 5 and 10 million order lines into their own collections. The paper doesn't say how it chose its smaller sets, so this is our choice.
- `--quick` is a short check on 1 million order lines.
- `jesica_benchmark.py` times each search from Python. It took about 1 hour 15 minutes.
- `jesica_server_topup.py` repeats the test using the time that MongoDB itself reports, as the paper's text describes. It took about 1 hour 30 minutes. Don't run it at the same time as another benchmark.

We don't include the dataset here. It is published on Kaggle by Swain under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).

## Run the access-control test

This test uses a second, empty MongoDB server with logins switched on (port 27018), so it never touches the benchmark data. The benchmark server itself has no logins.

1. Start the second server and leave the window open:

```powershell
$data = "$env:TEMP\mongo-access-test"
New-Item -ItemType Directory $data
& "C:\Program Files\MongoDB\Server\8.2\bin\mongod.exe" --auth --port 27018 --bind_ip 127.0.0.1 --dbpath $data
```

2. In another PowerShell window, in the main folder, run:

```powershell
.\.venv\Scripts\Activate.ps1
cd access-control-test
python access_control_test.py
```

3. Press Ctrl+C in the first window to stop the server. To repeat the test, use a new empty folder.

All seven lines should say `pass`. The user is allowed to find, update and insert products. Creating an index, dropping indexes, deleting a product and reading another collection are denied. The script makes random passwords, and never prints or saves them.

## Result files

**`inventory-benchmark/our-results`**

| File | Contents |
|---|---|
| `inventory_runs.csv` | Main results: 540 rows, three for each of the 180 runs (`read`, `write` and `all`) |
| `inventory_summary.csv` | Median, average, standard deviation, minimum and maximum over the 5 repeats |
| `inventory_run_log.csv` | One row per run: start and end time, index build time, size of the added index, and checks |
| `raw_latencies.zip` | The time of every operation |
| `validation/` | Proof of identical results, and MongoDB's explain output for each setup |
| `environment.md`, `run_config.json`, `pilot.json` | Hardware and versions, run settings, and the time estimate made before the full run |

Columns in `inventory_runs.csv`:

| Column | Meaning |
|---|---|
| `method` | Index setup (`A_none`, `B_single`, `C_compound`, `D_partial`) |
| `dataset_size`, `clients`, `run` | Number of products, clients (always 1) and repeat number |
| `workload` | `read_heavy` (95% searches), `balanced` (50%) or `write_heavy` (5%) |
| `op_type` | `read` (searches), `write` (updates) or `all` |
| `seed` | Seed for the order of operations. All four setups get the same operations. |
| `mean_ms`, `p95_ms` | Average time, and the time that 95% of operations stayed under |
| `throughput` | Operations of that type per second of the whole run. Use the `all` rows to compare setups. |
| `index_mb` | Size of all indexes, including the automatic `_id` index. For the added index alone, use `secondary_index_mb` in the run log. |

Don't average the `read`, `write` and `all` rows together.

**`jesica-reproduction/our-results`**

| File | Contents |
|---|---|
| `jesica_raw.csv`, `jesica_summary.csv` | Times measured from Python |
| `jesica_server_raw.csv`, `jesica_server_summary.csv` | Times reported by MongoDB |
| `jesica_vs_paper.csv`, `jesica_server_vs_paper.csv` | Our results next to the paper's. The `paper_` columns were typed in from Tables 2 and 3 of [1]. |
| `environment_jesica.txt` | Software versions. The hardware is the same as in `environment.md`. |

To rebuild `inventory_summary.csv` and `jesica_server_vs_paper.csv` from our published files, run `python summarise.py our-results` in `inventory-benchmark`.

## Limitations

- One client, one laptop, one MongoDB version, and generated data.
- Every product was equally likely to be updated, although real shops have popular items.
- Three runs at 500,000 products in the first repeat (B balanced, D balanced and D read-heavy) were unusually fast: searches took about 90 ms instead of about 160 ms. We didn't find the cause. We kept these runs and report medians.
- An earlier Python-timed run of the base paper test is included but not used in the report.

## Credits

- **Base paper:** [1] K. Inayati and U. Chotijah, "Performance-Storage Trade-Off Analysis of MongoDB Indexing Strategies Using Large-Scale E-Commerce Data," *JESICA*, vol. 3, no. 2, July 2026. The paper published no code, so the scripts here were written from its description.
- **Reference repository:** [KaJoGa/mysql-mongodb-indexing-benchmark](https://github.com/KaJoGa/mysql-mongodb-indexing-benchmark) (MIT licence, commit `51ed8e6`). We ran it early on to check our setup. None of its code is included here.
- **AI assistance:** Claude was used to write the benchmark and test scripts.

The code is under the [MIT licence](LICENSE). `CHANGES.md` lists what differs between these scripts and the versions that produced our results.


## Analysis, integrity test and access-control test (Member 3)

These parts were added after the benchmark runs. They do not change the benchmark code or its timings.

| Folder | What it holds |
|---|---|
| `analysis/` | `analyze_inventory.py`, the tables (`tables/`) and figures (`figures/`) used in the report, and `analyze_output.txt` (the console output) |
| `tests/scripts/` | `integrity_test.py`, `access_control_test.py` and their configuration files |
| `evidence/` | Results (`data/`), console logs (`logs/`) and screenshots (`screenshots/`) of the two tests and of `benchmark.py validate` |

### Tables and figures

Needs `pandas`, `numpy`, `scipy` and `matplotlib` (`pip install pandas numpy scipy matplotlib`). From the repository root:

```
python analysis/analyze_inventory.py
```

It reads `inventory-benchmark/our-results/inventory_runs.csv`, `inventory_run_log.csv` and `inventory_summary.csv`, `jesica-reproduction/our-results/jesica_server_vs_paper.csv` and `evidence/data/*.csv`. It checks that all 108 conditions have 5 runs and that Member 2's summary matches the raw runs, then writes the tables and four figures to `analysis/`. Statistics are medians with min–max, and exact Mann–Whitney U tests (5 vs 5 runs, so the smallest possible p is 0.0079).

### Integrity test (indexes must not change answers)

Run on the team's data (the same data as the benchmark, from `generate.py`). The test needs a MongoDB server without a password on port 27017:

```
docker run -d --name mongo-noauth -p 27017:27017 mongo
docker exec mongo-noauth mongod --version
cd inventory-benchmark
python benchmark.py load
python benchmark.py validate
cd ..
python tests/scripts/integrity_test.py --uri mongodb://localhost:27017 --db inventory_bench --source-coll master_100000 --coll products_integrity --configs tests/scripts/inventory_index_configs.json --queries tests/scripts/inventory_queries.json --updates 5000 --out evidence/data/integrity_results.csv
```

Expected: `benchmark.py load` reports 4,949 low-stock products at 100,000 products and `validate` ends with `VALIDATION PASSED`. The integrity test ends with `PASS: every index setup gave identical results (and identical data after updates)`. q01 returns 4,949 documents. The partial index (setup D) is used for q01, q02, q05, q07, q08 and q09, and not for q03, q04, q06 and q10. The test drops and refills only `products_integrity`; the master collection is never changed.

### Access-control test

This test needs a server with authentication on (a separate server, not the one above):

```
docker run -d --name mongo-auth -e MONGO_INITDB_ROOT_USERNAME=admin -e MONGO_INITDB_ROOT_PASSWORD=CHANGE_ME_PASSWORD -p 27018:27017 mongo
```
```
$uri = "mongodb://admin:CHANGE_ME_PASSWORD@localhost:27018/?authSource=admin"
python tests/scripts/access_control_test.py --admin-uri $uri --host localhost:27018 --db index_test --out evidence/data/access_control_results.csv
```

Expected: 20 of 20 checks pass. Roles `ac_reader` (find, listIndexes), `ac_tuner` (find, listIndexes, createIndex, dropIndex), `ac_app` (find, insert, update, remove; the test tries find and insert) and an unauthenticated connection are each tried on 5 operations and compared with the expected result. Use a variable for the connection string, as above, and do not write the password into any file.

(`access-control-test/access_control_test.py` is Member 2's separate test of an application role on the benchmark server, port 27018, MongoDB 8.2.12.)

### Environment of these tests

| | Benchmark (`inventory-benchmark/`, `jesica-reproduction/`) | Integrity and access-control tests (`evidence/`) |
|---|---|---|
| MongoDB | 8.2.12, native Windows service | 9.0.9, Docker (`mongo` image) |
| Run by | Member 2 | Member 3 |
| What is measured | time and storage | correctness and permissions (no timings) |

### Notes

* The `evidence/logs/*.txt` files are console output saved from PowerShell.
* Tests ran on MongoDB 9.0.9 and the benchmark on 8.2.12. The tests check correctness, which does not depend on timing.
* AI assistance: the analysis and test scripts and the draft of the results text were written with the help of an AI assistant and were checked and run by the team. 

