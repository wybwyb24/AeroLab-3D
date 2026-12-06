"""Translate observed OpenFOAM failures into bounded, user-facing diagnostic reports."""

import math
import re

COMMANDS = ("blockMesh", "snappyHexMesh", "checkMesh", "potentialFoam", "simpleFoam")
LOG_MARKER = re.compile(
    r"\*\*\*|failed|fatal|cannot|error\b|exception|skewFaces|negative volume|"
    r"no space|killed|out of memory|file:|数值发散", re.I,
)
SKEW = re.compile(
    r"max skewness\s*=\s*([+\-\d.eE]{1,48}),\s*(\d{1,12})\s+highly skew faces?", re.I,
)
# v1912 prints counts either before a defect or after "Number of …:".
VOLUME_DEFECT = r"(?:(?:zero or )?negative (?:(?:cell )?volumes?(?: cells?)?|face pyramids?)|faces with low quality or negative volume)"
VOLUME_COUNT = re.compile(
    rf"\b(\d+)\s+{VOLUME_DEFECT}\b|\b{VOLUME_DEFECT}\s*[:=]\s*(\d+)\b", re.I,
)
NONORTH_DEFECT = r"(?:(?:severely )?non-orthogonal faces?|non-orthogonality errors?)"
NONORTH_FAILURE = re.compile(
    rf"\*\*\*\s*(?:[1-9]\d*\s+{NONORTH_DEFECT}\b|(?:number of\s+)?{NONORTH_DEFECT}\s*[:=]\s*[1-9]\d*\b)"
    r"|\bnon-orthogonality check failed\b", re.I,
)
FATAL_CONTEXT = re.compile(r"FOAM FATAL(?: IO)? ERROR", re.I)
LINEAR_SOLVE = re.compile(r"\bSolving for (U[xyz]|p|k|omega),\s*Initial residual\s*=\s*([^,\s]*)")
FINAL_RESIDUAL = re.compile(r"\bFinal residual\s*=\s*([^,\s]*)")
CONTINUITY = re.compile(r"\bcontinuity errors\s*:\s*sum local\s*=\s*([^,\s]*)")
COEFFICIENT = re.compile(r"^(Cl|Cd)\s*[:=]\s*([^,\s]*)")
FLOAT_TOKEN = re.compile(r"[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?|inf(?:inity)?|nan)", re.I)


def _number(token, label, *, signed=False):
    # A malformed numeric suffix must not be silently accepted as a finite prefix.
    if not FLOAT_TOKEN.fullmatch(token):
        raise ValueError(f"{label} 的数值格式无效（{token[:80] or '空值'}）")
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"{label} 出现非有限值（{token[:80]}）")
    if not signed and value < 0:
        raise ValueError(f"{label} 为负数（{token[:80]}），超出残差定义范围")
    if abs(value) > 1e9:
        raise ValueError(f"{label}（{token[:80]}）超过工作台的数值发散判据")
    return value


def solver_observation(line):
    """Decode one monitored scalar. A missing line differs from an explicitly invalid value."""
    match = LINEAR_SOLVE.search(line)
    if match:
        field, token = match.groups()
        value = _number(token, f"{field} 初始残差")
        final = FINAL_RESIDUAL.search(line, match.end())
        if final:
            _number(final[1], f"{field} 最终残差")
        key = "momentum" + field[-1].upper() if field.startswith("U") else field
        return key, value
    match = CONTINUITY.search(line)
    if match:
        return "continuity", _number(match[1], "局部连续性误差")
    match = COEFFICIENT.match(line)
    if match:
        return match[1], _number(match[2], match[1], signed=True)
    return None


