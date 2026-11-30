---
name: yjk-cstrike-scene
version: 1.0.0
display_name: YJK to CS 1.6 Scene
display_name_en: YJK to CS 1.6 Scene
description: Converts an open YJK structural model read via local NSMcp into a sealed GoldSrc (mapversion 220) Counter-Strike 1.6 map, compiles it with VHLT v34, and launches it inside the user's portable CS 1.6 install.
description_zh: Converts an open YJK structural model read via local NSMcp into a sealed GoldSrc (mapversion 220) Counter-Strike 1.6 map, compiles it with VHLT v34, and launches it inside the user's portable CS 1.6 install.
description_en: Converts an open YJK structural model read via local NSMcp into a sealed GoldSrc (mapversion 220) Counter-Strike 1.6 map, compiles it with VHLT v34, and launches it inside the user's portable CS 1.6 install.
license: Apache-2.0
---

# YJK Model to Counter-Strike 1.6 Scene

Build one original local GoldSrc map from the open YJK structural model and launch it in the portable CS 1.6 install. Never patch game binaries, modify Steam registry keys, run portable repair or bot tools, or print CD-key files or the NSMcp session token.

The exported level is a sealed brush scene of the structural frame—studio models cannot substitute for world brushes. Map names starting with `de_` or `cs_` instruct CS 1.6 to require bomb sites or hostages, so use another prefix such as `ns_` unless the user explicitly requested that game mode.

## 1. Prerequisites & Offline Fallback

- **Required Local Environment**: Reading live models requires Windows **YJK** with an open project and the local **NSMcp** daemon exposing `%LOCALAPPDATA%\NSMcp\session.endpoint.json` (`baseUrl`) and `%LOCALAPPDATA%\NSMcp\session.token`.
- **Brush Geometry Verification**: Run `python scripts/goldsrc_brush.py selftest` (or `--self-check`) before emitting `.map` faces. If NSMcp or a CS 1.6 / VHLT v34 toolchain is unavailable in the current sandbox, report the missing local runtime instead of fabricating model elements or launch confirmation.

## 2. Read the Open YJK Model

NSMcp runs on localhost only. Read `baseUrl` from `%LOCALAPPDATA%\NSMcp\session.endpoint.json` and pass `--url` and `--token-file %LOCALAPPDATA%\NSMcp\session.token` (without echoing token contents). A port that does not speak HTTP is not this server. Typical WorkBuddy caller path:

`%USERPROFILE%\.workbuddy\mcp-servers\nsmcp_call.py`

Pass explicit `--url` and `--token-file` because defaults target another host/token file. Structural model tools are long-tail: invoke via `execute_tool` with `--nested-file` (direct `tools/call` returns `MCP_TOOL_NOT_DIRECT`).

- Never call `compile_and_execute_script`, and never start, restart, or switch the open YJK project.
- `get_runtime_capabilities` is the live project truth (a cached host JSON file may be stale). `get_active_project_context` requires `expectedHostProjectPath` and a positive `expectedHostProjectGeneration` on outer `execute_tool` arguments.
- Call `read_yjk_model` first with `expectedOpenProjectRoot` placed inside the nested arguments only and `AllowNativeRefresh` set to `true` for a cold read—omit `--identity-path`, because supplying both triggers `MCP_YJK_PROJECT_IDENTITY_MISMATCH`. Note that `read_yjk_model` saves the open project first; report if `.yjk` timestamp/hash changes and do not revert that save unless requested.
- Subsequent summary, floor, section, and element queries take `--identity-path <folder>` and `--identity-gen <n>` on outer arguments (nested copies are ignored); any mismatch error prints the live host path and generation.

```text
python nsmcp_call.py --url <baseUrl> --token-file %LOCALAPPDATA%\NSMcp\session.token --nested-file args.json read_yjk_model
python nsmcp_call.py --url <baseUrl> --token-file %LOCALAPPDATA%\NSMcp\session.token --nested-file args.json --identity-path <folder> --identity-gen <n> query_model_elements
```

- `query_model_elements` supports `MaxItems` `1..200`; paginate with string `Cursor` until results are untruncated. `list_model_sections` is unpaginated (`<= 200`) and not a usage histogram.
- Coordinates are in millimeters (`mm`). Elements omit section IDs—when unassigned, select a concrete size listed in `list_model_sections` and state the choice. Slab thickness `9999` denotes floor default (`120 mm` when absent). Do not invent stairs or ladders.
- Recover missing slab outlines from beam/wall centerlines: cluster endpoints (~`30 mm`), split intersecting segments, walk half-edges, keep positive interior faces above an area threshold, discard the outer boundary, emit all recovered faces, and report both slab count and face count when they differ.

