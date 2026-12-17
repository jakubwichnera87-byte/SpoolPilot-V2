from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile, ZIP_DEFLATED

from slices import inspect_file


def project(entries):
    data = BytesIO()
    with ZipFile(data,'w',ZIP_DEFLATED) as archive:
        for name,content in entries.items():
            archive.writestr(name,content)
    return data.getvalue()


class Slices(TestCase):
    def test_select_one(self):
        blob = project({"Metadata/plate_2.gcode":"; filament used [g] = 15.7",
                        "Metadata/plate_1.gcode":"; filament used [g] = 20",
                        "Metadata/project.json":"9999"})
        self.assertEqual(inspect_file(blob),dict(plates=[1,2]))
        self.assertEqual(inspect_file(blob,2)["grams"],15.7)
        with self.assertRaises(ValueError):
            inspect_file(blob,3)

    def test_tool_history(self):
        payload=b"""; filament used [g] = 12.25, 3.75
; total filament used [g] = 16
T0
; layer num/total_layer_count: 7/200
T1 ; secondary
T1
T255
;LAYER:8
T0"""
        result=inspect_file(payload)
        self.assertEqual(result["grams"],16)
        self.assertEqual(result["layers"],200)
        self.assertEqual(result["changes"],[dict(layer=7,tool=1),dict(layer=9,tool=0)])

    def test_no_guessing(self):
        for blob in [b"PKbad",b"; filament used [g] = -12", b"T0\0",
                     b"; total filament used [g] = 40\n; filament used [g] = 20",
                     project({"3D/3dmodel.model":"geometry"}),
                     project({"plate_01.gcode":"T0","plate_1.gcode":"T1"})]:
            with self.assertRaises(ValueError):
                inspect_file(blob)

    def test_event_limit(self):
        report=inspect_file(b"T0\nT1\n"*70)
        self.assertEqual(report["count"],139)
        self.assertEqual(len(report["changes"]),100)
        self.assertIsNone(report["grams"])
