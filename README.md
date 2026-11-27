# hmm-mm

An offline Python map matcher that infers a vehicle's route from noisy GPS fixes on a directed road network using a hand-written hidden Markov model.

| Noisy avenue turn | Parallel frontage entrance | Noise × sampling interval |
|:---:|:---:|:---:|
| [![GPS and two matched routes](docs/assets/trajectory_comparison.png)](docs/assets/trajectory_comparison.png) | [![Effect of transitions and heading](docs/assets/hard_case_zoom.png)](docs/assets/hard_case_zoom.png) | [![Route mismatch curves](docs/assets/benchmark_rmf_curve.png)](docs/assets/benchmark_rmf_curve.png) |

<!-- benchmark:start -->

| Method | RMF ↓ | Edge accuracy ↑ | Matched length ↑ | Points/s ↑ | ms/track ↓ | HMM speedup |
|---|---:|---:|---:|---:|---:|---:|
| NN | 1.324 | 54.3% | 69.9% | 34,891 | 1.02 | — |
| HMM naive | 1.091 | 65.1% | 76.9% | 4,557 | 7.79 | 1.00x |
| HMM cached | 1.091 | 65.1% | 76.9% | 10,823 | 3.28 | 2.38x |

<!-- benchmark:end -->

The table averages accuracy and route metrics across two synthetic drives and twelve degradation settings. Timing includes candidate lookup, decoding and route reconstruction. Each track starts with an empty routing cache. The JSON records the environment, all per-track timings, route errors and segment counts. [Measured results](docs/assets/benchmark.json)

## Reproduce locally

From the repository root, use Python 3.10+ and install the development dependencies once in a virtual environment.

```sh
python -m pip install -e ".[dev]"
```

With dependencies installed, the test suite and full benchmark ran offline in 3.71 seconds combined on the reference Windows machine (Python 3.13.12, Shapely 2.1.2, Matplotlib 3.10.8). The complete benchmark renders all three figures and prints the table above.

```sh
ruff check .
python -m pytest
python benchmarks/run_benchmark.py
hmm-mm data/sample/network.geojson data/sample/track.csv -o match.json
```

For a fresh air-gapped machine, build a wheelhouse once on a connected machine with matching OS, architecture and Python, then transfer the wheels and the repository.

```sh
python -m pip wheel --wheel-dir wheelhouse ".[dev]"
# On the offline machine, from the checkout
python -m pip install --no-index --find-links wheelhouse "hmm-mm[dev]"
```

## Model and engineering

For observation $z_t$ and projected candidate $c$, let $d_\\perp$ be their metric distance. The optional wrapped course difference $\\Delta\\theta$ is measured in degrees. The emission score is

$$
\\log p(z_t\\mid c)=-\\log(\\sqrt{2\\pi}\\sigma_z)-\\frac{d_\\perp^2}{2\\sigma_z^2}-\\frac{(\\Delta\\theta)^2}{2\\sigma_\\theta^2}.
$$

The heading term applies when the centered GPS displacement exceeds $2\\sigma_z$. Disable it with `--no-heading`. For calibration, `estimate_sigma` scales the median absolute perpendicular residual about zero by $1/0.67449$. The benchmark supplies the injected noise scale to the HMM.

For consecutive fixes, let $d_g$ be their straight-line displacement and $d_r$ the shortest legal distance between projections. The transition score is

$$
\\log p(c_t\\mid c_{t-1})=-\\log\\beta-\\frac{|d_r-d_g|}{\\beta}.
$$

- **Geometry.** WGS84 or GCJ-02 input is normalized and projected into a local equirectangular plane centered at the first road vertex. A Shapely STRtree radius query retrieves nearby LineStrings. Segment projection gives the precise snap, distance, local tangent bearing and offset scaled to the declared edge length. This local plane targets city-sized networks.
- **Routing.** Dijkstra follows explicit node IDs. A geometric crossing alone creates no junction. Partial first and last edges contribute to each route. Moving backward on a one-way edge requires a legal directed loop. The distance budget is the smaller of an absolute maximum and a chord-scaled limit with slack. A bounded LRU stores node-pair paths and the radius of failed searches. A later search with a larger radius can still succeed.
- **Decoding.** Log-Viterbi retains predecessor indices and backtracks each continuous segment. A fix outside the search radius receives a null match. A layer with candidates but no feasible transition starts a new segment. Both cases are visible in the output. The NN baseline chooses each projection independently. Both decoders use the same route reconstruction and break rules for evaluation.

