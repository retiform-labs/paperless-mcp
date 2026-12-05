# @retiform/paperless-mcp

## [2.4.3] - 2026-12-05

### Changed
- `homepage` now points at https://retiform.dev instead of the GitHub repository, so the npm page links to our own site. The registry only reflects the field at the next publish.
- The licence notice now names Retiform Labs LLC as the holder, with Baruch Odem original ISC line preserved verbatim above it and both authors credited.

## 2.4.2

### Four release-artifact defects found by the pre-publish gauntlet

- **A stale packed tarball was being embedded inside the `.dxt`, inside the next
  tarball.** `prepack` runs `dxt pack`, which sweeps the *working tree*, so a
  `retiform-paperless-mcp-2.4.1.tgz` left behind by an earlier `npm pack` was
  baked into `paperless-mcp.dxt` and then shipped inside the 2.4.2 tarball --
  **37.0 MB unpacked against 2.4.1's 18.9 MB**, with a superseded release nested
  two levels deep in a release that claims to supersede it. `*.tgz` and `*.dxt` are now in
  `.dxtignore` -- the file that governs the bundle, since `dxt pack` reads the
  filesystem and never reads `.gitignore` at all. Verified by planting a stale
  tarball and confirming it stayed out: **19.0 MB**, against 2.4.1's 18.9 MB.

- **`types` was missing from the published manifest.** 2.4.1 published
  `types: ./build/index.d.ts`; no commit in this repo has ever carried that field,
  so 2.4.2 would have silently dropped it and regressed type resolution for every
  TypeScript consumer -- while the `.d.ts` files themselves shipped. Restored, and
  now asserted in the artifact rather than trusted.

- **`cross-spawn@7.0.6` (critical, prod path via `@modelcontextprotocol/sdk`) is
  pinned to `^7.1.2` by an override.** Two Windows injection advisories,
  `GHSA-ghv9-86vm-4v8m` and `GHSA-m6qr-m48x-3xhh`, both fixed within the same
  major. `npm audit --omit=dev` goes from 1 critical to 0.

- **The `.dxt` did not start, and 2.4.1's does not either.** `.dxtignore` listed a
  bare `src`, which is not a path -- the matcher applies a name at *every* depth,
  so it stripped `node_modules/debug/src` along with the repository's own sources.
  debug ships its whole implementation in `src/`, so the server threw
  `Cannot find module .../node_modules/debug/src/index.js` while resolving imports,
  before answering `initialize`. Found by unzipping the bundle and running it;
  then confirmed against **2.4.1 on the registry**, whose bundle fails identically.
  So the published DXT has been dead on arrival for at least one release, and no
  test saw it: the repo's tests import from `src/` (present in a checkout), the npm
  tarball ships `build/`, and `dxt pack` exits 0 with a plausible size either way.
  Every repository-root pattern is now anchored. A second, narrower cleanup drops
  ten hoisted transitive devDependencies that were riding into the bundle --
  `node-forge@1.4.3` (a high advisory, shipped in 2.4.1), `fs-extra`, `js-yaml`,
  `argparse`, `chardet`, `ignore`, `jsonfile`, `universalify`, `undici-types`,
  `@changesets/types` -- none of which `build/` imports. The shipped bundle now
  answers `initialize` and `tools/list` with 45 tools.

### Patch Changes

