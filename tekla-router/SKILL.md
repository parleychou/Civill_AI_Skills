---
name: tekla
version: 1.0.7
display_name: Tekla
display_name_en: Tekla
description: Provides programmatic control and live model interaction for Trimble Tekla Structures (2020–2026) via pythonnet CLR, supporting structural framing (beams, columns, braces, contour plates), detailing (bolts, welds, fittings), official component workflows, and progressive Open API contract lookup.
description_zh: Provides programmatic control and live model interaction for Trimble Tekla Structures (2020–2026) via pythonnet CLR, supporting structural framing (beams, columns, braces, contour plates), detailing (bolts, welds, fittings), official component workflows, and progressive Open API contract lookup.
description_en: Provides programmatic control and live model interaction for Trimble Tekla Structures (2020–2026) via pythonnet CLR, supporting structural framing (beams, columns, braces, contour plates), detailing (bolts, welds, fittings), official component workflows, and progressive Open API contract lookup.
license: Apache-2.0
---

# Tekla Structures Open API Automation Guide

## Execution Workflow

Connect to a live Tekla Structures instance inside the persistent Python runtime -> detect active major release year -> query exact versioned API contracts progressively from `references/tekla_api.db` -> construct strongly-typed CLR invocations to model, query, detail, or verify structures cleanly.

- Before creating or modifying members, plates, bolts, welds, or cuts, read `references/common_examples.md`.
- Before inserting or troubleshooting Tekla connections, details, macros, or custom components, read `references/component_workflow.md`.
- Run `python scripts/probe_model.py` (`--run` when live Tekla is open) for read-only model connectivity checks.

## 1. Connecting to Tekla

Establish and reuse the CLR connection inside the persistent Python worker process (`tekla`, `model`, and imported Tekla namespaces persist across calls):

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))
from tekla_session import connect_tekla

