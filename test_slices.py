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

    def test_relative_after_retraction_and_tool_switch(self):
        raw=b"""; filament used [g] = 20,5
; filament_density = 1.24;1.28
M83
T0
; layer num/total_layer_count: 1/2
G1 X1 E10
G1 E-2
T1
G1 E4
; layer num/total_layer_count: 2/2
T0
G1 E2
G2 X4 E6
T1
G1 E1"""
        data=inspect_file(project({"Metadata/plate_1.gcode":raw}))
        self.assertEqual(data["extrusion"],[[0,1,10],[0,2,6],[1,1,4],[1,2,1]])
        self.assertEqual(data["densities"],[1.24,1.28])

    def test_absolute_reset_and_no_guessing(self):
        raw=b"""; total filament used [g] = 30
; layer_count = 2
M82
G92 E100
;LAYER:0
G1 X10 E110
G1 E108
;LAYER:1
G92 E0
G1 E22"""
        self.assertEqual(inspect_file(raw)["extrusion"],[[0,1,10],[0,2,20]])
        for bad in [raw.replace(b"M82",b""),raw.replace(b"E22",b"Eoops"),
                    raw.replace(b"LAYER:1",b"LAYER:3"),raw+b"\nG20"]:
            self.assertFalse(inspect_file(bad)["extrusion"])
            self.assertEqual(inspect_file(bad)["grams"],30)

    def test_selected_layer_relative_arcs_and_travel(self):
        raw=b"""; filament used [g] = 4,2
G90
M83
G0 X10 Y20
; layer num/total_layer_count: 1/2
G1 X15 E4
G1 X25
; layer num/total_layer_count: 2/2
G91
T1
G2 X10 Y0 I5 E1
G1 E-2
G1 Y2 E2
G92 X0
G1 X1 E1"""
        data=project({"Metadata/plate_3.gcode":raw,"Metadata/plate_2.gcode":"T0"})
        a,b=[inspect_file(data,3,i) for i in [1,2]]
        self.assertEqual(a["digest"],b["digest"])
        self.assertEqual(a["extrusion"],b["extrusion"])
        self.assertEqual(a["path"]["segments"],[[0,10,20,15,20],[-1,15,20,25,20]])
        self.assertEqual(b["path"]["segments"],[[1,25,20,35,20,30,20,True],
                                                [-1,35,20,35,22],[1,0,22,1,22]])

    def test_limited_drawing_keeps_whole_mass(self):
        from unittest.mock import patch
        raw=b"; filament used [g] = 10\n; layer_count = 1\nM83\nG0 X0 Y0\n;LAYER:0\nG1 X1 E1\nG1 X2 E2\nG1 X3 E3"
        with patch("slices.Toolpath.LIMIT",1):
            result=inspect_file(raw)
        self.assertEqual(result["path"]["omitted"],2)
        self.assertEqual(result["extrusion"],[[0,1,6]])
        self.assertEqual(len(result["path"]["segments"]),1)
        for layer in [0,-1,100001,1.5]:
            with self.assertRaises(ValueError):
                inspect_file(raw,target=layer)

    def test_scoped_moves_keep_shared_extrusion_and_tools(self):
        raw=b"""; filament used [g] = 12, 6
; layer_count = 2
M83
;LAYER:0
G1 E3
; start printing object, unique label id: 2
G1 E1
G1 E-2
G1 E2
; stop printing object, unique label id: 2
T1
EXCLUDE_OBJECT_START NAME=bracket
G1 E6
EXCLUDE_OBJECT_END
T0
;LAYER:1
; start printing object, unique label id: 2
G1 E2
; stop printing object, unique label id: 2
G1 E6"""
        plate=inspect_file(project({"Metadata/plate_1.gcode":raw}))
        self.assertFalse(plate["objectWarning"])
        self.assertEqual(plate["extrusion"],[[0,1,4],[0,2,8],[1,1,6]])
        self.assertEqual(plate["objects"],[
            dict(name="unique label id: 2",moves=[[0,1,1],[0,2,2]]),
            dict(name="bracket",moves=[[1,1,6]])])
        for bad in [raw.replace(b"EXCLUDE_OBJECT_END",b"EXCLUDE_OBJECT_END NAME=wrong"),
                    raw+b"\n; printing object extra",
                    raw.replace(b"EXCLUDE_OBJECT_END",b"EXCLUDE_OBJECT_START NAME=other")]:
            result=inspect_file(bad)
            self.assertTrue(result["objectWarning"])
            self.assertFalse(result["objects"])
            self.assertEqual(result["extrusion"],plate["extrusion"])