- 2371e70: Fix four silent passage-correctness defects and two contract mismatches in
  `search_passages`.

  **Anchors index the original string, not a lowercased copy.** Both passage
  builders used `full.toLowerCase().indexOf(term.toLowerCase())`. Lowercasing is not
  length-preserving -- `U+0130` (İ) folds to two code points -- so an expanding
  character before the match pushed the reported offset past the hit. Measured: 300
  of them moved a hit at 300 to a reported 501, and the returned window contained no
  part of the match. Both builders now share one matcher
  (`src/tools/utils/caseInsensitive.ts`) so the two cannot drift apart again.

  **A match's end is mapped, not assumed from the needle's length.** `anchorLength`
  was taken from the length of the string searched for rather than the text matched.
  A decomposed needle (`i` + combining dot + `stanbul`, 9 code units) is longer than
  the composed token it folds to (`İSTANBUL`, 8), so the window ran one character
  past the match and returned a trailing space that was not part of the hit.
  Containment assertions passed throughout -- the token _was_ in the window -- which
  is why only the exact span exposes it. `matchSpanIgnoreCase` returns start and end,
  deriving the end from the last original code point the match touched.

  **Astral HTML entities decode to the real character.** `String.fromCharCode` takes
  UTF-16 code units, so any reference above `U+FFFF` -- emoji, rarer CJK -- decoded to
  an empty string, the anchor fell through to the document head, and the caller got a
  window that did not contain the phrase `highlights` quoted. `String.fromCodePoint`
  is correct at both the decimal and hex sites.

  **`content_available` distinguishes "not fetched" from "genuinely empty."**
  `doc.content ?? ""` collapsed the two, so a `fields` filter excluding content
  produced an empty passage with `content_length: 0`, indistinguishable from a
  document with no extracted text.

  **`max_passages` is capped at five.** The schema advertised 20 while the tool
  truncated, so a caller who read the spec and asked for eight received five with no
  explanation. Five is the contract stated in the feature request.

  **`page_size` is injected only when the caller did not supply one.** The builder
  rejects a filter named twice, so `paperless_filters: { page_size: 7 }` failed with
  `Duplicate filter 'page_size'` -- an error about a value supplied once.

  **A `fields` selection that cannot produce a usable passage is refused before the
  request is sent.** `id` and `title` are non-optional on the passage type, so a
  response omitting them yields `undefined` and `JSON.stringify` drops the keys
  entirely: the caller receives a passage with no identity and no error. `fields` also
  arrives as a scalar or an array, and a scalar may be comma-separated, so the guard
  normalizes before checking and names which of `content`, `id`, `title` are missing.

  **Matching is Unicode-aware, not merely lowercased.** `toLowerCase` is a case
  MAPPING; case-insensitive search needs a case FOLD, and Unicode keeps them in two
  separate data files because they are different operations. Using the mapping where
  the fold is required produces silent FALSE NEGATIVES -- "not found" for text that is
  plainly present, which a caller cannot tell apart from the word genuinely being
  absent.

  Greek sigma is the clearest case: `SpecialCasing.txt` maps capital sigma to FINAL
  sigma at a word end and MEDIAL sigma everywhere else, so folding one code point at a
  time always takes the medial branch. A stored capital-sigma word then folded to
  medial sigma while a query typed as the word appears ends in final sigma -- already
  lowercase, and therefore unmoved by `toLowerCase`. `indexOf` returned -1.

  Sigma is one of 132 post-lowercase code points where this bites: long s, micro sign,
  the Greek iota-subscript forms, KELVIN, ANGSTROM, the Cherokee ranges, the Cyrillic
  additions and Deseret. The shared matcher folds each code point and then applies the
  Unicode SIMPLE fold (status `C` and `S`) from a table derived from
  `CaseFolding-18.0.0.txt`, so all of them match rather than only the reported one.

  Simple fold rather than full: the full fold maps `ß` to `ss` and `ﬁ` to `fi`, which
  is length-changing, and a match can then begin or end inside another character's
  expansion -- at which point "the span the match occupies" no longer has a single
  answer. Simple fold is 1:1 in code points, which is what keeps the offset map valid.
  It is not 1:1 in UTF-16 units (`U+1DF95` is two units and folds to one), and that
  single case is why the map exists rather than plain arithmetic.

  38 new tests: 28 unit tests for the shared matcher (both Unicode directions, the
  simple-fold table and its 1:1 property, the span end, astral width, absent and empty
  needles), 2 builder tests for the span delta on this fork's centring arithmetic, and
  8 tool-level tests for the `fields` guard's accept and both reject shapes, the
  `page_size` collision, the `max_passages` bound, `content_available` in both
  directions, and astral entity decoding. Suite 635 -> 673.

## 2.4.1

### Patch Changes

- 7b4ae90: Harden the surfaces this package ships: input bounds, a body-size fix, an error
  path that leaked internals, and the preflight gate that was missing.

  - **Bound four unbounded input paths.** `custom_field_query` had no recursion limit and no clause cap -- a deeply nested group exhausted the stack and surfaced as a transport error instead of a validation error. It now has a depth bound of 8 and a clause cap of 64. `paperless_filters` values are capped at 1024 characters and 500 entries, matching the limits Paperless-ngx declares on the same fields. Mail-rule strings are capped at 256 characters, which is Paperless' own `maxLength` rather than a number chosen here.

  - **Refuse hostile leaf values, not just bad structure.** `custom_field_query` leaf values must be a primitive or an array of primitives. An object, an `undefined`, a nested array, a function or a symbol was previously accepted and coerced into a GET parameter.

  - **Raise the request body bound in `--http` mode.** express' 100 kB default meant a legal base64 upload -- a document at the 100 MB `MAX_FILE_SIZE_BYTES` ceiling arrives as ~133 MB of JSON -- was refused by the transport before any tool ran. The new bound is 140 MB, overridable with `PAPERLESS_MCP_MAX_BODY_BYTES`.

  - **Stop disclosing stack traces to unauthenticated callers.** `express.json()` runs before the auth middleware, so a malformed body reached express' default error handler, which returns absolute filesystem paths and module names. The server now answers with a fixed minimal body and preserves the status code.

  - **Fix `search_passages` widening the window around the wrong phrase.** The window was widened by the longest query term rather than by the highlighted phrase that resolved it, so a narrow multi-word hit could return a passage that did not contain the phrase its `highlights` field quoted.

  - **Generate the `manifest.json` `tools` array from the server.** It was hand-maintained and listed 13 of the 48 tools the server registers, so a DXT host saw a third of the surface.

  - **Fix `parseDocumentId` coercing non-decimal ids.** `0x10` was read as 16 and `1e3` as 1000 -- one id in, a different real document out.

  - **Stop shipping the test mocks in `build/`.** `tsconfig.build.json` excluded `src/**/__mocks__/**`, but the directory is `src/test/mocks`.

  - **Move to zod 4.6.7.** Clears CVE-2023-54404 / GHSA-mrhx-c7xc-m3w5 (CWE-770, CVSS 7.5), which affects `<4.6.6`. Note the pair with the bounds above: the advisory is about a union expanding without bound, and in 4.4.3 a member-level `.max()` does not mitigate it because the length check runs after the element loop.

  - **Add the opsec preflight gate this repo was missing.** Runs over the staged tree, the commit message, and for releases the full history.

  - **Pin the e2e matrix to a specific Paperless-ngx patch.** Tracking `latest` made a red PR check unattributable: it passed on v3.4.2 and failed on v3.5.0 with no change on our side. Drift detection moves to a scheduled job that opens an issue.