def evidence_lines(message, log_text, priority_line=None):
    """Show the diagnostic and its cause, even when stack frames follow a FOAM error."""
    result = []

    def add(value):
        value = value.strip()[:480]
        if value and value not in result:
            result.append(value)

    lines = [line.strip() for line in log_text.splitlines() if line.strip()]
    fatal = next((i for i, line in enumerate(lines) if FATAL_CONTEXT.search(line)), None)
    if fatal is not None:
        for line in lines[fatal:fatal + 5]:
            add(line)
    if priority_line:
        add(priority_line)
    for line in lines:
        if LOG_MARKER.search(line) and "floating point exception trapping" not in line.lower():
            add(line)
        if len(result) >= 7:
            break
    # The exception may describe a Python-side validation, independently of the FOAM log.
    for line in message.splitlines()[:2]:
        add(line)
    return result[:9]


def inferred_stage(message):
    for name in COMMANDS:
        if name in message:
            return name
    if "重启" in message or "中断了计算" in message:
        return "service"
    if "分区没有有效三角面" in message:
        return "writeCase"
    if "未生成最终迭代" in message:
        return "simpleFoam"
    if any(term in message for term in ("最终场时间", "流线", "壁面压力", "求解压力", "求解网格缺少")):
        return "postprocessing"
    return "unknown"


def mesh_actions(manifest):
    quality = manifest.get("quality")
    first = {
        "coarse": "保持工况和装配不变，把网格从「粗略」换成「标准」重新提交，再对照质量检查。",
        "standard": "保持工况和装配不变，用「精细」网格做一次对照，检查坏面数量有无减少。",
        "fine": "当前已使用「精细」。保留本次工况，用「标准」网格做对照以判断问题对离散尺度的敏感性。",
    }.get(quality if isinstance(quality, str) else None,
          "保持工况和装配不变，换一个网格档位重新提交，对照质量检查。")
    return [first, "若仍失败，保存当前工况；在「套件装配」中一次拆下一个可疑部件重跑，定位后再检查该处的窄缝或相交表面。"]


def submission_issue(message, manifest, field):
    parts = {
        "surface": ("模型文件无法读取", "从工作台重新导出当前装配。使用 API 时，将非空二进制 STL 作为 multipart 文件字段 surface 发送。"),
        "case": ("工况清单无法读取", "按接口示例核对 case 的 JSON 对象、必填字段和分区，再与对应模型一并提交。"),
        "Idempotency-Key": ("提交标识无效", "在请求头使用一个 UUID 作为 Idempotency-Key。同一请求重试时沿用该标识。"),
    }
    if field in parts:
        title, action = parts[field]
        return title, message, [action]
    if "马赫" in message:
        action = "降低「自由流风速」后重新提交，保持 Ma ≤ 0.30。"
        setup = manifest.get("setup")
        boundary = setup.get("boundary") if isinstance(setup, dict) else None
        t = boundary.get("temperatureC") if isinstance(boundary, dict) else None
        if type(t) in (int, float) and -65 <= t <= 65:
            limit = math.floor(3.6 * 0.30 * math.sqrt(1.4 * 287.05287 * (t + 273.15)))
            action = f"保持当前 {t:g} °C 气温，将「自由流风速」调到 {limit} km/h 或以下再提交。"
        return "来流超过不可压缩模型适用范围", "后端根据提交的风速和气温算得 Ma > 0.30，因此在创建作业前拒绝了该工况。", [action]
    if "零风速" in message:
        return "风速为零", "来流动压为零，无法定义以动压归一化的 Cp。", ["将自由流风速设为非零值，再提交。"]
    if "队列已满" in message:
        return "本地计算队列已满", "等待及正在计算的作业已经占满本机队列，本次提交尚未进入队列。", ["等已有作业结束，再提交同一工况。"]
    if "标识已使用" in message:
        return "提交标识发生冲突", "同一提交标识已经关联其他输入。", ["从工作台重新点击提交以生成新的标识；API 客户端应为变更后的工况生成新的 Idempotency-Key。"]
    if any(k in message.lower() for k in ("stl", "sha-256", "三角", "分区", "轮心", "车型", "装配")):
        return "提交的几何或装配未通过校验", "后端无法将这份表面数据与工况匹配，网格划分尚未开始。", [
            "核对车型和已装配部件，从工作台重新导出并提交同一套工况和模型。",
            "使用 API 时，逐项核对下方错误涉及的表面、分区或校验值。",
        ]
    if "413" in message or "25 MiB" in message or "too large" in message.lower() or "过大" in message:
        return "上传内容超过服务限制", "本机服务限制单次请求的总大小。", ["减少导出网格的三角面数，使模型与工况合计小于 25 MiB，再提交。"]
    return "提交工况未通过检查", "本次请求在创建求解作业前遇到错误，具体输入或服务消息见下方证据。", [
        "对照错误中的参数名、范围或缺少的字段，修改工况再提交。",
        "若使用 API，确认 case、surface 和 Idempotency-Key 齐全，并与同一份导出对应。",
    ]


