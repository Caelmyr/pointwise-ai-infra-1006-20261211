# 采样和镜像接口

上传是 JSONL 或 HTTP `fragments` 数组。片段含 `head`、`generation`、`shipment`、`part` 和 `slots`。槽按 `[index, value, weight, mask]` 编码，掩码为零的负载可为任意 JSON 值。有效槽权重为正整数。每次上传要么完整保存，要么回退。

物理采样位置由 `head + generation + part + slot index` 唯一标识；`shipment` 只用于上传台账查重。归并按地址只读一次：同一地址相同的 `(value, weight)` 重复证据只计一次；同一地址出现不同有效证据时该头状态为 `conflict`，不可下装，`inspect`/`readiness` 保留地址、证据分组和来源运输编号。`part` 至少有一个掩码开启且通过校验的有效槽才算已到；全关闭分片不补齐缺片。历史采集代不参与当前代归并。增益仍使用原加权、最近偶舍入、硬件范围钳制和每头 `min_live` 约束。

镜像使用 `DPG1` 格式，含布局摘要、设备序列、每个有序槽的有符号定点增益及 CRC。镜像始终涵盖布局定义的所有探头。控制器状态包含窗口、活动镜像修订、写入预算及可直接使用的增益。相同窗口编号可重复打开当前窗口，先前窗口编号不能重新使用；换窗不改变镜像内容和修订号，只重置该窗写入预算。

准备单（`preparations` 表，位于 `registers.sqlite`）固定 `prep_id`、镜像字节/摘要、准备时刻的 `window` 与 `base_revision`。`activate --prep` 先核对附带镜像摘要，再按“已消耗则原样返回原回执（不写设备）；未消耗则窗口与基线修订同时匹配且预算未用才写入”处理；写入与消耗标记同事务提交，跨进程重启有效。同一 `prep_id` 不得绑定不一致内容；未写入旧单在换窗（即使修订未变）后拒绝，当前窗口可另开新单。

`fixtures/sweep-first.jsonl` 演示延迟补传，`fixtures/sweep-return.jsonl` 是迟到的最后一个运输片。两文件合计给出 east 增益 12、west 增益 24（镜像摘要 `80d746f3…335f`）。
