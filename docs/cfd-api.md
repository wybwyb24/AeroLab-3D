# Cloud CFD API v1

该协议定义浏览器、作业网关和计算节点的边界。第一阶段提供可运行的客户端、算例构造及适配器公共函数。生产网关、求解器镜像、CAD 处理程序和已训练权重属于后续部署资产。[完整 TypeScript 协议](../packages/contracts/src/cfd.ts) · [客户端](../packages/contracts/src/cfdClient.ts) · [适配器公共函数](../packages/contracts/src/adapter.ts)

## 1. 资源、传输与坐标

HTTP 根路径为 `/api/v1`，元数据使用 UTF-8 JSON。时间戳使用 UTC RFC 3339，ID 是不透明字符串。受保护的 HTTP 资源使用同源会话或 Bearer 令牌。WebSocket 地址由同源 API 签发短时、单次、绑定 jobId 和游标的票据。生产连接使用 HTTPS/WSS。二进制几何和场数据通过对象存储传输。

几何上传使用已烘焙到世界坐标的米制三角面 GLB，记录原始来源 STL、STEP、OBJ、glTF、GLB 或参数化生成器。采用前轴路面原点、X 向车尾、Y 向上、Z 向车手左侧。每个外表面三角形唯一归属一个命名分区。金属外形、轮胎、套件、地板与扩散器的湿表面均在此约定中；车轮分区还需提供轴心、正向单位转轴和半径。接触区与重叠装配面由几何预处理程序提取外表面后再划体网格。

网关根据最终文件校验 SHA-256、尺寸、包围盒、重边与开边、朝向、退化面和自交，并检查装配标签。客户端采用三项不同操作：

| 操作 | 对应字段 | 对云端输入的影响 |
| --- | --- | --- |
| 隐藏或显示 | 视图状态 | 保留求解几何和物理配置 |
| 拆除、替换、调翼角、改离地或 DRS | `GeometryConfiguration`、文件哈希 | 生成匹配的新几何或复用同哈希资源 |
| 改风速、密度、偏航或网格精度 | `CaseDefinition`、`CreateJob.quality` | 可基于同一几何建立新工况 |

## 2. REST 端点

| 方法与路径 | 输入 → 输出 | 成功语义 |
| --- | --- | --- |
| POST /geometries | CreateGeometry → GeometryUpload | 201，分配 geometryId、签名 PUT URL、必需请求头与到期时间 |
| PUT 签名地址 | GLB 原始字节 | 200/204，对象存储验证传输，请求仅携带签名约定的头 |
| POST /geometries/{id}/complete | 空 → GeometryState | 202，启动或复用检查；重复调用不重复建任务 |
| GET /geometries/{id} | → GeometryState | 200，awaiting-upload、inspecting、ready 或 rejected；拒绝时附具体几何问题 |
| POST /jobs | CreateJob → Job | 202，校验不可变输入、登记作业并入队 |
| GET /jobs/{id} | → Job | 200，原子返回状态与 latestSeq |
| POST /jobs/{id}/cancel | 空 → Job | 202，运行中进入 cancelling；终态返回 200 和已有终态 |
| GET /jobs/{id}/events?afterSeq=N&limit=L | → EventPage | 200，按 seq 升序返回历史与下一页游标，L 默认 512、范围 1–2048 |
| POST /jobs/{id}/event-ticket | {afterSeq} → EventTicket | 200，签发携带游标的 WebSocket 地址 |
| GET /results/{id} | → CloudResult | 200，含不可变工况、来源、力、力矩、分组、收敛说明与字段清单 |
| GET /artifacts/{id}/location | → SignedLocation | 200，刷新已授权二进制结果的下载地址 |

两个创建操作都使用 `Idempotency-Key`。键的作用域是用户、资源类型和请求哈希。同一键和相同请求返回原资源，同一键和不同请求返回 409。上传同一资源重试时可以重新签发 PUT 地址。已完成的对象只能按相同内容哈希复用。取消与完成竞争时，首先持久化的终态生效。作业提交获得 202 后即可断开浏览器，计算节点继续处理。