## 3. Build and Compile the GoldSrc Map

Assign a unique map filename for each model without overwriting existing files in `cstrike\maps`.

- Import `scripts/goldsrc_brush.py` and generate brushes solely through `axial_box`, `member_box`, or `brush` (`mapversion` 220 with Valve bracket texture axes; VHLT outward normal `Cross(p0-p1, p2-p1)`). `member_box` rounds cross-sections once across both ends so skewed members remain planar and pass `hlcsg`. Run `python scripts/goldsrc_brush.py selftest` before compiling.
- Convert dimensions via `units_from_mm`. If the structure plus member half-widths and ~`160` units sky margin would exceed `±4096`, apply one uniform scale `(4096 - margin) * 25.4 / half_span_mm` and report the scale factor—never clip geometry.
- When column bases represent ground, translate so column base elevation sits at `z = 0`, keep model slabs at their relative elevations, and note that the added ground brush seals the hull rather than representing a model slab.
- Player hulls are centered ~36 units above the feet; place spawns 48 units above walkable floor surfaces. Seal the enclosure with an under-floor brush, a sky ceiling, and four sky perimeter walls overlapping top/bottom by 2 units inside `±4096`. Stop columns under slabs and hang beams under slabs. Group frame members and slabs into chunked `func_detail` entities (`hlcsg`/`hlbsp` merge `func_detail` into worldspawn before portal generation, and touching world brushes union cleanly—any open face leaks).
- `format_face` appends texture scale as its last two parameters (default `1`). On Fatal Error `AllocBlock: full`, raise `tex_scale` (`2`, then `4`) rather than dropping slabs or relying on `-texchop`.
- Copy `valve\halflife.wad` to an ASCII temporary path for `wad` (VHLT `.map` output and Python `mbcs` cannot encode non-ASCII paths), use only textures present in that WAD (`NULL`, `HINT`, `SKIP`, `BEVEL` are absent), pass `-nowadtextures` so textures embed into `.bsp`, and remove the temporary WAD after compiling.
- Compile with 64-bit VHLT v34 (`https://github.com/nzp-team/vhlt/releases/download/Vanilla/vhlt-v34-windows-x86_64.zip` if absent) in the map directory:

```text
hlcsg.exe -nowadtextures <name>
hlbsp.exe <name>
hlvis.exe <name>
hlrad.exe -bounce 2 <name>
```

If full `hlvis` stalls in `LeafThread` after a few minutes, rerun `hlvis -fast`. Keep both visibility and lighting lumps `<= 2,097,152` bytes (add `-maxdistance` for VIS and raise `tex_scale` for RAD). Ignore benign ambiguous leafnode warnings from overlapping joints; verify zero leaks, zero errors, and BSP version 30.

Keep `<name>.map` and `<name>.bsp` in `cstrike\maps`, delete temporary `.log`, `.prt`, `.ext`, `.wa_`, and `.vdt` artifacts, and append `<name>` on a new line in `cstrike\mapcycle.txt` preserving line endings and prior entries. Include a shared `func_buyzone` over walkable floor, opposite-corner `info_player_start` and `info_player_deathmatch`, a coarse light grid, and one `light_environment`, confirming their classnames inside the compiled BSP.

## 4. Launch Counter-Strike 1.6

`hl.exe` uses ANSI Win32 calls (`GetModuleFileNameA` + `GetLongPathNameA`); under incompatible system code pages or non-ASCII folders it crashes (`0x14f9`). Verify `GetACP()` and `GetLongPathNameA` first, create/reuse an ASCII directory junction pointing to the folder containing `hl.exe`, and launch using the junction as executable path and working directory.

Never pass `-steam` (bypassing `-steam` loads `filesystem_stdio.dll` instead of legacy `Steam.dll` content servers). Start outside the shell job (`Win32_Process.Create`) so the game stays alive after command return:

```text
hl.exe -game cstrike -32bpp -window -w 1024 -h 768 +map <name>
```

The game window class is `Valve001` (custom `ns_*` maps do not appear in the New Game GUI menu). Verify the live window renders the map geometry, leave the process running, and share the junction command with the user.
