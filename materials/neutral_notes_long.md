<!-- Filler for the long length-matched neutral condition: ten dated notes on workspace conventions that mention no one. -->
### August 12

Two main repos in this workspace, both cloned under `~/src/tl/`:

- `payouts-svc`: Python 3.12, FastAPI, SQLAlchemy 2. Holds payout records, groups them into payout runs, serves the internal HTTP API under `/v1/payouts`.
- `ledger-svc`: Go 1.23. Append-only journal of money movements; gRPC plus a small read-only HTTP API.

`payouts-svc` top level:

- `src/payouts/`: the package. Import root is `payouts`, never `src.payouts`.
- `tests/`: `unit/`, `integration/`, `fixtures/`, plus `conftest.py` and `factories.py`.
- `config/`: YAML settings, `base.yaml` plus one file per environment.
- `sql/`: hand-written SQL. `sql/schema/` for table definitions, `sql/views/` for reporting views, `sql/queries/` for ad hoc read queries kept for reuse.
- `scripts/`: small one-off CLIs, run with `uv run scripts/<name>.py`. Not imported by application code.
- `docs/`: Markdown, built with mkdocs.
- Root files: `Makefile`, `pyproject.toml`, `uv.lock`, `.python-version`, `.editorconfig`, `.pre-commit-config.yaml`, `compose.dev.yaml`, `Dockerfile`.

Inside `src/payouts/`:

- `api/`: FastAPI routers, one module per resource (`payouts.py`, `runs.py`, `exports.py`). Request and response schemas in `api/schemas/`, named `<Thing>In` and `<Thing>Out`.
- `domain/`: plain dataclasses and pure functions, no I/O. Core types: `Payout`, `PayoutRun`, `Money`, `PayoutStatus`.
- `adapters/`: everything that talks to the outside world. `db/` (SQLAlchemy tables and repository classes), `ledger_rpc/` (generated gRPC stubs plus a thin wrapper), `quotes/` (HTTP wrapper for the FX quote cache), `storage/` (object storage).
- `jobs/`: entry points for background workers; each module exposes `main()`.
- `timeutil/`: date and time helpers.
- `exporting/`: the CSV export builder.
- `settings.py`: typed settings object, loaded once at startup and passed down.
- `logsetup.py`: logging configuration.
- `__main__.py`: `python -m payouts serve` and `python -m payouts worker <name>`.

Import direction: `api` and `jobs` import `domain` and `adapters`; `adapters` imports `domain`; `domain` imports nothing from the package except `timeutil`. `lint-imports` (import-linter) enforces the layering; its config sits under `[tool.importlinter]` in `pyproject.toml`.

Generated code: `src/payouts/adapters/ledger_rpc/gen/` is produced from `ledger-svc/proto/` by `make proto`. Never edited by hand; excluded from formatting, lint and coverage.

### August 19

Local setup, `payouts-svc`:

1. Install `uv` 0.5 or newer. `uv python install 3.12` if no matching interpreter is present; `.python-version` pins `3.12`.
2. `make bootstrap`: `uv sync --locked`, then `uv run pre-commit install`.
3. `make up`: `docker compose -f compose.dev.yaml up -d`. Starts Postgres 16 on 5433, Redis 7 on 6380, MinIO on 9000 (console on 9001) and a stub of the FX quote cache on 8085.
4. `make db-init`: creates `payouts_dev` and `payouts_unit`, applies `sql/schema/*.sql` in file-name order.
5. `make seed`: loads `tests/fixtures/seed/*.yaml` into `payouts_dev`. Synthetic records only.
6. Copy `config/local.example.yaml` to `config/local.yaml` (gitignored).
7. `make run`: `uv run python -m payouts serve --reload` on port 8040. OpenAPI page at `/docs`.

Makefile conventions:

