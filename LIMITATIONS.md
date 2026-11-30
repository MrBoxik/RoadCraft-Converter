# Supported work and current limits

All new conversions use shared source-driven adapters. Compilation and package validation do not certify gameplay.

| Area | Behavior and limits |
|---|---|
| Discovery | Reads installed PAKs. Missing or conflicting resources stop the affected job and appear in its log. |
| Textures | Recovers supported UV streams, material tiling and source albedo, normal and shading maps. Density can identify half-scale packing. Ambiguous packing and unsupported material layers can still need work. |
| Wheels | Original geometry and source scale. Compatible uniform/front-rear sets can have upgrades, including suspension collections with matching settings within each front/rear group. Complex per-slot layouts are source export only: the live truck spawner substitutes incorrect wheels for fixed classes. Native builds and collection batches exclude these layouts. |
| Suspension | Compatible collections retain source height, travel, strength and damping for each front/rear group, including rigid contacts. Collections requiring different settings within one group remain source export only. Legacy front/rear sets use estimated native tuning. Overall mass and handling remain estimates. |
| Tracks and drums | Tracked and drum-driven machines are excluded from the RoadCraft catalogue and builds. |
| Chassis | Recognized hinges, bogies, steering rods and linked trailers. Linked trailers remain permanently coupled. Supported trailers keep ramp and stabilizer controls. Industrial processing gameplay is unavailable. |
| Cranes | Recognized boom chains get native IK, controls and stabilizers. Logging rigs can have physical opposed jaws and grabber rotation. Source hydraulic and rocker axes are preserved. Travel, lifting balance, grip and clearance need gameplay checks. |
| Concrete | Mixer travel rotation uses converted native speed. Supported pumps have fold, slew, stabilizers and hydraulics. Concrete production, delivery and pouring are unavailable. |
| Wipers | Original blades remain parked. Manual commands and extra wiper bodies are removed. Automatic rain wiping and glass clearing are unavailable. |
| Rotators | Supported engine-driven rotation converts degrees to radians per second. Unsupported conditional animation graphs stay static. |
| Cockpit | Recovers steering, supported gauges, driver placement and mirrors. Hand alignment and calibration need gameplay checks. |
| Paint, lights and chains | Source or inferred paint masks, recognized lamps and fitted chains. Coverage and clearance can vary with the source layout. |
| Cargo and dump beds | Source packing bounds, recognized powered beds, tailgates and lift pistons. Unsupported folding panels remain static. |
| Stock add-ons | Eligible frames receive stock two-slot flatbed and sideboard options, saddles or drawbar trailer sockets. Source collision geometry limits where they can be fitted. |
| Expeditions | Experimental PC export of compiled vehicles, wheels, driving upgrades and compatible paint presets. Uses SnowRunner engine sounds. The local truck loader rejected compiled-only meshes. Package acceptance through mod.io remains unverified. Expeditions add-on gameplay, scouting tools, inventory and deployment are omitted. |
| Rail and stationary equipment | Static Editor model export, without rail movement or crane controls. |
| Deletion | Permanently removes selected jobs and matching owned installs/backups. Preserves unrelated mods, unmarked manual copies and paths outside the work folder. Game must be closed. Locked files produce an error and allow retry. |
| Packaging | Validates resources, native frame references, CRCs, source bytes and PC texture streaming. Gameplay remains unverified until tested in-game. |
| Online and console use | Multiplayer, consoles and mod.io uploads are unverified. The app does not publish mods. |
