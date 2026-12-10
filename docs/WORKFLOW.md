# east/west 双头标定维护工作流（west 晚到场景）

本文件给出 `fixtures/sweep-first.jsonl`（east 两片 + west 第 0 片）与
`fixtures/sweep-return.jsonl`（west 第 1 片，迟到的最后一个运输片）分两次导入
**同一维护窗口** 的完整可运行流程，以及准备单（preparation order）的重试、
换窗、重启语义和可执行验证。

所有命令在仓库根目录 `/workspace` 执行，仅需 Python 3.11 标准库：

```sh
cd /workspace
export PYTHONPATH=src
```

`--layout` 与 `--state` 必须放在子命令之前；`--state` 是一个目录，内含
`shipments.sqlite`（上传台账）与 `registers.sqlite`（控制器寄存器、窗口、
写入记录和准备单）。

## 1. 采用的策略：`reserve-dual-write`（保留唯一写入给双头完整镜像）

east、west 共用一个控制器，每个维护窗口只允许把整镜像写一次。本工作流采用的
明确策略是：

1. 每导入一个文件就跑 `readiness`，按**物理地址** `(head, generation, part, slot)`
   核对当前代有效槽，而不是按运输编号或“收到过某片记录”计数。
2. east 先就绪、west 尚缺第 1 片时，**不提前写设备**：窗口的一次写入机会保留；
   设备仍保持出厂/活动基线增益（本次为 `east=2, west=3`，修订 0）。
3. 迟到的 `sweep-return.jsonl` 继续正常导入（上传始终接受、按运输编号幂等去重、
   整批事务回退语义不变）。
4. 两个输入齐备且无冲突后，用 `prepare` 生成**确实正确的完整标定准备单**
   （`scope=complete`，镜像固定为 `east=12, west=24`），再用
   `activate --prep <id>` 把这一个整镜像写一次。
5. 值班人员用 `device` / `readiness` 的 `delivery.state` 从设备读回分辨是否已兑现：
   `incomplete`（证据不齐）→ `ready-not-delivered`（完整标定已算好但设备未采用）
   → `delivered`（设备读回摘要与当前完整候选一致）；冲突时为 `conflict`。

另一条“先为 east 花掉写入”的取舍也被支持（见第 6 节，`prepare --scope active-patch`），
但它会耗尽本窗口的唯一机会，完整双头镜像必须等换窗后才能下装；本次 east-first
维护按上述保留策略交付。

## 2. 本次 east-first 维护的实际命令与结果

使用独立状态目录 `state/east-first`（已被 `.gitignore` 的 `state/` 覆盖）和窗口
`maint-east`：

```sh
# 2.1 开立维护窗口（控制器初始为出厂镜像 east=2 west=3，revision=0，未消耗写入）
#     本流程使用全新状态目录；重复演练时先清理（state/ 已被 gitignore）
rm -rf state/east-first
python3 -m gainbench --state state/east-first provision maint-east

# 2.2 第一次导入：east 两片齐备且各有一个有效槽；west 只有 part 0
python3 -m gainbench --state state/east-first load fixtures/sweep-first.jsonl
python3 -m gainbench --state state/east-first readiness
```

第一次导入后 `readiness` 的关键字段（实际输出）：

```json
{
  "window": "maint-east", "revision": 0, "spent": false,
  "device_gains": {"east": 2, "west": 3},
  "ready": false,
  "blockers": [{"head": "west", "status": "missing-fragments", "missing": [1],
                "reason": "part(s) without any current-generation valid slot: 1"}],
  "options": {
    "reserve_complete": {"available": false},
    "early_ready_heads": {"available": true, "gains": {"east": 12, "west": 3},
                          "digest": "a710066a903dec2b7776b562051dcb3a3f37d64dd081970a2c6c51901626a920"}
  },
  "delivery": {"state": "incomplete"}
}
```

east 的地址精确归并结果为 `(east,field-7,0,0)=(9,w1)`、
`(east,field-7,1,0)=(13,w3)`：加权 `(9·1+13·3)/(1+3)=48/4=12`（最近偶舍入，
在硬件范围 `[-64,64]` 内，2 个唯一有效槽满足 `min_live=2`）。注意每条记录里
`index=1` 的槽掩码为 0（负载是 `"ADC_OPEN"`/`null`），按关闭槽处理，不计样本和权重；
west 的 part 1 没有任何当前有效槽，因此不算已到。此时**不写设备**。

```sh
# 2.3 第二次导入：west 迟到的最后一个运输片（同一窗口、同一状态目录）
python3 -m gainbench --state state/east-first load fixtures/sweep-return.jsonl
python3 -m gainbench --state state/east-first readiness
```

第二次导入后两个头都就绪：west 为
`(west,field-7,0,0)=(18,w1)`、`(west,field-7,1,0)=(26,w3)`，
`(18+78)/4=24`。完整候选镜像：

```json
{"available": true, "gains": {"east": 12, "west": 24},
 "digest": "80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f",
 "checksum": "0f2a089b", "payload_bytes": 64}
```