错误响应使用 `{ "error": Fault }`。必需字段为 `code`、`message`、`retryable`，适配器可补充 `field` 和 `diagnostic`。400 表示请求结构/范围错误，401 表示认证失效，404 表示资源不存在，409 表示状态、几何工况或幂等键冲突，410 表示游标过期，422 表示几何不合格、代理超域或求解器不支持该工况，503 表示计算服务暂不可用。异步发散和后处理失败写入 `Job.fault` 和错误事件。

## 3. 创建算例

`defineCase` 检查范围和几何引用，复制当前工况，计算实际气体属性、轮速、地面速度和力轴。网关从原始输入复算这些派生量；保存的服务端版本作为结果参考。`assertGeometryMatches` 检查已审查的几何、分区、装配版本、参数与风洞包围盒。以下代码可在仓库根目录用 Node.js 执行，生成一个完整提交 JSON。示例引用应替换为几何检查返回的实际 ID 与哈希。

```sh
node --input-type=module <<'JS'
import { baselineSetup } from './packages/physics/src/aeroPhysicsEngine.ts'
import { defineCase } from './packages/contracts/src/cfd.ts'
const setup = baselineSetup()
const domain = {
  minM: [-15, 0, -10], maxM: [35, 10, 10], topAndSides: 'far-field',
  outletGaugePressurePa: 0, inletTurbulenceIntensity: 0.01, inletTurbulenceLengthM: 0.1,
}
const input = {
  case: defineCase('example-geometry', 'ab'.repeat(32), setup, domain),
  solver: { engine: 'openfoam', release: 'v2306', flow: 'incompressible-rans',
    turbulence: 'k-omega-sst', maxIterations: 1500, residualTolerance: 1e-5,
    forceWindowIterations: 100, forceAbsoluteTolerance: 0.001 },
  quality: 'standard', requestedFields: ['U', 'Cp', 'pGauge'],
}
console.log(JSON.stringify(input, null, 2))
JS
```

入口速度、密度、温度和动力黏度使用 SI。移动地面在本车坐标系沿 +X 运动，速度为 V cosβ；独立的车轮开关控制绕各轮转轴的角速度 V cosβ/r。旋转正向应使车轮底部速度朝 +X。固定固壁采用无滑移，风洞出口使用指定表压。顶/侧开边界支持带横风的远场，封闭滑移壁对应另一类物理试验。网格需要解析近壁层、轮区、车底喉部与尾迹，实际网格报告进入结果清单。粗、中、细预设应映射到目标尺度、棱柱层和局部加密策略。

## 4. 事件、残差与断线恢复

CFD 生命周期为 queued → meshing → solving → postprocessing → succeeded。代理推理可从 queued 直接进入 inferring，再进入 postprocessing。失败进入 failed，取消经过 cancelling 到 cancelled。事件 seq 在每个作业内从 1 连续递增，状态查询中的 0 表示还没有事件。服务器先把事件写入持久记录，再广播同一内容。

```json
{
  "jobId": "job-example",
  "seq": 74,
  "at": "2026-12-03T04:00:00Z",
  "type": "iteration",
  "sample": {
    "iteration": 120,
    "residuals": { "momentumX": 0.000082, "momentumY": 0.000061, "momentumZ": 0.000058, "continuity": null },
    "normalization": "OpenFOAM first linear-solve initial residual of U; continuity metric unavailable",
    "clDown": 3.41,
    "cd": 0.91
  }
}
```

