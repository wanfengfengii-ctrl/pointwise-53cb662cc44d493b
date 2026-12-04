# 社区版画开放日盲看讲评服务

校样员把展品登记和作者给出的线索冻结为版次。讲评员用该版次开轮，按观察情况提交有序备选。两个值班台持证出纸，把实际公开的内容和出处留在各自台账。结束时公开正确版源，并按原号领取固定的闭场记录。

## 运行

需要 Python 3.11，使用标准库。平台提供标准回归入口。

```sh
python3 -B check_project.py
python3 -B -m rounds.http demo
```

演示启动三个环回 HTTP 服务，使用临时数据库。固定样例按甲、乙、丙、丁排列。东纸留下甲乙，西台首选只容许甲丙，备选容许甲乙丙。演示核对西台实印备选、共同候选甲乙，以及原号领取的闭场件。

要持续使用本机服务，先初始化一次，再在三个终端中各启动一个服务。

```sh
python3 -B -m rounds.http init --data open-day-data
python3 -B -m rounds.http desk --db open-day-data/east.sqlite3 --key-file open-day-data/local.key --name east --port 8711
python3 -B -m rounds.http desk --db open-day-data/west.sqlite3 --key-file open-day-data/local.key --name west --port 8712
python3 -B -m rounds.http review --db open-day-data/review.sqlite3 --key-file open-day-data/local.key --desk east=http://127.0.0.1:8711 --desk west=http://127.0.0.1:8712 --port 8710
```

初始化打印样例版号。可用 `--sample` 指定初次种入的数据文件，继续发布其他版次则调用 `/proof_publish`。重跑初始化保留已有版次、原轮、原许可、纸号和闭场件。重开服务时沿用原库文件和密钥。三个环回服务供受信任的本机工作人员使用，许可校验所用的密钥文件由三端共同配置。台侧出纸与领回原纸可在讲评台断线时独立办理。

## JSON HTTP 接口

下表路径均使用 POST，正文为 JSON 对象。`round_id`、`desk`、`request_id`、`reveal_id`、`close_id` 为非空标识。`edition_id` 为正整数。成功结果的 `status` 表明业务状态。HTTP 400 表示输入无效，404 表示未找到，409 表示异参、错误阶段或已作废等冲突。错误对象为 `{"error":"错误代码"}`。待查、拒绝及待结使用 HTTP 200 及各自的 `status`。

| 讲评台路径 | 正文 | 正常结果 |
|---|---|---|
| `/proof_publish` | `candidates`, `correct_source`, `clues`。每条线索含 `id`, `supports`，可附 `text` | `frozen`, `edition_id`, `previews` |
| `/round_open` | `round_id`, `edition_id`, `desks`（两个不同配置台号） | 原轮绑定及 `phase`。同参重投回原绑定 |
| `/round_read` | `round_id` | 当前阶段、固定版次、台席和原校样 |
| `/clue_issue` | `round_id`, `desk`, `request_id`, `alternatives`（线索号有序数组） | `issued` 及 `permit`，或 `pending`、`rejected`，或原已印/已作废终局 |
| `/clue_lookup` | `round_id`, `request_id` | 未明时 `pending`，如已领证则含 `attempt`。结清后回 `printed` 或 `voided` 及原 `receipt` |
| `/paper_resolve` | `round_id`, `desk`, `attempt`, `action`（`query` 或 `void`） | `pending` 或带原依据的 `printed`、`voided` |
| `/round_papers` | `round_id` | `live` 及按台分组的 `desks`、从当前读取的实际纸张算得的 `common_candidates`。有台不可读则 `pending` 及 `unavailable` |
| `/round_reveal` | `round_id`, `reveal_id` | `revealed` 及 `correct_source`、`edition_id`、原揭晓号 |
| `/round_close` | `round_id`, `close_id` | `closed` 及 `report`，或 `pending` 及 `waiting` |
| `/report_read` | `close_id` | `closed` 及原 `report`。尚未封存时返回 404 |

两个出纸台提供 `/paper_print`，正文为 `{"permit": ...}`。原样提交讲评台返回的许可。成功返回 `printed` 及 `receipt`，其中包含轮次、台号、请求号、尝试、原线索及内容、支持项、冻结版次和整数 `paper_no`。重投原许可会复领，无新增纸。`/round_papers` 也可直查单台，正文为 `{"round_id": ...}`，返回该台按实际纸号排列的 `papers`。讲评台通过台侧 `/attempt_evidence` 取得正式结局，携带原许可和 `action`；人员经讲评台的 `/paper_resolve` 查单或结清。

例如，样例版次为 1 时，可以开轮后向东台发一张线索。将回包中的整个 `permit` 对象放到东台 `/paper_print` 的 `permit` 字段。

```sh
curl -sS -H 'Content-Type: application/json' -d '{"round_id":"morning","edition_id":1,"desks":["east","west"]}' http://127.0.0.1:8710/round_open
curl -sS -H 'Content-Type: application/json' -d '{"round_id":"morning","desk":"east","request_id":"E","alternatives":["东线"]}' http://127.0.0.1:8710/clue_issue
```

## 出纸依据与闭场

候选和支持项使用版内标识。未知支持项或任何排除正确版源的线索会使整版拒绝。有效支持项按目录顺序显示。同一轮的原请求号绑定台号和完整的有序备选；换台或调整顺序均冲突。揭晓号及闭场号各自全局唯一。

每张累计公开的纸都保留信息约束。两个台可以独立行使已领的许可，因此把所有仍可能兑现的旧许可一同纳入，是候选数最少的情形。按请求优先序选第一条能留下至少两个共同候选的线索。已有正式实纸即使离开展台仍参加求交。没有安全选项时，只有未知终局可能改变结果才报待查。空备选及确定无解报拒绝。查无终局保留约束。正式未印作废后旧许可不能首印；已经实印时结清返回原实纸。

按轮实况读取各台已经提交的实纸，台内顺序按实际出纸号。两个台的实况可能在略有不同的时刻读取。闭场在全部尝试结清后对照台账与正式结果，冻结逐台原纸、揭晓出处及共同候选。待结期间原号可续办，已封存后原号复领同一份结果。
