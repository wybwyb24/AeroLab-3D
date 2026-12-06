"""Loopback Docker gateway. Each accepted job owns its case directory and contiguous event log."""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from case import validate
from diagnostics import COMMANDS, diagnose, inferred_stage
from flask import Flask, jsonify, request, send_file
from mesh_evidence import add_skew_locations
from waitress import serve
from worker import StepFailure, solve

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
store = Path(os.environ.get("AEROLAB_DATA", "/data"))
store.mkdir(exist_ok=True)
executor = ThreadPoolExecutor(max_workers=1)


def now():
    return datetime.now(UTC).isoformat()


def db():
    return sqlite3.connect(store / "jobs.sqlite", timeout=15)


with closing(db()) as conn:
    conn.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, token TEXT UNIQUE, digest TEXT, state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS events (job TEXT, seq INTEGER, body TEXT, PRIMARY KEY(job,seq));
    """)


def persist(job, event, **changes):
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        state = json.loads(
            c.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()[0]
        )
        seq = state["latestSeq"] + 1
        event = dict(event, jobId=job, seq=seq, at=now())
        state.update(changes, latestSeq=seq, updatedAt=event["at"])
        c.execute(
            "INSERT INTO events VALUES(?,?,?)",
            (job, seq, json.dumps(event, allow_nan=False)),
        )
        c.execute(
            "UPDATE jobs SET state=? WHERE id=?",
            (json.dumps(state, allow_nan=False), job),
        )


def diagnostic_for_case(root, message, *, manifest=None, stage=None, exit_code=None):
    # Historic records kept the command in the error string, without a separate stage.
    if not stage:
        first_word = message.partition(" ")[0]
        stage = first_word if first_word in COMMANDS else inferred_stage(message)
    if stage in COMMANDS and exit_code is None:
        code = re.match(r"\w+ 退出 (-?\d+)", message)
        exit_code = int(code[1]) if code else None
    log_text = ""
    if stage in COMMANDS:
        try:
            with (root / ("log." + stage)).open("rb") as log:
                size = log.seek(0, os.SEEK_END)
                log.seek(max(0, size - 65536))
                log_text = log.read(65536).decode(errors="replace")
        except OSError:
            pass  # The saved error remains available when a case log has been removed.
    diagnostic = diagnose(message, stage=stage, log_text=log_text, manifest=manifest, exit_code=exit_code)
    add_skew_locations(root, diagnostic)
    return diagnostic


@lru_cache(maxsize=64)
def archived_diagnostic(root, message, quality):
    # Completed cases are immutable. Share the historical report across status and event reads.
    manifest = {"quality": quality}
    try:
        with (root / "input.json").open("rb") as src:
            manifest = json.loads(src.read(65536))
    except (OSError, ValueError):
        pass
    return diagnostic_for_case(root, message, manifest=manifest)


def fault_record(value):
    if isinstance(value, str):
        return {"message": value}
    return value if isinstance(value, dict) else {}


def fault_message(record):
    value = record.get("message")
    return value if isinstance(value, str) and value.strip() else None


def replay_fault(state, saved, fallback):
    message = fault_message(saved)
    # An earlier error event can have a different cause from the terminal job fault.
    if message and fault_message(fallback) and message != fault_message(fallback):
        fallback = {}
    detail = state.get("detail")
    result = {**fallback, **saved}
    result["message"] = message or fault_message(fallback) or (
        detail if isinstance(detail, str) and detail.strip() else "缺少原始错误信息"
    )
    if not isinstance(result.get("code"), str):
        result["code"] = "INTERNAL"
    if type(result.get("retryable")) is not bool:
        result["retryable"] = False
    diagnostic = saved.get("diagnostic") or fallback.get("diagnostic")
    if not isinstance(diagnostic, dict) or not diagnostic:
        quality = state.get("quality")
        diagnostic = archived_diagnostic(
            store / state["id"], result["message"], quality if isinstance(quality, str) else None,
        )
    result["diagnostic"] = diagnostic
    return result


def with_diagnostic(state):
    if not state or state.get("phase") != "failed":
        return state
    saved = fault_record(state.get("fault"))
    fallback = {}
    if not fault_message(saved):
        # Status and the terminal event were committed together; either may have
        # retained the error text in older records. Only read that one event.
        with closing(db()) as c:
            row = c.execute(
                "SELECT body FROM events WHERE job=? AND seq=?", (state["id"], state["latestSeq"]),
            ).fetchone()
        if row:
            event = json.loads(row[0])
            if event.get("type") == "error":
                fallback = fault_record(event.get("fault"))
    state["fault"] = replay_fault(state, saved, fallback)
    return state


def run(job):
    root = store / job
    manifest = None
    try:
        manifest = json.loads((root / "input.json").read_text())
        solve(
            root,
            job,
            manifest,
            lambda e, **v: persist(job, e, **v),
        )
    except Exception as e:
        logging.getLogger(__name__).exception("Job %s failed", job)
        fault = {"code": "INTERNAL", "message": str(e)[:1600], "retryable": False}
        fault["diagnostic"] = diagnostic_for_case(
            root, fault["message"], manifest=manifest,
            stage=e.stage if isinstance(e, StepFailure) else "service",
            exit_code=e.exit_code if isinstance(e, StepFailure) else None,
        )
        persist(
            job,
            {"type": "error", "fault": fault},
            phase="failed",
            fault=fault,
            detail=fault["message"],
            progress=None,
        )


def fault(code, message, status, *, stage=None, manifest=None, field=None):
    error = {"code": code, "message": message, "retryable": False}
    if field:
        error["field"] = field
    if stage:
        error["diagnostic"] = diagnose(message, stage=stage, manifest=manifest, field=field)
    return jsonify(error=error), status


@app.errorhandler(413)
def request_too_large(_error):
    return fault("INVALID_INPUT", "上传请求超过 25 MiB 限制", 413, stage="submission")


@app.errorhandler(500)
def internal_error(error):
    if request.endpoint == "submit":
        cause = error.original_exception
        message = str(cause)[:1600] if cause else "服务无法接收提交"
        return fault("INTERNAL", message, 500, stage="service")
    return error


@app.get("/api/v1/health")
def health():
    return jsonify(engine="openfoam", release="v1912", ready=True)


@app.post("/api/v1/local-jobs")
def submit():
    manifest = None
    def invalid_part(field, message):
        return fault("INVALID_INPUT", message, 400, stage="submission", field=field)

    key = request.headers.get("Idempotency-Key")
    if not key:
        return invalid_part("Idempotency-Key", "请求缺少 Idempotency-Key 提交标识。")
    try:
        token = str(uuid.UUID(key))
    except ValueError:
        return invalid_part("Idempotency-Key", "提交标识 Idempotency-Key 必须是有效的 UUID。")
    surface = request.files.get("surface")
    if surface is None:
        return invalid_part("surface", "请求缺少 surface 模型文件。")
    raw = surface.read()
    if not raw:
        return invalid_part("surface", "surface 模型文件为空，无法读取三角面。")
    case_text = request.form.get("case")
    if not case_text or not case_text.strip():
        return invalid_part("case", "请求缺少 case 工况清单或其内容为空。")
    try:
        manifest = json.loads(case_text)
    except json.JSONDecodeError as e:
        return invalid_part("case", f"case 的 JSON 语法错误，位于第 {e.lineno} 行、第 {e.colno} 列。")
    except (RecursionError, ValueError):
        return invalid_part("case", "case 的 JSON 嵌套层级或数值长度超过读取限制。")
    if not isinstance(manifest, dict):
        return invalid_part("case", "case 必须是包含 setup、网格设置和分区信息的 JSON 对象。")
    try:
        triangles = validate(manifest, raw)
        sha = hashlib.sha256(raw).hexdigest()
        if sha != manifest["sha256"]:
            raise ValueError("几何 SHA-256 不匹配")
        body = json.dumps(manifest, sort_keys=True, allow_nan=False)
        digest = hashlib.sha256(body.encode()).hexdigest()
    except KeyError as e:
        return invalid_part("case", f"case 工况清单缺少必填字段 {e.args[0]}。")
    except (AttributeError, IndexError, TypeError):
        return invalid_part("case", "case 中的参数组或分区结构不符合接口格式。")
    except (ValueError, OverflowError) as e:
        return fault("INVALID_INPUT", str(e), 400, stage="submission", manifest=manifest)
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        old = c.execute(
            "SELECT state,digest FROM jobs WHERE token=?", (token,)
        ).fetchone()
        if old:
            return (
                (jsonify(with_diagnostic(json.loads(old[0]))), 200)
                if old[1] == digest
                else fault("IDEMPOTENCY_CONFLICT", "提交标识已使用", 409, stage="submission")
            )
        pending = c.execute(
            "SELECT COUNT(*) FROM jobs WHERE json_extract(state,'$.phase') NOT IN ('succeeded','failed','cancelled')"
        ).fetchone()[0]
        if pending >= 4:
            return fault("INVALID_STATE", "本地队列已满，请等待当前作业完成", 409, stage="submission")
        job = uuid.uuid4().hex
        state = {
            "id": job,
            "phase": "queued",
            "solver": "openfoam",
            "progress": 0,
            "latestSeq": 0,
            "createdAt": now(),
            "updatedAt": now(),
            "detail": "等待计算节点",
            "quality": manifest["quality"],
            "maxIterations": manifest["maxIterations"],
            "triangleCount": triangles,
            "geometrySha256": sha,
        }
        root = store / job
        root.mkdir()
        try:
            (root / "input.json").write_text(body)
            (root / "surface.stl").write_bytes(raw)
            c.execute(
                "INSERT INTO jobs VALUES(?,?,?,?)",
                (job, token, digest, json.dumps(state)),
            )
        except Exception:
            shutil.rmtree(root)
            raise
    executor.submit(run, job)
    return jsonify(state), 202


def lookup(job):
    with closing(db()) as c:
        row = c.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()
        return with_diagnostic(json.loads(row[0])) if row else None


@app.get("/api/v1/local-jobs/latest")
def latest():
    with closing(db()) as c:
        row = c.execute("SELECT state FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()
        return jsonify(with_diagnostic(json.loads(row[0])) if row else None)


@app.get("/api/v1/jobs/<job>")
def status(job):
    s = lookup(job)
    return jsonify(s) if s else fault("NOT_FOUND", "找不到作业", 404)


@app.get("/api/v1/jobs/<job>/events")
def events(job):
    state = lookup(job)
    if not state:
        return fault("NOT_FOUND", "找不到作业", 404)
    try:
        after = int(request.args.get("afterSeq", 0))
        limit = int(request.args.get("limit", 512))
        if after < 0 or not 1 <= limit <= 2048:
            raise ValueError()
    except ValueError:
        return fault("INVALID_INPUT", "无效事件游标", 400)
    with closing(db()) as c:
        rows = c.execute(
            "SELECT body FROM events WHERE job=? AND seq>? ORDER BY seq LIMIT ?",
            (job, after, limit + 1),
        ).fetchall()
    items = [json.loads(row[0]) for row in rows[:limit]]
    for item in items:
        if item["type"] == "error":
            item["fault"] = replay_fault(state, fault_record(item.get("fault")), fault_record(state.get("fault")))
    return jsonify(
        items=items,
        nextAfterSeq=items[-1]["seq"] if items else after,
        hasMore=len(rows) > limit,
    )


@app.get("/api/v1/jobs/<job>/fields")
def fields(job):
    s = lookup(job)
    if not s:
        return fault("NOT_FOUND", "找不到作业", 404)
    if s["phase"] != "succeeded":
        return fault("INVALID_STATE", "作业尚无可用场数据", 409)
    response = send_file(
        store / job / "fields.json.gz", mimetype="application/json", conditional=False
    )
    response.headers["Content-Encoding"] = "gzip"
    return response


if __name__ == "__main__":
    with closing(db()) as c:
        states = [
            json.loads(row[0])
            for row in c.execute("SELECT state FROM jobs ORDER BY rowid")
        ]
    for s in states:
        if s["phase"] == "queued":
            executor.submit(run, s["id"])
        elif s["phase"] not in ("succeeded", "failed", "cancelled"):
            f = {
                "code": "SOLVER_UNAVAILABLE",
                "message": "后端重启中断了计算，请重新提交。",
                "retryable": True,
            }
            f["diagnostic"] = diagnose(f["message"], stage="service")
            persist(
                s["id"],
                {"type": "error", "fault": f},
                phase="failed",
                detail=f["message"],
                fault=f,
                progress=None,
            )
    serve(
        app,
        host="0.0.0.0",
        port=8042,
        max_request_body_size=25 * 1024 * 1024,
        threads=6,
    )