`delivery.state` 为 `ready-not-delivered`，设备仍是出厂摘要
`532e2d4c…`（`east=2, west=3`，revision 0）。

```sh
# 2.4 制作“确实正确的标定准备单”：从当前地址精确归并结果重建完整 DPG1 镜像，
#     并把准备单绑定到准备时刻的窗口 maint-east 与活动基线修订 0；
#     --out 额外落一份镜像文件备查（准备单自身也保存镜像字节，重启后可直接下装）
python3 -m gainbench --state state/east-first prepare \
  --label dual-east-west --id sweep-dual-01 \
  --out state/east-first/dual.img

# 2.5 下装：脚本/值班员执行 activate；第一次返回新回执
python3 -m gainbench --state state/east-first activate --prep sweep-dual-01
```

首次下装返回（实际）：

```json
{
  "mode": "preparation", "replayed": false, "prep_id": "sweep-dual-01",
  "receipt": {"revision": 1, "window": "maint-east",
              "digest": "80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f",
              "label": "dual-east-west"},
  "device": {"window": "maint-east", "revision": 1, "spent": true,
             "gains": {"east": 12, "west": 24},
             "image_digest": "80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f"}
}
```

```sh
# 2.6 脚本重试同一张已消耗准备单（哪怕是新进程）：返回原回执，不再写设备
python3 -m gainbench --state state/east-first activate --prep sweep-dual-01

# 2.7 值班读回：设备已采用完整镜像；readiness 变为 delivered
python3 -m gainbench --state state/east-first device
python3 -m gainbench --state state/east-first readiness
python3 -m gainbench --state state/east-first windows
python3 -m gainbench --state state/east-first preparations
python3 -m gainbench --state state/east-first history
```

重试输出 `replayed: true` 且 `receipt` 与首次完全相同；`history`/`windows` 中
`maint-east` 只有 revision 1 一条写入。`readiness` 的 `delivery.state` 变为
`delivered`、`device_matches_candidate=true`。

### 本次 east-first 维护实际交付了什么

- 在窗口 `maint-east` 内**只实际写了一次整镜像**（revision 0 → 1，标签
  `dual-east-west`，摘要 `80d746f3…335f`，CRC `0f2a089b`）。
- 交付内容是**完整双头标定**：设备读回增益 `east=12、west=24`（保留既有权重、
  最近偶舍入、`[-64,64]` 硬件范围钳制和每头 `min_live=2` 约束）。
- east 先就绪时没有被提前单独下装；在唯一一次写入之前，设备上 east 一直保持
  出厂增益 2、west 保持 3。值班人员随时可用 `device`（看 `revision/spent/
  image_digest/gains`）和 `readiness`（看 `delivery.state`）分辨当下是否已兑现。
- 之后到达的证据仍可继续导入；本窗口写入预算已消耗，不会产生第二次写。

## 3. 物理位置归并与冲突规则（与实现一致）

- 物理采样位置由 `head + generation + part + slot index` 标识；归并只取
  `generation == fixtures/survey.json` 中当前采集代（`field-7`）的片段，
  历史代片段在入库时即记为 stale、不参与归并，不能补齐缺片。
- 运输编号 `shipment` 只用于上传台账与查重（同一 `(serial, generation, shipment)`
  内容相同记为 repeated；同运输编号不同内容整批回退），**不**用于标识物理槽。
- 一个 `part` 只有在至少有一个掩码开启且通过既有校验的有效槽时才算“已到”；
  全为关闭槽的分片是 padding，`missing` 中列出该 part。
- 同一地址的相同 `(value, weight)` 无论在多少个运输编号下重复，只计一次样本和权重；
  分片可拆成多次上传（同 `(head,generation,part)`、不同槽号或不同批次），按地址合并。
- 同一地址出现不同的有效读数或权重即证据冲突：该头状态为 `conflict`、`gain=null`，
  `inspect`/`readiness` 的 `conflicts` 保留地址、每组 `(value,weight)` 及来源
  shipment；`assemble` 与 `prepare` 都会拒绝，设备不会被写入；另一个无冲突的头
  仍可独立显示就绪。冲突原因由持久化上传记录确定性重算，重启后仍可查。

## 4. 准备单的核对与重试语义

准备单保存在 `registers.sqlite` 的 `preparations` 表，跨进程重启有效，包含：
`prep_id`、`label`、准备时刻的 `window` 与 `base_revision`、镜像字节与摘要、
增益、`scope`、状态（`prepared`/`consumed`）和原回执
（`receipt_revision/receipt_window`）。

`activate --prep <id>` 的判定顺序：

1. 若命令附带镜像路径，先核对其摘要与准备单固定摘要一致；不一致直接报错
   （`content mismatch`），不碰设备。
2. 准备单已是 `consumed`：原样返回**原回执**（`replayed=true`），不再调用写设备；
   即使已经换窗或重启也一样。
