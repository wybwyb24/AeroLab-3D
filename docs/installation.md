# 安装、运行与求解服务

只想操作赛车、查看遥测或保存 A/B 方案时，完成第 1、2 节即可。需要查看 **OpenFOAM 实际算出的残差、壁面压力和流线** 时，再启动第 3 节的 Docker 服务。两个进程可以独立启停。[工作台操作手册](user-guide.md)

## 1. 准备开发环境

| 用途 | 需要的环境 |
| --- | --- |
| 下载源码、运行前端 | Git、Node.js、pnpm 11、支持 WebGL 2 的桌面浏览器 |
| 在终端运行物理算例 | Node.js 22.18 或更高版本 |
| 本机运行 CFD | 能运行 Linux 容器的 Docker Engine 或 Docker Desktop，以及支持 `--wait` 的 Docker Compose v2 |

推荐使用 Node.js 24.x（24.11 或更新的 24.x）。项目的 pnpm 配置会为脚本选择兼容的 Node.js，首次安装需要联网下载依赖和运行时。运行以下命令检查工具。缺少 pnpm 时，有 npm 的环境可执行 `npm install --global pnpm@11`，然后重新打开终端。

```sh
git --version
node --version
pnpm --version
```

下载源码并在仓库根目录安装锁定版本的依赖。已下载源码的用户可直接进入含有 `package.json` 和 `compose.yaml` 的目录。

```sh
git clone https://github.com/wyb0508/AeroLab-3D.git
cd AeroLab-3D
pnpm install --frozen-lockfile
```

macOS、Linux 和 Windows PowerShell 均可在项目根目录运行前端命令。Windows 使用 Docker Desktop 的 Linux 容器模式即可执行下文的 `docker compose` 命令；在 WSL 中操作时，先确认当前发行版可以运行 `docker info`。

## 2. 启动浏览器工作台

在终端 A 启动前端并保持它运行。

```sh
pnpm dev
```

