"""Run with python3 -m unittest discover -s services/openfoam -p test_diagnostics.py."""

import unittest

from diagnostics import diagnose


class Diagnoses(unittest.TestCase):
    def test_stored_quality_failure_with_or_without_original_log(self):
        reason = "***Max skewness = 4.9188087, 6 highly skew faces detected which may impair the quality of the results"
        old = "checkMesh 未通过 · " + reason + " Failed 1 mesh checks."
        for log_text in ("", "\n".join((reason, "<<Writing 6 skew faces to set skewFaces", "Failed 1 mesh checks."))):
            with self.subTest(log=bool(log_text)):
                d = diagnose(old, manifest={"quality": "coarse"}, log_text=log_text)
                self.assertEqual(("checkMesh", "log.checkMesh"), (d["stage"], d["logFile"]))
                self.assertIn("6 个高度偏斜面", d["explanation"])
                self.assertIn("4.9188087", d["explanation"])
                self.assertIn("「标准」", d["suggestions"][0])
                self.assertTrue(any(reason in line for line in d["evidence"]))
                self.assertEqual(bool(log_text), any("skewFaces" in s for s in d["suggestions"]))

    def test_fatal_dictionary_errors_not_misinterpreted_as_geometry_or_divergence(self):
        banner = "trapFpe: Floating point exception trapping enabled (FOAM_SIGFPE)."
        for stage, detail, title in (
            ("snappyHexMesh", 'Cannot open etc file "caseDicts/mesh/generation/meshQualityDict"', "配置文件"),
            ("simpleFoam", "Entry 'freestreamValue' not found in dictionary \".../0/p.boundaryField.sideMinus\"", "字典缺少"),
        ):
            with self.subTest(stage=stage):
                log = "\n".join((banner, "--> FOAM FATAL IO ERROR:", detail, *["stack frame"] * 28))
                d = diagnose("工具退出 1", stage=stage, log_text=log)
                self.assertIn(title, d["title"])
                self.assertIn(detail, d["evidence"])
                self.assertNotIn(banner, d["evidence"])
        unknown = diagnose("simpleFoam 退出 1", log_text=banner)
        self.assertNotIn("数值异常", unknown["title"])

    def test_other_failure_types_have_relevant_actions(self):
        for stage, detail, title in (
            ("checkMesh", "***Negative volume cells found. Failed 1 mesh checks.", "无效单元"),
            ("checkMesh", "***严重非正交面\nFailed 1 mesh checks.", "质量检查"),
            ("checkMesh", "列表解析出错", "未能完成"),
            ("blockMesh", "不合法的块", "背景网格"),
            ("simpleFoam", "Floating point exception (core dumped)", "数值异常"),
            ("simpleFoam", "未生成最终迭代的 p / U 场", "缺少最终"),
            ("postprocessing", "无法从最终 U 场积分出流线", "流线"),
            ("postprocessing", "求解压力含有非有限值", "压力场"),
            ("postprocessing", "求解网格缺少壁面分区或体网格：floor", "壁面"),
            ("service", "后端重启中断了计算", "中断"),
            ("snappyHexMesh", "std::bad_alloc", "内存"),
            ("simpleFoam", "simpleFoam 退出 -9", "SIGKILL"),
            ("writeCase", "[Errno 28] No space left on device", "存储空间"),
        ):
            with self.subTest(stage=stage, message=detail):
                d = diagnose(detail, stage=stage)
                self.assertIn(title, d["title"])
                self.assertTrue(d["suggestions"])
                self.assertIn(detail.splitlines()[0], d["evidence"])

    def test_numeric_diagnosis_retains_the_offending_line_despite_other_markers(self):
        for line, field in (
            ("GAMG: Solving for p, Initial residual = -nan, Final residual = 0", "p 初始残差"),
            ("smoothSolver: Solving for Ux, Initial residual = 0, Final residual = Inf", "Ux 最终残差"),
            ("Cd: 0.1bad", "Cd"), ("Cl: -infinity", "Cl"),
            ("time step continuity errors : sum local = -0.1, global = 0", "局部连续性误差"),
        ):
            with self.subTest(line=line):
                log = "\n".join([f"*** old warning {i}" for i in range(12)] + [line])
                result = diagnose("simpleFoam 退出 1", log_text=log)
                self.assertIn("数值异常", result["title"])
                self.assertIn(field, result["explanation"])
                self.assertIn(line, result["evidence"])

    def test_mesh_counts_are_bound_to_the_reported_defect(self):
        for log, title in (
            ("0 negative volume cells detected.\n*** 7 severely non-orthogonal faces", "非正交性"),
            ("***Number of negative volume cells: 0. ***Number of non-orthogonality errors: 2", "非正交性"),
            ("*** 0 severely non-orthogonal faces; Failed 1 mesh checks.", "质量检查未通过"),
            ("*** Number of non-orthogonality errors: 0. 7 cells found;", "质量检查未通过"),
            ("*** 4 negative volume cells detected", "无效单元"),
            ("***Zero or negative cell volume detected. Number of negative volume cells: 3", "无效单元"),
            ("*** zero or negative cell volume detected. Number of negative volume cells: 0", "质量检查未通过"),
            ("0 zero or negative cell volume detected.\n***Non-orthogonality check failed", "非正交性"),
        ):
            with self.subTest(log=log):
                self.assertIn(title, diagnose("checkMesh 未通过", log_text=log)["title"])

    def test_native_and_shell_fpe_status_without_assuming_root_cause(self):
        banner = "trapFpe: Floating point exception trapping enabled (FOAM_SIGFPE)."
        for status in (-8, 136):
            for d in (diagnose(f"simpleFoam 退出 {status}", log_text=banner),
                      diagnose("求解进程停止", stage="simpleFoam", exit_code=status, log_text=banner)):
                self.assertIn("SIGFPE", d["title"])
                self.assertIn("无法确定", d["explanation"])
        for message in ("simpleFoam 退出 1 · 子进程退出 -8", "simpleFoam 退出 1360", "simpleFoam 任务退出 136"):
            self.assertNotIn("SIGFPE", diagnose(message, log_text=banner)["title"])
        d = diagnose("simpleFoam 退出 136", log_text="FOAM FATAL IO ERROR:\nEntry 'value' not found in dictionary '0/p'")
        self.assertIn("字典缺少", d["title"])

    def test_unknown_error_identifies_evidence_limit(self):
        d = diagnose("unexpected raw error")
        self.assertEqual("unknown", d["stage"])
        self.assertIn("不足", d["title"])
        self.assertEqual(["unexpected raw error"], d["evidence"])

    def test_malformed_submission_manifest_still_reports_actions(self):
        for m in (None, [], {"setup": []}, {"setup": {"boundary": {"temperatureC": "bad"}}}):
            d = diagnose("马赫数超过 0.30", stage="submission", manifest=m)
            self.assertIn("Ma ≤ 0.30", d["suggestions"][0])
        d = diagnose("马赫数超过 0.30", stage="submission", manifest={"setup": {"boundary": {"temperatureC": 15}}})
        self.assertIn("367 km/h", d["suggestions"][0])
        for msg, title in (("零风速时 Cp 无定义", "零"), ("本地队列已满", "队列"),
                           ("表面分区与装配不匹配", "装配"), ("Payload too large", "上传")):
            with self.subTest(message=msg):
                self.assertIn(title, diagnose(msg, stage="submission")["title"])

    def test_evidence_bounded_and_skew_at_finest_does_not_advise_increasing_grade(self):
        d = diagnose("checkMesh 未通过", manifest={"quality": "fine"}, log_text=("***" + "x" * 2000 + "\n") * 80)
        self.assertLessEqual(len(d["evidence"]), 9)
        self.assertLessEqual(max(map(len, d["evidence"])), 480)
        self.assertIn("「标准」", d["suggestions"][0])


if __name__ == "__main__":
    unittest.main()