The distance model and route mismatch definition follow Newson and Krumm, *Hidden Markov Map Matching Through Noise and Sparseness* (ACM SIGSPATIAL 2009). [Paper](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/12/map-matching-ACM-GIS-camera-ready.pdf)

## Benchmark design

The bundled road network has 88 directed edges, including paired directions, a one-way top street, a frontage road connected only at its ends, and a flyover crossing the grid on separate nodes. All coordinates and tracks are synthetic. Two hand-specified, 120-second truth routes are independent of the shortest-path solver. Each drives at constant along-route speed from a specified first offset to a specified last offset.

Each route has its own fixed seed. Independent Gaussian noise is applied to the east and north coordinates at 1 Hz and the same noisy series is subsampled at 1, 10, 30 and 60 seconds. Noise standard deviations are 5, 15 and 30 metres. The full grid contains 24 tracks per method. Filtering is off. Each timing is the median of three complete matches; throughput is total points divided by summed median times. The script checks that naive and cached HMM produce identical states, segment boundaries and routed intervals for every track.

$$
\\mathrm{RMF}=\\frac{d_-+d_+}{d_{\\mathrm{true}}}
$$

Here $d_-$ is omitted truth length and $d_+$ is excess predicted length. An interval sweep computes overlap on each directed edge, counting traversal multiplicity and fractional endpoints. Repeated excess traversals can push RMF above one. Gaps add no predicted distance. Edge accuracy is the share of all fixes with the correct directed edge. Matched length ratio is overlap divided by truth length. The route metric measures directed length coverage and does not distinguish permutations that have identical edge coverage.

At 10 s and 30 s the HMM recovers the frontage route well. With dense noisy fixes, projected offsets can reverse between observations; enforcing one-way travel can introduce loops or breaks. At 60 s, only three fixes cover each two-minute drive and distinct legal paths fit the same observations. The curves include those failures. Dotted NN connectors in the avenue figure join consecutive projections across breaks for visualization and contribute zero routed distance. The hard-case figure isolates the frontage entrance and shows the effect of turning the heading term on for the same fixes.

## Input and output

| Input | Format |
|---|---|
| Network | Link GeoJSON FeatureCollection with LineString features, or CSV with WKT in `polyline` or `geometry`. Every row supplies `from_node` and `to_node`. |
| Edge identity and scale | Optional `link_id` or `edge_id`. Missing IDs become `link_1`, `link_2`, etc. Positive `length` is in metres, otherwise geometric length is used. |
| Direction | Vertices run from start to end. Supply a separate edge for reverse travel. Legacy `start_point` and `end_point` fields may be present. |
| GPS | A single track CSV with strictly increasing numeric `time` in seconds and `lon,lat` in degrees. Select `--network-crs` and `--gps-crs` independently. |
| JSON output | One row per retained fix with timestamp, segment ID, directed edge, offset, distance, snapped WGS84 lon/lat and directed route intervals since the previous fix. |

Use `--dwell-m` to merge consecutive nearby fixes into their first representative and `--spike-mps` to remove isolated speed spikes with a plausible direct bypass. Both default to zero. `--method nn` selects nearest neighbor and `--naive` runs HMM with unbounded, uncached node searches. Both HMM modes enforce the same final transition limits. Use `--output-dir` on the benchmark to keep a separate measurement run.

## 中文摘要

本项目在米制有向路网上手写 HMM 地图匹配。内置合成路网、两条真值路径和固定种子，可离线复现定位噪声与稀疏采样实验。结果保留每个采样点的匹配状态、断链位置和实际推断的路段；三张图及所有指标均由同一个 benchmark 生成。
