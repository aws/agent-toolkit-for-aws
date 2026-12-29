# Neptune Analytics vector API migration

Contents: [migration table](#migration-table) ·
[score and distance direction](#score-and-distance-direction) ·
[`topK.byEmbedding` constraints](#topkbyembedding-constraints) ·
[`vertexFilter`](#vertexfilter)

## Migration table

Four vector procedures are deprecated. Use the replacements in every new query,
and never put a deprecated name in a runnable example.

| Old (deprecated) | Replacement |
|---|---|
| `vectors.distance(n, m, {metric: 'L2'})` | `vectors.distance.byNode(n, m, {metric: 'L2'})` |
| `vectors.distanceByEmbedding([0.12, -0.03, ...], n, {metric: 'L2'})` | `vectors.distance.byEmbedding(n, {embedding: [0.12, -0.03, ...], metric: 'L2'})` |
| `vectors.topKByEmbedding([0.12, -0.03, ...], {topK: 10})` | `vectors.topK.byEmbedding({embedding: [0.12, -0.03, ...], topK: 10})` |
| `vectors.topKByNode(n, {topK: 10})` | `vectors.topK.byNode(n, {topK: 10})` |

`[0.12, -0.03, ...]` stands for the full embedding written inline. Neptune
Analytics rejects query parameters anywhere inside a `CALL` procedure's
arguments, with `Parameterization inside CALL procedure is not supported`:
`embedding`, `topK`, `metric`, `vertexFilter` values, and the whole
configuration map all have to be literals, in the deprecated procedures and
their replacements alike. Parameters outside the `CALL`, such as in the
`MATCH` that selects `n`, work. (Verified on a live graph on 2026-11-26.)
Build the literal from validated numbers, for example
`"[" + ", ".join(repr(float(x)) for x in vector) + "]"` in Python, never by
pasting untrusted text into the query. When the vector arrives at runtime
(for example an application's `$embedding`), generate the query string with the
vector inlined. Do not work around the restriction with `vectors.get` and a
distance computed in Cypher: that scans every vertex and skips the vector
index.

- `distance.byNode` is a rename. The arguments and `YIELD distance` are unchanged.
- `distance.byEmbedding` reorders the arguments: the node comes first, and the
  embedding moves into the configuration map as `embedding`. It no longer
  yields `embedding`; it yields `target` and `distance`.
- `topK.byEmbedding` takes a single configuration map with `embedding` inside it,
  and yields only `node` and `score`: drop `embedding` from the old `YIELD`.
  It needs a static embedding, so a `vectors.get(n) ... WITH vector` feed into
  the old `topKByEmbedding` cannot be ported to it; use `topK.byNode(n, ...)`.
- `topK.byNode` keeps the source node and configuration map, and adds `efSearch`.
  It does not take `vertexFilter`. Its results include the source node itself
  (score `0`), so for the k nearest other nodes request `topK: k + 1` and drop
  it with `WHERE node <> n` after `YIELD`.

`vectors.upsert(node, embedding)` is unchanged. `vectors.get` and
`vectors.remove` are not deprecated.

```cypher
MATCH (n:Chunk {`~id`: $source_id})
CALL neptune.algo.vectors.distance.byEmbedding(n, {embedding: [0.12, -0.03, 0.88]})
YIELD distance
RETURN n, distance
```

## Score and distance direction

`topK.byEmbedding` and `topK.byNode` return `score`: the
squared Euclidean distance between the embeddings, so **lower scores are nearer**. The
documentation does not guarantee result order, so add `ORDER BY score ASC` when
callers need nearest-first results. `ORDER BY score DESC` returns the farthest
of the `topK` results first.

`distance.byNode` and `distance.byEmbedding` return `distance` computed with
`metric` (default `L2Squared`). Lower is nearer for `L2Squared`, `L2`, and
`CosineDistance`; higher is more similar for `CosineSimilarity` and
`DotProduct`. Sort by the direction of the metric you chose. `DotProduct` is
the raw inner product (for `[1, 0, 0]` and `[2, 0, 0]` it returns `2.0`), so it
also grows with vector length; treat it as a similarity only for normalized
embeddings.

## `topK.byEmbedding` constraints

```cypher
CALL neptune.algo.vectors.topK.byEmbedding({
  embedding: [0.12, -0.03, 0.88],
  topK: 10
})
YIELD node, score
RETURN node, score
ORDER BY score ASC
```

- Call the procedure directly: prefixing it with `MATCH (n)` or `WITH` is
  forbidden.
- Write the embedding inline as a literal list: not a query parameter (see
  the [migration table](#migration-table)), and not the output of another
  query or a `WITH` variable (`Expected LIST but received ... Variable`). Its
  dimension must match the graph's vector index.
- Optional keys: `efSearch` (HNSW candidate list; start near 10 × `topK` and
  raise it for recall), `filteredThreshold` (default 10000: when fewer vertices
  than this match `vertexFilter`, Neptune pre-filters; otherwise it uses
  pushdown; ignored without `vertexFilter`), and `concurrency` (`0` or `1`).
- For `topK.byNode` and the `distance.*` procedures, bound the `MATCH` that
  feeds them: every matched node, or node pair, is a separate run.

## `vertexFilter`

The deprecated procedure did not expose `vertexFilter`. When migrating a
label-scoped search, move any post-`YIELD` label predicate into the supported
procedure so the algorithm selects `topK` results from the intended label:

```cypher
CALL neptune.algo.vectors.topK.byEmbedding({
  embedding: [0.12, -0.03, 0.88],
  topK: 10,
  vertexFilter: {equals: {property: '~label', value: 'Chunk'}}
})
YIELD node, score
RETURN node, score
ORDER BY score ASC
```

Pass `vertexFilter` as an openCypher map, not a quoted JSON string, even
though the API reference gives its type as a JSON string. Neptune Analytics
rejects a string with `Type mismatch: ... Expected MAP`. Values inside the map
must be literals too: a `$` parameter there failed on a live graph (with
`UnprocessableException` rather than the parameterization error). Escape or validate any dynamic value before writing it
into the query.

Do not apply the label filter with `WHERE` after `YIELD`. That filters an
already-selected global `topK` result and can return fewer matching vertices
than requested.

| Operation | Example | Value |
|---|---|---|
| `equals`, `notEquals` | `{notEquals: {property: 'status', value: 'archived'}}` | Property value, or a label with `~label` |
| `in`, `notIn` | `{in: {property: 'country', value: ['US', 'UK']}}` | List |
| `greaterThan`, `greaterThanOrEquals`, `lessThan`, `lessThanOrEquals` | `{greaterThan: {property: 'runways', value: 3}}` | Number |
| `startsWith`, `stringContains` | `{startsWith: {property: 'sku', value: 'A-'}}` | String |
| `andAll`, `orAll` | `{andAll: [{equals: {property: '~label', value: 'Airport'}}, {greaterThan: {property: 'runways', value: 3}}]}` | Two or more filters; joiners nest |

Filter labels with `equals` or `notEquals` on `~label`. To match several
labels, combine `equals` filters with `orAll`, or use `in` / `notIn` with a
list of label strings. One sentence in the operator reference says only
`equals` and `notEquals` filter labels, but its own `in` / `notIn` entries
document `~label`, and both work on a live graph.
