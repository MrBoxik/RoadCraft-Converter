"""Build one multi-truck SnowRunner PC ZIP per source game. Re-run to resume."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from rc_converter import __version__
from rc_converter.archive import Archives, safe_relative
from rc_converter.expeditions import Expeditions
from rc_converter.package import digest, pack
from rc_converter.pipeline import Pipeline
from rc_converter.runtime import find_installs, snowrunner_layout


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    tmp.replace(path)


@contextmanager
def worker_lock(folder):
    import msvcrt
    with (folder / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError(f"A collection worker already owns {folder}") from exc
        yield


def build_key(source, game, target, blender):
    fingerprint = hashlib.sha256(__version__.encode())
    for path in sorted([*(ROOT / "src/rc_converter").glob("*.py"),
                        *(ROOT / "assets").glob("*.py"), *(ROOT / "assets").rglob("*.xml")]):
        fingerprint.update(path.relative_to(ROOT).as_posix().encode())
        fingerprint.update(path.read_bytes())
    exe, paks = snowrunner_layout(target)
    source_paks = source.paks if game == "Expeditions" else source.root
    inputs = [exe, *paks.glob("*.pak"), *source_paks.rglob("*.pak")]
    if game == "RoadCraft":
        inputs.append(Path(blender))
    for path in sorted(inputs):
        stat = path.stat()
        fingerprint.update(f"{path}:{stat.st_size}:{stat.st_mtime_ns}\n".encode())
    return fingerprint.hexdigest()[:20]


def assemble(packages, folder, game, partial):
    name = game.lower() + "_collection"
    destination = folder / (name + ("_partial" if partial else "") + "_pc.zip")
    with TemporaryDirectory(dir=folder, prefix="assemble_") as scratch:
        stage = Path(scratch)
        mod = stage / "mod"
        owners = {}
        preset_path = "classes/customization_presets/customization_preset.xml"
        presets = ET.Element("TruckSet")
        preset_owners = set()
        for vehicle, package in sorted(packages.items()):
            with ZipFile(package["file"]) as outer:
                common = package["modId"] + ".pak"
                if sorted(outer.namelist()) != sorted((common, "pc.pak")):
                    raise ValueError(f"Unexpected package layout for {vehicle}")
                for part in (common, "pc.pak"):
                    with outer.open(part) as stream, ZipFile(stream) as inner:
                        if part == common:
                            inner.getinfo("classes/trucks/" + package["modId"] + ".xml")
                        for info in inner.infolist():
                            rel = safe_relative(info.filename)
                            if info.is_dir():
                                continue
                            key = rel.as_posix().casefold()
                            with inner.open(info) as src:
                                if key == preset_path:
                                    group = ET.parse(src).getroot()
                                    if group.tag != "TruckSet":
                                        raise ValueError(f"Invalid paint preset file in {vehicle}")
                                    for truck in group:
                                        truck_name = truck.get("Name")
                                        if truck.tag != "Truck" or not truck_name or truck_name in preset_owners:
                                            raise ValueError(f"Invalid or duplicate paint entry {truck_name} in {vehicle}")
                                        presets.append(truck)
                                        preset_owners.add(truck_name)
                                elif key in owners:
                                    first_path, first_vehicle = owners[key]
                                    if hashlib.file_digest(src, "sha256").hexdigest() != digest(first_path):
                                        raise ValueError(f"Conflicting {rel} in {first_vehicle} and {vehicle}")
                                else:
                                    path = mod / rel
                                    path.parent.mkdir(parents=True, exist_ok=True)
                                    with path.open("xb") as out:
                                        shutil.copyfileobj(src, out, 1024 * 1024)
                                    owners[key] = path, vehicle
        if len(presets):
            path = mod / preset_path
            path.parent.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(presets).write(path, encoding="utf-8")
            owners[preset_path] = path, "collection"
        temp = stage / destination.name
        result = pack(mod, name, temp)
        if result["commonFiles"] + result["pcFiles"] != len(owners):
            raise ValueError("Some resources were omitted from the collection")
        temp.replace(destination)
    return dict(result, file=str(destination))


class CollectionPipeline(Pipeline):
    def namespace_textures(self, mod):
        # RoadCraft variants can share an atlas name while using different pixels.
        # Give the SDK the final names before it embeds them in the native meshes.
        textures = mod / "textures"
        layer = hashlib.sha256(self.result["modId"].encode()).hexdigest()[:12]
        aliases = {}
        for path in list(textures.rglob("*.tga")):
            rel = path.relative_to(textures)
            dest = rel.parent / layer / rel.name
            (textures / dest).parent.mkdir(parents=True, exist_ok=True)
            path.rename(textures / dest)
            aliases[rel.as_posix()] = dest.as_posix()

        def rename(match):
            key = match[1].decode("utf-8")
            return b'"' + aliases[key].encode() + b'"' if key in aliases else match[0]

        for directory in ("meshes", "classes"):
            for path in (mod / directory).rglob("*.xml"):
                original = path.read_bytes()
                if b".tga" not in original:
                    continue
                updated = re.sub(rb'"([^"<>]+\.tga)"', rename, original)
                if updated != original:
                    path.write_bytes(updated)
    def compile(self, mod):
        self.namespace_textures(mod)
        super().compile(mod)


def convert_one(source, row, args, work, cached):
    vehicle = row["id"]
    if cached:
        package = cached["package"]
        if Path(package["file"]).is_file() and digest(package["file"]) == package["sha256"]:
            return dict(package, modId=cached["modId"])
    record = work / vehicle
    record.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=args.scratch, prefix=vehicle[:24] + "_") as scratch, \
            (record / "build.log").open("a", encoding="utf-8", buffering=1) as log:
        pipe = CollectionPipeline(source, ROOT / "assets", scratch, args.snowrunner, args.blender,
                                  log=lambda msg: print(msg, file=log))
        try:
            result = pipe.convert(row, compile_native=True)
            if result["status"] != "BUILD_READY_RUNTIME_UNVERIFIED":
                raise ValueError(result["status"])
            package = result["package"].copy()
            target = record / (result["modId"] + "_pc.zip")
            pending = target.with_suffix(".tmp")
            shutil.copyfile(package["file"], pending)
            if digest(pending) != package["sha256"]:
                raise ValueError(f"Copy verification failed for {vehicle}")
            pending.replace(target)
            package["file"] = str(target)
            save(record / "result.json", {"status": result["status"], "vehicle": vehicle,
                                         "modId": result["modId"], "package": package})
            return dict(package, modId=result["modId"])
        except Exception:
            if hasattr(pipe, "job"):
                for name in ("result.json", "failure.txt"):
                    if (pipe.job / name).exists():
                        shutil.copy2(pipe.job / name, record / ("last_" + name))
                if (pipe.job / "logs").is_dir():
                    shutil.copytree(pipe.job / "logs", record / "logs", dirs_exist_ok=True)
            raise


def build(game, args):
    folder = args.output.resolve() / game
    folder.mkdir(parents=True, exist_ok=True)
    with worker_lock(folder):
        source = (Archives if game == "RoadCraft" else Expeditions)(getattr(args, game.lower()))
        key = build_key(source, game, args.snowrunner, args.blender)
        work = folder / "builds" / key
        work.mkdir(parents=True, exist_ok=True)
        rows = source.catalog()
        eligible = []
        skipped = {}
        for row in rows:
            reason = "; ".join(row["errors"])
            if row.get("wheelLayout") in {"tracked", "roller", "map-model", "no-chassis", "fixed"}:
                reason = reason or row.get("supportNote") or row["wheelLayout"]
            if reason:
                skipped[row["id"]] = reason
            else:
                eligible.append(row)
        manifest = folder / "status.json"
        state = {"game": game, "converter": __version__, "buildKey": key,
                 "eligible": len(eligible), "skipped": skipped, "built": {}, "failed": {},
                 "stage": "building", "runtimeVerified": False}
        save(manifest, state)
        try:
            cached = {}
            for report in work.glob("*/result.json"):
                try:
                    result = json.loads(report.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    continue
                if result.get("status") == "BUILD_READY_RUNTIME_UNVERIFIED":
                    cached[result["vehicle"]] = result
            workers = getattr(args, game.lower() + "_workers")
            state["workers"] = workers
            if getattr(args, "keep_failures", False):
                for row in eligible:
                    vehicle = row["id"]
                    failure = work / vehicle / "last_result.json"
                    if vehicle not in cached and failure.is_file():
                        previous = json.loads(failure.read_text(encoding="utf-8"))
                        if previous.get("status") == "FAILED" and previous.get("vehicle") == vehicle:
                            state["failed"][vehicle] = previous.get("error") or "Previous build failed"
            remaining = (row for row in eligible if row["id"] not in state["failed"])
            with ThreadPoolExecutor(max_workers=workers) as pool:
                pending = {}
                while True:
                    while len(pending) < workers:
                        row = next(remaining, None)
                        if row is None:
                            break
                        future = pool.submit(convert_one, source, row, args, work, cached.get(row["id"]))
                        pending[future] = row["id"]
                    state["current"] = list(pending.values())
                    save(manifest, state)
                    if not pending:
                        break
                    future = next(as_completed(pending))
                    vehicle = pending.pop(future)
                    try:
                        state["built"][vehicle] = future.result()
                    except Exception as exc:
                        state["failed"][vehicle] = str(exc)
            state.pop("current", None)
            if not state["built"]:
                raise ValueError("No eligible vehicles built")
            state["stage"] = "packing"
            save(manifest, state)
            state["package"] = assemble(state["built"], folder, game, bool(state["failed"]))
            state["stage"] = "partial" if state["failed"] else "complete"
        except BaseException as exc:
            state.update(stage="interrupted", error=str(exc) or type(exc).__name__)
            raise
        finally:
            save(manifest, state)
        return state["stage"] == "complete"


if __name__ == "__main__":
    installs = find_installs()
    settings = Path(os.environ.get("APPDATA", ".")) / "RoadCraftConverter/settings.json"
    if settings.is_file():
        saved = json.loads(settings.read_text(encoding="utf-8"))
        installs.update({k: saved[k] for k in ("RoadCraft", "Expeditions", "SnowRunner")
                         if saved.get(k) and Path(saved[k]).is_dir()})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="ASCII-only output and resume folder")
    parser.add_argument("--game", choices=["RoadCraft", "Expeditions", "both"], default="both")
    parser.add_argument("--keep-failures", action="store_true",
                        help="Keep recorded failures excluded when resuming the same build")
    parser.add_argument("--scratch", type=Path, help="Fast ASCII-only drive for temporary vehicle builds")
    parser.add_argument("--roadcraft-workers", type=int, default=min(3, max(1, (os.cpu_count() or 2) // 4)))
    parser.add_argument("--expeditions-workers", type=int, default=min(2, max(1, (os.cpu_count() or 2) // 6)))
    for game in ("RoadCraft", "Expeditions", "SnowRunner"):
        parser.add_argument("--" + game.lower(), default=installs.get(game))
    parser.add_argument("--blender", default=str(ROOT / "release/RoadCraftConverter/tools/blender/blender.exe"))
    args = parser.parse_args()
    if min(args.roadcraft_workers, args.expeditions_workers) < 1:
        parser.error("Worker counts must be positive")
    args.scratch = (args.scratch or args.output / "scratch").resolve()
    if not str(args.scratch).isascii():
        parser.error("Use an ASCII-only scratch path for the native toolchain")
    args.scratch.mkdir(parents=True, exist_ok=True)
    games = ["RoadCraft", "Expeditions"] if args.game == "both" else [args.game]
    for game in [*games, "SnowRunner"]:
        if not getattr(args, game.lower()):
            parser.error(f"Specify --{game.lower()} for your local installation")
    with ThreadPoolExecutor(max_workers=len(games)) as workers:
        jobs = {workers.submit(build, game, args): game for game in games}
        success = True
        for future in as_completed(jobs):
            try:
                complete = future.result()
                print(jobs[future], "complete" if complete else "partial", flush=True)
                success = success and complete
            except Exception as exc:
                print(f"{jobs[future]}: {exc}", file=sys.stderr, flush=True)
                success = False
        sys.exit(0 if success else 1)