class LayerEstimates(TestCase):
    def test_weight_each_tool_independently(self):
        from slices import plate_curve
        data=dict(layers=2,tools=[30,20],grams=50,extrusion=[[0,1,3],[0,2,7],[1,1,20],[1,2,20]])
        self.assertEqual(plate_curve(data),(0,1900,5000))
        for changes in (dict(grams=40),dict(tools=[49,0,1]),dict(extrusion=[]),
                        dict(extrusion=data["extrusion"]*2),dict(extrusion=[[0,1,5]])):
            self.assertEqual(plate_curve(dict(data,**changes)),())

    def test_nonuniform_layers_and_retraction(self):
        from slices import plate_curve
        gcode=b"""; filament used [g] = 28.72
M83
; layer num/total_layer_count: 1/2
G1 E3
G1 E-1
; layer num/total_layer_count: 2/2
G1 E1
G1 E5"""
        self.assertEqual(plate_curve(inspect_file(gcode)),(0,1077,2872))
        self.assertFalse(plate_curve(inspect_file(gcode.replace(b'M83',b'G20'))))


class MaterialRegions(TestCase):
    payload=b"""; filament used [g] = 40
; filament_density = 1.24
; total layer number: 2
M83
G1 E80
G1 E-2
G1 E22
M983.1
; CHANGE_LAYER
; layer num/total_layer_num: 1/2
; printing object Part
G1 E100
; FilamentChangeGCodeStart
G1 E10
; FLUSH_START
G1 E20
; FLUSH_END
; FilamentChangeGCodeEnd
; WIPE_TOWER_START
G1 E30
; WIPE_TOWER_END
; stop printing object Part
; CHANGE_LAYER
; layer num/total_layer_num: 2/2
G2 E240
"""

    def test_nested_sections_cannot_inflate_totals_or_skipped_objects(self):
        data=inspect_file(project({"Metadata/plate_3.gcode":self.payload}),3)
        self.assertEqual(data["extrusion"],[[0,1,160],[0,2,240]])
        self.assertEqual(data["objects"],[dict(name="Part",moves=[[0,1,100]])])
        self.assertEqual(data["auxiliary"],dict(start=[[0,100]],flowCommand=True,uncertain=False,
                        shared=[[0,1,"change",10],[0,1,"flush",20],[0,1,"tower",30]]))

    def test_markers_without_numbers_and_malformed_sections(self):
        raw=b"\n".join(l for l in self.payload.splitlines() if not l.startswith(b"; layer num/"))
        for token in [b"CHANGE_LAYER",b"LAYER_CHANGE"]:
            data=inspect_file(raw.replace(b"CHANGE_LAYER",token))
            self.assertEqual(data["extrusion"],[[0,1,160],[0,2,240]])
        broken=inspect_file(raw.replace(b"; FLUSH_END",b""))
        self.assertTrue(broken["auxiliary"]["uncertain"])
        self.assertFalse(broken["auxiliary"]["shared"])
        self.assertFalse(broken["objects"])
        self.assertEqual(broken["extrusion"],data["extrusion"])

    def test_motion_without_usable_extrusion_has_no_automatic_amount(self):
        for raw in [self.payload.replace(b"M83",b""),self.payload.replace(b"G2 E240",b"G10")]:
            aux=inspect_file(raw)["auxiliary"]
            self.assertEqual(aux["start"],[])
            self.assertEqual(aux["shared"],[])
