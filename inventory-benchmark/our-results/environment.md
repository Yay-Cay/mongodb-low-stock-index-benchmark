# Environment for the inventory benchmark  
  
Recorded: 2026-12-22 11:29  
  
CPU: Intel(R) Core(TM) i5-14450HX, 10 cores, 16 threads  
RAM: 31.7 GB  
Disk: NVMe Micron_3500_MTFDKBA1T0TGD-1BK15ABYY (SSD)  
OS: Microsoft Windows 11 Home Single Language 10.0.26300  
MongoDB: 8.2.12, native Windows service, standalone, no Docker limits  
WiredTiger cache limit: 15.4 GB (default)  
Write concern: standalone default (w:1)  
Python: 3.12.0, PyMongo: 4.20.3  
  
Sizes: [100000, 500000, 1000000]; clients: 1; repetitions: 5  
Measured operations per run: 1000; warm-up: 100 (discarded)  
Data seed: 42; the operation seed is in inventory_runs.csv  
throughput = operations of that op_type / wall time of the whole mixed run  
index_mb = all indexes including _id; secondary_index_mb is in inventory_run_log.csv
