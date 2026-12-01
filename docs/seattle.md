# Seattle route evaluation

Newson and Krumm published a GPS trace, a road network and an ordered list of directed road edges for one drive on 17 January 2009. The record covers 02:06:51 UTC elapsed time and contains 7,531 fixes. All matcher inputs come from the GPS and road files. The release includes reference edge order and direction. Per-fix truth, endpoint offsets and independently measured stop times are unavailable. [Microsoft Research dataset and paper](https://www.microsoft.com/en-us/research/publication/hidden-markov-map-matching-noise-sparseness/)

## From the source files to a shared comparison

1. Download and verify the three source files. Keep the first observation, sample the first subsequent fix at least the requested number of seconds later, and always retain the last fix. The sampling interval is a minimum between regular selections. Gaps in reception remain.
2. Select a corridor using the sampled GPS line simplified by 0.001 degrees and buffered by 0.015 degrees. This geographic buffer trims the input network for the benchmark. Each matcher receives the same physical roads and directional permissions. Self-loops and zero-length geometries are excluded. The loader checks that every reference edge remains available.
3. Join dangling endpoints at identical source coordinates when exactly two endpoint IDs occur there, both have degree one in the full road file, and their first seven ID digits differ. This Seattle-specific rule runs before loading truth. At 10 s it joins 257 pairs. On raw IDs the reference itself has 14 disconnected transitions. After the joins it has zero. Ordinary library inputs retain their explicit node IDs.
4. Run nearest projections, the in-repo HMM and GoTrackIt 0.3.26. All use a 75 m candidate radius. GoTrackIt uses compact internal IDs, UTM zone 10N, the full cropped graph, and its default scoring parameters. Its GPS densification is off and duplicate threshold is zero. The in-repo HMM uses its default settings, including a 15 m assumed noise scale. GoTrackIt's returned links, including its own route completion, map back to the source IDs and directions. The comparison performs no additional shortest-path completion on either output. [GoTrackIt release](https://pypi.org/project/gotrackit/0.3.26/)
5. Collapse adjacent reports of the same directed edge in each prediction. Align to the reference using a length-weighted longest common subsequence. Only identical direction and ID can align. Each traversal can be used once. Missing and extra metres use full edge lengths measured in the same local metric plane. This evaluates ordered road identity. Partial travel along a correctly identified edge requires separate interval-level evidence. The synthetic benchmark supplies that evidence.

The JSON includes the reference and inferred sequence lengths, unmatched length on each side, and the number of consecutive reported edges whose endpoint IDs disagree. Local segment breaks are recorded separately. Two edges can share a node even when the decoder starts a new segment. On dense tracks, repeated wrong-road visits can produce error above 100%.

## The ten-second stop

From 21:18:51 to 21:19:01 UTC, the two GPS points moved 2.23 m. With stop anchoring disabled, the HMM traversed 42.84 m forward on edge 884148003732 and 40.61 m back on the same road. With the anchor enabled both observations snap to the same forward offset. The reference contains no reverse traversal of this edge. The 0 m value is inferred travel for this interval. The dataset supplies no independent measurement of the vehicle's exact movement during those ten seconds.

Across the full drive at this sampling interval, switching on the anchor reduced excess ordered edge length from 396.18 m to 42.18 m. Missing length was 88.85 m in both runs. Keeping the original disconnected node IDs raised the final HMM's ordered error from 0.164% to 1.589%. These comparisons isolate the two changes. The same Seattle drive was used to diagnose and evaluate this failure. Independent trips are needed to measure generalization.

## Reproduce and inspect

From the repository root, install the Seattle extra and run the suite.

```sh
python -m pip install -e ".[seattle]"
python benchmarks/seattle.py --suite
```

The default invocation without `--suite` reproduces the 10 s case and its figure. Use `--interval 1` or `--interval 30` to select another sampling interval. Use `--raw-nodes` to reproduce the topology comparison and `--output PATH` to keep a separate run. Source files are cached in the ignored `data/seattle/` directory.

[Full 10 s edge sequences and case intervals](assets/seattle.json) · [Results for the four comparisons](assets/seattle_comparison.json) · [Benchmark implementation](../benchmarks/seattle.py)

The 10 s run also writes `seattle-trip.html` to the output directory. Open it locally to explore the entire 80.06 km drive with independently switchable road, GPS, reference and inferred-route layers. Only the background map is thinned for display. The decoder uses all 31,991 directed edges in the observation corridor.
