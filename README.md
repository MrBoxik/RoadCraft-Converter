# RoadCraft Converter (WIP)

A Windows application for converting vehicles from local game installations into SnowRunner mod files. The current preview is **0.3.15**. Conversions are experimental and can require in-game tuning.

The public checkout includes the app, shared conversion adapters, editable export scripts, XML templates, and regression tests. It can scan RoadCraft installations and export experimental PC packages from Expeditions. Full RoadCraft conversion requires the separately maintained local mesh reader. Both workflows use your own game installations.

## Quick start

Install 64-bit Python 3.13 for Windows with Tkinter, then run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe dev.py
```

In **Settings**, select your source game and SnowRunner installation. For full RoadCraft builds with the local component, also select Blender 5.0.1 or point the packager to its extracted Windows distribution. [Current limits](LIMITATIONS.md)

## Build vehicle collections

From the project root, run the collection builder with separate folders for the final packages and temporary SSD work.

```powershell
python tools/build_collections.py --output G:\SnowRunnerCollections --scratch H:\SnowRunnerCollectionWork --roadcraft-workers 3 --expeditions-workers 2
```

Each source game gets a separate SnowRunner PC ZIP and a live `status.json` with active vehicles, completed packages, and errors. The builder filters the catalog before scheduling. Failed builds stay out of the ZIP and give the collection a `_partial` filename. Repeat the command to retry failures and reuse verified packages. Use `--game Expeditions` or `--game RoadCraft` to run one catalog. The PC ZIPs use the compiled mod format. Gameplay and loader acceptance require an in-game check.

## Changes in 0.3.13

- Fits RoadCraft garage cameras to the converted truck, wheels, and equipment. Expeditions packages retain their authored garage views.
- Carries over cockpit eye offsets, look limits, and available windshield textures.
- Uses source opacity for translucent decals and radiator masks, and retains opacity variation in the glass atlas.
- Supports folding and extending interlocked stabilizers. Preserves the authored outrigger extension where available and gives chassis-mounted stabilizers a deploy control.
- Keeps hydraulic linkages attached to their moving frames on permanently coupled trailers.

## Changes in 0.3.12

- Runs up to three SnowRunner texture conversions concurrently with separate scratch directories. Mesh compilation follows after the textures finish.
- Reuses identical verified texture outputs from earlier jobs in the same batch. Reused files are copied into each job so deleting one conversion does not affect another.
- Indexes archive resources by filename to speed up catalogue scans and model extraction.

## Changes in 0.3.11

- Offers SnowRunner engine families, gearboxes and winches alongside the converted defaults. Engine options retain their torque differences.
- Adds compatible stock tyre and rim choices at the RoadCraft wheel size. Fixed layouts keep their individual original wheel classes.
- Fits stock fuel tanks, service vans and maintenance bodies where the source chassis has room for them.
- Expeditions exports retain supported default bumpers, body parts, snorkels and switchable diff locks. The importer repairs default tyre and rim references and removes unlocks that point to Expeditions objectives.

## Changes in 0.3.10

- Writes wheel assets to SnowRunner’s wheel directories and keeps fixed-wheel suspension on the individual wheels. Rebuilds retire the superseded assets.
- Recovers the folding and telescoping support leg from a linked trailer’s ramp controller and its piston linkage when the source rig exposes them.
- Remembers the install directories used by each conversion so permanent deletion can find owned copies after the install folder changes.
- Finds variant-specific RoadCraft paint masks for shared cab and equipment materials when the atlas proportions match.

## Changes in 0.3.9

- Aligns linked tractor and trailer tyre contact heights and adds limited suspension travel to rigid tractors with three or more axles.
- Preserves undriven wheels and exposes switchable AWD where the source has both permanent and selectable driven axles.
- Records the reason for skipping local installation of compiled-only Expeditions exports.

## Changes in 0.3.8

- Exports logging jaws and their collisions in the RoadCraft open pose, then uses the stock SnowRunner grab control to close them.

## Changes in 0.3.7

- Packs mesh descriptions with the native caches, so package installs carry the truck, wheel and material definitions used by the converter.
- Keeps the chassis collision when a crane shares a physical branch with the cab. Sources without a cockpit locator can build with an exterior camera.
- Excludes drum-driven vehicles alongside tracked vehicles.
- Reads named RoadCraft livery atlases and adds paint coverage to compatible utility bodies.
- Fits stock beds, saddles and drawbar mounts when source chassis clearance allows.
- Retains linked trailer articulation, supported ramp hinges and stabilizers.
- Adds an experimental Expeditions source route for compiled chassis, wheel, upgrade and paint resources.

## Changes in 0.3.6

- Rotators convert source degrees per second to native radians per second, correcting excessive mixer and beacon speeds.
- Hydraulic chains retain source hinge and slide axes, dependent rockers and longer piston chains.
- Four-body logging arms retain their folding hinge even when their solver also exposes sliding-speed settings.
- Folded elbows gain the travel required to straighten their recovered arm geometry. Log-grabber controls no longer fix the jaws rigidly in their resting state.
- Active suspension collections are read per wheel. Rigid axles retain zero additional travel; trailers use their own suspension. These layouts use fixed wheel classes.
- Manual wiper commands and extra wiper bodies are removed. Original blades remain parked on their cab. Rain-driven wiping is unavailable.
- Tracked vehicles are excluded from the catalogue and conversion, including rebuilds of older approximations.
- **Permanently delete selected conversions** deletes job folders, packages, logs, and owned installs, install backups and removed-mod copies. Successful entries disappear; failures remain with an error for retry.
- All new builds use the shared automatic adapters. Preconverted per-vehicle recipes are no longer selected by the app or CLI.

The 0.3.5 UV packing recovery uses baked texel density to decide whether to rescale texture coordinates. Ambiguous draws retain their source coordinates.

## Use

Version 0.3.14 corrects suspension-collection classification so compatible RoadCraft trucks use their original wheel geometry through registered SnowRunner wheel and suspension upgrades. Preview-only wheel correctness is insufficient: fixed per-slot layouts that are still replaced by the live truck spawner are excluded from native builds and collection batches. Editable source export remains available for them. Existing packages require repair or rebuilding; changing the converter does not update installed mods.

Version 0.3.15 checks DDS texture caches before installing a local test mod. PC packages use PCT caches, but copying those packages into the local editor without DDS caches can leave a vehicle absent from the spawn list and trigger a native texture rebuild. Normal native builds produce both cache formats. An incomplete local install is rejected before any files are copied; rebuild the conversion to restore its DDS caches.

The MIT licence covers this project's original code. Source game assets, converted meshes, textures, game tools and bundled dependencies retain their respective ownership and licences.

1. Launch the app from source as shown above, or open `release/RoadCraftConverter/RoadCraftConverter.exe` after building the portable app.
2. Set the source game, SnowRunner and Blender paths in **Settings** if detection misses them. Expeditions imports use the original native caches.
3. Choose an ASCII-only **Work folder**, such as `C:/Users/Public/Documents/RoadCraftConverter`. Native tools can fail on accented work paths.
4. Select RoadCraft or Expeditions and click **Scan source**. Filter and select vehicles with Ctrl/Shift, then click **Build selected**. Close SnowRunner before native compilation.
5. Review results and warnings in **Builds & logs**. One failure does not stop a batch.
6. Enable **Automatically install successful builds for testing**, or use **Install selected build**. In Proving Grounds, use **Tools → Reload**, then **Create**.
7. After an adapter update, use **Rebuild selected job** on an automatic job. Verified unchanged resources can be reused. Opening a new converter does not update existing generated vehicles.
8. To remove conversions permanently, select them in **Builds & logs** and use **Permanently delete selected conversions**. This also deletes matching owned copies under `ConverterTestBackups`, `ConverterRemovedMods` and `ConverterInstallStaging` beside Mods. Unrelated mods and manually copied unmarked folders are preserved.

**Export source only** stops before native compilation and packaging. Rail and stationary equipment can export as static SnowRunner Editor map models.

Use the converter's full-folder installation for local RoadCraft tests. The PC ZIP contains compiled resources for the published package route. Extracting it into the local Mods folder does not load the editable truck. Expeditions currently exports experimental PC packages and skips local installation.

`BUILD_READY_RUNTIME_UNVERIFIED` means resource and package checks passed. Playability needs an in-game check.

## Generated files

RoadCraft jobs retain `result.json`, original resources, decoded geometry, editable FBX/XML/TGA, native caches, logs and a PC ZIP. Expeditions jobs retain rewritten XML and native caches with their PC ZIP. Rebuilds keep older packages inside the job. Permanent deletion removes the entire job, including those packages.

## Development

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe cli.py scan --roadcraft "C:/Games/RoadCraft" --work "C:/RCConverterJobs"
.venv\Scripts\python.exe cli.py convert --expeditions "C:/Games/Expeditions" --snowrunner "C:/Games/SnowRunner" --work "C:/RCConverterJobs" --ids afim_hornet
```

Mesh-reader tests are skipped in the public checkout. For a Windows portable build from this checkout, run the commands below. The optional `--blender` argument to `build_app.py` takes a folder containing `blender.exe` and bundles that distribution and its licences.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe build_app.py --public
.venv\Scripts\python.exe tools/package_release.py
```

The app does not upload or publish mods. Game archives remain unchanged.
