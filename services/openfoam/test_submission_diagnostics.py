"""Exercise malformed multipart requests against the gateway, without creating any jobs."""

import io
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch


class SubmissionDiagnostics(unittest.TestCase):
    def test_invalid_parts_are_distinguishable_before_enqueue(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, AEROLAB_DATA=tmp):
            import server
            client = server.app.test_client()
            key = str(uuid.uuid4())
            cases = [
                (None, None, None, "Idempotency-Key", "缺少"),
                ("broken", None, None, "Idempotency-Key", "UUID"),
                (key, None, "{}", "surface", "缺少"),
                (key, b"", "{}", "surface", "为空"),
                (key, b"stl", None, "case", "缺少"),
                (key, b"stl", " ", "case", "为空"),
                (key, b"stl", "{\n,", "case", "第 2 行"),
                (key, b"stl", "null", "case", "JSON 对象"),
                (key, b"stl", "{}", "case", "setup"),
                (key, b"stl", '{"setup":null}', "case", "结构"),
                (key, b"stl", "[" * 2000 + "]" * 2000, "case", "层级"),
            ]
            with patch.object(server.executor, "submit") as enqueue:
                for token, surface, body, field, detail in cases:
                    with self.subTest(field=field, detail=detail):
                        form = {"case": body} if body is not None else {}
                        if surface is not None:
                            form["surface"] = (io.BytesIO(surface), "car.stl")
                        headers = {"Idempotency-Key": token} if token else {}
                        response = client.post("/api/v1/local-jobs", data=form, headers=headers)
                        self.assertEqual(response.status_code, 400)
                        error = response.get_json()["error"]
                        self.assertEqual(error["field"], field)
                        self.assertIn(detail, error["diagnostic"]["explanation"])
                        self.assertIn(field, error["diagnostic"]["suggestions"][0])
                enqueue.assert_not_called()
