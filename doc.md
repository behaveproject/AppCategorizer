# AppCategorizer — architecture

This page is for developers. For using the tool, see the [README](README.md).

## Layout

```
app.py                         run from a checkout: no args → GUI, args → terminal
src/appcategorizer/
  __init__.py                  public API (Categorizer, categorize, Category, Result, …)
  api.py                       Categorizer: modes, cache, batching, sync/async entry points
  categories.py                default categories + validation of custom ones
  results.py                   Result, Evidence, Vote dataclasses
  matching.py                  name cleaning and match scores
  resolver.py                  asks all sources in parallel; shared HTTP client
  sources/                     one class per source (stores, linux, games, knowledge)
  tags.py                      store label → category lookup table
  scoring.py                   local classification (labels + model, weighted votes)
  encoder.py                   the bundled MiniLM model, run with numpy
  llm.py                       LLM providers (OpenAI-style and Anthropic requests)
  cache.py                     SQLite result cache
  cli.py, gui.py, launcher.py  terminal tool, desktop app, `python app.py` dispatcher
  gui_theme.py                 the desktop app's colours, fonts and rounded shapes (images painted with numpy)
  gui_settings.py              its Settings window: categories, sources, lookup options
  data/minilm/                 8-bit model weights, tokenizer, license
tools/build_model.py           rebuilds data/minilm from Hugging Face
tools/evaluate.py, tools/eval/ accuracy on labelled app lists (see "Checking accuracy")
tests/                         offline tests (HTTP is mocked)
```

The library modules never import `rich`, `dotenv` or `tkinter`, and never configure logging; only `cli.py` and the `gui*.py` modules do. `numpy`, `tokenizers` and `safetensors` load the first time local mode classifies something.

## Flow of a local lookup

1. `Categorizer.acategorize(name)` checks the cache (key = settings signature + the name, NFKC-normalised, case-folded, spaces collapsed).
2. `Resolver.resolve` cleans the name (`matching.clean_app_name`: file extension, version numbers and installer words removed) and calls `Source.lookup` on every source concurrently. Sources flagged `last_resort` (GitHub) run only if nothing else returned evidence. It returns a `Resolution`: the evidence, and the names of the sources that failed.
3. Each source returns an `Evidence(source, matched_name, match, tags, texts, url)`, or `None` when it has nothing for this name, or raises `SourceFailure` when it could not answer (network error, timeout, HTTP 4xx/5xx other than 404/410, unexpected data). The difference matters: a result with failed sources is cached for a day only, and when every source failed the result is an error and is not cached.
4. `LocalScorer.unit_votes` builds one score vector per source: labels found in `tags.TAG_TABLE` add `TAG_STRENGTH` to their category; everything else (descriptions, unknown labels) is embedded and compared with the category descriptions (centred). Sources with the same `group` (`linux`, `games`) are averaged into one vote. `LocalScorer.combine` turns each vote into shares that add up to 1 (softmax, `VOTE_TEMPERATURE`) and sums them weighted by `source.weight × match`; the largest total wins. With the default categories and the bundled model, `OTHERS_DESCRIPTION` (everyday services: weather, money, shopping, transport, travel, health, learning…) is embedded too, and a vote with no category label whose text is closer to it than to the best category, by more than `OTHERS_MARGIN`, goes to `Others` instead.
5. `confidence = (weighted share of votes agreeing with the winner) × min(1, total weight / 2)`.

LLM modes skip step 4 and ask the provider instead (`llm+metadata` still runs steps 2–3 and includes the evidence in the prompt, between `<metadata>` tags, at most 250 characters of text per source).

## Requests

Every request goes through `Source.fetch` (or `get_json`, built on it), which:

- waits for the source's `RateLimiter`, shared by all threads, event loops and `Categorizer`s of the process. `min_interval` always applies (GitHub: 6.5 s, or 2.1 s with `GITHUB_TOKEN`; Wikidata: 0.2 s); `throttled_interval` (Apple and Microsoft Store: 3 s, others: 1 s) applies after the service says it is busy (a `busy` status such as HTTP 429, the Microsoft Store's 403, or a refused connection), until it has been quiet for a minute (`RateLimiter.recovery`);
- gives the request its own deadline (`timeout`, 10 s by default), so time spent waiting for the rate limit never counts as a timeout;
- reads at most 5 MB, and retries once on HTTP 429 or 5xx (after `Retry-After`, at most 10 s).

HTML pages are parsed in a worker thread (`asyncio.to_thread`) so that a large page never blocks the other lookups. The itch.io source never follows a redirect, as the page address comes from the search page's HTML.

## Adding a source

```python
from appcategorizer.sources.base import Source

class ExampleSource(Source):
    name = "example"          # used in --sources and in results
    label = "Example Store"   # shown to people
    weight = 1.0              # lower for noisy sources
    # min_match = STRICT_MATCH for catalogues full of similar names
    # group = "linux" to share one vote with similar sources

    # min_interval = 1.0 if the service documents a request rate

    async def search(self, client, query):
        data = await self.get_json(client, "https://example.org/api/search", params={"q": query})
        item, score = self.pick(query, (data or {}).get("items", []), lambda i: [i["title"]])
        if item is None:
            return None
        return self.evidence(item["title"], score, tags=item["categories"], texts=[item["summary"]], url=item["url"])
```

Use `self.fetch`/`self.get_json`, never `client.get` directly: they pace, cap and time-limit requests, and turn failures into `SourceFailure`. Let exceptions propagate from `search`; `lookup` wraps them.

Register it in `sources/__init__.py`, map any new store labels in `tags.py`, and add a test with a trimmed copy of a real response to `tests/test_sources.py`. Sources identify themselves with an honest `User-Agent` (some sites block browser look-alikes; Debian answers them with HTTP 429).

## Checking accuracy

`tools/eval/` holds labelled lists (`{"app name": "expected category"}`): 63 well-known applications, 62 lesser-known ones, and applications that fit none of the default categories (expected: `Others`). They were used to tune `TAG_STRENGTH`, `VOTE_TEMPERATURE`, `OTHERS_DESCRIPTION` and `OTHERS_MARGIN`.

```bash
python tools/evaluate.py              # look every app up live, save the evidence, score it
python tools/evaluate.py --offline    # score the saved evidence again, without the network
```

The evidence is saved in `tools/eval/.evidence/` (not committed: it holds the stores' own texts). Run it before and after any change to matching, sources, scoring, the model or the category descriptions.

## The bundled model

`encoder.py` is a plain numpy implementation of the 6-layer BERT encoder used by all-MiniLM-L6-v2 (mean pooling, 128-token inputs). Weights are stored as int8 with one float32 scale per row (22.9 MB). The test suite checks the output against similarity scores published by sentence-transformers. The dense layers run on 2-D `(tokens, hidden)` arrays: numpy multiplies those with one BLAS call, while a 3-D `(batch, length, hidden) @ W` takes a much slower path. Category description vectors are computed once per process (`scoring._category_vectors`). This keeps the install free of PyTorch and onnxruntime, which matters because onnxruntime has no packages for the newest Python releases.

To change the model, adapt `tools/build_model.py` and `encoder.py`, then check accuracy on a labelled list of apps before switching: in our test, all-MiniLM-L6-v2 beat bge-small-en-v1.5 and the potion static models on this task.