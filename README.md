# Threshold FHE decryption on velox

Threshold decryption of LWE ciphertexts with secure multi-party computation,
after Zyskind, Zarchy, Leibovich and Peikert, "High-Throughput Universally
Composable Threshold FHE Decryption" (CCS 2025). The secret key is
secret-shared. The ciphertext noise is removed inside the MPC before anything
is opened, because an opened noise leaks the key. See `src/lib.rs` for the
scheme and the steps.

The application runs on the [velox](https://github.com/scalable-mpc/velox) MPC
engine, through its Planner, over the field Mersenne-127 only. It was in the
velox repository as `apps/fhe_decrypt` (velox issue 10) until 2026-12; this
repository keeps its history.

Two methods remove the noise (`--method`):

- `carry` (default): the Planner's `Mod2m`, a masked reveal and then a carry
  tree of 6 multiplication rounds.
- `table`: the lookup tables of the paper (`src/lookup_tables.rs`), 4 rounds
  that do not need the ciphertext, then 2 reveals.

## Engine version

`Cargo.toml` pins velox to one commit (`rev`), and `Cargo.lock` is committed.
To move to a newer engine, change `rev`, run `cargo update -p velox`, and run the
checks below.

### Use a local velox checkout

To build against a local velox, put this in `.cargo/config.toml` (do not commit
it):

```toml
[patch."https://github.com/scalable-mpc/velox.git"]
velox = { path = "../velox/velox" }
```

## Build

```bash
cargo build --release
cargo test --release
```

## Run on one machine

1. **Configuration files.** Build the velox `config` binary at the pinned commit,
   and generate the files for `n` parties. The script reads them from
   `testdata/<n>/`. The command also writes `ip_file` in the current directory.

   ```bash
   cargo install --git https://github.com/scalable-mpc/velox.git --rev 83ab98bbb0f1d962ec55970152a92d76fa65c279 config
   mkdir -p testdata/10
   config --base_port 15000 --client_base_port 19000 --client_run_port 19500 --NumNodes 10 --blocksize 100 --delay 100 --target testdata/10/ --local true
   ```

2. **Key and ciphertexts.** `testdata/fhe/gen_lwe.py` writes `key.txt` (read by
   party 0 only, which deals the key bits), `ciphertexts.txt` (read by every
   party) and `plaintexts.txt` (the expected bits) into `testdata/fhe/`:

   ```bash
   python3 testdata/fhe/gen_lwe.py --num 64 --seed 1
   ```

3. **Run.** `scripts/test_fhe_decrypt.sh {num_parties} {comp} [method] [rand_batches]`.
   `{comp}` must be at least 2; use 10.

   ```bash
   bash scripts/test_fhe_decrypt.sh 10 10 carry
   bash scripts/test_fhe_decrypt.sh 10 10 table
   ```

   `TESTDIR` (configuration folder) and `TYPE` (build profile, default
   `release`) change the defaults.

4. **Results.** The syncer writes the phase latencies to
   `logs/syncer_fhe_<method>_n_<n>_<comp>.log`. The run is done when this log
   shows `status {"output"}`. Each party writes
   `logs/party-<i>-fhe_<method>_n_<n>_<comp>.log`, which has the line
   `FheDecrypt: online latency <ms> ms for <k> ciphertexts` and then
   `FheDecrypt: plaintexts ...` with the decrypted bits. Compare them with
   `testdata/fhe/plaintexts.txt`.

## Benchmark

`scripts/bench_fhe_decrypt.py run` writes a key and ciphertexts for each point
with `gen_lwe.py`, runs the 10-party configuration, checks every party's bits
against `plaintexts.txt`, and writes one CSV row for each run
(`logs/bench_fhe_decrypt.csv`). `scripts/bench_fhe_decrypt.py report` prints the
medians. Each run overwrites `testdata/fhe/{key,ciphertexts,plaintexts}.txt`.

### Local results

Measured on 2026-12-07 on one Apple M5 laptop (10 cores, 16 GB, macOS), with
all 10 parties and the syncer on this machine, `--comp 10`. Engine: velox
`83ab98b` (the pinned commit), rustc 1.97.1, release build. Command:
`scripts/bench_fhe_decrypt.py run --reps 3`, one point at a time.

Each time is the median of 3 runs, in milliseconds. The phase columns are at
the (n − t)-th party, from the syncer's phase latencies. "App online" is the
time that party 0 logs from the moment the key (and, for `table`, the tables)
is ready to the opened outputs. "Footprint" is the largest sum of the physical
footprints of all 11 processes during the 3 runs. "Runs ok" counts the runs in
which all 10 parties printed their bits and all bits were correct.

| method | ciphertexts | preprocessing | online | verification | output | total | app online | footprint | runs ok |
|---|---|---|---|---|---|---|---|---|---|
| carry | 64 | 248 | 26 | 47 | 34 | 358 | 106 | 0.5 GB | 3/3 |
| carry | 256 | 497 | 46 | 79 | 37 | 679 | 172 | 1.0 GB | 3/3 |
| carry | 1024 | 1,463 | 121 | 213 | 54 | 1,872 | 385 | 2.9 GB | 3/3 |
| table | 64 | 547 | 186 | 145 | 33 | 887 | 183 | 1.8 GB | 3/3 |
| table | 256 | 1,685 | 751 | 828 | 41 | 3,316 | 881 | 6.2 GB | 3/3 |
| table | 1024 | not run: predicted footprint about 24 GB | | | | | | | |

- All bits were correct in all 15 runs.
- The memory budget of the laptop runs was 10 GB for all processes together.
  The footprint of `table` grows by about 23 MB for each ciphertext (2351
  multiplications each, against 88 for `carry`), so `table` with 512 (about
  12 GB) or 1024 ciphertexts was not run.

Note: the generated `nodes-<i>.json` files set `"client_addr": "0.0.0.0:5000"`.
On macOS, the AirPlay Receiver also listens on port 5000, and the syncer then
cannot bind. Turn off the AirPlay Receiver, or change `client_addr` in each
`nodes-<i>.json` to a free port.
