![Motion Bench · 用同一组验收点，比较两版动作。](docs/brand/cover.png)

[Unlimited Design](https://github.com/unlimited-design)　/　[Studio](https://github.com/unlimited-design/unlimited-studio) · [Motion](https://github.com/unlimited-design/unlimited-motion) · **Bench**　　 [![Bench 测试](https://github.com/unlimited-design/motion-bench/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/unlimited-design/motion-bench/actions/workflows/ci.yml)

**Motion Bench** 帮你对照两段视频，检查动作有没有按要求完成。比如让园丁搬起花盆，评审要看他是否屈膝伸手、双手是否一直扶住盆沿、最后有没有站直并把花盆举到腰部。

[**快速开始 →**](#快速开始) · [对比两版成片](#对比两版成片) · [通用输入格式](#通用输入格式) · [发布前隐私检查](#发布前隐私检查)

## 快速开始

先用三个几何动画看懂报告。这个演示由本机合成两组短片，**使用预设分数**，无需 API Key，也不会调用生成模型或视觉裁判。

准备 Python 3.10 或更高版本和支持 `libx264` 的 FFmpeg。直接运行源码无需安装第三方 Python 包。

```bash
git clone https://github.com/unlimited-design/motion-bench.git
cd motion-bench
python -m agent_bench run --dataset motion40 --limit 3 --judge demo --out reports/quick-demo
```

打开 `reports/quick-demo/report.html`。第一题要求圆点向右移动、在中间停顿，再回到起点。下方是演示报告的第一题，右侧第二个验收点预设为未通过。**截图中的分数仅说明如何读报告。**

[![离线演示的第一题，左右为合成视频，下方列出三个验收点及预设判定](docs/brand/demo-report.webp)](docs/brand/demo-report.webp)

正常运行后，报告应显示 3 道已评题，目录中有 `results.json` 和 `videos/` 下的 6 个无声 MP4。保留视频目录，报告通过相对路径播放原片。

> 如果已经生成 MP4，但报告显示两侧均为 0 条解码成功，先检查 `ffmpeg -version`。本地验证中，FFmpeg 9.1 不识别采样器使用的 `-vsync`，换用 FFmpeg 7.1 后三题均通过解码。重新运行时请指定新的输出目录。

| 目标 | 选用的输入 | 是否联网 |
| --- | --- | --- |
| 熟悉流程 | `motion40` 几何题与 `--judge demo` | 离线，分数预设 |
| 比较真实版本 | `motion-scenes40`、两版成片与验收点 | 导出题库离线，视觉裁判接收题目和抽帧 |
| 复核已有评审 | [结构化评审结果](#复用已有评审结果)与验收标签 | 离线汇总 |

## 对比两版成片

可以用 [Unlimited Motion](https://github.com/unlimited-design/unlimited-motion) 的不同版本，或把其他视频系统作为基线。Bench 提供题库、采样和评审工具。请自行准备两侧视频，或接入[符合协议的生成服务](#http-生成两路视频并自动评审)。

### 1. 导出同一套测试题

推荐用 `motion-scenes40` 做版本回归：人物、动物、多物体、科普、绘本各 8 题，共 40 道原创纯文本任务、120 个验收点。每题要求生成一个 6 秒单镜头视频，附带难度和逐项运动标签（`check_tags`）。导出不联网，也不需要密钥：

```bash
python -m agent_bench export-dataset --dataset motion-scenes40 \
  --out reports/motion-scenes40.json
```

### 2. 准备两版成片并盲评

将每题的 `prompt` 分别交给两个版本的 Unlimited Motion，保持生成条件一致。内置题目的 `prompt` 已写明三个动作要求，不另传 `checks` 和 `check_tags` 字段。按题目 ID 保存 MP4，例如新版放在 `data/current/HUM-01.mp4`，旧版放在 `data/previous/HUM-01.mp4`。本地模式下 `--model` 和 `--baseline` 仅是报告标签，不会启动生成器。

配置视觉裁判的 API 地址 `MOTION_BENCH_JUDGE_URL`、模型名 `MOTION_BENCH_JUDGE_MODEL` 和密钥 `MOTION_BENCH_API_KEY`。**评审会将题目、验收点和两侧视频抽帧发送到指定裁判服务，可能产生费用。** 确认允许外发后运行：

```bash
python -m agent_bench run --dataset motion-scenes40 --limit 40 \
  --model unlimited-motion-current --baseline unlimited-motion-previous \
  --candidate-dir data/current --baseline-dir data/previous \
  --judge openai-compatible --judge-url "$MOTION_BENCH_JUDGE_URL" \
  --judge-model "$MOTION_BENCH_JUDGE_MODEL" --out reports/version-comparison
```

### 3. 查看新版改进和退步

打开 `reports/version-comparison/report.html`，并排查看两版视频和逐项证据。先看成功出片数和已评审题数，再看 **GSB（以新版为准）**：新版通过的验收点更多记 G，相同记 S，更少记 B。缺片、坏片或任一侧有未判项的题目不计胜负。报告引用原片，请保留两个视频目录。

用 `results.json` 按场景、难度或动作维度分析差异。例如只看人物动作，检查新版的肢体姿态、接触和时序表现：

```bash
python -m agent_bench motion-report reports/version-comparison/results.json --track human_motion
```

## 其他运行方式

从源码安装：`python -m pip install .`，可使用 `agent-bench` 和 `motion-bench` 命令。无需安装即可 `python -m agent_bench run --help`。默认输出到 Git 忽略的 `reports/motion-bench/`；每次请指定新目录。

演示题库 `motion40` 含 40 道几何物体运动题，每题三个验收点。安装后也可以运行 `motion-bench run --dataset motion40 --limit 3 --judge demo`。演示裁判不支持 `motion-scenes40`。

### HTTP 生成两路视频并自动评审

如果已将 Unlimited Motion 和基线系统接入同一个符合下方协议的生成服务，可以直接生成并评审。先通过安全方式在环境中配置 `MOTION_BENCH_GENERATOR_KEY` 和 `MOTION_BENCH_API_KEY`，不要把密钥填进命令或提交到仓库。将下面的示例 URL 和三个模型名替换为服务实际值；只有确认数据外发和费用后才运行。

```bash
export MOTION_BENCH_GENERATOR_URL='https://generator.example/v1/generate'
export MOTION_BENCH_JUDGE_URL='https://judge.example/v1'
export MOTION_BENCH_JUDGE_MODEL='your-vision-model'
python -m agent_bench run --dataset motion40 --limit 3 \
  --model unlimited-motion --baseline your-baseline \
  --generator-url "$MOTION_BENCH_GENERATOR_URL" --generator-key-env MOTION_BENCH_GENERATOR_KEY \
  --judge openai-compatible --judge-url "$MOTION_BENCH_JUDGE_URL" \
  --judge-model "$MOTION_BENCH_JUDGE_MODEL" --api-key-env MOTION_BENCH_API_KEY \
  --timeout 90 --report html --out reports/http-run
```

`--generator-url` 是完整 POST 地址，不是通用模型 API 前缀。每题每侧一次 Bearer 鉴权请求，JSON 为 `{"model":"该侧模型名","prompt":"任务文字","duration_seconds":6,"resolution":"400x300","audio":false}`。需要同步返回 `video/mp4` 字节或 `application/json` 的 `{"video_base64":"..."}`（响应体不超过 128 MiB），不支持异步任务、下载链接或返回代码。生成物在输出目录的 `videos/`。`--timeout` 单位秒，默认 90，适用于两种 HTTP 请求。

### 本地视频与视觉裁判

将两侧同名视频放入独立目录，例如 `motion-01.mp4`。配置上面的裁判地址、模型和 `MOTION_BENCH_API_KEY`。本模式不请求生成器，`--model` 与 `--baseline` 仅作系统标签。HTML 引用原片，须保留原目录；**会向裁判发送 JPEG 帧**。

```bash
python -m agent_bench run --model candidate --baseline baseline --dataset motion40 \
  --candidate-dir ./candidate-videos --baseline-dir ./baseline-videos \
  --judge openai-compatible --judge-url "$MOTION_BENCH_JUDGE_URL" --limit 40 \
  --report html --out reports/real-run
```

两种真实模式都需要裁判。默认 `--judge auto` 会读取上述 URL 环境变量，没有服务配置和本地输入时才演示。建议显式选模式。裁判使用 Bearer 鉴权，`POST {judge-url}/chat/completions`，请求含 model、temperature=0、JSON response format、题目、验收点和匿名 A/B 的 JPEG base64 帧。每侧默认最多 12 张，可用 `--max-frames 2..32` 调整，`--sampling adaptive|uniform` 默认 `adaptive`。实际结果需要人工复核。

抽帧限制和行为如下：

- 先用 ffmpeg 的低分辨率灰度预览读取整个视频流的真实 PTS，再在实际可解码帧中选时间点；均匀模式包含首尾，adaptive 会在帧差明显的短变动前后补点，再用时间锚点填满预算。时间戳按视频首帧归零，按时间升序写入请求、`runs[*].frame_timestamps` 和 HTML。
- 单次每侧最多 32 张 JPEG，默认 12 张；单视频响应不超过 128 MiB，最多解码 18,000 帧，ffmpeg 阶段 60 秒超时，图片缩放到最长边不超过 512 像素。短视频和静态片会降级到真实可用帧，不会复制帧；低帧率和 VFR 使用 PTS，不用平均 FPS 推算片尾。
- 只读取第一个视频流、丢弃音频和元数据，不把文件名、目录名或系统名放入裁判内容。A/B 标签随机平衡后才恢复候选与基线身份。帧会外发给裁判，因此真实模式有隐私、流量和视觉模型 token 费用；12 张/侧只是默认上限，32 张/侧费用约为默认的 2.67 倍，实际费用由图片尺寸、服务计费规则和失败重试决定。
- 离线演示和题库导出不联网。真实评审会调用配置的裁判服务，缺少场景视频时不会生成几何替代品。

响应 `choices[0].message.content` 必须是 JSON 字符串。`A`、`B` 各含 `checks` 和 `evidence` 字典，两个字典的键都必须是全部验收点原文，值分别为 `1`、`0` 或 `null` 和文字证据。随机平衡 A/B，按本地 `judge_label` 还原身份。仅当两片均已解码且两侧全部判定时，`run` 比较通过项数，候选多为 G，相等为 S，基线多为 B。这是规则换算，不是独立偏好票。含 `null` 保留部分判定；缺片、坏片、生成或评审异常记录 `invalid`，均不补胜负或平局。

### 报告与旧命令复用

**完整报告仅供本地复核**，包含模型标签、视频相对路径和裁判返回的文字证据。异常只记录预定义原因或 HTTP 状态码。需要分享时，在 `run` 命令中加上 `--redact-report` 并指定新输出目录。此选项将两侧改名为 `candidate` 和 `baseline`，从 HTML 和 JSON 去掉视频引用及文字证据，保留题目、时间戳、耗时和评分。它不会更改旧报告、对视频打码或阻止真实模式向服务发送数据。分享前仍需核对结果是否获准公开，不要分享整个输出目录。

默认生成 `report.html` 和 `results.json`，`--report json` 省略 HTML。报告并列两侧的解码数、有效运行数、任务通过数、已判验收得分和逐题视频证据；按阶段与原因汇总异常（`failure_reasons`），另按题级主维度统计明确未通过项。耗时为单侧开始至完成视频核验，不含裁判。进程正常结束不等于所有题成功，需检查失败和 GSB 覆盖率。

```bash
python -m agent_bench summarize reports/quick-demo/results.json
python -m agent_bench motion-report reports/quick-demo/results.json
```

这里不加 `--video`。`motion-scenes40` 的运行结果已携带题库标签，直接运行 `motion-report` 即可；其他通用输入如需逐项维度统计，先用 `motion-template` 制作并人工填写标签，再给 `motion-report` 传 `--rubric`。

## 复用已有评审结果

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
2. **记录真实结果。** 用程序核验产物或最终状态；从独立审计或执行日志记录策略检查。`success` 不等于任务通过。旧统计命令不执行 Agent、不调用裁判。
3. **独立判质量。** 主观质量使用固定验收点，并对 A/B 输出隐藏系统身份、随机交换左右。恢复候选／基线身份后，再录入 `G`（候选胜）、`S`（平）、`B`（基线胜）。旧统计命令只汇总已有 GSB，不以 rubric 分数补判；`run` 的规则见上文。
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

## 合成示例怎么读

`examples/motion-demo.json` 和 `examples/motion-rubric.json` 用于解释统计口径，不代表真实模型能力。

| 观察项 | 候选版本 | 基线版本 |
| --- | ---: | ---: |
| 成功出片 / 计划运行 | 2 / 3 | 3 / 3 |
| 已确认通过 / 计划运行 | 1 / 3 | 1 / 3 |
| 未能判定的任务 | 1 | 0 |
| 已通过验收点 / 已判定验收点 | 3 / 3 | 3 / 5 |

三组任务里，两组都有可核验的视频，只有一组完成了盲评。这一组由候选版本胜出，**盲评覆盖率为 1/3**，不能据此推断候选版本在全部任务上占优。

## 本地自测

媒体测试需要 `ffmpeg`、`libx264` 和 `ffprobe`。测试中的生成和评审服务只监听 `127.0.0.1` 随机端口，使用合成素材和假密钥，不评估模型质量。

```bash
python -m agent_bench motion-report examples/motion-demo.json --rubric examples/motion-rubric.json
python -m unittest discover -s tests -v
```

## 发布前隐私检查

- 将此目录作为仓库根目录；`.github/workflows/ci.yml` 会在 push 和 pull request 上运行测试及公开示例。
- 只提交代码、文档、合成示例和测试。真实样本、结果、媒体和密钥留在本地。自动生成的标签模板包含原验收文字，也留在被忽略的本地目录；提交前核对暂存清单。
- 项目采用 [MIT License](LICENSE)；对外发布前请确认版权署名 `Motion Bench contributors` 符合实际归属。

用干净的源码包初始化新仓库，不要直接压缩工作目录或复制 `.git`。在新仓库配置好希望公开的署名及 GitHub 提供的 `noreply` 邮箱后，替换下方示例署名，提交前执行：

```bash
python -m agent_bench check-identity --public-name "PublicAlias"
git diff --cached --stat
```

`check-identity` 只读检查当前 Git 作者与提交者的署名是否符合预期、邮箱是否一致且符合 GitHub 隐私邮箱格式。它不修改配置，不校验账号所有权，不是自动提交钩子，也不检查历史。隐私邮箱仍可关联公开账号。检查失败时先不要提交；确认暂存清单和内容均可公开后再发布。
