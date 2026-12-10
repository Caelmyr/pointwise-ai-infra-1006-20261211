# 双探头标定维护台

## 本机验证

本地使用 Python 3.11，无需安装依赖。

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m gainbench demo
PYTHONPATH=src python3 -m gainbench bench --cycles 20
PYTHONPATH=src python3 -m gainbench fuzz --trials 20
```

## 设备操作

以当前探头布局验证采样片，检查遮罩后的增益，生成设备镜像，并把整镜像写入设备控制器。`demo` 使用临时目录执行一次完整维护操作。

```sh
export PYTHONPATH=src
python3 -m gainbench provision shift-7
python3 -m gainbench load fixtures/calibration.jsonl
python3 -m gainbench inspect
python3 -m gainbench assemble /tmp/depth-survey.img
python3 -m gainbench activate /tmp/depth-survey.img --expected-revision 0 --label morning
python3 -m gainbench device
python3 -m gainbench serve
```

`--state` 位于子命令之前，指定两个 SQLite 文件的目录。`GET /routes` 列出 HTTP 接口，片段批量提交使用 `POST /shipments`，请求体的 `fragments` 字段是一组片段。

`qualify` 比较采样增益和当前镜像，`coverage` 报告仍缺采样的槽位，`review` 下装前展示探头变化，`windows` 案卷列出每个窗及已发生的写入。

## 可选 Docker Compose

`docker compose up --build` 启动本机服务。