## 2.4.0

### Minor Changes

- d82fd47: Add semantic search: `semantic_search`, `embedding_status`, and `sync_embeddings`.

  `semantic_search` searches the corpus by meaning as well as by words, fusing a
  vector index with the lexical BM25 search the fork already had. Its `passages[]`
  mirrors `search_passages` — `id`, `title`, `score`, `passage`, `offset`,
  `content_length` — so a client that has learned one has learned the other. It
  adds `matched` (`"meaning"` / `"words"` / `"both"`), which says whether a hit came
  from the vector side, the lexical side, or both; a `"words"` hit is a lexical
  match the vector side did not find, so it should not be read as absence of a
  paraphrase.

  `score` is a **reciprocal-rank-fusion sum, not a similarity** — `Σ 1/(k + bestRank)`
  across the arms that returned the document. With two retrievers the maximum is
  `2/(k+1)`, so the ceiling is a property of the fusion constant rather than of the
  engine, and it is **not** a 0–1 similarity scale. Read rank order, not magnitude.
  Both the package README and the tool's KDoc say so, because a bare `score: 0.18`
  with no explanation is worse than no score at all.

  ### Bounded results

  `semantic_search` never returns whole documents and never floods a caller. Each
  passage is a window (`window`, default 800, range 200–4000) around the hit, and
  the **total serialised result** is capped at 20,000 characters. A result that
  would exceed that is cut and says exactly what was cut:

  ```typescript
  trimmed?: { reason: "result_size"; dropped: number; limit_chars: 20000; query_truncated?: boolean }
  ```

  The bound covers the echoed `query` as well as the passages (`query_truncated`
  announces the former), because a caller echoing a very long query was otherwise
  the way this overflowed. A trimmed response is a real answer — the passages it
  kept are the highest-ranked ones.

  ### How the passage window is anchored

  Each window is placed on the **rarest matching query term**, measured as that
  term's chunk count across the index and computed once per request, with term
  length only as a tiebreak. Two earlier heuristics were wrong: anchoring on the
  first term in query order landed on "the" at character 3 for English queries, and
  anchoring on the longest term then picked a common long word over a short
  distinctive one (`doctor`, 1,903 chunks, over `ankle`, 808). Rarity matched a
  human read in 3 of 3 probes where length matched 0 of 3.

  ⚠️ **`offset` addresses the RECONSTRUCTED text, not the raw file** — passages are
  rebuilt by joining the document's chunks. Each passage carries `offset_space`
  (`"normalized"` on this path, `"document"` when it fell back to the API's own
  content) so a caller can tell which space it is in without assuming.

  `embedding_status` reports what the index actually holds — document and chunk
  counts, the dimensions/model/prefix mode it was built with, the last sync stamp,
  how many documents are pending, index size on disk, and how many documents were
  truncated at the chunk cap. A truncated document can produce a false negative on
  "not found", which is why it is reported rather than inferred.

  `sync_embeddings` builds and updates the index. A normal run is incremental
  (driven by each document's `modified` stamp, plus a 24-hour metadata refresh for
  tags/correspondent/document-type changes that do not touch `modified`);
  `force: true` re-embeds everything, after first proving the embedder is alive so
  a failed rebuild cannot leave you with no index to fall back on.

  ## Embedding providers

  Any OpenAI-compatible `/embeddings` endpoint works: a local server such as
  Ollama, or a hosted provider with an API key. Both reply envelopes are accepted
  without configuration — `{embeddings: [[...]]}` (Ollama native) and
  `{data: [{embedding: [...]}]}` (OpenAI-compatible) — so there is no setting
  telling the client which shape to expect.

  - `PAPERLESS_MCP_EMBEDDING_LOCAL_ONLY=true` restricts the endpoint to a literal
    loopback or RFC 1918 address and refuses DNS names. Off by default, so an
    install pointing at a hosted provider does not have to fight a policy it never
    chose. Set it if indexed text must not leave your network.
  - `PAPERLESS_MCP_EMBEDDING_API_KEY` is sent as `Authorization: Bearer <key>` and
    is never logged or included in a returned object.

  ## Background sync

  `PAPERLESS_MCP_SYNC_INTERVAL_MS` starts an incremental sync timer when the tools
  register: one run immediately, then once per interval, cleared on close. `0`
  remains the default and means no timer. `PAPERLESS_MCP_SYNC_BATCH_SIZE` now
  controls the number of texts per embedding request; both settings were previously
  read and range-checked with nothing consuming them.

  ## Degradation contract

  An unavailable embedding server is an expected condition, not an error. Search
  returns the lexical results it can still produce with `semantic: "unavailable"`
  and a `degraded_reason` naming the cause, and never a silent empty list — an empty
  result and "half the engine was missing" are different facts that `passages: []`
  cannot distinguish. `retrievers` lists which halves ran, and `filtered_out` says
  how many candidates your filters dropped. An empty list with `semantic: "ok"` is a
  genuine answer. Sync is the opposite: it aborts rather than writing an index that
  is missing documents while claiming to be complete.

  The whole feature is optional and off until at least one `PAPERLESS_MCP_*` search
  variable is set; with none set the server registers nothing new and behaves
  exactly as before. The index is a SQLite file outside the Paperless container,
  regenerable by re-running `sync_embeddings`.

  Both dependencies are new: `better-sqlite3` and `sqlite-vec`.

