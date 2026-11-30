from contextlib import nullcontext
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_collections as batch
from test_core import PCT


class CollectionTests(unittest.TestCase):
    def package(self, root, vehicle, shared=b"same"):
        folder = root / vehicle
        files = {
            f"classes/trucks/{vehicle}.xml": b"<Truck/>",
            "classes/customization_presets/customization_preset.xml":
                f'<TruckSet><Truck Name="{vehicle}"><CustomizationPreset Id="0"/></Truck></TruckSet>'.encode(),
            "prebuild/meshes/shared": shared,
            "prebuild/textures/pct/shared.pct": PCT,
        }
        for name, data in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return dict(batch.pack(folder, vehicle, folder / "pc.zip"), modId=vehicle)

    def test_trucks_share_pak_and_retain_individual_paint(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            packages = {v: self.package(root, v) for v in ("alpha", "beta")}
            result = batch.assemble(packages, root, "RoadCraft", False)
            self.assertEqual(result["pcFiles"], 1)
            with ZipFile(result["file"]) as outer:
                self.assertCountEqual(outer.namelist(), ["roadcraft_collection.pak", "pc.pak"])
                with outer.open("roadcraft_collection.pak") as stream, ZipFile(stream) as common:
                    presets = ET.fromstring(common.read("classes/customization_presets/customization_preset.xml"))
                    self.assertCountEqual([t.get("Name") for t in presets], packages)
                    self.assertTrue(all(f"classes/trucks/{v}.xml" in common.namelist() for v in packages))

    def test_conflicts_preserve_previous_collection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "expeditions_collection_pc.zip"
            dest.write_bytes(b"previous")
            packages = {v: self.package(root, v, v.encode()) for v in ("alpha", "beta")}
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                batch.assemble(packages, root, "Expeditions", False)
            self.assertEqual(dest.read_bytes(), b"previous")

    def test_one_failure_does_not_prevent_other_vehicles_packing(self):
        rows = [{"id": v, "wheelLayout": kind, "errors": []} for v, kind in
                (("first", "front-rear"), ("bad", "uniform"), ("roller", "roller"), ("fixed", "fixed"), ("third", "uniform"))]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(output=root, roadcraft="", snowrunner="", blender="", roadcraft_workers=2)
            def convert(source, row, args, work, cached):
                if row["id"] == "bad":
                    raise ValueError("native build failed")
                return {"modId": row["id"]}
            with patch.object(batch, "Archives", return_value=Mock(catalog=lambda: rows)), \
                    patch.object(batch, "worker_lock", return_value=nullcontext()), \
                    patch.object(batch, "build_key", return_value="test"), \
                    patch.object(batch, "convert_one", side_effect=convert), \
                    patch.object(batch, "assemble", return_value={}) as assemble:
                self.assertFalse(batch.build("RoadCraft", args))
            packages, _, _, partial = assemble.call_args.args
            self.assertEqual(set(packages), {"first", "third"})
            self.assertTrue(partial)
            state = json.loads((root / "RoadCraft/status.json").read_text())
            self.assertEqual(state["failed"], {"bad": "native build failed"})
            self.assertEqual(set(state["skipped"]), {"roller", "fixed"})
