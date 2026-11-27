# MyPCBench 数据构造管线

从 MyPCBench 的任务元数据、已保存 rollout 和少量固定 VM 实验中，抽取带证据来源的候选图，用于设计新的桌面操作任务。**目前产出的是图和 4 个待验证的任务蓝图，还没有实现通用随机游走造题器，也没有把蓝图加入正式 benchmark。**

目标仓库：[cua-datapipe](https://github.com/Drifting12345/cua-datapipe)。以下统计对应当前 `output/evidence_graph.json`，会随输入批次和评分结果变化。

## 现在有哪些节点

| 层 | 节点类型 / 数量 | 例子 | 作用 |
| --- | ---: | --- | --- |
| 环境 | `app` / 24 | `app:hoolimail` | 标记操作所属应用、跨应用意图和 VM 中需要可用的应用；不是一条操作步骤。 |
| 操作 | `api_operation` / 238 | `api:hoolimail:POST:/api/drafts` | 从轨迹中的显式 localhost API 调用归一化得到；主要用于推断读写和对象关系。实际做题仍须走桌面 UI。 |
| 操作 | `gui_semantic_operation` / 50 | `gui:hoolimail:open_drafts_folder`、`gui:hoolimail:create_draft` | 从 GUI 动作模式、点击前后截图人工复核或固定 VM 状态检查得到；每个节点保留自己的证据等级。 |
| 对象 | `entity_type` / 23 | `entity:hoolimail:drafts` | 表示被读取或修改的对象**类型**；不含具体草稿、邮件 ID 或内容。 |

四类节点共 **335** 个。任务指令暂未建成独立节点；13 条人工审阅的跨应用任务意图，以应用间的边表示。`output/graph.json` 只含应用和 API 两类节点；完整三层视图见 `output/evidence_graph.json`。GUI 的 50 个节点中，17 个仅有导航动作模式、32 个有截图复核、1 个有固定 VM 状态验证；因此不能把所有 GUI 节点视为同等可靠。

GUI 节点覆盖 18 个应用，其中 17 个 `open_app_page` 表示观察到的导航尝试。其余 33 个操作如下；这是一份**已标注节点清单，不是完整应用功能表**，尤其 `send_*`、`submit_*` 等名字不等于持久状态已验证。完整的 238 个 API 操作和 23 个对象类型 ID 可直接在 [`output/evidence_graph.json`](output/evidence_graph.json) 的 `nodes` 数组中按 `kind` 查找。

| 应用 | 除 `open_app_page` 外的 GUI 操作 ID 后缀 |
| --- | --- |
| Cheskepdia | `open_booking`, `open_trips_page` |
| Dinoco Airlines | `confirm_reservation_cancellation`, `issue_boarding_pass` |
| HangryDash | `open_orders_page` |
| HooliCalendar | `open_delete_event_confirmation`, `open_event_form` |
| HooliChat | `open_chat_search`, `send_chat_message` |
| HooliMail | `close_draft_window`, `create_draft`, `open_compose_window`, `open_draft`, `open_drafts_folder`, `return_to_search_results` |
| HooliShop | `confirm_order`, `open_checkout_review`, `set_review_rating` |
| HooliWork | `send_channel_message` |
| Kwik-E-Mart | `open_cart_drawer`, `run_product_search` |
| LibreOffice Writer | `focus_save_as_filename`, `insert_document_text`, `open_save_as_dialog`, `save_document` |
| OddsMarket | `open_markets_page`, `open_portfolio_page`, `open_watchlist_page` |
| SprintBoard | `open_board_view`, `open_cycles_page`, `select_project_board`, `submit_issue_changes` |
| TableFind | `open_saved_lists` |

```mermaid
flowchart TB
  subgraph ENV[环境层]
    A["app:hoolimail"]
  end
  subgraph OPS[操作层]
    G1["gui:hoolimail:open_drafts_folder"]
    G2["gui:hoolimail:create_draft"]
    P["api:hoolimail:POST:/api/drafts"]
    R["api:hoolimail:GET:/api/drafts"]
  end
  subgraph OBJ[对象层]
    D["entity:hoolimail:drafts"]
  end
  A -->|contains_operation| G1
  A -->|contains_operation| G2
  A -->|contains_operation| P
  A -->|contains_operation| R
  G1 -->|views_object_type · 截图复核| D
  G2 -->|creates_object_type · 固定 VM 验证| D
  R -->|reads_object_type · 结构化响应| D
  P -.->|write_then_read_candidate · 轨迹启发式| R
```

图中 `POST → GET` 只说明轨迹里观察到“写后读”的候选关系；HooliMail 草稿的固定 VM 试验另有 `pilot_state_change_verified` 边。`app → app` 的 `task_cooccurrence` 只表示同题提及两个应用，`source_to_artifact` 等意图边只来自题目文字；两者都不能直接当成执行依赖。GUI 操作之间的 `gui_sequence_observed` 也只记录先后顺序。所有 630 条边都有 `evidence_layer`，构题时需按证据级别筛选。

## 计划怎样游走造题

主游走空间是**操作与对象**，应用节点提供环境约束。先抽取一个可检查的目标状态或答案，再从满足约束的候选边中随机选择可能实现它的操作；遇到需要多个对象的操作，分叉寻找输入，再合成有向无环的任务步骤图。候选采样可按证据等级和观察次数加权，但频次本身不能证明因果关系；权重方案仍待实现和校准。API 边帮助提出候选依赖，最终执行路径必须映射到 GUI 并在同一固定 VM 镜像中验证。

```mermaid
flowchart LR
  S["起点：目标对象及目标状态<br/>例如新增未发送草稿"] --> W["反向随机选候选操作<br/>核对证据与前置条件"]
  W --> I{需要哪些输入对象？}
  I -->|输入 A| RA["寻找读取/创建 A 的操作"]
  I -->|输入 B| RB["寻找读取/创建 B 的操作"]
  RA --> J["合并为操作依赖图"]
  RB --> J
  I -->|无额外输入| J
  J --> M["映射为可执行 GUI 步骤<br/>检查应用与镜像可达性"]
  M --> P["固定镜像：填具体参数<br/>记录初始状态"]
  P --> V["干净 CoW VM：桌面执行<br/>截图与只读状态检查"]
  V --> Q{前置条件、效果和评分点都成立？}
  Q -->|是| T["输出题目、rubric、来源和复现证据"]
  Q -->|否| X["拒绝候选或回溯换路径"]
```

以草稿题为例：目标是 `drafts` 中新增一封指定内容的未发送草稿；候选路径包含 GUI 打开写信窗口、填写、保存、打开草稿箱；API 的 `POST /api/drafts → GET /api/drafts` 提示可检查的对象变化。固定 VM 试验通过桌面完成创建，再用只读接口核对草稿增加、内容匹配且已发送邮件未增加，12 项检查通过。这个例子证明该镜像上的一条路径可行，**不代表任意主题、收件人或镜像都已验证**。

跨应用任务也按对象依赖分叉并合并，例如“读取日历事件 → 写邮件引用事件”。当前跨应用边仅有题目意图、没有通过保守对象字段复用规则的跨应用数据流；因此此类路径仍是探索候选，必须补 GUI 可达性和固定 VM 前后状态证据。建议的停止条件是：每个操作有明确输入和输出、所有应用在同一镜像可用、对象参数能从该镜像实例化、评分点能从状态或可见结果独立核对。游走长度与应用数应在实现时作为可配置限制，而不是靠无约束随机跳边。

**实现边界：** `construct_candidates.py` 目前只用预设模板及同应用观察边生成 4 个未验证蓝图；上图的反向搜索、分叉合并、GUI/API 效果映射、跨应用路径验收和自动回溯均是下一阶段计划。

## 产物与复现

| 文件 | 内容 |
| --- | --- |
| `output/graph.json` | 应用、API 操作及轨迹启发式关系。 |
| `output/object_graph.json` | 结构化 JSON 对象类型、字段复用和目标对象证据。 |
| `output/gui_graph.json`、`output/gui_report.md` | GUI 语义操作、截图复核和证据等级。 |
| `output/intent_graph.json` | 13 条人工审阅的跨应用任务意图。 |
| `output/evidence_graph.json` | 335 节点、630 边的统一证据视图。 |
| `output/candidates.json` | 4 个仍需固定状态和 VM 回放的任务蓝图。 |
| `pilot/README.md` | HooliMail 草稿的固定镜像试验与复核方法。 |

从仓库根目录运行下面的命令。完整重建需要本地 `tasks/final/` 与 `results/` 输入；GitHub 上若不提供这些 rollout，现有 JSON 仍可用来查看图。单元测试使用 `examples/intent_task_apps.json` 中提取的 13 条最小任务元数据，可以在只下载本目录时运行；它不替代完整构图输入。截图 OCR 需要 Tesseract 英语模型，具体安装和选择方式见后文。

```bash
python3 datapipeline/build_graph.py
python3 datapipeline/build_object_graph.py
python3 datapipeline/build_intent_graph.py
python3 datapipeline/state_snapshots.py pilot
python3 datapipeline/cluster_gui_clicks.py
python3 datapipeline/build_gui_graph.py
python3 datapipeline/assemble_evidence_graph.py
python3 datapipeline/construct_candidates.py
python3 -m unittest discover -s datapipeline -p 'test_*.py'
```

公开仓库中不要提交真实 API Key、`memory.md`、原始 VM 快照或未脱敏的运行轨迹。现有 `pilot/after_state.json` 含试验草稿的地址和正文，上传前请按仓库公开范围决定是否保留；`output/` 中的统计与证据文件不含原始 API 响应值，但仍建议复核生成文件。当前工作区的 Git `origin` 指向 MyPCBench 原仓库，目标地址需在上传时明确指定。

## 方法与证据细节

The sections below document the extraction rules and current limitations in more detail.

This directory extracts a **candidate graph** from saved MyPCBench rollouts.
It follows AutomationBench's idea of using observed trajectories to propose
operations and relations, but preserves the distinction between evidence and
verified dependencies. It can generate task blueprints, but does not publish
new benchmark tasks without state grounding and VM replay.

A one-task HooliMail desktop/state pilot is documented in
[`pilot/README.md`](pilot/README.md).

### Input selection

The default run reads `tasks/final/all_tasks_with_grading.json` and discovers
result batches with 184 `messages.json` files under `results/`. For each batch,
it uses the newest `judge-*/scores.json` by file modification time and keeps
episodes with score 1.0. The exact selected score path and its SHA-256 appear
in the output, so a later re-score cannot silently masquerade as the same
input. `--result-dir` can be repeated to select runs explicitly; `--min-score`
changes the task-level score threshold. For a pilot, for example:

```bash
python3 datapipeline/build_graph.py \
  --result-dir results/full-kimik3-max-tensoris-20261120 \
  --output /tmp/mypcbench-graph-pilot
```

Outputs are `datapipeline/output/graph.json`, `report.md`, and
`app_data_flow.dot`; if Graphviz `dot` is installed, a PNG preview is also
rendered. `construct_candidates.py` writes `candidates.json`, containing
instruction templates, slots to fill from a pinned VM state, source edges,
expected postconditions, and a replay plan. Each candidate is explicitly
marked unverified. The graph JSON contains
two levels of nodes:

| Node | Source | Meaning |
| --- | --- | --- |
| `app:*` | `apps_involved` in task metadata | An application expected for a task |
| `api:*` | Explicit localhost `/api/...` or `/graphql` call in a bash tool input | A normalized HTTP operation |

The assembled graph also includes `gui:*` nodes from `gui_graph.json`. This
separate layer reads `traj.jsonl` from the same score-selected episodes:

- Automatic `open_app_page` nodes require a literal desktop sequence: focus
  the browser address bar, type a known localhost app URL, then press Enter.
  This records a navigation attempt, not proof that the page loaded.
- `gui_annotations.json` records screenshot-reviewed UI transitions. Each
  annotation pins the exact action and resulting screenshot hash. These show
  visible changes such as opening a draft or displaying a sent message; they
  do not prove durable application state.
- `cluster_gui_clicks.py` pairs pre-click and post-click screenshots from the
  same scored trajectories. It groups nearby click coordinates only when the
  pre-click page and control crops look similar. When Tesseract is available,
  it reads the browser address bar or LibreOffice window title for frequent
  groups without an app hint and splits groups with different applications.
  The result, `output/gui_click_clusters.json`, is a **review queue**, not a
  list of verified operations. `gui_cluster_reviews.json` pins the first and
  last manually reviewed examples in each labelled group with both screenshot
  hashes. Only those reviewed pairs contribute semantic observations; the
  other group members remain candidates.
- `gui:hoolimail:create_draft` comes from the separate pinned-VM pilot, where
  desktop actions were followed by 12 read-only state checks. The image hash
  and evidence layer are kept on its object edge.

The current score-selected trajectories contain 7,903 simple `pyautogui.*`
actions, including 3,683 coordinate clicks. The click pipeline pairs 3,622
clicks with before/after screenshots and leaves 61 without a valid pair or
image position. The current OCR pass read 841 screenshots, classified 811
clicks in previously unknown-app groups, and split 27 mixed-app clusters.
It produced 2,054 candidate clusters and manually reviewed 50 pairs from 25
clusters. The GUI graph now contains 50 semantic operation nodes, including
the pre-existing pinned-VM draft node. It keeps
candidate counts separate from reviewed semantic evidence. Complex Qwen action
code and many low-frequency clicks remain unclassified. These counts are not
a complete GUI operation catalog. State-changing GUI operations need VM state
verification before becoming executable task steps.

The OCR pass requires a Tesseract English installation. On this development
machine, the packages were unpacked only under `/tmp/mypc-tesseract`; rerun
with `--ocr-binary /tmp/mypc-tesseract/usr/bin/tesseract`. On another machine,
install `tesseract-ocr` and `tesseract-ocr-eng` so the default command finds
the executable. The reviewed source hash prevents a non-OCR regrouping from
silently replacing the reviewed manifest.

Edges have five distinct relations:

| Relation | Meaning |
| --- | --- |
| `task_cooccurrence` | Two apps are listed for the same task; **not** a dependency |
| `contains_operation` | An API operation belongs to one app |
| `data_reuse_inferred` | An opaque value returned by one single-operation tool call appears in a later HTTP request, after excluding values already supplied by the task or the source call |
| `app_data_flow_inferred` | Directional cross-app projection of operation-level data reuse; still inferred |
| `write_then_read_candidate` | A write call with a non-error tool result is followed by a read of the same normalized route; HTTP success and state change have **not** been verified |

The graph stores counts and task/run IDs, but **no raw shell commands, response
text, matching values, screenshots, cookies, or credentials**. Only explicit
local API URLs are parsed. Dynamic URL segments are replaced by `{id}`. A
multi-command shell call yields operation nodes, but its combined result is
not assigned to one of them. Qwen's archived text-format tool calls yield
nodes, but usually no response-based relations because structured tool results
were not saved in `messages.json`.

## Object-level evidence

`build_object_graph.py` adds an independent, more conservative evidence layer.
It exports `object_graph.json`, `object_evidence.jsonl`, and `object_report.md`.
Within each selected episode, complete JSON returned by a **single** local API
call can create an anonymous object instance. A later request can be linked to
a field of that object when it uses the same value, the value was not supplied
by the task or a background account variable, and the source object is
unambiguous. Read observations, write responses, and requests targeting a
previously seen object ID are labelled separately. The episode file contains
call indexes and field names for auditing, but no raw values or IDs.

The current 320 selected rollouts contain 1,809 explicit API calls, but only
49 attributable complete JSON responses. They yield 123 episode-scoped object
instances and 12 field reuses within HooliCalendar, HooliMail and SprintBoard. No cross-app field
transfer or complete before/after chain of direct, untransformed `curl` reads
meets the conservative rules.
This is a **coverage limitation of the archived trajectories and parser**,
not a claim that multi-app tasks lack dependencies. GUI actions and screenshots
remain outside this layer; a judge score of 1.0 is still task-level evidence.

## Pinned-VM state snapshots

`state_snapshots.py` provides a repeatable read-only capture and comparison
path for future candidates. Create a manifest such as
[`examples/snapshot_manifest.json`](examples/snapshot_manifest.json), then run
the following **inside the VM** (or wherever its localhost app APIs are
reachable), using the same pinned image and endpoint manifest for both captures:

```bash
python3 datapipeline/state_snapshots.py capture \
  --manifest datapipeline/examples/snapshot_manifest.json \
  --image-sha256 <PINNED_IMAGE_SHA256> --output /tmp/mypc-before.json
# Perform the candidate task through the desktop UI.
python3 datapipeline/state_snapshots.py capture \
  --manifest datapipeline/examples/snapshot_manifest.json \
  --image-sha256 <PINNED_IMAGE_SHA256> --output /tmp/mypc-after.json
python3 datapipeline/state_snapshots.py compare \
  --before /tmp/mypc-before.json --after /tmp/mypc-after.json \
  --output datapipeline/output/state_diff.json
```

The capture is GET-only and accepts only localhost APIs for known apps. The
raw snapshots contain application data and are written with mode `0600`; keep
them outside the repository. The diff includes only counts, changed field
names and anonymous object references. It refuses mismatched image hashes,
endpoint sets, incomplete collections and duplicate or missing object IDs;
identified single-object responses are also supported.
The image hash is supplied by the caller and must be independently checked.
If an endpoint requires a session, pass `--headers-file /tmp/headers.json`
with a private JSON map from endpoint name to HTTP headers; those headers are
used for the request and are never written into the snapshot or diff.
A state diff shows what changed; task causality still requires a clean VM and
controlled execution.

The existing HooliMail desktop pilot has 12 passing state checks on one pinned
image. `state_snapshots.py pilot` exports its value-free evidence to
`output/pilot_state_evidence.json`; it does not turn the new task into a
canonical benchmark item or prove other images behave the same way.

The new GUI send/save VM probe is recorded in `output/gui_vm_probe.json`. On
2026-11-27, the Sandbox API responded but rejected a fresh 4-CPU KVM Sandbox
with `QUOTA_EXCEEDED` (4604/4604 project CPUs used). No new VM was booted and
no new send or SprintBoard save state is claimed. The pinned HooliMail draft
pilot remains the sole VM-verified GUI state transition.

## Cross-app task intent

`requested_relations.json` contains 13 hand-reviewed examples where the
canonical instruction explicitly requests a cross-app step. Running
`build_intent_graph.py` validates each pair against task metadata and writes
`output/intent_graph.json`. Its edges distinguish source-to-artifact transfer,
messaging, expected notification, schedule notification and cross-reference.
Every edge is labelled `task_instruction_only`: it says what the task asks,
not what a rollout achieved or what a VM state diff proved. This layer can
seed annotation of more multi-app tasks without inflating the observed
cross-app field-flow count, which remains zero.

`assemble_evidence_graph.py` writes `output/evidence_graph.json` as one view
with explicit `evidence_layer` on every edge. It includes the original app
and API graph, structured object-type edges, task-intent annotations and the
one pinned-VM pilot transition. These layers must not be treated as equivalent
proof when constructing new tasks.

The current conservative run has **zero cross-app data-flow edges**. The
blueprint constructor therefore uses only observed single-app operation
relations. App co-occurrence alone is not an ordering rule, so it cannot
justify composing a cross-app workflow. Earlier apparent cross-app links
mostly arose from common account identifiers or unrelated commands in the
same shell step; those are now excluded.

## What is still needed to create tasks

The existing benchmark measures desktop interaction, so a graph over internal
APIs cannot by itself show that a task is feasible through the user interface.
Only reviewed GUI click pairs become semantic observations here. The next
stage should pin a qcow2 image, extract concrete before/after app state in a fresh VM, generate
an instruction and rubric from a coherent subgraph, execute it from a clean
overlay, and compare the resulting state. Existing LLM judge scores identify
promising source trajectories but do not verify each step or the new task.