- **The opsec gate is a local gate, not a publish hook.** Wiring it into `prepublishOnly` made publishing impossible in CI: the pattern file holds vocabulary that must never be published, so it cannot be committed and a runner has no copy, and the gate correctly refuses to report clean without its rules. `prepublishOnly` now runs the build; the pre-push hook -- which sees the commits, and a leak in a commit is the leak that reaches the registry -- remains the enforcement point. `npm run release:gate` is the explicit local pre-publish check.

## 2.3.6

### Patch Changes

- 1385624: Derive the DXT manifest version from `package.json` at pack time.

  The manifest carried its own copy of the version, and `changeset publish` bumps
  only `package.json`, so the two drifted on every bot-driven release: 2.3.3
  shipped a bundle declaring 2.3.2, and 2.3.5 shipped one declaring 2.3.4. The
  bundle is inside the tarball, so every install of those versions downloaded a
  manifest that disagreed with the package around it.

  `prepack` now stamps the manifest from the package version before the bundle is
  built, so the two cannot diverge. Two regression tests pin the mechanism: one
  drives the script over a deliberately stale manifest and asserts it is corrected
  without disturbing other fields, one asserts the script is idempotent.

  Verified on the built artifact rather than the source tree: the 2.3.6 tarball
  carries `2.3.6` in both the package and the embedded bundle, where the 2.3.5
  tarball carries `2.3.5` and `2.3.4`.

## 2.3.5

### Patch Changes

- c87823e: Update transitive dependencies to clear published security advisories.

  reported 11 advisories (1 critical, 5 high, 5 moderate)
  against the locked tree. All but one are now resolved by moving within existing
  ranges, so is unchanged and only the lockfile moves:

  - proxy-addr 2.0.7 -> 2.0.8 (critical: IP spoofing via IPv4-mapped IPv6)
  - body-parser 2.3.0 -> 2.4.0 (high: DoS via trailing bytes after compressed body)
  - follow-redirects 1.16.0 -> 1.16.2 (high: credential headers following redirects)
  - path-to-regexp 8.2.0 -> 8.4.2 (high: ReDoS via sequential optional groups)
  - @modelcontextprotocol/sdk 1.30.0 -> 1.32.2 (high, direct)
  - express 5.2.1 -> 5.3.0, axios 1.20.0 -> 1.21.0

  One advisory remains and is deliberately not fixed: zod is held at 4.4.3 because
  versions from 4.5.0 onward collapse unions of unchecked primitives into an
  array-form , which strict MCP clients reject and silently drop the whole
  tool. That regression is pinned by , which fails on the
  bump. The advisory (memory exhaustion while validating oversized constrained
  collections) is a DoS reachable only from input the caller already controls, and
  trading it for a schema the clients cannot read is the worse exchange. Revisit
  when zod's converter stops emitting the array form.

  No source changes. 141/141 tests pass; clean; the build is green
  run twice in a dirty tree.

