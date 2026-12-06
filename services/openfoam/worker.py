import os
import re
import subprocess
from contextlib import contextmanager

from case import write_case
from diagnostics import solver_observation
from fields import export_fields


class StepFailure(Exception):
    def __init__(self, stage, message, exit_code=None):
        super().__init__(message)
        self.stage = stage
        self.exit_code = exit_code


@contextmanager
def step(stage):
    try:
        yield
    except StepFailure:
        raise
    except Exception as error:
        raise StepFailure(stage, str(error)) from error


def command(root, args, observe=lambda line: None):
    last = []
    with step(args[0]), (root / ("log." + args[0])).open("w") as log:
        with subprocess.Popen(
            ["stdbuf", "-oL", "-eL", *args],
            cwd=root,
            env={**os.environ, "PWD": str(root)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as proc:
            try:
                for line in proc.stdout:
                    log.write(line)
                    stripped = line.strip()
                    if stripped:
                        last = (last + [stripped])[-18:]
                        observe(stripped)
            except BaseException:
                proc.kill()
                raise
        if proc.returncode:
            raise StepFailure(
                args[0],
                args[0]
                + " 退出 "
                + str(proc.returncode)
                + " · "
                + " ".join(last)[:1400],
                proc.returncode,
            )


def checked_cells(root):
    valid = False
    cells = None
    details = []
    with (root / "log.checkMesh").open(errors="replace") as log:
        for line in log:
            if "Mesh OK." in line:
                valid = True
            if ("***" in line or "Failed" in line) and len(details) < 12:
                details.append(line.strip()[:360])
            match = re.match(r"\s*cells:\s+(\d+)", line)
            if match:
                cells = int(match[1])
    if not valid:
        raise ValueError("checkMesh 未通过 · " + " ".join(details)[:720])
    if cells is None:
        raise ValueError("checkMesh 未报告网格单元数")
    return cells


def solve(root, job_id, m, update):
    def phase(name, text, progress, **data):
        update(
            {"type": "phase", "phase": name, "progress": progress},
            phase=name,
            detail=text,
            progress=progress,
            **data,
        )

    phase("meshing", "导出装配分区，生成背景网格", 0.02)
    with step("writeCase"):
        write_case(root, m)
    command(root, ["blockMesh"])
    phase("meshing", "snappyHexMesh · 表面细化", 0.09)
    stages = {
        "Snapping phase": (0.29, "贴合赛车壁面"),
        "Removing unreachable parts": (0.21, "移除实体内部单元"),
    }

    def mesh_log(line):
        for term in list(stages):
            if term in line:
                percent, stage = stages.pop(term)
                phase("meshing", "snappyHexMesh · " + stage, percent)

    command(root, ["snappyHexMesh", "-overwrite"], mesh_log)
    phase("meshing", "checkMesh · 检查网格拓扑与质量", 0.34)
    command(root, ["checkMesh"])
    with step("checkMesh"):
        cells = checked_cells(root)
    phase("solving", "potentialFoam · 初始化速度场", 0.4, cells=cells)
    command(root, ["potentialFoam", "-initialiseUBCs", "-noFunctionObjects"])
    phase("solving", "simpleFoam · 稳态不可压缩 RANS / k–ω SST", 0.4, cells=cells)
    iteration = 0
    converged = False
    residuals = {}
    coeffs = {}

    def sample():
        if not iteration or not residuals:
            return
        event = {
            "type": "iteration",
            "sample": {
                "iteration": iteration,
                "residuals": {
                    k: residuals.get(k)
                    for k in (
                        "momentumX",
                        "momentumY",
                        "momentumZ",
                        "continuity",
                        "p",
                        "k",
                        "omega",
                    )
                },
                "normalization": "方程曲线为每步首次线性求解的初始归一化残差；连续性为最后一次 sum local 误差",
                "clDown": coeffs.get("Cl"),
                "cd": coeffs.get("Cd"),
            },
        }
        update(
            event,
            iteration=iteration,
            progress=0.4 + 0.53 * iteration / m["maxIterations"],
        )

    def solver_log(line):
        nonlocal iteration, converged
        clock = re.fullmatch(r"Time = (\d+)", line)
        if clock:
            sample()
            iteration = int(clock[1])
            residuals.clear()
            coeffs.clear()
        try:
            observation = solver_observation(line)
        except ValueError as error:
            step_name = f"第 {iteration} 步" if iteration else "迭代开始前"
            raise ValueError(f"simpleFoam {step_name}求解日志数值异常：{error}\n{line[:480]}") from error
        if observation:
            key, value = observation
            if key in ("Cl", "Cd"):
                coeffs[key] = value
            elif key in ("p", "k", "omega"):
                residuals.setdefault(key, value)
            else:
                residuals[key] = value
        if "solution converged" in line.lower():
            converged = True

    command(root, ["simpleFoam"], solver_log)
    sample()
    if (
        not iteration
        or not (root / str(iteration) / "p").exists()
        or not (root / str(iteration) / "U").exists()
    ):
        raise StepFailure("simpleFoam", "未生成最终迭代的 p / U 场")
    phase("postprocessing", "提取壁面 Cp，从最终速度场积分流线", 0.95)
    with step("postprocessing"):
        faces, lines = export_fields(root, job_id, m, iteration)
    stop = "满足 SIMPLE 残差阈值" if converged else "达到迭代上限，未收敛"
    phase(
        "succeeded",
        f"{stop} · {faces:,} 个壁面三角形 · {lines} 条流线",
        1,
        converged=converged,
    )
