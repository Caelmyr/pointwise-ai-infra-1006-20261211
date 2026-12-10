# 采样和镜像接口

上传是 JSONL 或 HTTP `fragments` 数组。片段含 `head`、`generation`、`shipment`、`part` 和 `slots`。槽按 `[index, value, weight, mask]` 编码，掩码为零的负载可为任意 JSON 值。有效槽权重为正整数。每次上传要么完整保存，要么回退。

镜像使用 `DPG1` 格式，含布局摘要、设备序列、每个有序槽的有符号定点增益及 CRC。镜像始终涵盖布局定义的所有探头。控制器状态包含窗口、活动镜像修订、写入预算及可直接使用的增益。相同窗口编号可重复打开当前窗口，先前窗口编号不能重新使用。

`fixtures/sweep-first.jsonl` 演示延迟补传，`fixtures/sweep-return.jsonl` 是迟到的最后一个运输片。