示例为协议载荷。实际迭代事件来自求解器。三个动量分量按经典力学坐标系对齐。连续性必须说明使用的质量不平衡或连续性方程残差定义；无法映射的指标为 null。适配器将对数残差还原为线性数值，图表自行使用对数轴。局部估算仅发布瞬时载荷，PhysicsNeMo 发布推理阶段与适用域诊断。求解器残差的定义和归一化随算法变化。[OpenFOAM 残差定义](https://doc.openfoam.com/2212/tools/processing/numerics/solvers/residuals/) · [SU2 外流 RANS 的收敛监控](https://su2code.github.io/docs_v7/Setup-Guide-RANS-External-Aero/)

1. 初次进入监控页，可从 afterSeq=0 重放。只需要实时状态时，读取 Job 后以 latestSeq 订阅。
2. 票据连接先原子重放 seq>afterSeq 的事件，再接入实时流。客户端每成功处理一个连续事件才推进游标。
3. 断开后以最后成功处理的 seq 换取新票据。重复事件被忽略；遇到间隙则中止该连接，使用历史端点补齐，随后继续订阅。签名地址按其到期时间刷新。
4. 若网关返回 410，重读作业状态与可用的最终结果，并在图中标识丢失的历史区间。
5. 结果先落盘并登记 resultId，再发送 result 事件和终态事件。结果可能因达到迭代上限而 `converged=false`，界面应保留此标记。

CFD 稳态收敛至少同时检查选定的控制方程误差和 CL↓、CD 的窗口稳定性。协议中的残差阈值针对适配器声明的归一化值，力阈值针对窗口内系数的绝对极差。只有达到该适配器的全部判据才输出 converged。作业成功表示已产出可读取结果。

## 5. 结果与计算节点

`CloudResult.input` 固定几何哈希、实际求解器版本、参数和网格档位。`provenance` 分为 cloud-cfd 和 cloud-surrogate。CFD 结果含实际网格及终止原因；代理结果记录模型标识、权重哈希及训练域状态。

- **力与力矩**。适配器对每个命名湿表面分区积分压力和黏性剪力，统一成“流体对车”的 SI 笛卡尔力。力矩原点为前轴路面点。`projectLoads` 计算 F↓=−Fy 与 D=F·ê∞。分组垂向载荷一阶矩提供前后轴下压力分配，避免把不同高度的阻力俯仰力矩计入压力中心。局部模型和云端用同一 Sref。OpenFOAM 的 forceCoeffs 提供 Aref、lRef、liftDir、dragDir 与 CofR 等参考设置。[OpenFOAM forceCoeffs](https://doc.openfoam.com/2306/tools/post-processing/function-objects/forces/forceCoeffs/)
- **场数据**。U 单位 m/s，pGauge 单位 Pa，Cp=(p−p∞)/q∞。适配器须先把运动压力换算为 Pa，q∞=0 时省去无定义的 Cp 场。VTP 存储三角表面，VTU/VTI 存储非结构或规则体场。每个字段记录数组名、meshId、点/单元关联、分量数、范围、哈希和字节数。下载得到的自包含数据集具有米制坐标。显示网格不同于求解网格时，通过显式表面插值映射 Cp。
- **后处理**。流线沿实际 U 积分，色值取 |U|。剖面从体网格插值标量与矢量。瞬时经验场与云端离散场各自携带数据来源。
- **求解器适配**。OpenFOAM 与 SU2 适配器生成原生网格/标记、工况、日志映射及湿表面力积分，转到项目坐标系。PhysicsNeMo 使用适用于该几何族、工况与输出变量的训练权重，检查输入是否超出训练分布；模型缺失或不支持所请求字段时返回结构化错误。NVIDIA 的风洞案例展示了训练数据、几何表示与物理场预测的关系。[NVIDIA AI 虚拟风洞案例](https://developer.nvidia.com/blog/learning-fluid-flow-with-ai-enabled-virtual-wind-tunnels/)
- **工作节点交付**。`SolverAdapter.run` 接收冻结工况、已核验几何、取消信号和异步事件发布函数。工人完成二进制上传后返回结果清单，由网关绑定 jobId/resultId。事件持久化、作业租约、取消竞争和终态提交由网关统一管理。

A/B 快照包含来源、工况与版本。比较系数前应对齐面积、符号和边界条件。风速扫描曲线的每一个点都关联本地重算或实际云端作业；单次云端工况仅支持一个真实采样点。

## 本机 Docker 适配器

本机网关提供直接提交参数化赛车和 OpenFOAM 计算的路径。工作台仍可用标准客户端读取作业状态和带游标的事件。生产网关的 GLB 检查、对象存储和 WebSocket 属于上文定义的独立部署协议。

| 操作 | 数据 |
|---|---|
| GET /api/v1/health | 镜像内求解器和版本 |
| POST /api/v1/local-jobs | multipart 表单含 `case` JSON 和 `surface` 二进制 STL，携带 UUID 格式的 `Idempotency-Key`。首次入队返回 202，同一请求按原键重试返回 200 和原作业。 |
| GET /api/v1/local-jobs/latest | 最近作业的状态，空库返回 null |
| GET /api/v1/jobs/{id} | 作业阶段、网格单元、当前步、停止原因、输入 SHA-256 |
| GET /api/v1/jobs/{id}/events?afterSeq=0&limit=512 | 按序分页的真实日志事件。动量、压力和湍流项为初始归一化残差，continuity 为本步最后一次 sum local 连续性误差。 |
| GET /api/v1/jobs/{id}/fields | gzip 编码 JSON，含作业 ID、几何哈希、提交时的 setup、实际迭代、求解壁面 points、triangles、每三角形 Cp、全范围及每条流线的 x/y/z/速度模四元组 |

提交清单含 `setup`、`quality`、`maxIterations`、`sha256`、`patches`。二进制 STL 的三角形属性 uint16 为分区下标；该约定仅适用于本机导出器。坐标已变换至车辆坐标系，单位为米。车轮清单含世界轮心，转轴沿 +Z。网关校验哈希、三角面计数、坐标、分区与参数匹配后按分区写入 triSurface，再由 snappyHexMesh 提取计算域。达到残差阈值的判定来自 simpleFoam 日志；达到上限时保留最后一步供检查。

### 读取失败诊断

| 时机 | 客户端应读取的内容 |
| --- | --- |
| 提交被拒绝 | 检查 HTTP 状态和 `error`。本机网关对输入校验返回 400，可用 `error.field` 定位上传字段，JSON 语法错误在说明中给出行列。队列已满或幂等键冲突返回 409。整个请求体上限为 25 MiB，处理 413 时还应兼容服务器直接返回的纯文本。 |
| 提交后失去连接 | 保留本次 UUID 和完整请求。重新连接后使用原键和原始内容重试，可取回已被服务接收的作业。变更工况或模型需使用新的键。 |
| 已入队的作业失败 | `GET /jobs/{id}` 仍返回 200，状态为 `failed`。从 `fault.diagnostic` 或同一作业的错误事件读取详情。旧记录会在读取时用可用状态、终态事件和算例日志补全，已有事件序号保持有效。 |

以下是未发送提交标识时的本机 HTTP 400 响应。可在已启动的服务上用 `curl -i -X POST http://127.0.0.1:8042/api/v1/local-jobs` 验证，该请求会在创建作业前被拒绝。

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "请求缺少 Idempotency-Key 提交标识。",
    "retryable": false,
    "field": "Idempotency-Key",
    "diagnostic": {
      "stage": "submission",
      "title": "提交标识无效",
      "explanation": "请求缺少 Idempotency-Key 提交标识。",
      "suggestions": ["在请求头使用一个 UUID 作为 Idempotency-Key。同一请求重试时沿用该标识。"],
      "evidence": ["请求缺少 Idempotency-Key 提交标识。"]
    }
  }
}
```

`stage` 标识实际步骤，可为 `submission`、`writeCase`、OpenFOAM 命令名、`postprocessing`、`service` 或 `unknown`。`evidence` 为错误摘录或经面数核对的分区结果，可选的 `logFile` 是算例内的文件名。若旧网关仅提供 `message`，客户端可展示该摘要。有可用迭代样本时仍可显示失败前的曲线。残差缺测用 `null`，零值按零存储；解析到非有限数值或非法格式时，本机求解器记录该步异常。完整数据结构见 [FailureDiagnostic](../packages/contracts/src/cfd.ts)。