def diagnose(message, *, stage=None, log_text="", manifest=None, exit_code=None, field=None):
    """No model guesses: the report distinguishes measured errors from next experiments."""
    message = str(message or "")
    log_text = log_text or ""
    manifest = manifest if isinstance(manifest, dict) else {}
    stage = stage or inferred_stage(message)
    source = message + "\n" + log_text
    numeric_issue = None
    numeric_line = None
    if stage in ("simpleFoam", "potentialFoam"):
        for line in log_text.splitlines():
            try:
                solver_observation(line.strip())
            except ValueError as issue:
                numeric_line, numeric_issue = line, str(issue)
                break
    evidence = evidence_lines(message, log_text, numeric_line)

    def report(title, explanation, suggestions):
        result = dict(stage=stage, title=title, explanation=explanation,
                      suggestions=suggestions, evidence=evidence)
        if stage in COMMANDS:
            result["logFile"] = "log." + stage
        return result

    if re.search(r"no space left|disk quota exceeded|errno 28\b", source, re.I):
        return report("算例存储空间不足", "系统在写入作业数据时报告空间或配额不足，输出可能不完整。", [
            "检查 Docker 数据卷和 Docker 虚拟磁盘的可用空间；保留需要的历史算例后扩容或腾出空间。",
            "恢复可用空间后重新提交。",
        ])
    if re.search(r"out of memory|cannot allocate memory|std::bad_alloc|oom.?kill", source, re.I):
        return report("计算进程内存分配失败", "日志明确报告内存分配失败，计算进程未完成当前步骤。", [
            "增加 Docker 可用内存，关闭其他占用内存的计算任务后重试。",
            "若当前档位较高，可先用粗略网格验证链路。",
        ])
    if exit_code is None and stage in COMMANDS:
        hit = re.match(rf"{stage}\s+退出\s+(-?\d{{1,3}})(?=\s|$|·)", message)
        exit_code = int(hit[1]) if hit else None
    if exit_code in (137, -9):
        return report("进程收到终止信号 SIGKILL", "退出状态表明进程被强制终止。单凭此状态无法区分系统内存回收、手动终止或容器停止。", [
            "检查同一时刻的 Docker 事件和宿主机内存记录；若确认内存不足，增加内存或降低网格档位。",
            "确认 Docker 服务稳定后再提交。",
        ])
    if stage == "service" and ("重启" in message or "中断" in message):
        return report("后端重启中断作业", "服务重新启动时发现该作业仍处于执行状态，求解进程已中断。", [
            "确认 Docker 服务已就绪，再重新提交原工况；计算期间保持容器运行。",
        ])
    if stage == "submission":
        return report(*submission_issue(message, manifest, field))
    if re.search(r"command not found|failed to run command|permission denied|errno 13\b", source, re.I):
        return report("求解工具或文件无法访问", "系统报告执行命令或访问文件时失败，具体对象见错误行。", [
            "检查 Docker 服务日志，核实求解镜像内已安装相应工具，且算例卷可由服务账户读写；修复后重新提交。",
        ])
    if "foam fatal io error" in source.lower():
        missing_entry = re.search(r"""entry\s+['"]([^'"]+)['"]\s+not found in dictionary""", source, re.I)
        missing_file = re.search(r"""cannot open etc file\s+['"]([^'"]+)['"]""", source, re.I)
        if missing_entry:
            return report("算例字典缺少必填条目",
                          f"OpenFOAM 在读取字典时找不到 {missing_entry[1][:120]}，无法完成该步骤。", [
                "在错误行指定的字典与分区核对边界条件类型及所需条目。由工作台生成的算例需修正对应字典模板后重新提交。",
                "若使用了旧后端，请更新代码并重新构建 OpenFOAM 服务，再提交原始工况复核。",
            ])
        if missing_file:
            return report("OpenFOAM 配置文件缺失或无法读取",
                          f"OpenFOAM 读取引用配置 {missing_file[1][:180]} 时失败，当前进程无法继续解析算例。", [
                "检查镜像内该文件是否存在，以及 FOAM_ETC 是否指向当前 OpenFOAM 版本的 etc 目录。",
                "修正引用路径或部署与算例模板匹配的求解镜像，再提交原工况。",
            ])
        return report("OpenFOAM 算例读取失败", "OpenFOAM 报告了致命的输入输出错误。出错文件和字典条目以原始日志为准。", [
            "先在错误行定位字段、字典或缺失文件，再核查对应的初始场、边界条件与当前求解镜像版本。",
        ])
    if stage == "checkMesh":
        actions = mesh_actions(manifest)
        skew = SKEW.search(source)
        if skew and int(skew[2]) > 0:
            if "to set skewFaces" in log_text:
                actions.insert(1, "在该作业的原生算例中查看 checkMesh 写出的 skewFaces 面集合，确认异常位置。")
            return report("体网格面偏斜超出质量要求",
                          f"checkMesh 检出 {skew[2]} 个高度偏斜面，最大偏斜度为 {skew[1]}。这会影响面上的插值精度，质量检查阻止了后续方程求解。", actions)
        counts = VOLUME_COUNT.findall(source)
        if counts:
            invalid_volume = any((before or after).strip("0") for before, after in counts)
        else:
            invalid_volume = re.search(
                r"\bzero or negative (?:cell|pyramid) volume detected\b"
                r"|\*\*\*\s*negative (?:volume cells|face pyramids) (?:found|detected)\b", source, re.I,
            )
        if invalid_volume:
            return report("网格包含无效单元或翻转面", "质量检查报告了负值或退化几何。对应单元的体积或方向不满足离散要求，方程求解尚未开始。", actions)
        if NONORTH_FAILURE.search(source):
            return report("网格非正交性检查失败", "质量检查标记了非正交面。面法线与相邻单元中心连线的偏角过大，会影响通量计算。", actions)
        if re.search(r"Failed\s+[1-9]\d*\s+mesh checks?|checkMesh 未通过", source, re.I):
            return report("体网格质量检查未通过", "checkMesh 报告有检查项失败；具体拓扑或几何指标见证据中的标记行。方程求解尚未开始。", actions)
        return report("网格检查程序未能完成", "checkMesh 未返回可用的网格质量结论，具体原因见错误行。", [
            "在原生算例检查 log.checkMesh 的首个错误，结合该作业的 log.snappyHexMesh 确认网格文件是否完整。",
        ])
    if stage in ("snappyHexMesh", "blockMesh", "writeCase"):
        if stage == "writeCase":
            return report("算例输入生成失败", "从装配表面和工况建立 OpenFOAM 文件时出现错误。", [
                "核对错误中提到的部件或文件；若某分区没有有效三角面，分别检查其装配和导出网格。",
                "在相同车型基准工况重试，以区分装配变化与服务端写入问题。",
            ])
        if stage == "blockMesh":
            return report("背景网格生成失败", "blockMesh 在生成风洞背景网格时退出，尚未进入赛车表面贴合阶段。", [
                "根据 log.blockMesh 的错误行检查算例 system/blockMeshDict 中的顶点、块定义与字典格式。",
                "用该车型基准工况做对照；若仍复现，保留出错算例及日志以检查生成器。",
            ])
        return report("赛车表面贴合网格未生成", "snappyHexMesh 在背景网格细化或贴合几何时中止，详细错误见摘录。", mesh_actions(manifest))
    if stage in ("simpleFoam", "potentialFoam"):
        if numeric_issue or re.search(r"求解日志数值异常|数值发散|floating point exception(?!\s+trapping)|sigfpe::sighandler|"
                     r"initial residual\s*=\s*(?:nan|inf)\b", source, re.I):
            explanation = (f"日志中{numeric_issue}。该步无法提供有效的数值记录。" if numeric_issue
                           else "求解过程报告数值异常，该步的计算结果无法作为稳定解使用。")
            return report("求解过程中出现数值异常", explanation, [
                "检查异常前最后几步的残差及已通过的网格质量记录，确认从哪个方程开始增长。",
                "载入车型基准工况作对照，之后逐项恢复风速、侧偏、翼角和离地间隙，定位触发条件。",
            ])
        if exit_code in (-8, 136):
            return report("求解进程异常终止（SIGFPE）",
                          f"退出状态 {exit_code} 与浮点异常信号 SIGFPE 相符。仅凭该状态无法确定具体算式、方程或工况原因。", [
                f"查看 log.{stage} 退出前的最后一个方程和堆栈；保留原工况，核对该步的残差与初始场。",
            ])
        if "未生成最终迭代" in message:
            return report("缺少最终压力或速度场", "程序未找到末次迭代可读取的 p 和 U，后处理缺少必要输入。", [
                "对照 log.simpleFoam 的最后迭代与算例时间目录，核查写出是否中断、卷是否有足够空间。",
            ])
        if stage == "potentialFoam":
            return report("速度场初始化失败", "potentialFoam 未完成入口和域内速度场的初始化，稳态迭代尚未开始。", [
                "检查 log.potentialFoam 中第一个错误指向的字段或边界面，与算例的 0/U 及网格边界名称核对。",
            ])
        return report("稳态求解器提前退出", "simpleFoam 未完成预期计算，退出原因以日志中首个错误及当时的迭代记录为准。", [
            "检查 log.simpleFoam 的首个错误所指的文件、方程或边界条件，并对照停止前的残差和气动系数。",
            "如果在基准工况上也能复现，请保留作业 ID 和相同网格设置供对照。",
        ])
    if stage == "postprocessing":
        if "求解网格缺少壁面分区或体网格" in message:
            return report("后处理缺少体网格或已装配套件的壁面", "VTK 未读到完整的流体区域或期望的部件表面，无法把压力映射回提交的赛车装配。", [
                "对照算例 input.json 的 patches、constant/polyMesh/boundary 和错误列出的缺失分区。",
                "若已有部件在网格中消失，可保持装配不变更换网格档位，复查该部件的壁面是否保留。",
            ])
        if "无法从最终 U 场积分出流线" in message:
            return report("最终速度场未生成可显示的流线", "VTK 在本作业的入口种子上积分 U，未得到至少含两个点的流线。", [
                "从原生算例打开最终速度场，检查入口附近是否存在有效流体单元和非零有限速度。",
                "核对种子位置相对于流体域和入口的关系，并对照该作业的收敛记录。",
            ])
        if "求解压力含有非有限值" in message:
            return report("最终压力场含有无效数值", "从壁面压力计算得到的 Cp 含有无穷大或非数值，无法绘制可解释的压力云图。", [
                "在原生算例中核查最终时间步的 p 和对应壁面；查看 log.simpleFoam 的末段残差及系数有无异常。",
            ])
        return report("最终场后处理失败", "后处理未能把最后一次计算的壁面压力和速度场转换为可显示结果。", [
            "对照错误行检查最终时间目录的 p、U、流体体网格及已装配部件的壁面分区；流线错误可先核查 U 是否有效。",
            "保留该作业的原生算例，对照 log.simpleFoam 最终迭代和写出的场时间。",
        ])
    return report("作业失败，现有信息不足以定位根因", "服务记录了异常退出；已有证据无法确定具体的物理、几何或系统原因。", [
        "用作业 ID 在 docker compose logs --tail 100 openfoam 中查找异常堆栈，并对照该算例最后生成的 log.* 文件。",
        "保留工况、网格档位和首个错误行，再用相同车型的基准工况做一次对照。",
    ])
