# Motion Bench

面向代码生视频和图生视频的离线运动评测工具。评的是实际成片：能否生成可播放视频、动作有没有做对、两路谁更好、生成花了多久。支持独立盲评、逐验收点的运动维度统计，以及按轨道、难度和输入类型拆分。Python 3.10+，运行时无第三方依赖。

## 快速开始

在仓库根目录运行：

```bash
python -m agent_bench motion-report examples/motion-demo.json --rubric examples/motion-rubric.json
python -m unittest discover -s tests -v
```

可选安装：`python -m pip install .`，安装后可使用 `agent-bench` 命令。各子命令支持 `-o PATH`，默认输出到终端，且不会覆盖已有文件。

## 评测自己的视频

把已核验、已评审的双视频报表放到本地 `data/`。`data/` 和 `reports/` 需预先创建，均被 Git 忽略。

```bash
python -m agent_bench motion-template --video data/comparison.json -o data/motion-rubric.local.json
# 按下表给模板里的验收点填写标签；不确定时保留 []。
python -m agent_bench motion-report --video data/comparison.json \
  --rubric data/motion-rubric.local.json -o reports/motion-summary.json
```

不加 `--rubric` 也能看出片率、分组、GSB 和耗时，但动作维度会显示为未标注。只想看动作样本时，可重复指定 `--track human_motion --track animal_motion --track object_motion`，排除科普与绘本。视频适配器用样本 ID 前缀 `HUM`、`ANI`、`OBJ`、`SCI`、`PIC` 区分这五类，其他 ID 为 `unspecified`；通用规范化输入可以自行填 `track`。

`motion-report --video` 默认取双方同轮盲评，使用 `ours.rubric`、`blind_reference.rubric` 与 `blind_gsb`。没有盲评的样本仍统计技术出片，质量评审留空。若要复现旧报表，显式传 `--review-mode fixed`（基线为 `gpt_rubric`，胜负为 `gsb`）。旧命令 `import-video` 仍默认使用 `fixed`，并支持 `--review-mode blind`。同一份报告不混用两种评审。

适配器沿用报表的成片核验与评审结论，不下载或重新验证视频，不复制 Query、图片、视频路径或评审证据。带 `rerun_status` 的记录以本轮为准，网页回填的旧片不算成功。作业耗时和「模型＋成功渲染」分开统计。

### Motion 验收标签

| 标签 | 看什么 |
| --- | --- |
| `articulation` | 骨骼、四肢、步态与姿势变化，而非整体平移 |
| `trajectory` | 位移方向、路径、旋转、停在目标位置 |
| `timing` | 动作顺序、节奏、同步、何时启动或停止 |
| `contact_physics` | 接触、碰撞、附着、重力与反弹 |
| `object_coordination` | 多物体分别运动，且需要固定的物体不动 |
| `spatial_continuity` | 遮挡、前后景、无穿模、目标不瞬移 |
| `identity_consistency` | 主体、服饰、物体数量与外观一致 |
| `camera` | 跟拍方向、构图、镜头连续性 |
| `state_transition` | 动作触发的状态变化、变化前后对应 |
| `explanation` | 科普解释本身正确，单列，不冒充动作得分 |

一条验收点可适用多个标签；不同维度的分母可能重叠，不能相加作为总分。检查同一动作时，建议把「观察到的时刻、主体和结果」写入原评审记录；密集动作（触碰、落脚、交叉）要看相邻帧，而不是仅凭平均抽帧。看不清就标未判定。

`motion.dimensions` 同时给出单侧的已通过、未通过、未判、未产出可核验视频，以及同题、同验收点、同重复次数上两侧都已判定的配对差异。单侧通过率和配对差异都带覆盖率，**没出片不是动作失败，没评审也不是平局**。`all`、`groups` 和 `facets` 保留全量出片率、GSB、耗时和稳定性口径。

## 评估流程