> **Fork notice.** This package was published as `@baruchiro/paperless-mcp` up
> to and including 2.3.0. From 2.3.1 it is published as
> `@retiform/paperless-mcp` by Retiform Labs, continuing from upstream 2.2.1
> (tag `upstream-v2.2.1`) plus the bounded-read work recorded at 2.3.0.
> Entries at 2.2.1 and below are upstream's history, preserved verbatim.
> 2.3.0 is ours: merged here, never published at the upstream scope.

## 2.3.4

### Patch Changes

- Correct the README Development section, which described a build system this
  package does not use: it pointed contributors at (a file that does
  not exist) and named as the framework. The package is built with
  from on , and the entry point is
  . Documentation only - no code or behaviour change.

## 2.3.3

### Patch Changes

- Decode numeric and hexadecimal character references in search_passages
  highlight anchors. Django returns the hex form of an apostrophe; the decoder
  handled only the decimal form and apos, so the longest anchor phrase failed to
  match the stored text and fell through to a short head-of-document phrase.
  The reported offset then pointed at a region containing none of the hit.

  Measured on document 5: the phrase sits at offset 60313, the tool reported 9410. A regression test built from the live shape fails on the old decoder
  and passes on the new one.

## 2.3.2

### Patch Changes

- Correct the fork section: it claimed the bounded-read work was offered
  upstream by pull request. No such pull request exists. The shipped README in
  2.3.1 therefore asserted work that had not been done. Documentation only;
  no code changes.

## 2.3.1

### Patch Changes

- Publish under the `@retiform` scope. The bounded-read changes are agentic-work
  improvements that were never released upstream, and the package could not be
  published to the upstream scope. Code content is unchanged from 2.3.0.

- Fix a non-idempotent build: `tsconfig.json` set `outDir` and `declarationDir`
  to `./build` with no `include`, so a second `tsc` run read its own emitted
  `.d.ts` files as inputs and failed with `TS5055`. A fresh checkout always hid
  this; every local rebuild hit it. `prepack` now clears `build/` first.

## 2.3.0

### Minor Changes

- 3ed6444: Bound document content responses: `get_document_content` now returns bounded windows (default 8000 chars) with `offset`/`max_chars` pagination and honest metadata (`content_length`, `truncated`, `has_more`), requests above the new `PAPERLESS_MCP_MAX_INLINE_CHARS` budget (default 50000) fail loudly instead of returning the whole document, and a new `search_passages` tool returns bounded passages around full-text hits with score/highlight/offset metadata. List/query/get results now carry `content_length`.

### Patch Changes

- ef0a1e6: Anchor `search_passages` windows on the server's own highlight (falling back to verbatim terms, then the document head) so returned passages contain the actual hit even when stemming matched a word variant absent from the stored text. Full-text queries rejected by the server with an HTTP 400 are retried once with a defensively sanitized query (apostrophes and stray quotes removed; filter values untouched); such responses carry `query_sanitized: true` and persistent failures name every attempted query. The npm `test` script glob is quoted so nested `src/tools/utils` suites actually run.
- 54b0bc5: Move `typescript` from `dependencies` to `devDependencies`

  The compiled entrypoint (`build/index.js`) doesn't need the TypeScript compiler at runtime, but it was declared as a production dependency, so it shipped in the production container image even after pruning devDependencies. It now stays out of a `--omit=dev` install.

## 2.2.1

### Patch Changes

- 9f0adcf: Ship only production dependencies in the container image and bump axios

  The production stage inherited `node_modules` from the builder, which ran `npm ci` and therefore installed devDependencies too — 261 installed packages instead of the 95 the compiled entrypoint needs. `npm prune --omit=dev` drops them before the copy. axios was separately held at 1.9.0 by the lockfile although the declared range already allowed the fixed releases.

  Together these take the image from 81 advisories with a fix available (2 critical) down to 20 (0 critical).

## 2.2.0

### Minor Changes