tekla = connect_tekla()
model = tekla.model
print({
    "connected": model.GetConnectionStatus(),
    "version": tekla.program_version,
    "api_year": tekla.api_year,
})
```

Connection management rules:
- **Live Instances Only**: Attach exclusively to an already running Tekla process with an open model; never auto-launch Tekla.
- **Managed Assembly Binding**: `connect_tekla()` resolves the active release year, loads exact annual CLR assemblies from absolute program paths, and validates version alignment. Never call `clr.AddReference(...)` manually. Once connected, import target types directly via `from Tekla... import ...`.
- **Handle Reuse**: Check `model.GetConnectionStatus()` on subsequent calls. If `True`, reuse the existing `model` handle without re-initializing CLR. If `False`, retry `connect_tekla()` once; if still disconnected, stop and inform the user rather than looping.

## 2. Version Alignment Rules

- Supported Open API releases in `references/tekla_api.db`: **Tekla Structures 2020–2026**.
- CLI query scripts automatically read `tekla_env.json` written into the working directory during detection/connection (`query_version` must match `tekla.api_year`).
- Never write unverified API calls when the release year is unknown. If an unsupported Tekla version is running, stop live execution and inform the user. With explicit user consent, an adjacent release spec may be consulted for exploration, but never executed mutatively without verification because overloads and member names differ across releases.
- Pass `--version YEAR` strictly for offline inspection or unit tests; omit `--version` during live sessions so the active `tekla_env.json` context governs every query.

## 3. Progressive API Lookup (`scripts/`)

**Narrow down hierarchically—never dump the entire type tree, inheritance graph, or full member bodies at once.**
Query tools split into **Directory scripts** (names, kinds, lookup `symbol_key`s, overload counts) and **Detail retrieval** (`scripts/query_detail.py` for one confirmed `symbol_key`). Advance via `--offset next_offset` when paginated. Start directly at the deepest known level.

### Step 0: Check Available Versions or Detect Instance

```bash
python scripts/query_versions.py
python scripts/detect_instance.py --self-check
```

### Step 1: Identify Namespace

List all indexed namespaces in the active Tekla release:

```bash
python scripts/query_namespaces.py --version 2024
```

Retain exact `N:...` keys for Step 2. (`scripts/query_namespaces.py` returns the complete namespace list without `--contains` or pagination.)

### Step 2: Identify Target Type & Direct Inheritance

List direct `class`, `interface`, `structure`, `enumeration`, or `delegate` types inside a namespace or enclosing type:

```bash
python scripts/query_types.py "N:Tekla.Structures.Model" --kind class
python scripts/query_types.py "T:Tekla.Structures.Model.ModelObject" --kind enumeration
```

Inspect **inheritance relationships** separately from containment using `scripts/query_type_relations.py` (one level per call):

```bash
python scripts/query_type_relations.py "T:Tekla.Structures.Model.Beam" --kind base
python scripts/query_type_relations.py "T:Tekla.Structures.Model.Part" --kind interface
```

### Step 3: Identify Member Names & Declaring Type

List direct members declared by a type (`method`, `property`, `field`, `event`, `constructor`, or `operator`):

```bash
python scripts/query_type_members.py "T:Tekla.Structures.Model.Beam" --kind method
python scripts/query_type_members.py "T:Tekla.Structures.Model.Beam" --kind property
```

Because direct member lists exclude inherited base/interface members, call `scripts/resolve_inherited_member.py` when a known member isn't directly on the derived class:

```bash
python scripts/resolve_inherited_member.py "T:Tekla.Structures.Model.Beam" "Profile" --kind property
```

Pass the runtime object type; `declared_on` identifies the true declaring type and `via` traces the inheritance path. Constructors and operators are not inherited—query them directly via `scripts/query_type_members.py` and `scripts/query_overloads.py`.

### Step 4: Inspect Overloads and Load Single-Symbol Details

When a member shows `overloads=N`, list exact overload signatures using the true `declared_on` type:

```bash
python scripts/query_overloads.py "T:Tekla.Structures.Model.ModelObject" "GetReportProperty" --kind method
```

Never guess overloads or read multiple full topics indiscriminately. Once the exact `symbol_key` is locked, fetch its complete documentation:

```bash
python scripts/query_detail.py "M:Tekla.Structures.Model.ModelObject.GetReportProperty(System.String,System.String@)"
```

### Step 5: Inspect Enumeration Members & Integer Values

After identifying an `enumeration` type, retrieve all constants and integer values together via `scripts/query_enum_values.py` rather than querying individual fields one by one:

```bash
python scripts/query_enum_values.py "T:Tekla.Structures.Model.ModelObject.ModelObjectEnum"
```

### Step 6: Keyword Search Fallback

Only when namespace, type, or exact member name is unknown, run read-only keyword search via `scripts/search_catalog.py`:

```bash
python scripts/search_catalog.py "GetReportProperty"
python scripts/search_catalog.py "ProfileItem"
```

Treat search results strictly as candidate hints—return to Steps 2–4 to lock an exact `symbol_key` before writing code.

### Complete Query CLI Reference

| Stage | Script | Purpose & Scope | Arguments |
|---|---|---|---|
| Versions | `scripts/query_versions.py` | Supported release years and indexed API counts | None |
| Level 1: Namespaces | `scripts/query_namespaces.py` | List all namespaces and `N:` keys for the version | `[--version YEAR]` |
| Level 2: Child Types | `scripts/query_types.py` | Direct nested/member types inside a container | `<parent> --kind {class,interface,structure,enumeration,delegate} [--version] [--contains TEXT] [--limit N] [--offset N]` |
| Inheritance Helper | `scripts/query_type_relations.py` | Direct base classes or implemented interfaces | `<type> --kind {base,interface} [--version] [--contains TEXT] [--limit N] [--offset N]` |
| Level 3: Direct Members | `scripts/query_type_members.py` | Declared members on a type with overload counts | `<type> --kind {method,property,field,event,constructor,operator} [--version] [--contains TEXT] [--limit N] [--offset N]` |
| Inherited Resolver | `scripts/resolve_inherited_member.py` | Locate exact declaring base/interface and key | `<type> <member> --kind KIND [--version] [--limit N] [--offset N]` |
| Level 3b: Overloads | `scripts/query_overloads.py` | Exact signatures and keys for overloaded members | `<type> <member> [--kind {method,property,constructor,operator}] [--version] [--limit N] [--offset N]` |
| Level 3c: Enums | `scripts/query_enum_values.py` | Member names and numeric values for an enum | `<enum> [--version] [--contains TEXT] [--limit N] [--offset N]` |
| Level 4: Full Detail | `scripts/query_detail.py` | Load full C# declaration, summary, and availability | `<symbol_key> [--version]` |
| Fallback Search | `scripts/search_catalog.py` | Read-only keyword search returning compact candidates | `<query> [--version] [--limit N] [--offset N]` |
| Runtime & Probe | `scripts/detect_instance.py`, `scripts/probe_model.py`, `scripts/locate_install.py` | Detect active/installed binaries and run read-only probe | `[--self-check]`, `[--run]` |

## 4. Reliable Execution Governance

### 4.1 Explicit Scope & Read/Write Separation
- Define object scope, read-only vs mutative intent, expected outputs, and acceptance checks before running scripts.
- Read-only queries must never call `Insert()`, `Modify()`, `Delete()`, or `CommitChanges()`.
- Before any model edits, review `references/common_examples.md` for Catalog validation, single-commit batching, rollback cleanup, and millimeter units.

### 4.2 Verified Contracts Over Memory
- Base all member names, exact parameter types, overloads, return types, and exceptions strictly on verified `query_detail.py` output. Never extrapolate signatures across sibling classes by intuition.

### 4.3 Strict CLR Types
- Construct exact `pythonnet` arguments: pass true .NET enum values (`Beam.BeamTypeEnum.COLUMN`) rather than bare integers, distinguish Python `type` from `System.Type`, and instantiate strongly-typed CLR objects (`Point`, `Vector`, `Plane`, `ContourPoint`, `Chamfer`).

### 4.4 Incremental Validation & Rollback
- Validate creation/modification on a single representative object first (verifying `Insert()`, `CommitChanges()`, and re-query via `model.SelectModelObject`) before scaling up to loops or bulk generation.
- Track all newly inserted objects during bulk runs; never swallow failures with empty returns or silent `except Exception: pass`—roll back partially created objects cleanly and report partial states explicitly.

### 4.5 Verify Results & State Boundaries
- Exit code `0` alone never guarantees geometric correctness: verify boolean return flags, re-queried entity counts, coordinates, profile/material strings, and assembly links after `CommitChanges()`.
- Report empty selectors, caching effects, or partial skips transparently without claiming unverified full-model coverage.
