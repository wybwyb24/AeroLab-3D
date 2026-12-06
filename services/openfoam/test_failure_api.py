"""Run with the Python dependencies from the OpenFOAM image."""
import json
import os
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


class FailureApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.data.cleanup)
        with patch.dict(os.environ, AEROLAB_DATA=cls.data.name):
            import server
        cls.server = server
        cls.client = server.app.test_client()

    def job(self, phase, message=None):
        job = uuid.uuid4().hex
        state = {"id": job, "phase": phase, "latestSeq": 0, "quality": "coarse"}
        root = Path(self.data.name) / job
        root.mkdir()
        (root / "input.json").write_text('{"quality":"coarse"}')
        with closing(self.server.db()) as conn, conn:
            conn.execute("INSERT INTO jobs VALUES(?,?,?,?)", (job, job, job, json.dumps(state)))
        if message:
            fault = {"code": "INTERNAL", "message": message, "retryable": False}
            self.server.persist(job, {"type": "error", "fault": fault}, phase="failed", fault=fault)
        return job, root

    def read_fault(self, job):
        state = self.client.get("/api/v1/jobs/" + job).get_json()
        event = self.client.get("/api/v1/jobs/" + job + "/events").get_json()["items"][-1]
        self.assertEqual(state["fault"], event["fault"])
        latest = self.client.get("/api/v1/local-jobs/latest").get_json()
        self.assertEqual(state, latest)
        return state["fault"]

    def test_archived_job_enriched_with_available_log(self):
        job, root = self.job("meshing", "checkMesh 未通过 · Failed 1 mesh checks.")
        (root / "log.checkMesh").write_text(
            "***Max skewness = 4.9188087, 6 highly skew faces detected which may impair the quality of the results\n"
            "Failed 1 mesh checks.\n"
        )
        fault = self.read_fault(job)
        self.assertEqual(fault["code"], "INTERNAL")
        self.assertEqual(fault["diagnostic"]["stage"], "checkMesh")
        self.assertIn("4.9188087", "\n".join(fault["diagnostic"]["evidence"]))
        self.assertTrue(fault["diagnostic"]["suggestions"])
        (root / "log.checkMesh").unlink()
        (root / "input.json").unlink()
        self.server.archived_diagnostic.cache_clear()
        self.assertEqual(self.read_fault(job)["diagnostic"]["stage"], "checkMesh")

    def test_worker_failure_persists_exact_step_and_diagnostic(self):
        job, root = self.job("queued")
        (root / "log.potentialFoam").write_text("FOAM FATAL ERROR: cannot find reference cell\n")
        exception = self.server.StepFailure("potentialFoam", "potentialFoam 退出 1", 1)
        with patch.object(self.server, "solve", side_effect=exception), self.assertLogs("server", "ERROR"):
            self.server.run(job)
        fault = self.read_fault(job)
        self.assertEqual(fault["diagnostic"]["stage"], "potentialFoam")
        with closing(self.server.db()) as conn:
            raw = conn.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()[0]
        self.assertEqual(json.loads(raw)["fault"], fault)

    def test_incomplete_history_replays_without_changing_saved_state_or_event_sequence(self):
        cause = "checkMesh 未通过 · Failed 1 mesh checks."
        for saved, event, expected in (
            (None, {"type": "error", "fault": {"message": cause}}, cause),
            ({"code": "DIVERGED"}, {"type": "error", "fault": {"message": cause}}, cause),
            ({"message": cause}, {"type": "error", "fault": None}, cause),
            ({"message": cause}, {"type": "error"}, cause),
            ({}, {"type": "error", "fault": {}}, "缺少原始错误信息"),
        ):
            with self.subTest(saved=saved, event=event):
                job, _ = self.job("meshing")
                self.server.persist(job, event, phase="failed", detail="", fault=saved)
                fault = self.read_fault(job)
                self.assertEqual(fault["message"], expected)
                self.assertEqual(fault["code"], (saved or {}).get("code", "INTERNAL"))
                self.assertIs(fault["retryable"], False)
                self.assertEqual(fault["diagnostic"]["stage"], "checkMesh" if expected == cause else "unknown")
                page = self.client.get(f"/api/v1/jobs/{job}/events?afterSeq=0&limit=1").get_json()
                self.assertEqual((page["items"][0]["seq"], page["nextAfterSeq"], page["hasMore"]), (1, 1, False))
                with closing(self.server.db()) as c:
                    state = json.loads(c.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()[0])
                    entry = json.loads(c.execute("SELECT body FROM events WHERE job=?", (job,)).fetchone()[0])
                self.assertEqual(state["fault"], saved)
                self.assertEqual(entry.get("fault"), event.get("fault"))

    def test_distinct_error_event_retains_its_own_cause_after_later_failure(self):
        job, _ = self.job("solving")
        early = {"code": "SOLVER_UNAVAILABLE", "message": "后端重启中断了计算", "retryable": True}
        final = {"code": "INTERNAL", "message": "checkMesh 未通过", "retryable": False}
        self.server.persist(job, {"type": "error", "fault": early})
        self.server.persist(job, {"type": "error", "fault": final}, phase="failed", fault=final)
        page = self.client.get(f"/api/v1/jobs/{job}/events").get_json()
        first, last = (item["fault"] for item in page["items"])
        self.assertEqual((first["message"], first["diagnostic"]["stage"]), (early["message"], "service"))
        self.assertEqual((last["message"], last["diagnostic"]["stage"]), (final["message"], "checkMesh"))

    def test_bad_submission_returns_explanation_and_advice(self):
        response = self.client.post("/api/v1/local-jobs")
        self.assertEqual(response.status_code, 400)
        fault = response.get_json()["error"]
        self.assertEqual(fault["code"], "INVALID_INPUT")
        self.assertEqual(fault["diagnostic"]["stage"], "submission")
        self.assertTrue(fault["diagnostic"]["explanation"])
        self.assertTrue(fault["diagnostic"]["suggestions"])


if __name__ == "__main__":
    unittest.main()