打开终端 **Local** 一行给出的地址，默认是 [风洞工作台](http://127.0.0.1:5173/?camera=iso#workbench)。看到赛车模型和实时遥测后，在「工况参数」中调整风速，检查「总下压力」随之更新。「恢复基准」可以重新载入当前车型的初始工况。相机、套件和快照的具体操作见[工作台操作手册](user-guide.md)。

关闭浏览器只会关闭页面。在终端 A 按 `Ctrl+C` 则会停止前端服务。之后回到项目根目录再次运行 `pnpm dev` 即可恢复访问。要固定端口，让占用冲突直接显示在终端，可使用以下命令代替 `pnpm dev`。

```sh
pnpm dev --port 5173 --strictPort
```

**构建发布文件。** 下面两条命令先执行类型检查，再构建并预览 `dist/`。预览地址以终端显示为准，通常是 4173 端口。浏览器按来源保存快照；若要继续查看在 5173 上保存的快照，请使用原浏览器及原地址。

```sh
pnpm build
pnpm preview
```

## 3. 启动本机 OpenFOAM

另开终端 B，进入同一项目目录。启动 Docker 后执行以下命令。首次构建需要下载 Debian 镜像和 OpenFOAM、VTK 等软件包。

```sh
docker info
docker compose version
docker compose up -d --build --wait
docker compose ps
```

在 `sh` 环境下，`pnpm cfd:up` 是项目提供的启动入口。已有项目专用 Colima 环境的 macOS 用户也可以使用这条命令。普通 Docker 安装直接使用上面那组 Compose 命令即可。

**升级已有安装。** 等正在计算的作业完成，在仓库根目录更新源码并执行 `pnpm install --frozen-lockfile`。再次运行 `docker compose up -d --build --wait` 或原先使用的 `pnpm cfd:up`，让网关加载新版诊断代码。沿用同一 Docker context 和 `aerolab-cases` 卷即可查阅历史记录。开发前端使用 `pnpm dev` 启动，使用构建预览时先重新运行 `pnpm build`。

**连通性检查。** 用浏览器打开[后端健康检查](http://127.0.0.1:8042/api/v1/health)。应返回含 `"engine":"openfoam"`、`"release":"v1912"` 和 `"ready":true` 的 JSON。再打开[通过前端访问的同一接口](http://127.0.0.1:5173/api/v1/health)，应看到相同内容。如果前端使用了其他端口，请在第二个地址替换 5173。

| 入口 | 用途 |
| --- | --- |
| 127.0.0.1:5173 | Vite 开发工作台，默认仅供本机访问 |
| 127.0.0.1:8042 | Docker 映射出的本机 OpenFOAM HTTP API |
| 工作台同源的 `/api/v1` | 本机求解面板的请求路径。开发服务和本机构建预览都将它代理到 8042 |

Compose 启动后可以关闭终端 B，容器仍在后台运行。单独部署 `dist/` 可提供模型预览与本地遥测；要在该部署使用本机求解面板，还需要在其同一来源提供 `/api/v1`。仓库中的 Docker 网关按本机使用设计，无用户鉴权。公开 GitHub 仓库只分发源码，读者需在自己的机器启动服务。

## 4. 从提交到检查求解场

1. **固定输入。** 首次验证可以使用默认车型和工况，保留 200 km/h 风速。在「套件装配」确认实际装车的部件。提交时导出当前装配几何、车轮分区、工况及边界条件。之后继续编辑会得到新的本地估算，已经提交的作业仍使用提交时的输入。
2. **提交试算。** 在工作台的「OpenFOAM · 本机 Docker」区选择网格档位「粗略」，将「迭代上限」设为 40，点击「提交 OpenFOAM」。窄屏先打开「求解作业」检查面板。界面支持粗略、标准、精细三档网格和 40、80、200、500、1500 步上限。40 步适合确认链路；定量比较还需检查收敛和网格敏感性。
3. **看网格和残差。** 展开作业行。后端先用 `blockMesh` 建立背景网格，再经 `snappyHexMesh` 细化、贴合表面，使用 `checkMesh` 核查拓扑和质量。检查通过后显示实际体网格单元数。随后运行 `potentialFoam` 初始化并用 `simpleFoam` 求解。进入迭代后可在「方程残差」和「气动系数」之间切换；网格生成期间没有迭代样本是正常现象。
4. **判断停止原因。** 阅读「结果就绪」旁的文字。「满足 SIMPLE 残差阈值」和「达到迭代上限，未收敛」都可能产出可视化文件。解读载荷前同时查看方程残差和 CL↓、CD 是否稳定。短算例达到上限时得到的是该迭代步的场。
5. **检查三维结果。** 点击「查看求解场」。此时色标对应作业壁面 Cp，流线沿最终速度场积分；场和几何使用同一份提交记录。切换「实体」返回可调模型。快照、实时遥测和 A/B 比较的来源是浏览器本地物理引擎。
6. **记录与复查。** 展开作业行复制完整的 32 位十六进制作业 ID。书签路径可用 `/?foamJob=JOB_ID&field=1#workbench`，将 `JOB_ID` 替换成真实 ID。链接在保存该作业的后端上有效。没有 ID 参数时工作台读取该服务的最近作业。

本机适配器求解稳态不可压缩 RANS，使用 k–ω SST。零风速时壁面 Cp 没有定义，服务接受的来流需满足 Ma ≤ 0.30。浏览器里可调到的风速上限与此求解边界是两个独立条件。

## 5. 作业记录、停止与复核

Docker 命名卷 `aerolab-cases` 挂载在 `/data`。数据库 `jobs.sqlite` 保存状态和事件。每个作业的目录 `/data/JOB_ID/` 包含输入 `surface.stl`、`input.json`、原生算例、`log.*` 和成功导出的 `fields.json.gz`。浏览器快照另存于前端来源的 localStorage。清除网站数据会同时清除该来源的快照，Docker 卷中的算例有独立生命周期。

核查一项「结果就绪」的作业时，将命令中的 `JOB_ID` 替换为实际 ID。校验脚本对照保存的输入哈希、连续事件序号、原生气动系数和最终压力场，再输出单元数、迭代数、壁面三角形数、流线数和 Cp 范围。

```sh
docker compose exec -T openfoam python3 verify_case.py JOB_ID
```

若作业在生成最终场之前失败，先在「查看诊断依据」取得完整 ID 和日志文件名。下面以 `checkMesh` 为例，替换命令中的 `JOB_ID` 后查看该作业的原始日志。其他阶段使用报告给出的相应文件名。

```sh
docker compose exec -T openfoam tail -n 80 /data/JOB_ID/log.checkMesh
```

在 `sh` 环境下也可执行 `pnpm cfd:verify JOB_ID`。查看服务日志和停止后台服务分别使用以下命令。在日志界面按 `Ctrl+C` 即可退出日志跟踪。

```sh
docker compose logs --tail 100 -f openfoam
docker compose stop
```

请在所需作业完成后停止服务。`docker compose stop` 保留命名卷，之后用 `docker compose up -d --wait` 重新启动。后端重启后会重新调度仍在队列的作业；执行中被中断的作业会标为失败并提示重新提交。要保留历史，避免执行会删除卷的 `docker compose down -v`。有关实际 HTTP 接口、事件和返回文件格式，请参阅[本机适配器协议](cfd-api.md#本机-docker-适配器)。

## 6. 在终端复现实验

包管理器会为下列示例使用项目运行时。CLI 的默认基准为 **AL-01**；与浏览器对照数据时，请在界面选择相同车型和工况。

| 命令 | 输出 |
| --- | --- |
| `pnpm demo` | 整车遥测、套件受力和离地扫描表 |
| `pnpm demo --json` | 完整受力、效率和装拆增量 JSON |
| `pnpm demo --config` | 基准工况输入 JSON |
| `pnpm demo --heave` | 3 秒单自由度垂向响应 CSV |
| `pnpm demo --bench` | 预热后 2,000 组工况的运行时间统计 |
| `pnpm test` | 物理、协议与工作台测试 |
| `pnpm typecheck` | 共享代码与浏览器端 TypeScript 检查 |

要重放修改过的工况，先用 `pnpm demo --config` 取得 JSON，保存成 UTF-8 的 `setup.json`，在 `boundary.windKmh` 中写入希望测试的风速，再运行以下命令。在支持 UTF-8 输出重定向的 shell 中，也可以用 `pnpm exec node examples/run-tunnel.ts --config > setup.json` 直接生成文件。

```sh
pnpm exec node examples/run-tunnel.ts setup.json --json
```

开发者验证诊断修改时，先按第 3 节构建当前源码的镜像，再在同一 Docker context 运行以下命令。临时容器使用独立数据库，覆盖提交拒绝、历史错误回放、面集定位与求解日志数值解析。已有作业的持久化卷无需挂载。

```sh
docker run --rm --network none -e AEROLAB_DATA=/tmp/aerolab-tests aerolab-openfoam:local python3 -m unittest discover -v
```

## 7. 常见故障

| 现象 | 如何定位与处理 |
| --- | --- |
| 浏览器提示连接被拒绝 | 查看启动前端的终端。若服务已退出，回到根目录运行 `pnpm dev`，打开终端实际显示的 Local 地址。若提示端口已占用，核对地址或使用 `pnpm dev --port 5174`。端口变化会切换浏览器快照来源。 |
| 控件可见，车辆视口空白或提示 WebGL 2 | 使用支持 WebGL 2 的浏览器，开启图形硬件加速后重新启动浏览器，并检查显卡驱动。先确认默认「实体」模式能显示模型。 |
| 工作台提示「作业状态读取失败」或「未能确认提交结果」 | 先检查 8042 的健康接口。它失败时运行 `docker compose ps` 和 `docker compose logs --tail 100 openfoam`。若 8042 正常但前端的健康接口失败，核实 Vite 地址和端口。恢复连接后点可见的「重新读取作业」或刷新页面，核对最近作业后决定是否重新提交。 |
| `docker info` 失败或无法识别 `--wait` | 启动 Docker 引擎，确认终端连接到正确的 Docker context，并检查 Compose v2 是否支持 `up --wait`。Windows PowerShell 里没有 `sh` 时可直接使用本页的 `docker compose` 命令。 |
| 选中零风速无法提交，或服务报告马赫数超限 | 设置非零风速。若错误明确提示马赫数超过 0.30，降低来流速度再提交，声速取决于设定的气温。 |
| 作业排队、失败或达到迭代上限 | 本机单工作线程依次执行排队作业。若显示「作业失败诊断」，按提示核对出错阶段和原始日志。若结果就绪且提示达到迭代上限，先检查残差和载荷曲线，再决定是否增加迭代上限或调整网格。 |
| 快照或旧作业看似消失 | 快照须使用相同浏览器配置和来源，`localhost` 与 `127.0.0.1` 是不同来源。旧作业需连接到含对应 `aerolab-cases` 卷的 Docker 环境，再通过完整作业 ID 读取。 |
