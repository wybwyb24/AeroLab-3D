# AeroLab 3D · 赛车虚拟风洞

工作台通过 React Three Fiber 显示赛车与压力云图，通过 ECharts 显示实时遥测、套件贡献和 A/B 方案对比。默认加载 2022 原版 BMW M4 GT3，可在「赛车模型」切换到原有的 AL-01 开轮赛车。工作台可分别显示本地工程估算和 Docker OpenFOAM 作业的原生场。

**从这里开始**　[安装与启动](docs/installation.md) · [中文使用说明书](docs/user-guide.md) · [物理模型](docs/physics.md) · [CFD 接口](docs/cfd-api.md)

第一次使用可先运行浏览器工作台，调节风速并保存两个快照。要检查求解得到的压力和流线，再启动本机 Docker 服务。仓库提供源码与本地运行环境。

### BMW M4 GT3 原版模型

基准姿态的长、宽、高为 **5,020 × 2,040 × 1,308 mm**，车长包含前分流板和尾翼，宽度包含后视镜。前轴位于 x = 0，后轴位于 x = 2.917 m。轮胎按前 30/68-18、后 31/71-18 建模，前后轮距采用 SUPER GT 原版赛车登记的 1,705 / 1,698 mm。[BMW 客户手册第 5 页（三视图）](https://s3.amazonaws.com/themes.limelightplatform.com/client/bmw-na/files/Other/BMW+M4+GT3+Infobrochure.pdf#page=5) · [SUPER GT 车队登记](https://supergt.net/teams_and_drivers/old_team?team_id=4961)

以两根车轴和总长配准侧视图。手册的两段悬长加轴距比官方总长少 104 mm，因此模型把分流板尖端放在 x = −0.940 m、尾翼最后缘放在 x = 4.080 m。车体截面、翼型、翼展和底面通道按外形拟合。基准底板高度 50 mm、尾翼角 5°、扩散器角 9° 是项目设定。默认迎风面积 2.35 m² 取自基准网格的正面投影。实时载荷和 Cp 云图属于工程估算。视口与求解表面导出共用同一装配和调姿函数。[独立 GLB 模型](output/models/BMW-M4-GT3-2022.glb) · [模型三视图](output/models/BMW-M4-GT3-views.jpg)

## 浏览器风洞

在工程根目录使用 pnpm 11 启动。项目锁定开发运行时，首次安装会下载 Node.js 和前端依赖。

```sh
git clone https://github.com/wyb0508/AeroLab-3D.git
cd AeroLab-3D
pnpm install --frozen-lockfile
pnpm dev
```

打开终端显示的 Local 地址，默认是 [本机风洞工作台](http://127.0.0.1:5173/)。生产构建使用 `pnpm build`，本机检查产物使用 `pnpm preview`。

以下离地扫描、可调轴距和 DRS 示例使用 AL-01。先通过顶部「赛车模型」选择 AL-01，再执行相应步骤。

1. 在「工况参数」调整翼角、离地间隙和扩散器倾角。「更多工程参数」可改变轴距、翼展、迎风面积、质量及空气条件。轮胎接地点保持在路面上。
2. 切到「Cp 云图」并选择「车底仰视」。以基准风速 200 km/h 将间隙从 40 mm 调至 29 mm，再降至 16 mm，观察车底负压、分离状态和整车下压力。
3. 点击赛车表面可定位所属部件。「套件装配」中眼睛按钮控制显示，独立装配开关改变实际工况。打开 DRS 后观察尾翼襟翼角度及前后轴平衡。
4. 选择「实验室全景」同时查看上游喷口和下游收集口。「喷口观察」从下游看向整流蜂窝和吊架，「赛车近景」使用透视摄影机，正、侧、顶和车底使用正交投影。拖动旋转，滚轮缩放，右键拖动平移。快捷键 1、2、3 切换实体、压力和网格，F 归位，空格暂停动画。移动设备可单指旋转、双指缩放，通过视口下方的「遥测读数」「工况与装配」「求解作业」切换检查面板。
5. 相机预设之间会平滑移动，拖动可随时接管镜头。前景舱壁与地坪会在遮住赛车的位置自动淡出。[轴测视图](http://127.0.0.1:5173/?camera=iso#workbench)会剖去镜头一侧伸入画面的喷口外壳、舱壁和吊架，保留赛车下方的滚动带和远处实验室背景。关闭视口工具栏的「环境」可单独检查赛车和流场。切换遥测或 A/B 页面可保留自由镜头。系统开启减少动态效果时，预设与显示参数直接就位。

### 实验室、赛车与流场

![工作台实拍，左侧为工况检查器，右侧为风洞视口，下方为本地遥测和 OpenFOAM 作业控制。](docs/workbench.jpg)

1. [设施和滚动路面](apps/web/src/viewport/Facility.tsx)使用米制坐标。喷口位于 x = −4.65 m，收集口位于 x = 9.85 m，滚动带宽 3.62 m。地面速度取提交工况或实时工况的纵向带速，暂停冻结位移。摄影棚反射由本地 Lightformer 构成；HDR 后期管线依次应用 N8AO、Bloom（阈值 1.1）、SMAA 和 ACES Filmic。缺少浮点颜色缓冲的 WebGL 2 设备使用直接光照与 ACES 输出。[灯光与后期](apps/web/src/viewport/StudioLighting.tsx)
2. [AL-01 几何生成器 v3](apps/web/src/viewport/car.ts)由车身、悬架、四个旋转车轮和六组装配件构成。程序化碳布和橡胶的法线、粗糙度贴图均在本机生成。带有固定卡钳的制动器、穿孔盘、翼缝和连接支架可放大检查。求解导出仅收集赛车的已装配实体表面。新快照记录生成器版本；历史 OpenFOAM 作业保留提交时的几何哈希与网格。[材质库](apps/web/src/viewport/carMaterials.ts)
3. 经验 Cp 根据朝向、来流和部件载荷重建；真实作业读取每个壁面面元的 Cp。两者使用 −2 至 +1 的 Viridis 色标，范围外取端点色，表面高光用于辨认几何。零来流时经验 Cp 区域呈灰色。流线光迹以慢放显示方向；本地路径使用几何绕流示意，OpenFOAM 路径使用已存 RK4 采样坐标与各点速度模。真实场的色标绑定 0 至 1.5 倍该工况的自由流风速。[丝带渲染](apps/web/src/viewport/FlowRibbons.tsx) · [求解场映射](apps/web/src/cfd/SolvedMesh.tsx)

## 本机 Docker / OpenFOAM 风洞

启动 Docker 后，在项目根目录执行 `pnpm cfd:up`、`pnpm dev`。本机已有的 AeroLab 专用 Colima 环境由启动脚本识别。其他环境可用带 Compose 的 Docker 直接执行 `docker compose up -d --build --wait`。网关监听 127.0.0.1:8042，Vite 开发和预览服务均通过同源 `/api/v1` 转发请求。

**更新已有安装。** 等正在计算的作业结束后，在仓库根目录执行 `git pull --ff-only` 和 `pnpm install --frozen-lockfile`，再按上面的命令重建求解服务并重新启动前端。Compose 会沿用保存历史算例的 `aerolab-cases` 卷。

**遇到作业失败。** 打开工作台的 OpenFOAM 面板，先看停止在哪一步，再展开「查看诊断依据」核对错误行和日志文件名。如果提交途中断线，先读取最近作业，确认上次提交是否入队。[按现象排查并查看 BMW 实例](docs/user-guide.md#作业失败时怎么处理)

1. 打开[风洞工作台](http://127.0.0.1:5173/#workbench)，调节风速、侧偏角、翼角、离地间隙、地面和车轮。选网格与迭代上限，点击「提交 OpenFOAM」。几何导出采用当前装配的三角面和世界坐标，保留四个独立车轮分区，剔除贴花。工作台的显示/隐藏开关仅影响预览。
2. 展开作业行查看网格阶段、实际单元数与残差。迭代开始后还可切换到 CL↓ / CD 历程。终态明确区分达到上限与满足 SIMPLE 残差阈值。关闭页面不会停止计算；刷新工作台恢复最近一次作业。
3. 点击「查看求解场」在视口显示该次作业的壁面 Cp 和流线。可旋转、切换车底视角或隐藏流线。点击「实体」返回参数化模型。当前工况的本地遥测与快照以本地物理引擎为数据源。
4. 固定作业链接采用 `/?foamJob=<32位作业ID>&field=1#workbench`。原始 STL、提交参数、OpenFOAM 算例、各阶段日志、求解场及事件历史均保存在 Docker 数据卷 `aerolab-cases`。停止服务使用 `pnpm cfd:stop`，再次启动可读取原有结果。

**数值配置。** 镜像安装 Debian bookworm 的 OpenFOAM v1912。风洞轴向从 −2 倍轴距至 4 倍轴距外加 2 m，高度 4.8 m、半宽 4.8 m。blockMesh 与 snappyHexMesh 生成贴体体网格，checkMesh 通过后，potentialFoam 初始化速度，simpleFoam 求解不可压缩稳态 RANS，采用 k–ω SST 和壁面函数。来流湍流强度 2%，混合长度 0.12 m，出口表压为零。地面沿车身纵向运动，轮速为纵向风速除以轮半径；偏航时横向上游面指定来流，下游面允许排出。此适配器支持非零风速、来流 Ma ≤ 0.30。SIMPLE 对 p、U、k、ω 的初始残差阈值均为 10⁻⁴。[OpenFOAM Debian 软件包](https://packages.debian.org/bookworm/openfoam)

**场的含义。** 将最终迭代的壁面运动学表压换算为 Cp = 2p / V∞²，每个壁面三角形继承对应面元的值。视口固定色标为 −2 至 +1，同时显示未裁剪的实际场范围。VTK 将体单元速度插值到网格点，按 RK4 从上游种子沿 U 场积分流线。粗网格及一阶迎风格式用于检查工作流和初步趋势，近壁层和狭小翼缝对载荷的影响仍需网格独立性与实测验证。

使用 `pnpm cfd:verify <作业ID>` 可从持久化算例核对几何哈希、各步事件、原生 forceCoeffs、壁面压力与浏览器场文件。[本地接口和文件格式](docs/cfd-api.md#本机-docker-适配器)

## 实时遥测与方案对比

在 [实时遥测](http://127.0.0.1:5173/#analysis) 中调整工况，可查看下压力（N 与 kgf）、阻力、CL↓、CD、升阻比、前后轴载荷与平衡、功率限制下的极速、侧向极限及气体参考量。瀑布图分别累计七个分组的下压力或阻力，含有负升力贡献时保留方向和符号。「套件贡献表」可切换到「装拆增量」，逐件列出固定其他配置时整车 ΔF↓ 与 ΔD，以及两者的比值。

1. 点击「保存快照」，命名并保存方案 A。调整翼角、DRS 或套件装配，再保存方案 B。
2. 打开 [A/B 对比](http://127.0.0.1:5173/#compare)。两个来源可分别选择已保存快照、基准或当前工作台工况。页面展示 CL↓、CD、L/D、B−A 差值、输入差异、同坐标的离地/风速扫描曲线和各套件效率表。雷达图各轴使用同一尺度，比较具备有效效率的套件。
3. 「独立 L/D」按分组表面载荷计算，「装拆效率」按含干扰的整车装拆增量计算。零风速或分母为零时使用缺测符号。点击「载入工况」可以在工作台上继续调校已存方案。
4. 快照写入本浏览器同一来源的 localStorage，每条独立保存工况、几何生成器与物理版本、完整结果、装拆增量和实际采样曲线。保存后编辑工况不改变历史值。刷新可恢复快照和已选的 A/B 来源。清除站点数据会同时清除快照。

「云端求解监控」可连接现有 CFD API v1 作业，读取状态、真实的动量/连续性残差和 CL/CD 迭代值。填写网关与作业 ID 后开始按序增量读取事件，运行中约每 1.5 秒更新，终态停止。默认网关路径为 `/api/v1`，也可以通过 `VITE_CFD_API_URL` 配置。作业来自外部求解服务，本地快照采用本地工程估算。

## 运行与复核

使用 Node.js 22.18+。物理引擎和算例均无运行时依赖，在仓库根目录直接运行：

```sh
node examples/run-tunnel.ts
node examples/run-tunnel.ts --json
node examples/run-tunnel.ts --heave
node examples/run-tunnel.ts --bench
```

第一条打印七项受力、整车遥测和离地扫描。第二条输出完整精度 JSON。第三条输出 0–3 s 的垂向响应 CSV。第四条预热后测量 2,000 个变速工况，每次包含整车求解、极速寻根及六次装拆对照。导出默认输入，修改其中的翼角、质量或其他参数后可直接重放：

```sh
node examples/run-tunnel.ts --config > /tmp/aerolab-setup.json
node examples/run-tunnel.ts /tmp/aerolab-setup.json --json
```

测试和严格类型检查使用开发依赖。协议集成测试会在本机回环地址启动临时 HTTP 与 WebSocket 服务，结束时自动关闭。

```sh
pnpm install --frozen-lockfile
pnpm test
pnpm typecheck
```

## 工程目录

下列文件已实现。每个源码入口都包含完整实现。

```text
.
├── README.md
├── docs/
│   ├── workbench.jpg                   当前工作台浏览器实拍
│   ├── ground-effect.png               基准模型离地扫描与垂向响应图
│   ├── physics.md                      公式、符号、经验参数、验证与标定范围
│   └── cfd-api.md                      上传、求解、事件重放、结果与适配器协议
├── apps/web/
│   ├── index.html、tsconfig.json、public/aerolab.svg
│   └── src/
│       ├── main.tsx、App.tsx、style.css、instruments.css   工作台、视口工具与响应式仪表
│       ├── Controls.tsx、Telemetry.tsx    参数、套件装配与工况校核读数
│       ├── analysis/
│       │   ├── LiveAnalysis.tsx、Charts.tsx    实时遥测、套件瀑布图与 ECharts 图表
│       │   ├── Compare.tsx、SaveSnapshot.tsx  A/B 对比、冻结工况与结果
│       │   ├── model.ts、archive.ts           扫描、累计量与本地快照存储
│       │   └── SolverMonitor.tsx、analysis.css
│       ├── engine.ts                     引用共享物理核心
│       └── viewport/
│           ├── WindTunnel.tsx            场景组合与真实/预览场选择
│           ├── Facility.tsx、facility/    设施结构、PBR 表面与移动带
│           ├── StudioLighting.tsx         环境反射、灯光与 HDR 后期
│           ├── TunnelCameras.tsx          车身/全舱透视与正交检查视角
│           ├── ParametricCar.tsx         工况与渲染材质、组件拾取
│           ├── car.ts、geometry.ts       模块化赛车、翼型放样及文丘里底板
│           ├── carMaterials.ts           车漆、织纹、橡胶与机械材质
│           ├── FlowLines.tsx、FlowRibbons.tsx  经验路径和速度丝带
│           ├── Axes.tsx、useAxes.ts      跟随相机的 XYZ 坐标轴
│           └── shaders/pressure.{vert,frag}.glsl
├── examples/
│   └── run-tunnel.ts                   基准算例、配置重放、离地与垂向响应扫描
├── services/openfoam/                  本机网关、OpenFOAM 算例生成、求解、后处理与复核
├── compose.yaml                        本机求解容器、健康检查及持久化卷
├── scripts/openfoam-local.sh           启动、停止、查看日志与复核作业
├── packages/
│   ├── physics/
│   │   ├── src/aeroPhysicsEngine.ts    输入类型、稳态受力、拆件效应及单自由度动态模型
│   │   └── test/aeroPhysicsEngine.test.ts
│   └── contracts/
│       ├── src/cfd.ts                  REST / WS 类型、算例构造及 SolverAdapter
│       ├── src/adapter.ts              几何工况一致性检查、求解器力矢量投影
│       ├── src/cfdClient.ts            浏览器兼容的上传、作业、订阅及下载地址客户端
│       └── test/protocol.test.ts
├── package.json
├── pnpm-lock.yaml
├── pnpm-workspace.yaml、vite.config.ts
├── tsconfig.json
└── .gitignore
```

下列是完整应用的目标目录，由后续阶段接入上述两个包。

```text
apps/
  web/src/
    geometry/
      importModel.ts                   STL / OBJ / glTF / GLB 解码及 STEP 曲面离散
      inspectGeometry.worker.ts        单位、拓扑、法线、外表面与补片检查
      exportForSolver.ts               装配变换烘焙、水密外表面及分组导出
    viewport/
      Streamlines.tsx                  云端体速度场积分与粒子
      CutPlanes.tsx                    云端体场的三轴剖面采样
services/
  gateway/src/
    geometries.ts                      元数据、签名上传、水密审查状态
    jobs.ts                            工况校验、幂等入队、取消与状态读取
    events.ts                          持久化事件游标、历史页与 WebSocket
    artifacts.ts                       结果清单与有时效的二进制下载
  workers/
    geometry/                          STEP/网格预处理、外表面与命名分区
    openfoam/                          算例生成、网格、运行、残差和表面积分
    su2/                               标记及坐标变换、配置与结果映射
    physicsnemo/                       权重版本、适用域检查、推理与场输出
    postprocess/                       生成 VTP 表面、VTU/VTI 体场与显示 LOD
```

## 云端架构规划

下表是面向多用户云端部署的设计。当前可运行的后端是上文的本机 Docker / OpenFOAM 适配器。通用 CAD 导入、交互式截面、SU2 和 PhysicsNeMo 均属规划内容。

| 层 | 技术选择 | 数据与职责 |
| --- | --- | --- |
| 工作站 | React、TypeScript、Tailwind、R3F、Drei、GLSL、ECharts | 编辑工况与装配，展示标记来源的估算或求解结果；相机、剖面位置和可见性属于视图状态 |
| 本地求解 | 纯 TypeScript | 输入 `TunnelSetup`，输出 `AeroResult`；实际装拆改变力学模型，隐藏 Mesh 只改变显示 |
| 网关 | 规划采用 Fastify、PostgreSQL、S3 兼容对象存储 | 保存不可变几何与工况，签发上传及事件票据；关系库保存作业、事件序列与结果引用 |
| 计算节点 | 独立 OpenFOAM / SU2 容器或 PhysicsNeMo GPU 工作者 | 作业队列通过租约分配，按适配器生成算例，发布进度并登记场数据 |
| 后处理 | VTK 数据集与 WebGL 显示网格 | 体场提供流线、速度矢量和截面；表面场提供 Cp；按 meshId 与点/单元关联采样 |
| A/B 数据 | 版本化快照 | 存储工况、装配、几何哈希、参考量、模型版本或云端结果清单；重放中保留求解来源 |

一次参数编辑立即生成本地估算。提交云端作业时固定输入版本和几何哈希。求解期间继续编辑会产生新工况，迟到的结果仍归属于原作业。服务端按作业和执行尝试隔离临时输出，在同一事务内登记最终结果、状态及最后一批事件；客户端凭游标重放。

STL、OBJ、glTF/GLB 和 STEP 最终都转换为带命名分区的米制三角面。STEP 使用 CAD 内核离散化。任意导入车型的云端载荷来自实际几何，本地模型则使用明确填写的参考面积、翼面面积、轴距等参数及通用车型闭合关系。面片密度与本地经验系数分别管理。云端粗略、标准、精细三档映射为后端网格策略，结果记录实际单元数、体积质量与可用的壁面 y⁺。

## 审查入口

- **物理模型**涵盖面积归一化、部件正负号、零风速、失速区间、气动干扰与默认工况的数值复现。[物理模型说明](docs/physics.md)
- **云端协议**给出上传到结果下载的完整通信顺序、事件载荷、错误语义及三类求解适配器的输出要求。[CFD API v1](docs/cfd-api.md)
- **验证范围**涵盖零风速、风速平方律、六个套件的 64 种组合、DRS、移动地面与轮胎、临界离地、功率平衡和垂向积分分段一致性。本机网络测试使用合成数据验证客户端传输。具体车型的误差区间与真实云端求解性能需要风洞数据或已验证 CFD 算例。

## 开源许可与模型来源

项目原创代码、文档与程序化建模作品采用 [MIT 许可证](LICENSE)。引用的第三方软件和字体遵循各自随附的许可。OpenFOAM 在构建本地镜像时由 Debian 软件仓库安装。

BMW M4 GT3 是项目根据公开规格建立的独立参考模型。BMW 名称、车标及其他第三方标识的权利归各自权利人所有，项目的 MIT 许可不授予这些商标权。厂商手册可通过上方来源链接查阅。该项目与 BMW 无官方合作或认证关系。