3. 仍是 `prepared`：在同一个控制器事务内核对
   - 当前活动窗口必须等于准备时窗口（**换窗但修订号没变也算旧准备单**，例如
     revision 始终为 0 时从 `w1` 滚到 `w2`）；
   - 当前活动基线修订必须等于 `base_revision`（别人用旧 `activate` 或别的准备单
     写过都会使修订前进）；
   - 窗口写入预算未消耗。
   任一不满足都以 `stale preparation …` 拒绝，准备单保持 `prepared` 但永不可在旧窗使用；
   当前窗口的机会不受影响——对当前窗口重新 `prepare` 一张新单即可下装。
4. 校验通过后，设备写入与准备单置 `consumed` 在**同一事务**提交，因此进程在写入后、
   标记前崩溃也不会导致重试时重复写。
5. 同一个 `--id` 不得用于不一致内容：重复 `prepare --id …` 且内容/绑定完全相同会
   幂等返回原单（`created=false`）；摘要、窗口、基线或镜像字节不同则报错
   `already used for different content …`，跨重启同样生效。

相关命令：

```sh
python3 -m gainbench --state state/east-first preparations          # 列出全部准备单
python3 -m gainbench --state state/east-first preparation sweep-dual-01
python3 -m gainbench --state state/east-first history              # 设备写入回执（按修订倒序）
python3 -m gainbench --state state/east-first windows               # 每个窗口的起始修订与写入
```

旧的直接下装方式保持不变，`demo` 也仍走这套现成流程：

```sh
python3 -m gainbench demo
python3 -m gainbench --state S assemble image.img
python3 -m gainbench --state S activate image.img --expected-revision 0 --label morning
```

## 5. 可执行验证

一键验证脚本（纯标准库，通过子进程调用真实 CLI，每次调用都是新进程，
因此真实覆盖换窗与重启持久化）：

```sh
python3 scripts/verify_workflow.py
# 可选：固定/保留工作目录；在隔离模式下运行：
python3 -I scripts/verify_workflow.py --workdir /tmp/gsb-verify-run
```

脚本共 78 项断言，分四组，全部通过时退出码 0，并在工作目录写 `verify-report.json`：

- **第 0 组 头条流程**：上述 east-first 两次导入、保留策略、准备/下装/重试/读回/
  窗口台账的完整断言（即第 2 节的实操回放）。
- **第 1 组 上传不变性**：同一组采样分别按
  `two-files`（原文件两次导入）、`reordered`（乱序）、
  `duplicate-shipments`（同运输编号重复导入 + 新运输编号同证据重传 + 重传文件再导）、
  `split-chunk-1/2/4`（每个槽拆成独立上传记录并按每批 1/2/4 条分块）导入，
  比较就绪范围（状态/增益/缺失片/唯一地址数/合计权重/冲突数）与设备读回摘要；
  另有冲突证据负例，断言冲突头不可下装且原因可查、设备未写。
- **第 2 组 准备单生命周期**：正确准备单首次下装 → 同单重试返回原回执 →
  制作未写入旧单 → 同 ID 异内容（activate 路径与 prepare 路径）被拒 →
  实际 `roll` 换窗（修订不变）+ 每次 CLI 均为新进程 → 旧未写单被拒、
  已消耗单换窗后重试仍返回原回执、写入数不增 → 当前窗口新准备单成功交付
  revision 2 → 窗口写入记录逐一核对。
- **第 3 组 备选策略对照**：隔离状态下只用 `sweep-first` 走
  `prepare --scope active-patch` 提前写 east=12/west=3；晚到证据仍被接受；
  同窗第二次完整写入被预算拒绝；换窗后旧单失效、新窗新单交付 `{east:12,west:24}`；
  两个窗口各恰好一次写入。

回归测试（含新增 `tests/test_address_reduction.py`、`tests/test_preparation.py`）：

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## 6. 备选策略：允许为 east 提前花掉本窗口写入（如需）

若值班决定在 west 晚到时先交付 east，可显式使用活动基线补丁范围
（就绪头取地址精确增益，未就绪头保留设备当前增益，本次即 west=3）：

```sh
rm -rf state/east-early
python3 -m gainbench --state state/east-early provision maint-early
python3 -m gainbench --state state/east-early load fixtures/sweep-first.jsonl
python3 -m gainbench --state state/east-early readiness     # 看 options.early_ready_heads
python3 -m gainbench --state state/east-early prepare \
  --scope active-patch --label east-first --id east-early
python3 -m gainbench --state state/east-early activate --prep east-early
# 设备读回 {east:12, west:3}，revision 1，本窗口机会已消耗
python3 -m gainbench --state state/east-early load fixtures/sweep-return.jsonl
# west 齐备后：本窗口不能再写完整镜像；换窗后对当前基线重新 prepare 再 activate
python3 -m gainbench --state state/east-early roll maint-next
python3 -m gainbench --state state/east-early prepare --label dual-next --id dual-next
python3 -m gainbench --state state/east-early activate --prep dual-next
```

两种策略都保证：每个窗口实际只写一次、晚到证据持续接收、设备读回严格等于其
已采用的 DPG1 完整镜像（摘要/CRC/逐头增益可核对）。本仓库的推荐与第 2 节实操
采用 `reserve-dual-write`，因为两个输入都属于同一次维护且窗口仍有机会时，
要求在同一窗口交付完整标定。