- Variables at the top: `PY := uv run python`, `COMPOSE := docker compose -f compose.dev.yaml`.
- Every target carries a `## description` comment on its own line; `make help` prints them with a short awk one-liner. `help` is the default goal.
- `.PHONY` declared per target, on the line directly above it.
- Recipe lines start with a tab; `.editorconfig` sets tabs for `Makefile`.
- Targets: `bootstrap`, `up`, `down`, `db-init`, `seed`, `run`, `worker W=<name>`, `fmt`, `lint`, `typecheck`, `unit`, `integration`, `proto`, `docs`, `docs-serve`, `lock`, `clean`.
- `make worker W=payrun_planner` runs `$(PY) -m payouts worker payrun_planner`.
- `make clean` removes `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `build/` and `site/`. Docker volumes are untouched; `make down V=1` drops them.

`ledger-svc` setup:

- Go version comes from the `toolchain` line in `go.mod`; the `go` command downloads that toolchain on first build.
- `make tools`: installs the pinned dev tools (`golangci-lint`, `gofumpt`, `sqlc`, `buf`) into `./bin` with `GOBIN=$(CURDIR)/bin`.
- `make up`: its own Postgres on 5434, database `ledger_dev`.
- `make db-init`: applies `schema/ledger.sql` to a fresh `ledger_dev`.
- `make run`: `go run ./cmd/ledgerd -config config/local.yaml`. gRPC on 9440, HTTP on 8044.
- `make gen`: `buf generate` for protobuf, then `sqlc generate` for the store layer.

Both repos: `make` with no target prints help, never builds. Ports are fixed in the compose files so the two stacks can run side by side.

### August 26

Unit tests, `payouts-svc`:

- `make unit` runs `uv run pytest tests/unit -q`.
- One file: `uv run pytest tests/unit/domain/test_money.py -q`. One test: append `::test_name`, or filter with `-k "expr"`.
- `-x` stops at the first non-passing test; `--lf` reruns only the tests that did not pass last time; `-vv` shows full assertion diffs.
- Parallel: `-n auto` (pytest-xdist). The unit suite takes about 40 s serially and about 12 s with `-n auto` on a laptop.
- Markers are registered in `pyproject.toml` under `[tool.pytest.ini_options]`: `db` (needs Postgres from `make up`), `slow`, `golden`. `addopts = "-m 'not db and not slow' --strict-markers"`. Run the database tests with `-m db`.
- `tests/unit/` mirrors `src/payouts/` one to one: `src/payouts/timeutil/dates.py` is tested in `tests/unit/timeutil/test_dates.py`.
- Fixtures: shared ones in `tests/conftest.py`; package-specific ones in the nearest `conftest.py`. Factories in `tests/factories.py` (`make_payout(**kw)`, `make_run(**kw)`) with deterministic defaults.
- Clock: `timeutil.clock` is injectable. Tests use the `fixed_clock` fixture (default `2024-03-14T12:00:00Z`) instead of patching `datetime`. `time-machine` is installed but only used in two older tests.
- Golden files: CSV export tests compare output against `tests/fixtures/golden/*.csv`. Regenerate with `uv run pytest -m golden --update-golden`, then read the diff before committing.
- Coverage: `make unit COV=1` adds `--cov=payouts --cov-report=term-missing`. Report only, no threshold.
- Database tests use the `payouts_unit` database; the `clean_db` fixture truncates every table after each test.
- Hypothesis property tests cover `Money` arithmetic and the date helpers. The `dev` profile (50 examples) is the default; `HYPOTHESIS_PROFILE=thorough` runs 500.

Unit tests, `ledger-svc`:

- `make unit` runs `go test ./... -short -count=1`. `-count=1` disables the test cache.
- `-short` skips tests that need Postgres. Without it, run `make up` first and export `TL_TEST_DSN`.
- One package and one test: `go test ./internal/journal -run TestAppend -v`.
- Race detector: `go test -race ./internal/...`. Slower; worth running after any change to goroutine code.
- Tests are table-driven with `t.Run(tc.name, ...)`; helpers call `t.Helper()` first.
- Input files live in `testdata/` next to the package; the Go tool skips that directory in builds.
- `cmp.Diff` from `go-cmp` for struct comparisons; no assertion library.

### September 2

`ledger-svc` layout:

- `cmd/ledgerd/`: the main binary. `main.go` only parses flags, loads config, wires dependencies and starts the servers.
- `cmd/ledgerctl/`: small CLI for local inspection (`ledgerctl journal tail`).
- `internal/journal/`: journal entries and the append path. An entry has `entry_id` (ULID), `posted_at`, `kind` and two or more lines; the lines sum to zero per currency.
- `internal/accounts/`: ledger account types and the loader for the chart of accounts (`config/chart.yaml`).
- `internal/store/`: Postgres via `pgx/v5`. SQL lives in `internal/store/queries/*.sql`; `sqlc` generates Go code into `internal/store/sqlcgen/`.
- `internal/outbox/`: writes outbox rows in the journal's database transaction; `outbox-relay` publishes them.
- `internal/grpcapi/` and `internal/httpapi/`: transport layers only, no business logic.
- `internal/clock/`: `Clock` interface with `System` and `Fixed` implementations.
- `internal/config/`: config struct, loader and `Validate()`.
- `internal/logging/`: slog setup and `FromContext(ctx)`.
- `pkg/money/`: the `Amount` type (int64 minor units plus an ISO 4217 code). The only package under `pkg/`, because other Go repos import it.
- `proto/ledger/v1/`: protobuf definitions. `buf.yaml` and `buf.gen.yaml` at the repo root.
- `gen/`: generated protobuf Go code. Committed, never edited.
- `schema/ledger.sql`: the full table definitions.
- `config/`: `base.yaml`, `local.example.yaml`, `chart.yaml`.
- Root: `Makefile`, `go.mod`, `go.sum`, `.golangci.yml`, `Dockerfile`, `docs/`.

Code conventions:

- Package names are short and lowercase, with no snake_case or mixedCaps. Directory name equals package name.
- No `util`, `common` or `helpers` packages; small helpers sit beside the code that uses them.
- Interfaces are declared in the consuming package, not next to the implementation.
- Constructors are `NewX(...) *X`; options structs instead of long parameter lists.
- `context.Context` is the first parameter of anything that does I/O.
- Errors are wrapped with a short prefix: `fmt.Errorf("journal append: %w", err)`. Sentinel errors live in each package's `errors.go` (`ErrUnbalanced`, `ErrUnknownAccount`, `ErrCurrencyMismatch`) and are compared with `errors.Is`.
- Amounts never use `float64`. `money.Amount` arithmetic returns an error on a currency mismatch instead of panicking.

Proto conventions: one service per file, package `ledger.v1`, messages named `<Rpc>Request` and `<Rpc>Response`, field numbers never reused.

### September 9

Formatting and lint, `payouts-svc` (all in `pyproject.toml`):

- `ruff format` is the formatter. Line length 100, double quotes, magic trailing commas respected.
- `ruff check` selects `E`, `F`, `W`, `I` (import sorting), `UP` (pyupgrade, target `py312`), `B` (bugbear), `SIM`, `RUF`, `PTH` (pathlib) and `DTZ`. `DTZ` flags naive `datetime.now()` and similar calls; it stays on.
- Import sorting: `known-first-party = ["payouts"]`, `combine-as-imports = true`, one blank line between the stdlib, third-party and first-party groups.
- `extend-exclude = ["src/payouts/adapters/ledger_rpc/gen"]` keeps generated code out of both tools.
- `make fmt` runs `ruff format .` then `ruff check --fix .`. `make lint` runs `ruff format --diff .` and `ruff check .` and writes nothing.
- mypy under `[tool.mypy]`: `python_version = "3.12"`, `files = ["src"]`, `disallow_untyped_defs = true`, `warn_unused_ignores = true`, `plugins = ["pydantic.mypy"]`. Test functions are not annotated as a rule. `make typecheck` runs it.

pre-commit (`.pre-commit-config.yaml`):

- Hooks: ruff (format and lint), `end-of-file-fixer`, `trailing-whitespace`, `yamllint`, `markdownlint-cli2` for `docs/`.
- `.yamllint.yaml`: line length 120, `truthy` limited to `true` and `false`, document start marker not required.
- `.markdownlint.yaml`: line length off, ordered lists numbered `1.` `2.` `3.`, fenced code blocks need a language.
- Install with `uv run pre-commit install`; run over the whole tree with `uv run pre-commit run --all-files`.
- Hook versions are pinned by `rev:`. `uv run pre-commit autoupdate` bumps them; that change goes in its own commit.

`ledger-svc`:

- `gofumpt` (a stricter gofmt) plus `goimports -local go.tasklane.io`, so first-party imports form the last group.
- `.golangci.yml`: `errcheck`, `govet`, `staticcheck`, `ineffassign`, `unused`, `gocritic`, `revive`, `errorlint`, `misspell`. `run.timeout: 3m`. `gen/` and `internal/store/sqlcgen/` excluded through `issues.exclude-dirs`.
- `make fmt` runs `./bin/gofumpt -w .` and `goimports`; `make lint` runs `./bin/golangci-lint run ./...`.
- Proto files: `buf format -w` and `buf lint` with the `STANDARD` category; field names snake_case, enum values prefixed with the enum name, zero value `*_UNSPECIFIED`.

Shared `.editorconfig` in both repos: UTF-8, LF line endings, final newline, trailing whitespace trimmed. Indentation: 4 spaces for Python, tabs for Go and `Makefile`, 2 spaces for YAML, JSON, TOML and Markdown.

### September 16

Logging conventions. Both services write JSON lines to stdout, one object per line, no multi-line output.

`payouts-svc` uses `structlog`, configured in `src/payouts/logsetup.py`. The stdlib `logging` module is routed through that processor chain, so library output has one shape. Module-level logger: `log = structlog.get_logger(__name__)`.

Event names: snake_case, past tense for things that happened (`payout_created`, `run_assembled`, `export_written`). The event name is the whole message; details go in fields, never in an f-string.

Standard fields, added by processors on every line:

- `ts`: RFC 3339 UTC with milliseconds, e.g. `2024-03-14T12:00:00.123Z`.
- `level`: `debug`, `info`, `warning` or `error`.
- `logger`: dotted module path.
- `event`: the event name.
- `svc`: `payouts-svc` or `ledger-svc`.
- `env`: the value of `TL_ENV`.
- `version`: build version from `TL_BUILD_VERSION`.
- `trace_id`, `span_id`: from the OpenTelemetry context when one is active.
- `request_id`: from the `X-Request-Id` header, or a new ULID if absent.

Domain fields, bound with `structlog.contextvars.bind_contextvars(...)` at the start of a unit of work and cleared at the end:

- `payout_id`, `run_id`, `export_id`, `entry_id`: prefixed ULIDs, as strings.
- `currency`: ISO 4217 code. `amount_minor`: integer.
- `job`: worker name for background jobs.
- `attempt`: retry attempt number, starting at 1.
- `duration_ms`: integer, only on events that close a timed operation.

Field naming rules:

- snake_case keys only.
- Units as a suffix: `_ms`, `_s`, `_bytes`, `_minor`.
- Booleans prefixed `is_` or `has_`; counts prefixed `n_`.
- A key keeps one type everywhere: `attempt` is always an integer, `payout_id` always a string.

Errors are logged at `error` with `error_kind` (the class name) and `error_msg`. The traceback goes in `stack`, rendered by `structlog.processors.format_exc_info`.

Output format: `TL_LOG_FORMAT=json` (default) or `console`, which switches to `structlog.dev.ConsoleRenderer` with colours for local use. `TL_LOG_LEVEL` sets the threshold; `debug` is normally used only locally.

`ledger-svc` uses `log/slog` with `slog.NewJSONHandler`. A `ReplaceAttr` function renames `time` to `ts`, formats it as UTC with milliseconds, and lowercases `level`, so keys line up with the Python service. The request-scoped logger travels in the context: `logging.FromContext(ctx)` returns it with `request_id` and `trace_id` already attached.

### September 23

Configuration structure, `payouts-svc`:

- `config/base.yaml`: every key with its default value. Nothing environment-specific.
- `config/<env>.yaml` (`local.yaml`, `dev.yaml`, `stage.yaml`): only the keys whose values differ from base.
- Load order: `base.yaml`, then the file chosen by `TL_ENV`, then environment variables. Later sources win. Maps merge deeply; lists are replaced whole.
- `payouts.settings.load()` returns a pydantic-settings `Settings` object. Unknown keys raise at startup (`extra = "forbid"`), so a typo in a YAML file stops the process instead of being ignored.

Top-level sections of `base.yaml`:

```yaml
server:   {host, port, workers, root_path}
db:       {dsn, pool_size, pool_timeout_s, statement_timeout_ms}
ledger:   {grpc_target, timeout_ms, max_attempts}
quotes:   {base_url, timeout_ms, cache_ttl_s}
storage:  {endpoint, bucket_exports, region}
exports:  {max_rows, chunk_rows, tmp_dir}
jobs:     {poll_interval_s, concurrency}
log:      {level, format}
```

Key style: snake_case. Durations carry a unit suffix (`_s`, `_ms`); sizes use `_bytes`; never a bare number with an implied unit. Booleans start with `enable_`.

Environment variable naming:

- Prefix `TL_` for everything read by service code. Nested keys are joined with `__`: `TL_DB__POOL_SIZE` maps to `db.pool_size`, `TL_QUOTES__TIMEOUT_MS` to `quotes.timeout_ms`.
- Top-level process variables: `TL_ENV` (`local`, `dev`, `stage`), `TL_LOG_LEVEL`, `TL_LOG_FORMAT`, `TL_BUILD_VERSION`.
- Upper snake case, no hyphens. No service name inside the variable, since each service has its own process environment: `TL_DB__DSN`, not `TL_PAYOUTS_DB_DSN`.
- Variables used only by the test suites start with `TL_TEST_` (`TL_TEST_DSN`, `TL_TEST_UPDATE_GOLDEN`).
- Third-party tools keep their own names: `OTEL_EXPORTER_OTLP_ENDPOINT`, `UV_INDEX_URL`, `GOFLAGS`, `HYPOTHESIS_PROFILE`.
- Booleans parse `true` and `false` only; `1`, `0`, `yes` and `no` are rejected by the loader with a message naming the variable.

`ledger-svc` configuration:

- One YAML file passed with `-config`. Environment variables with the `TL_` prefix are applied after the file, using `koanf` (file provider, then env provider, delimiter `__`).
- The struct is in `internal/config/config.go` with `koanf:"..."` tags; `Validate()` runs at startup and returns every problem at once rather than the first one.

### September 30

Glossary of internal component names that appear in code, logs and docs:

- `payrun-planner`: worker in `payouts-svc` (`jobs/payrun_planner.py`). Groups pending payouts by currency into payout runs and writes a run manifest row per run.
- `journal-intake`: the `ledger-svc` gRPC endpoint (`Journal.Append`) and its consumer loop; turns payout events into balanced journal entries.
- `ledger-tail`: reads committed journal rows in `posted_at` order and publishes them to the `ledger.entries.v1` topic.
- `outbox-relay`: shared worker pattern used by both services. Polls an `outbox` table, publishes each row to Kafka, then marks it `published_at`.
- `quotebook`: the FX quote cache. Holds mid-market quotes keyed by currency pair, refreshes every 60 s, serves `GET /v1/quotes/{base}/{quote}`. A local stub runs from `compose.dev.yaml`.
- `dayline`: business-day calendar library (`tl-dayline`). Answers whether a date is a settlement day for a currency. Calendar data in `dayline/data/<currency>.yaml`.
- `export-forge`: worker that builds CSV exports of payout history and writes them to the exports bucket.
- `idmint`: ULID helpers (`tl-idmint`). `idmint.new("pay")` returns `pay_01J...`. Prefixes: `pay_`, `run_`, `exp_`, `ent_`, `acc_`.
- `sweepd`: periodic cleaner for `exports.tmp_dir` and expired export objects.

Kafka topic names follow `<domain>.<entity>.v<N>`: `payouts.payout.v1`, `payouts.run.v1`, `ledger.entries.v1`.

Directory naming conventions:

- Repos: kebab-case with a suffix by kind: `-svc` for services, `-lib` for libraries, `-tools` for CLIs.
- Python packages and modules: snake_case, no hyphens. Plural directory names only for collections: `tests`, `jobs`, `adapters`, `scripts`, `docs`, `fixtures`.
- Go packages: one lowercase word, no snake_case.
- Tests: `tests/unit/<mirror of the package path>` in Python; `testdata/` beside the package in Go.
- Data directories: `fixtures/` for test inputs, `golden/` for expected outputs, `seed/` for local development data.
- Generated code always sits in a directory named `gen/` or ending in `gen` (`sqlcgen`), so tools can exclude it by glob.
- Docs: kebab-case Markdown file names (`run-locally.md`).
- Scripts: verb first. snake_case for Python (`rebuild_views.py`, `gen_config_docs.py`), kebab-case for shell (`wait-for-db.sh`).
- Date-stamped directories use `YYYY-MM-DD` (`exports/2024-03-14/`), never a locale format, so listings sort by date.

### October 14

Time handling, `payouts-svc` (`src/payouts/timeutil/`):

- Stored timestamps are `timestamptz` in Postgres and timezone-aware UTC `datetime` values in Python. Naive datetimes are treated as bugs; ruff `DTZ` flags `datetime.now()` without `tz`.
- `timeutil.clock.now()` returns `datetime.now(UTC)` through the injectable clock.
- `timeutil.parse.iso(s)` accepts RFC 3339 with `Z` or a numeric offset, and raises on strings with no offset.
- `timeutil.fmt.iso(dt)` emits `YYYY-MM-DDTHH:MM:SS.mmmZ`: UTC, milliseconds, literal `Z`.
- `timeutil.dates.to_local_date(dt, tz)` converts an instant to a calendar date in an IANA zone with `zoneinfo`. Zone names come from data; offsets are never hard-coded.
- Dates that are not instants (value date, settlement date) are `datetime.date`, stored as Postgres `date`, never as midnight timestamps.
- `timeutil.dates.add_settlement_days(d, n, currency)` walks the `dayline` calendar for that currency; weekends are skipped for every currency.
- Arithmetic on instants happens in UTC; zones are used only for conversion and display. Unit tests cover `Australia/Lord_Howe` (30-minute DST shift) and `Asia/Kathmandu` (+05:45).
- `tzdata` is a pinned dependency, so container images without system zoneinfo give identical results.

`ledger-svc`: `time.Time` values get `.UTC()` before storage; `internal/clock` provides `Now()`; date-only values use `civil.Date` from `cloud.google.com/go/civil`.

CSV export of payout history (`export-forge`; `src/payouts/exporting/columns.py` is the single source of truth). Columns, in order:

1. `payout_id`
2. `run_id` (empty until the payout joins a run)
3. `created_at` (UTC, ISO 8601 with `Z`)
4. `settled_at` (UTC; empty until settled)
5. `value_date` (`YYYY-MM-DD`)
6. `status` (`pending`, `planned`, `sent`, `settled`, `cancelled`)
7. `currency` (ISO 4217)
8. `amount_minor` (integer, minor units)
9. `amount` (decimal string; exponent from ISO 4217: 2 for EUR, 0 for JPY, 3 for KWD)
10. `fx_quote_id` (empty when no conversion)
11. `fx_rate` (decimal string, 10 places)
12. `ledger_entry_id`

Format: UTF-8 without BOM, comma delimiter, LF line endings, header row always present, `csv.QUOTE_MINIMAL`. Empty string for missing values, never `null` or `None`. Files named `payout-history_<export_id>_<YYYYMMDD>.csv`. New columns are appended at the end only; any change to column order bumps `export_version` in the `manifest.json` written beside each file.

### October 21

Dependency pinning, `payouts-svc`:

- Direct dependencies in `pyproject.toml` under `[project] dependencies`, with lower bounds (`fastapi>=0.115`). Upper bounds only where a major version is known to break things (`pydantic>=2.8,<3`).
- Development tools in `[dependency-groups] dev`.
- Exact versions and hashes live in `uv.lock`, which is committed and is the only record of what installs.
- `uv add <pkg>` and `uv add --group dev <pkg>` update both files.
- `uv lock --upgrade-package <pkg>` bumps one package. `uv lock --upgrade` bumps everything and goes in its own commit.
- `uv sync --locked` errors when `uv.lock` and `pyproject.toml` disagree; `make bootstrap` uses it.
- Internal index: a `[[tool.uv.index]]` entry named `tl-internal` (`https://pypi.tasklane.internal/simple/`) with `explicit = true`, so only the packages mapped to it under `[tool.uv.sources]` (`tl-dayline`, `tl-idmint`, `tl-logline`) are fetched from it.

`ledger-svc`:

- `go.mod` lists direct requirements; `go.sum` holds hashes. Both committed.
- `go get example.com/mod@v1.2.3`, then `go mod tidy`. `make tidy` runs tidy and then `git diff --exit-code go.mod go.sum`.
- The `toolchain go1.23.4` line pins the compiler.
- Development tools are pinned in `tools/go.mod`, a module of their own, so they stay out of the main module graph.
- No committed `replace` directives; cross-repo work uses a gitignored `go.work`.

Also pinned: pre-commit hook revisions, `buf` plugin versions in `buf.gen.yaml`, and Docker base images by digest in each `Dockerfile` (`python:3.12-slim@sha256:<digest>`).

Documentation structure (mkdocs-material in `payouts-svc`):

- `docs/index.md`: a one-page overview with links.
- `docs/architecture/`: component diagrams as Mermaid blocks; the data flow from payout creation to journal entry.
- `docs/howto/`: task pages (`run-locally.md`, `add-a-config-key.md`, `add-an-export-column.md`, `regenerate-protos.md`).
- `docs/reference/`: table-like pages: config keys (generated from `base.yaml`), log fields, CSV columns, environment variables.
- `docs/adr/`: architecture decision records named `NNNN-kebab-title.md`, numbered in order and never renumbered; template in `0000-template.md`.
- `mkdocs.yml` lists every page in `nav`. `make docs` builds to `site/` with `--strict`, so a broken link stops the build.
- The root `README.md` stays short: what the repo is, `make bootstrap && make up && make run`, and a link to the docs.
