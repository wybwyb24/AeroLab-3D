import tempfile
import unittest
from pathlib import Path

from mesh_evidence import add_skew_locations


class FaceLocationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mesh = self.root / "constant/polyMesh"
        (self.mesh / "sets").mkdir(parents=True)
        (self.root / "system").mkdir()
        self.header = "FoamFile { format ascii; }\n"
        (self.mesh / "boundary").write_text(
            self.header + "2( road { nFaces 4; startFace 10; } floor { startFace 14; nFaces 5; } )"
        )
        self.line = "***Max skewness = 4.91, 4 highly skew faces detected"
        self.diag = dict(stage="checkMesh", evidence=[self.line], suggestions=["检查网格"])

    def test_boundaries_and_internal_faces(self):
        (self.mesh / "sets/skewFaces").write_text(self.header + "4(9 10 14 18)")
        (self.root / "system/snappyHexMeshDict").write_text(
            '#includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg"'
        )
        add_skew_locations(self.root, self.diag)
        for text in ("体网格内部 1 个", "地面 (road) 1 个", "底板 (floor) 2 个"):
            self.assertIn(text, self.diag["evidence"][-1])
        self.assertIn("原工况", self.diag["suggestions"][0])

    def test_incomplete_or_out_of_range_set_keeps_original_report(self):
        for suffix in ("2(10)", "2(15 19)", "1(-1)", "1(15 15)"):
            with self.subTest(suffix=suffix):
                (self.mesh / "sets/skewFaces").write_text(self.header + suffix)
                add_skew_locations(self.root, self.diag)
                self.assertEqual(self.diag["suggestions"], ["检查网格"])
                self.assertFalse(any("底板 (floor)" in line for line in self.diag["evidence"]))

    def test_stale_or_conflicting_evidence_cannot_locate_a_part(self):
        for lines in ([self.line], [self.line, "<<Writing 2 skew faces to set skewFaces"]):
            with self.subTest(lines=lines):
                diag = dict(stage="checkMesh", evidence=list(lines), suggestions=["检查网格"])
                (self.mesh / "sets/skewFaces").write_text(self.header + "2(14 18)")
                add_skew_locations(self.root, diag)
                self.assertIn("无法确认受影响分区", diag["evidence"][-1])
                self.assertEqual(["检查网格"], diag["suggestions"])

    def test_zero_count_does_not_reuse_leftover_set(self):
        self.diag["evidence"] = ["Max skewness = 1.2, 0 highly skew faces detected"]
        (self.mesh / "sets/skewFaces").write_text(self.header + "1(14)")
        add_skew_locations(self.root, self.diag)
        self.assertEqual(1, len(self.diag["evidence"]))