1. **冻结任务和条件。** 提前约定环境、工具权限、预算与验收点。被测 Agent 只收到任务指令和实际可用工具，不收到隐藏验收点。
2. **记录真实结果。** 用程序核验产物或最终状态；从独立审计或执行日志记录策略检查。`success` 只说明产物已验证，不等于任务通过。指标所需的运行证据由调用方提供；本工具不会执行 Agent、调用裁判或读取原始执行轨迹。
3. **独立判质量。** 主观质量使用固定验收点，并对 A/B 输出隐藏系统身份、随机交换左右。恢复候选／基线身份后，再录入 `G`（候选胜）、`S`（平）、`B`（基线胜）。工具只汇总，不以 rubric 分数擅自补判 GSB。
4. **区分统计分母。** 成功率、任务验收、GSB 与策略违规率分别报告；未完成、不确定或缺少评审都不得悄悄变成负样本。重复试验使用固定次数，并明确哪些案例已完全判定。

## 通用输入格式

通用 `summarize` 仍可独立使用，完整示例见 [examples/demo.json](examples/demo.json)。Motion 也可直接读此格式（带标签的完整示例见 [examples/motion-demo.json](examples/motion-demo.json) 和 [examples/motion-rubric.json](examples/motion-rubric.json)）。顶层字段包括：

- `version: 1`、`systems`、`repetitions`：系统名列表和每题计划重复次数（1–1000）。缺失记录仍保留在预期分母内。
- `cases`：每题提供唯一 `id`、`checks`（非空且不重复的验收点名），可加 `group` 和 `require_policy_check`（默认 `false`）。Motion 拆分可额外填写 `track`、`difficulty`、`input_type`。
- `runs`：每条由 `case_id`、`system`、`repeat`（从 1 开始）唯一标识，`status` 为 `success`、`failed`、`timeout`、`invalid` 或 `pending`；不存在的记录为 `missing`。仅 `success` 可附 `checks`，值为 `true`、`false` 或 `null`（未判）。
- 运行记录可附 `policy: clear | violation | unknown`、`failure_stage`、`latency: {"seconds": 2.1, "basis": "start_to_artifact"}`、`tool_calls`、`cost_usd`。`basis` 应标识明确的起止边界。
- 比较时填写 `comparison: ["candidate", "baseline"]` 和 `reviews`（每条含 `case_id`、`repeat`、`verdict`）。只接受两路均为 `success` 的比较。

## 汇总读法

| 指标 | 统计口径 |
| --- | --- |
| 产物成功率 | `success` ÷ 全部计划运行 |
| 任务通过率 | 验收项全部通过且无已知违规 ÷ 全部计划运行。要求策略检查的任务还需 `policy: clear`。未判单列，部分覆盖时此比率是已确认下限 |
| 单项验收率 | 只看已验证产物，已通过项 ÷ 已判项；待判单列 |
| GSB | 只看已有明确胜负的可比对；同时报告可比对数、已评审数和全量覆盖率 |
| 重复稳定性 | 只用全部计划重复均已判定通过／未通过的案例，报告至少一次通过和每次通过，并单列案例覆盖 |
| 策略违规率 | 明确违规 ÷ 明确做过策略检查的记录；无策略检查不等同于无违规 |
| 耗时与成本 | 成功运行的耗时按 `basis` 报 P50 和最近秩 P95；仅同口径双侧记录进入配对性能统计。工具调用及成本按实际有记录的运行聚合 |

## 提交到 GitHub

- 将此目录作为仓库根目录；`.github/workflows/ci.yml` 会在 push 和 pull request 上运行测试及公开示例。
- 只提交代码、文档、合成示例和测试。真实样本、结果、媒体和密钥留在本地。自动生成的标签模板包含原验收文字，也留在被忽略的本地目录；提交前核对暂存清单。
- 若计划授权他人使用或修改，请由仓库所有者选定适合的许可证后再添加 `LICENSE`；本目录没有预设授权条款。

如果还没有本地仓库，可运行：

```bash
git init -b main
git add -- .gitignore .github pyproject.toml setup.cfg README.md agent_bench examples tests
git diff --cached --stat
git commit -m "Add offline agent evaluation toolkit"
```

在 GitHub 建立空仓库后，再用仓库的实际地址配置 `origin` 并执行 `git push -u origin main`。