- a199f80: fix(schema): finish #138 by moving to Zod v4, so no tool advertises an array-valued `type`

  Strict MCP clients and gateways reject an array-valued `type` (`"type": ["string", "null"]`) and silently drop the whole tool. The remaining occurrences after the previous fix were the mail-rule fields the API declares with no constraint to carry — `filter_attachment_filename_include`, `filter_attachment_filename_exclude`, `action_parameter` — and `query_documents`' `paperless_filters`, none of which could be fixed by declaring constraints.

  They came from `zod-to-json-schema`, which the MCP SDK uses for Zod v3 shapes and which collapses any union of unchecked primitives into that form. No SDK release changes this: 1.11.1 through 1.30.0 emit byte-identical schemas for a v3 shape. The SDK does convert `zod/v4` shapes with Zod's own `toJSONSchema`, which emits `anyOf` instead, so the server now uses Zod v4 with `@modelcontextprotocol/sdk` at ^1.30.0 (1.23.0 is the first release that reads v4 shapes; earlier ones drop them from the advertised schema). `zod` is pinned to `~4.4.3` because 4.5.0 reintroduced the collapse.

  Alongside the bump:

  - `matching_algorithm` on tags, correspondents and document types is declared once and narrows to `MatchingAlgorithm` after its range check, so the API request types take it without a cast. The advertised schema is unchanged.
  - `Document.storage_path` and `Document.archive_serial_number` are typed `number | null`, matching the spec, which declares both as nullable integers. They were typed `string | null`.
  - Tool schemas no longer carry `additionalProperties: false` at the top level. It was never enforced — unknown properties were stripped, not rejected — so the schemas now describe what the server actually does. Nested objects declared `.strict()`, such as `bulk_edit_documents`' `set_permissions`, still advertise and enforce it.

  This also fixes a `tsc` out-of-memory crash: SDK 1.23.0 and later paired with Zod 3.25.x hits an unbounded type instantiation (modelcontextprotocol/typescript-sdk#1180) that exhausts the heap even at 8GB, which is why the SDK could not be upgraded on its own.

### Patch Changes

- ccd454d: fix(schema): declare the OpenAPI constraints on nullable document and mail-rule fields, which also stops `update_document` and `bulk_edit_documents` from being dropped by strict MCP clients

  `Paperless_ngx_REST_API.yaml` declares the document foreign keys as `type: integer` and the mail-rule text filters as `maxLength: 256`, but the tool schemas declared them as unconstrained `z.number()` / `z.string()`. They now carry `.int()` and `.max(256)`.

  This also fixes part of #138. `zod-to-json-schema` collapses a nullable primitive that carries no checks into `"type": ["number","null"]`; strict MCP clients and gateways reject an array-valued `type` and silently drop the whole tool. Because the collapse only applies to check-less primitives, declaring the constraints the API already mandates makes the emitted schema `{"anyOf":[{"type":"integer"},{"type":"null"}]}` instead. `null` is still accepted at call time, so clearing a correspondent, document type, storage path or owner keeps working.

  `update_document` and `bulk_edit_documents` no longer advertise any array-form `type`. `create_mail_rule` and `update_mail_rule` are fixed for the four spec-bounded filters; their `filter_attachment_filename_include`, `filter_attachment_filename_exclude` and `action_parameter` fields, and `query_documents`' `paperless_filters`, are unchanged because the spec declares no constraint to carry there.

## 2.1.0

### Minor Changes

- f5953cc: Surface the resource URI as text in `download_document` and `get_document_thumbnail` (#134).

  Both tools returned a single `resource` content block, so MCP clients that read
  only `content[].text` and drop resource blocks (Hermes Agent, older Claude
  Desktop) saw an empty result and never learned the URI. Each tool now also
  returns the bare `paperless://` URI in a leading `text` block. The resource block
  is unchanged, so clients that already follow it keep working.

  Thanks to @zbingos for the report and diagnosis.

### Patch Changes

- 031bde9: fix(documents): `bulk_edit_documents` with `method: "set_permissions"` always failed with HTTP 500. The tool nested `set_permissions`/`owner`/`merge` under an extra `permissions` key, but Paperless reads them directly from `parameters`. The tool now takes `set_permissions`, `owner` and `merge` as top-level arguments matching the Paperless API, supports owner-only changes (sends the empty `set_permissions` object Paperless requires), and rejects a call with neither `set_permissions` nor `owner` instead of forwarding a request that would crash the server or silently clear ownership.

## 2.0.1

### Patch Changes

- 700c055: Clarify update_document's custom_fields behavior: the array replaces the document's entire custom-field set (omitted fields are cleared). Updated the tool and parameter descriptions to warn about this and describe how to do a partial update.
- c3e0a49: Bump the default Paperless-ngx REST API version from `5` to `9`. Paperless-ngx v3.0.0 dropped support for API versions below `9` and returns HTTP 406 for them, which broke every request under the previous default. Version `9` is supported on both recent Paperless-ngx v2.x and v3.x, giving the widest compatibility; it remains overridable via `PAPERLESS_API_VERSION`.

  `update_document` now sends select custom-field values in Paperless's stored form (the option id for 2.17+ fields, the index for legacy string-option fields) to match the v9+ document endpoint, which rejects the bare option index — bringing it in line with `bulk_edit_documents`.

  The e2e workflow now runs against both a 2.x and the latest 3.x Paperless image to guard against version-compatibility regressions.

## 2.0.0

### Major Changes

- 18d49ce: Secure HTTP mode by default and stop leaking the API token in logs.

  **BREAKING CHANGE:** In HTTP mode, requests without an `Authorization: Bearer <token>` header are now rejected with `401 Unauthorized`. Previously they silently fell back to the server-configured `PAPERLESS_API_KEY`, which left the endpoint unauthenticated for anyone able to reach the port. To restore the old fallback behaviour (trusted/local networks only), start the server with the new `--no-auth` flag; it requires a server token to be configured. Client-supplied Bearer tokens and stdio mode are unchanged.

  Also stops logging the raw request `options` (which included the request body) on API errors; only `url`, `method`, and `status` are logged now.

### Minor Changes

- 5032cec: Add MCP tools for document notes: `create_document_note`, `list_document_notes`, and `delete_document_note` (backed by the Paperless `/api/documents/{id}/notes/` endpoint). Notes are the natural place for an audit trail or progress notes on a document.
- 36e0255: Add `archive_serial_number`, `archive_serial_number__isnull`, `custom_field_query`, and `custom_fields__icontains` filters to the `list_documents` tool.
- c55da21: Add MCP tools for Paperless mail accounts and mail rules.
- 9871612: Add `query_documents` for advanced document querying with full-text search, custom field filters, and validated Paperless document query parameters. `search_documents` remains available as a compatibility wrapper.

### Patch Changes

- 0d236aa: Stop pre-enumerating Paperless documents in MCP `resources/list`. Documents remain available on demand via tools and `resources/read` on `paperless://documents/{id}/{resource}`.

  Fixes #112.

- 62e5b06: Fix setting `select` custom field values failing against Paperless (#119). The MCP forwarded the option label, which Paperless rejects. The server now fetches the field definition and translates the label to the encoding each write path expects: `update_document` (the document endpoint) takes the option's zero-based index, while `bulk_edit_documents` → `modify_custom_fields` writes the stored form directly and takes the option id on 2.17+ (or the index on pre-2.17 string options). A label, an already-encoded value, or an option id read back from a document all resolve correctly, and unknown options are rejected with an actionable error listing the valid choices.
- 6f8aada: Allow `post_document` to upload from an absolute server-side `file_path` instead of base64 `file`, avoiding base64 overhead for large files. Reads are validated (absolute path, regular file, 100MB limit, non-empty) and can be confined to allowed directories via the `PAPERLESS_MCP_UPLOAD_PATHS` environment variable.

## 1.0.0

### Major Changes

- 22a55f0: Add MCP `resources/list` and `resources/read` support for documents (issue #90).

  **Breaking change**: `download_document` and `get_document_thumbnail` no
  longer return the file/image bytes inline. They now return only a
  resource reference (URI + mime type); clients fetch the actual content
  via `resources/read`. Existing clients that consumed the inline base64
  blob need to be updated to follow the resource URI.

  Each Paperless document is now exposed as two MCP resources under the
  `paperless://` scheme established by the resource-URI fix:

  - `paperless://documents/{id}/download` — the document file
  - `paperless://documents/{id}/thumb` — the document thumbnail

  Clients that understand MCP resources can list them via `resources/list`
  and lazy-fetch content via `resources/read`. This keeps large binary
  payloads out of tool results — important for clients (e.g. n8n LangChain
  agents) that accumulate full tool results in the conversation context.

  The `download_document` and `get_document_thumbnail` tools now return a
  resource reference (URI + mime type) instead of an inline base64 blob.
  To fetch the actual bytes, call `resources/read` with the URI. The
  `download_document` URI also supports an `?original=true` flag.

  The resource `name` field carries the human-readable filename, so
  filename info that previously had to be encoded in the URI is now
  available via resource metadata.

### Minor Changes

- 9d677b2: Add E2E test suite that runs the compiled MCP server against a real Paperless-ngx instance in CI. Covers list/create for tags, correspondents, document types, list/get/search/download/thumbnail for documents, bulk_edit_documents, and post_document — all with deterministic tool calls and no LLM in the loop.

## 0.5.1

### Patch Changes

- ad17c18: Fix MCP resource URI validation for `download_document` and `get_document_thumbnail`.

  The two tools previously returned MCP resources whose `uri` was a raw
  filename (e.g. `"2026-02-15 Vendor Co._Mobile.pdf"`) or an unscoped
  string. Python MCP clients (the `mcp` package, pydantic-validated)
  rejected these with `ValidationError: Input should be a valid URL,
relative URL without a base`, making downloads and thumbnails
  unusable from any Python MCP client.

  Tools now return URIs under a custom `paperless://` scheme that mirrors
  the Paperless REST API paths, so the same identifiers can later back
  proper MCP resources (`resources/list` / `resources/read`):

  - `download_document` → `paperless://documents/{id}/download?filename=<encoded>`
  - `get_document_thumbnail` → `paperless://documents/{id}/thumb`

  The original filename is preserved (URL-encoded) as a `filename` query
  parameter on the download URI, so clients that need the human-readable
  name can still recover it via standard URL parsing.

## 0.5.0

### Minor Changes

- fef4c62: In HTTP mode, clients can now supply their own Paperless-NGX API token per-request via `Authorization: Bearer <token>`. The client-supplied token takes precedence over the server-configured `PAPERLESS_API_KEY`. If neither is available, the server responds with `401 Unauthorized`. This applies to both `/mcp` and `/sse` endpoints. stdio mode is unchanged.

### Patch Changes

- de661ae: Add `PAPERLESS_API_VERSION` environment variable to configure the Paperless-ngx REST API version (default: `5`). Set to `10` for Paperless-ngx v3+. On HTTP 406, a clear error message is shown directing users to set this variable.
- 5927777: Fix bulk document custom field edits to send Paperless-NGX compatible `add_custom_fields` parameters and preserve intentionally empty custom field values.
- 1c1ec60: Fix `bulk_edit_documents` with `method: "delete"` failing with HTTP 400 — MCP-only parameters (`confirm`, `delete_originals`) are no longer forwarded to the Paperless bulk-edit endpoint, which doesn't accept extra kwargs for the `delete` action.
- 7b483a4: Switch update endpoints for tags, correspondents, document types, and custom fields from PUT to PATCH to support partial updates.

## 0.4.5

### Patch Changes

- 47de91d: Omit the `all` pagination ID array from multi-document responses returned by document enhancement, reducing payload size for `list_documents` and `search_documents`.

## 0.4.4

### Patch Changes

- 76c7d8b: Preserve the `build/` directory in the production Docker image and run `node build/index.js` so the compiled entrypoint can resolve `../package.json` at runtime.
- 7981f6b: Run Docker image smoke tests in the Docker publish workflow before push, reuse build cache between amd64 smoke and multi-arch publish, and remove the duplicate Docker build from CI. Add `workflow_dispatch` to the Docker publish workflow.

## 0.4.3

### Patch Changes

- 47fdf28: Fix CLI binary regression by restoring build/index.js as the executable entrypoint for the published package.

## 0.4.2

### Patch Changes

- 606fc45: Fix bulk_edit_documents delete method failing with unexpected 'confirm' argument. The `confirm` parameter is now consumed client-side as a safety gate and stripped before sending the request to the Paperless-NGX API.
- b950817: Read server version dynamically from package.json instead of hardcoding it

## 0.4.1

### Patch Changes

- 9783e4c: Fix post_document action: use Buffer instead of browser File API, correct archive_serial_number type to number per API spec, add base64 input validation, and explicitly build metadata to exclude undefined values
- 77d77e9: Improve UX for monetary custom fields: clarify currency format in tool descriptions, and add client-side validation that catches common mistakes (e.g., trailing `# @baruchiro/paperless-mcp like `10.00# @baruchiro/paperless-mcp) with actionable error messages suggesting the correct format (e.g., `USD10.00`).

## 0.4.0

### Minor Changes

- 9972ac7: Add get_document_thumbnail tool for retrieving document preview images

### Patch Changes

- e2ac0f6: Add Docker Compose and Continue VS Code extension configuration documentation
- 8953487: Remove Smithery documentation and badge as the service no longer supports this MCP server

## 0.3.0

### Minor Changes

- f9291df: Optimize document queries by excluding content field by default. The `content` field is now excluded from `list_documents`, `get_document`, `search_documents`, and `update_document` tool responses to improve performance and reduce context window usage. Added new `get_document_content` tool to retrieve document text content when needed.

### Patch Changes

- 61d5609: Fix documentlink custom field validation to accept arrays of document IDs. The Zod validation schema now properly supports arrays for documentlink type custom fields, allowing users to set single document IDs or arrays of document IDs.
- f1f62e1: Update Node.js version requirement to 24 for improved performance and security. Updated Dockerfile, package.json engines field, and added .node-version file.

## 0.2.3

### Patch Changes

- 5a5d6d2: Docker: Add arm64 architecture

## 0.2.2

### Patch Changes

- ff27606: add descriptions to tools

## 0.2.1

### Patch Changes

- 270a695: bump to fix the release pipeline

## 0.2.0

### Minor Changes

- 63b31c1: Use correct format and number range for matching_algoritm parameter

### Patch Changes

- 7c89701: improve types

## 0.1.0

### Minor Changes

- 27583ae: custom fields support

### Patch Changes

- 42c94bd: fix(filter): correct date filtering logic to ensure accurate results
- 17990fb: Add packaged Desktop Extension file, manifest

## 0.0.2

### Patch Changes

- 74b9cc1: change API_KEY to PAPERLESS_API_KEY

## 0.0.1

### Patch Changes

- b3ad43d: adjust entry point, and arguments or envs
