# hmm-mm

[![CI](https://github.com/stopbye/one_for_map-matching/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/stopbye/one_for_map-matching/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

An offline Python map matcher that infers a vehicle's route from noisy GPS fixes on a directed road network using a hand-written hidden Markov model.

**[Inspect a Shanghai flyover failure](https://stopbye.github.io/one_for_map-matching/shanghai-drive.html#fix=169)** · [中文实车验证报告](docs/urban-validation.md) · **[Open the motion replay](https://stopbye.github.io/one_for_map-matching/)** · [100 full trips](#100-full-trips-on-directed-road-networks) · [Seattle case study](#seattle-case-study)

### Interactive route map · 上海实车轨迹

[![Shanghai flyover at observation 170. Green follows the inferred road, orange shows GPS observations, and the two positions are 14.8 m apart.](docs/assets/shanghai-map.png)](https://stopbye.github.io/one_for_map-matching/shanghai-drive.html#fix=169)

[Explore the full 18.19 km drive](https://stopbye.github.io/one_for_map-matching/shanghai-drive.html) or [jump to observation 170](https://stopbye.github.io/one_for_map-matching/shanghai-drive.html#fix=169). Toggle the road network, GPS observations and decoded route, then step through the fixes to see which road the algorithm chose.

### Try the bundled GPS track

From the checkout in a Python 3.10+ virtual environment:

```sh
python -m pip install -e .
hmm-mm data/sample/network.geojson data/sample/track.csv -o match.json --report trip.html
```

In the second output row, the fix at 10 s snaps to edge `E0_1`, 17.92 m from the measurement. Its route interval advances from 17.93 to 121.83 m along that road. For an offline visual example, open `docs/index.html` from the checkout. The replay shows three controlled tracks and draws the decoder's routed intervals at each observation.

## Elevated roads and tunnel outages

| Test | Evidence | Default HMM | Nearest road |
|---|---|---:|---:|
| Shanghai flyovers and parallel surface roads | 9 drives, 8 camera-resolved windows and 1 uncertain | 7/8 correct levels | 4/8 |
| Hong Kong Cross-Harbour Tunnel | One crossing, two receivers, 152–162 s GNSS outages | Connected through the named tunnel on both | Both disconnected |
| Geometric crossings without shared nodes | 426 road-pair encounters across 57 trips with reference routes | 409/426 reference side only | 311/426 |

The Shanghai dashcam labels were recorded by one AI reviewer before decoding. They score one selected observation per drive. The Hong Kong reference trajectory measures geometric error through the gap. The worldwide crossing test measures directed-road choice. [Methods, failure analysis and reproduction commands](docs/urban-validation.md)

Open the generated `trip.html` to inspect your own matched intervals, interruptions and exact ties between optimal road choices. The report works offline with the same inputs as the JSON CLI.

## Seattle case study

Two observations taken ten seconds apart moved **2.23 m**. The HMM found a legal **83.45 m** route by travelling to the end of the road and coming back. Sharing one estimated position across a cluster of low-motion fixes removes that reversal. The published reference sequence uses only the forward direction here.

![GPS jitter near a junction, with both inferred routes](docs/assets/seattle_case.png)

| Sampling interval | GPS fixes | Nearest neighbor | hmm-mm | GoTrackIt |
|---|---:|---:|---:|---:|
| 1 s | 7,531 | 143.286% | **1.759%** | 2.243% |
| 10 s | 756 | 60.637% | 0.164% | **0.111%** |
| 30 s | 254 | 41.867% | **1.998%** | 4.578% |

Lower is better. Each percentage is missing plus extra directed edge length after aligning the two edge sequences in order, divided by the 80.06 km reference edge length. These are three samplings of one drive used during development. At 10 s, all methods returned a match for every fix. GoTrackIt recovered the route with 88.85 m missing and zero extra edge length. Our HMM missed the same length and added 42.18 m. [Protocol and results](docs/seattle.md) · [Machine-readable comparisons](docs/assets/seattle_comparison.json)

To reproduce the real-data comparison in a virtual environment, run the following commands from the checkout. The first run downloads three checksum-verified files from Microsoft Research. Subsequent runs use the local cache.

```sh
python -m pip install -e ".[seattle]"
python benchmarks/seattle.py --suite
```

## 100 full trips on directed road networks

We ran every record in [Kubicka et al.'s worldwide dataset](https://doi.org/10.5281/zenodo.57731) with frozen defaults. For each trip the matcher receives its supplied directed graph and every tenth GPS observation plus the last fix. It decodes the full trajectory, including travel between fixes. Only after decoding do we compare the inferred directed-edge sequence against the hand-corrected route. Reference labels are never used to select roads. Each graph contains 649 to 307,388 nonzero-length directed edges. These are dataset-supplied trip networks; vehicle type is unverified.

Across 100 records we evaluated 24,860 sampled fixes and 2,674.27 km of reference routes. The error is missing plus extra directed-edge length after order-sensitive alignment, divided by reference length. The median gives each trip one vote. P90 is the 90th ordered value. The pooled result gives each reference metre equal weight.

| Matcher | Median trip error | P90 trip error | Pooled length error | Unmatched fixes |
|---|---:|---:|---:|---:|
| Nearest projection | 51.59% | 122.20% | 58.73% | 1,372 |
| HMM, stop anchor off | 1.20% | 6.00% | 2.69% | 1,372 |
| HMM, default | **1.09%** | **5.97%** | **2.39%** | 1,372 |

The default HMM beat nearest on 99 trips and tied on one. It produced a single continuous segment with every fix matched on 85 trips. Seven trips had full coverage, one segment and effectively zero missing-plus-extra distance (tolerance 0.00001 m). With an ordered-error threshold of 1%, 49 trips passed; at 5%, 84 passed; at 10%, 96 passed. An exact directed-edge sequence still leaves within-edge positions unverified. Records 0–2 were previously inspected. On the remaining 97 the median error was 1.09% and pooled error was 2.44%. Seattle remains a separate development case with an external GoTrackIt comparison. The 100-trip comparison uses nearest and anchor-off baselines.

**Inspect the actual trips** on maps with independent layers for the road network, observed fixes, reference route and routed intervals. Background roads are thinned only for display.

| Trip | Why inspect it | Main observation |
|---|---|---|
| [20 · near the median](https://stopbye.github.io/one_for_map-matching/trip-20.html) | Typical ordered error | 1.08% error over 40.04 km, with one unmatched fix. |
| [43 · largest ordered error](https://stopbye.github.io/one_for_map-matching/trip-43.html) | Wrong-road travel and omissions | 7.51 km missing and 6.64 km extra over 59.23 km. |
| [54 · most unmatched fixes](https://stopbye.github.io/one_for_map-matching/trip-54.html) | Coverage and continuity | 1,297 of 1,933 fixes unmatched, 54 segments; route error alone is 5.97%. |
| [2 · previous external example](https://stopbye.github.io/one_for_map-matching/worldwide-trip.html) | Reproduce the earlier example | 941.86 m extra, 33 unmatched fixes. |

To reproduce, install the project, download the ZIP from Zenodo and run the commands below. The loader verifies the archive checksum. Each trip uses the input time values as supplied. Every tenth observation need not represent ten seconds. GPS coverage and whole-edge route agreement measure different outcomes; there are no per-fix road labels in this evaluation.

```sh
python benchmarks/worldwide.py map-matching-dataset.zip > worldwide.json
python benchmarks/worldwide.py map-matching-dataset.zip --record 43 --map trip-43.html
```

[All trip results and archive checksum](docs/assets/worldwide.json)

## Travel-time attribution on parallel road levels

The corridor benchmark compares an entire upper route with an entire surface route through the same two sections. It evaluates selection at equal observed time coverage and reports slow-passage retention. The Chengdu archive supports corridor screening and cadence estimation. The actual seconds put on the wrong level remain unmeasured. In controlled replay, the benefit of the whole-route score reverses with stronger noise. [Chengdu study and reproduction commands (Chinese)](docs/成都拥堵归因研究方案.md)

Run the controlled replay with the included aggregate cadence and no taxi-level input.

```sh
python -m pip install -e .
python benchmarks/corridor_replay.py --trips 100 --cadence-report docs/assets/chengdu-cadence.json
```

[Reference replay](docs/assets/corridor-replay.json) · [Higher-noise replay](docs/assets/corridor-replay-stress.json) · [Public-route comparison](docs/assets/public-route-confidence.json)

## Synthetic noise and sampling experiments

| Noisy avenue turn | Parallel frontage entrance | Noise × sampling interval |
|:---:|:---:|:---:|
| [![GPS and two matched routes](docs/assets/trajectory_comparison.png)](docs/assets/trajectory_comparison.png) | [![Effect of transitions and heading](docs/assets/hard_case_zoom.png)](docs/assets/hard_case_zoom.png) | [![Route mismatch curves](docs/assets/benchmark_rmf_curve.png)](docs/assets/benchmark_rmf_curve.png) |

<!-- benchmark:start -->

| Method | RMF ↓ | Edge accuracy ↑ | Matched length ↑ | Points/s ↑ | ms/track ↓ | HMM speedup |
|---|---:|---:|---:|---:|---:|---:|
| NN | 0.799 | 54.3% | 62.8% | 32,145 | 1.10 | — |
| HMM naive | 0.308 | 74.7% | 83.1% | 7,530 | 4.71 | 1.00x |
| HMM cached | 0.308 | 74.7% | 83.1% | 11,609 | 3.06 | 1.54x |

<!-- benchmark:end -->

The table averages accuracy and route metrics across two synthetic drives and twelve degradation settings. Timing includes candidate lookup, decoding and route reconstruction. Each track starts with an empty routing cache. The JSON records the environment, all per-track timings, route errors and segment counts. [Measured results](docs/assets/benchmark.json)

## Reproduce locally

From the repository root, use Python 3.10+ and install the development dependencies once in a virtual environment.

```sh
python -m pip install -e ".[dev]"
```

With dependencies installed, the tests and benchmark run offline. The benchmark renders all three figures and prints the table above.

```sh
ruff check .
python -m pytest
python benchmarks/run_benchmark.py
hmm-mm data/sample/network.geojson data/sample/track.csv -o match.json
```

As a Python library:

```python
from hmm_mm import Config, Fix, RoadGraph, match

graph = RoadGraph.load("data/sample/network.geojson")
fixes = [
    Fix(0.0, *graph.plane.project(-99.999793, 40.000985)),
    Fix(10.0, *graph.plane.project(-99.998536, 40.000906)),
]
result = match(graph, fixes, Config(sigma=15.0))
```

For a fresh air-gapped machine, build a wheelhouse once on a connected machine with matching OS, architecture and Python, then transfer the wheels and the repository.

```sh
python -m pip wheel --wheel-dir wheelhouse ".[dev]"
# On the offline machine, from the checkout
python -m pip install --no-index --find-links wheelhouse "hmm-mm[dev]"
```

## Model and engineering

For observation $z_t$ and projected candidate $c$, let $d_z$ be the metric distance from the raw fix to the candidate snap. The optional wrapped course difference $\Delta\theta$ is measured in degrees. The emission score is

$$
\log p(z_t\mid c)=-\log(\sqrt{2\pi}\sigma_z)-\frac{d_z^2}{2\sigma_z^2}-\frac{(\Delta\theta)^2}{2\sigma_\theta^2}.
$$

The heading term applies when the centered displacement between the estimated positions exceeds $2\sigma_z$. Disable it with `--no-heading`. For calibration, `estimate_sigma` scales the median absolute perpendicular residual about zero by $1/0.67449$. The benchmark supplies the injected noise scale to the HMM.

For dense tracks, the HMM estimates each position from its measured fix and up to four neighboring pairs within a four-second half-window. Each pair interpolates to the central timestamp, which preserves constant velocity under irregular sampling. Each pair gets weight two and the central fix gets weight one. Track ends and fixes without a pair keep their measured positions. An empty candidate layer stops the window, and corrections larger than twice the GPS noise scale are discarded. Set `--smooth-window-s 0` to disable this interpolation.

A separate stop rule groups at least three consecutive fixes within half a noise scale of the first fix, spanning at least five seconds, with gaps of at most 30 seconds. Zero motion or a net displacement below 85% of the accumulated GPS displacement qualifies the cluster. Its median position anchors the snaps while the output retains each timestamp and GPS residual. Four or more nonzero steps with successive directions less than 90° apart provide evidence of continuing movement, preserving a sampled slow bend. A sufficiently smooth GPS drift can also pass this heuristic. In the controlled replay the 3.5 m radius bend retains 10.87 m of routed travel (previously 0.00 m at commit `0bdb86d`), the straight track retains 6.00 m, and the parked track accumulates 0.00 m. Run `python benchmarks/motion_replay.py` to rebuild the replay data. `--no-stop-anchor` disables it.

Only roads within the raw fix's search radius enter the HMM. The position estimate sets the snap on each road. If a snap would exceed the raw radius, the algorithm uses the raw fix's closest projection on that road. The output distance and emission score both use the raw fix-to-snap residual.

For consecutive fixes, let $d_g$ be the straight-line displacement between their estimated positions and $d_r$ the shortest legal distance between projections. The transition score is

$$
\log p(c_t\mid c_{t-1})=-\log\beta-\frac{|d_r-d_g|}{\beta}.
$$

- **Geometry.** WGS84 or GCJ-02 input is normalized and projected into a local equirectangular plane centered at the first road vertex. A Shapely STRtree radius query retrieves nearby LineStrings. Segment projection gives the precise snap, distance, local tangent bearing and offset scaled to the declared edge length. This local plane targets city-sized networks.
- **Routing.** Dijkstra follows explicit node IDs. A geometric crossing alone creates no junction. Partial first and last edges contribute to each route. Moving backward on a one-way edge requires a legal directed loop. The route budget is the minimum of the absolute maximum, the chord-scaled budget with slack, and elapsed seconds times `--max-speed-mps` (default 55.6) plus two GPS noise scales. A bounded LRU stores node-pair paths and the radius of failed searches. A later search with a larger radius can still succeed.
- **Decoding.** Log-Viterbi retains predecessor indices and backtracks each continuous segment. A fix outside the search radius receives a null match. A layer with candidates but no feasible transition starts a new segment. Both cases are visible in the output. The NN baseline chooses each projection independently. Both decoders use the same route reconstruction and break rules for evaluation.

The distance model and route mismatch definition follow Newson and Krumm, *Hidden Markov Map Matching Through Noise and Sparseness* (ACM SIGSPATIAL 2009). [Paper](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/12/map-matching-ACM-GIS-camera-ready.pdf)

## Benchmark design

The bundled road network has 88 directed edges, including paired directions, a one-way top street, a frontage road connected only at its ends, and a flyover crossing the grid on separate nodes. All coordinates and tracks are synthetic. Two hand-specified, 120-second truth routes are independent of the shortest-path solver. Each drives at constant along-route speed from a specified first offset to a specified last offset.

Each route has its own fixed seed. Independent Gaussian noise is applied to the east and north coordinates at 1 Hz and the same noisy series is subsampled at 1, 10, 30 and 60 seconds. Noise standard deviations are 5, 15 and 30 metres. The full grid contains 24 tracks per method. Dwell and spike removal are off. The HMM uses its default four-second smoothing half-window. Each timing is the median of three complete matches; throughput is total points divided by summed median times. The script checks that naive and cached HMM produce identical states, segment boundaries and routed intervals for every track.

$$
\mathrm{RMF}=\frac{d_-+d_+}{d_{\mathrm{true}}}
$$

Here $d_-$ is omitted truth length and $d_+$ is excess predicted length. An interval sweep computes overlap on each directed edge, counting traversal multiplicity and fractional endpoints. Repeated excess traversals can push RMF above one. Gaps add no predicted distance. Edge accuracy is the share of all fixes with the correct directed edge. Matched length ratio is overlap divided by truth length. The route metric measures directed length coverage and does not distinguish permutations that have identical edge coverage.

At 1 s, mean HMM RMF is 0.007, 0.056 and 0.668 at the three increasing noise levels. At 10 s and 30 s the HMM recovers the frontage route well. At 60 s, only three fixes cover each two-minute drive and distinct legal paths fit the same observations. The curves include those failures. Dotted NN connectors in the avenue figure join consecutive projections across breaks for visualization and contribute zero routed distance. The hard-case figure isolates the frontage entrance and shows the effect of turning the heading term on for the same fixes.

## Input and output

| Input | Format |
|---|---|
| Network | Link GeoJSON FeatureCollection with LineString features, or CSV with WKT in `polyline` or `geometry`. Every row supplies `from_node` and `to_node`. |
| Edge identity and scale | Optional `link_id` or `edge_id`. Missing IDs become `link_1`, `link_2`, etc. A supplied `length` must be positive and in metres. Omit it to use geometric length. |
| Direction | Vertices run from start to end. Supply a separate edge for reverse travel. Legacy `start_point` and `end_point` fields may be present. |
| GPS | A single track CSV with strictly increasing numeric `time` in seconds and `lon,lat` in degrees. Optional `heading` is in degrees clockwise from north and `speed_mps` in metres per second. Select `--network-crs` and `--gps-crs` independently. |
| JSON output | One row per retained fix with timestamp, segment ID, directed edge, offset, distance, snapped WGS84 lon/lat and directed route intervals since the previous fix. |

Use `--dwell-m` to merge consecutive nearby fixes into their first representative and `--spike-mps` to remove isolated speed spikes with a plausible direct bypass. Both default to zero. `--method nn` selects nearest neighbor and `--naive` runs HMM with unbounded, uncached node searches. Both HMM modes enforce the same final transition limits. Use `--output-dir` on the benchmark to keep a separate measurement run.

Each output row includes `break_reason`. A continuous leg has a null reason. The other values identify the first fix (`start`), an empty candidate layer (`no_candidate`), resumption (`after_gap`), or a failed connection. `speed_limit` means the selected projections can connect under the spatial budget when the travel-time cap is lifted. `no_route_within_budget` also covers disconnected roads.

For the HMM, add `--confidence` to include `road_margin` for matched fixes. This is the complete-segment log-score gap to the best path that uses a different directed edge at the fix. A tie produces zero and a missing rival produces `null`. The score describes competition at the fix. The corridor benchmark also compares routes that share endpoint edges.

## 中文摘要

输入 GPS 和有向路网，输出逐点匹配、实际推断的路段区间和断链原因。西雅图案例演示了两个相距 2.23 米的定位点如何产生 83.45 米的虚假折返，以及停留点处理怎样消除这段折返。真实路线对照与可控噪声实验分别衡量有序路段恢复和部分路段的距离误差。

[交互回放](https://stopbye.github.io/one_for_map-matching/)可逐点查看慢弯、直线慢行和停车抖动。完整路网验证覆盖 100 条公开轨迹，逐行程有序路段误差中位数 1.09%，按里程汇总为 2.39%。页面提供典型行程、最大路线误差与未匹配点最多的整程对照地图。

[算法说明](docs/有向路网地图匹配算法说明.md) · [桥上桥下案例](docs/车辆轨迹地图匹配.md) · [成都出租车匹配评估](docs/成都出租车匹配评估.md)
