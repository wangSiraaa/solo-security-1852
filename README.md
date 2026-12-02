# 值班磁带发行与恢复终端

> **本次任务新增：档案中心借档柜岗位停用处置模块 [`archive_center/`](archive_center/)。**
> 开场问题“少一个临时权限员，应该停掉哪一个借档柜”的答案是 **停【东柜】的发鉴真卷口**
> （共用临时鉴封权限 `PG_GATE` 的唯一持权人丁缺员；北柜高值口同组冻结，西/南柜独立不必停）。
> 完整说明见文末 [档案中心 · 借档柜岗位停用处置](#档案中心--借档柜岗位停用处置archive_center)，
> 运行 `python3 archive_demo.py`（8 情景 / 94 条检查）或 `python3 -m archive_center answer`。

## 先回答问题

一卷恢复带尾部读坏时，**可以安全提前启用的是已经完整到达、并通过受托封条器回执核验的联系人缩写表 `contacts`**。

值班表 `duty` 不能单独按新柜号值班：它的发行头精确钉住了对应柜号表 `lockers` 的完整 SHA-256 摘要。若接收端只有旧代柜号表，即使新值班表本身已验签，也只能保存为“已验证但未挂载/被依赖阻塞”，查询端不会把它和旧柜号错误连接。

这里实现的是题目允许的第二种办法：**独立内容尽早挂载，依赖组到齐后整体切换**。已经验签、挂载、复制或写入审计链的部分交付，不会因为后来发现带尾错误而被回滚、删除或解释成“从未发出/复制过”。

## 可独立挂载边界

| 资料 | 边界 | 服务方式 |
|---|---|---|
| `contacts` 联系人缩写表 | 无依赖，可独立挂载 | 按 `person_id` 或姓名查缩写；缺尾时的救急资料 |
| `lockers` 柜号对应表 | 自身可验签/保存；作为值班依赖时必须与值班表精确成组 | 柜号 ID → 柜号文本 |
| `duty` 值班表 | 头中包含 `lockers` 的 `artifact_id/generation/batch/digest` | 只有本地存在同一摘要、未撤销且未被旧代锁阻止时，才与柜号表一起挂载 |

联系人表通过稳定的 `person_id` 与值班表连接，因此可以在不破坏旧值班组柜号依赖的情况下提前更新。值班表对柜号表使用**完整摘要钉死**，不是只比表名或代号，所以另一批次的同名柜号表不能混入本批值班。

## 磁带与回执格式

磁带是顺序 JSONL 小记录。每个表为一组：

1. `head`：批次、种类、代号、列、行数、正文哈希、依赖钉；
2. 若干 `line`：顺序到达的短文本 CSV 记录；
3. `receipt`：题内测试封条器对该制品摘要出具的 HMAC-SHA256 核验回执。

封条器实现见 `duty_tape/sealer.py`，默认使用公开测试密钥
`duty-tape-public-test-sealer-key-v1`。这只用于本题的公开测试回执；生产环境应把 HMAC 测试封条器替换成真正的受托签名设备/非对称签名。

恢复端在见到合法回执前不会把制品投入服务。改一条正文会导致正文哈希、制品摘要和回执全部对不上；把另一批次的完整同名制品整片换入虽然可能带有该批次的合法回执，但其摘要不等于本批值班表钉住的依赖，仍不能成本批依赖。也可以在 `feed --expected-batch BATCH` 时更早拒绝外批次记录。

## 状态目录

```text
state/
  tmp/
    staging/         # 未终验的分段重组，可随时删除
    feed-buffer.bin  # 最后一个不完整 JSON 行，也可删除后重发
  store/artifacts/   # 已验签制品和回执，提交事实
  catalogs/cat-*/    # 每次切换生成的不可变目录
  current -> ...     # 原子替换的符号链接，查询端只看这里
  pins.json          # 例如把 lockers 锁在旧摘要/旧代
  revocations.jsonl  # 合法撤销回执
  ledger.jsonl       # 哈希链、只追加的挂载/复制/撤销/清临时区事件
```

`tmp/` 随时可清空；已验签表在 `store/`，正式查询只经过原子切换后的 `current/`。审计账本是带 `prev_hash/event_hash` 的只追加哈希链，可用 `history --verify` 校验。

## 运行公开测试

无需第三方依赖：

```bash
python3 -m unittest discover -s tests -v
python3 demo.py
```

测试覆盖：

- 分段投入、任意字节边界、退出后重开；
- 带尾损坏后只提前启用联系人缩写表；
- 清空临时区不影响已挂载表；
- 修复后恢复正确完整卷并真正切换到新柜号；
- 另一批次同名记录/篡改记录不能作为本批依赖；
- 柜号目录锁旧代时，已验证新值班表保持阻塞；
- 完整且可切换的普通卷能挂上并返回缩写与新柜号；
- 复制事件和导出的副本在撤销后仍存在，撤销只对本终端后续读取产生效力。

## CLI 速览

从示例表发行一卷：

```bash
./duty-tape --root /tmp/duty-state issue \
  --batch B-2026-11-27 \
  --contacts examples/new/contacts.csv:3 \
  --lockers  examples/new/lockers.csv:2 \
  --duty     examples/new/duty.csv:7 \
  --out /tmp/full.jsonl
```

分段恢复时可反复执行 `feed`；每次命令结束都相当于关闭并重开程序，状态在磁盘上：

```bash
./duty-tape --root /tmp/duty-state feed --tape part-01.jsonl
./duty-tape --root /tmp/duty-state feed --tape part-02.jsonl
./duty-tape --root /tmp/duty-state status
```

真实查询端：

```bash
./duty-tape --root /tmp/duty-state query abbreviation 'Chen An'
./duty-tape --root /tmp/duty-state query person 'Chen An' --date 2026-11-27
./duty-tape --root /tmp/duty-state query duty 2026-11-27

# 可选 HTTP/JSON 查询端点
./duty-tape --root /tmp/duty-state serve --host 127.0.0.1 --port 8765
# /health, /v1/abbreviation?name=..., /v1/person?name=...&date=..., /v1/duty?date=...
```

记录带尾事故并清空临时区：

```bash
./duty-tape --root /tmp/duty-state tail-failed --note 'CRC error'
./duty-tape --root /tmp/duty-state clear-tmp
```

把柜号表锁在当前旧代：

```bash
OLD_DIGEST=$(./duty-tape --root /tmp/duty-old status |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["active"]["lockers"]["digest"])')
./duty-tape --root /tmp/duty-old pin --kind lockers --digest "$OLD_DIGEST"
```

此后喂入正确新卷，`status.duty_readiness` 会说明新值班表缺少被钉住的精确柜号摘要或被旧代锁阻止；查询仍只返回旧柜号。新终端不设锁，或对操作上允许切换的终端执行 `unpin --kind lockers` 后，完整正确卷会原子挂载。

复制与撤销：

```bash
./duty-tape --root /tmp/duty-state export --kind contacts --to /tmp/desk-2/
./duty-tape --root /tmp/duty-state new-revocation \
  --artifact-digest sha256:... --reason leaked --out /tmp/rev.json
./duty-tape --root /tmp/duty-state revoke --file /tmp/rev.json
./duty-tape --root /tmp/duty-state history --verify
```

撤销令是后续效力控制和追加审计事件，不是历史橡皮擦：已复制到其他值班台的文件不会被本程序删除，`table_copied/external_copy_noticed` 事件也仍在哈希链账本中。

---

# 档案中心 · 借档柜岗位停用处置（`archive_center/`）

在旧接带系统（上面的 `duty_tape`：验封、分段重开、原子挂载、`QueryEndpoint.duty_roster()` 查询实挂班册）之上，为档案中心补的一项**岗位停用处置**能力。纯标准库实现，直接复用 `duty_tape` 的封条器、制品协议与哈希链风格。

## 先回答本次问题

**少一个临时权限员（丁，馆域共用临时鉴封组 `PG_GATE/P_GATE_SEAL` 的唯一持权人，席位 `GATE_SEAT`），此刻应停的是同排【东柜 E】的“东柜发鉴真卷”口——东柜只有这一个功能，整柜停。**

- 同一权限组还挂着【北柜 N】的“北柜高值核放”，该高安全口一并冻结；但北柜“普通借档”用独立的 `PG_N/KEY_N/庚`，照常营业。
- 【西柜 W】（甲早班→乙 09:00 接，`PG_W`、`KEY_W` 独立）与【南柜 S】（辛，`PG_S/KEY_S`）的班卷、在手钥匙、签过的权限组都不引用 `PG_GATE`，**同排其他柜不必停**，报告里有逐柜归因。
- 范围按 `2026-12-01 08:30` 当时**已实挂**班卷计算；次日（12-02 08:00）补录的“丙接昨天下午班”行 `mounted_at` 更晚，不进入昨天 15:00 撤岗的知识边界，**补录不回溯改变撤岗范围**。

运行 `python3 -m archive_center answer` 可单独得到这段答案与主管解释；`python3 archive_demo.py` 打印全部 8 个情景、94 条验收检查的中文报告。

## 判定模型（只认三类在管事实 + 两条业务硬规则）

- **实挂班卷** `RosterEntry`：时刻落在班段内、角色/资格/席位匹配、行已实际挂载（`mounted_at <= t`）。区分“有资格但不在本班时段”（`ROSTER_OUT_OF_WINDOW`，变异②考点）与“根本无班行”。
- **在手钥匙** `KeyState`：钥匙此刻在当班掌席手中，且新持钥人已**亲自确认**（`KEY_NOT_PERSONALLY_CONFIRMED` 拦截未完成新钥确认）。
- **签过的权限组** `PermissionGrant`（保全方秦保全用 HMAC 封条器签定，回执可验）：授权在有效期内，持权人本人在绑定席位、有在场目视确认，且该席位 `visual_zones` 覆盖被办柜别——落实“每个权限只能在这名掌席人的目视范围使用”（缺员现场症状为 `PERM_HOLDER_ABSENT`）。
- **独立性**：东柜发鉴真卷的独立核人（甲）不得与发卷掌席（乙）同人（`VERIFIER_NOT_INDEPENDENT`）。
- **实物件位**：交卷所需卷必须此刻在本柜件位；改送到收件席并标“尚未领走”时判 `ITEM_WRONG_LOCATION`，且内部移件≠客户交付。
- 预约开放说明只是客户约定文字，不参与授权；停用职责未经新在岗者**当面签回**，恢复联不就绪。已交付卷幂等，恢复后重跑只返回 `ALREADY_DELIVERED`，不重交。

## 恢复办法（题目允许二选一，本实现采用“每柜恢复联”）

每柜一张 `RecoverySlip`：新在岗者当面签回 + 本柜引用的钥匙全部由持钥人亲认 + 本柜各功能在时刻 `t` 复验全绿 → `READY`，调用开柜才置 `OPEN` 并记审计；齐备的柜先开，无在办业务的空柜 `IDLE` 各等。共用权限换人时 `reconcile_shared()` 对每个引用该组的柜**逐柜核**权限/班卷/钥匙/实物去向，一个柜的件位异常只挡该柜。（“整馆保全清单完整锁定再统一切换、关键角色到齐、一齐开业/暂停”的另一种办法按题意未实现；旧磁带系统的精确摘要成组挂载是同思想的既有机制。）

## 八个验收情景（`archive_center/scenarios.py`）

| # | 情景 | 题面对应 | 关键断言 |
|---|---|---|---|
| 1 | `opening` | 开场问答 + 影响识别/主管解释 | 答案=东柜；丁牵连 E 鉴真+N 高值；W/S 不停；辛单岗只停 S；甲兼两岗牵动 W 两口+E 核人 |
| 2 | `handover_base` | 当时挂载件：甲签西接库兼东核人、乙接两项、两处换钥、文件齐、申请合法 | 西 09:12?（D0 10:12）与东 10:18 均真交卷；角色乙操作/甲核验；并经旧磁带验签链路读回班卷与柜号 |
| 3 | `roster_mutation` | 只把实际班卷改成乙够西柜资格却不在东柜时段 | 西照交；东 `ROSTER_OUT_OF_WINDOW` 被挡；经营员具名拒办回单（封条可验）；14:05 复验恢复；变异班卷经旧系统读回确为 14:00 起 |
| 4 | `physical_reroute` | 照原班卷，仅把东柜所需实物送另一柜，收件席标尚未领走 | `ITEM_WRONG_LOCATION`；具名改变地点回单指向西柜收件席；东不交付、件不被领走 |
| 5 | `async_batch` | 一批委托：只有西柜换到班人、东柜共享依赖当天后来才恢复 | 西联 09:12 就绪/09:15 开/09:20 起交 3 卷；东上午 `PERM_HOLDER_ABSENT`、3 张拒办回单、批量全挡；14:20 丙接 PG_GATE+逐柜核 E/N；东 14:25 开、14:28 恢复回单、14:35-14:45 交 3 卷；孙衡 12:00 期限件逾期；吴岸跨柜案卷西先东后；重跑零新交付，总数恰 6；拒办/恢复回单各 3 张留痕 |
| 6 | `partial_early` | 凭新柜单做部分席早到 | 西（己，柜单 07:30 班段+签回+亲认）07:40 先开 07:45 交；东（壬 07:45 早到、预约称 07:45 开放）07:50 被拒（班段/核人/鉴封均 08:00、钥未亲认），08:02 齐、08:03 开、08:08 交 |
| 7 | `dep_twice` | 同一依赖换人两次 + 共用权限柜多处变化逐柜核去向 | 丁→丙（15:15）→戊（16:25）两次换权/换封实物；四轮 8 行逐柜核验；第二次换人时北柜一件误送东柜 → 仅北柜核验失败，东柜不受牵连；归位复验通过后北交；4 委托各交一次、已交不重交 |
| 8 | `yesterday_supplement` | 不以次日补录名单改变昨天撤岗范围 | D0 15:00 范围记录=E+N_GAOFANG；D1 08:00 补录丙班行后，带 `mounted_by=D0 15:00` 重算范围不变、原记录不改写；不带边界时补录行可见 |

## 代码与数据

```text
archive_center/
  model.py        # 领域模型：柜/功能/班行/在场/授权/钥匙/件/委托/交付/回单/恢复联/核行
  world.py        # 同排四柜与六个柜功能的依赖目录、ArchiveWorld 查找
  authority.py    # assess()：时刻判定引擎（班卷/钥匙/权限目视/独立性/件位）
  impact.py       # analyze_withdrawal()：提供者钉位、剔除推演、范围与主管解释
  desk.py         # ArchiveDesk：签权/在场/签回/换钥/回单/交卷/恢复联/逐柜核/审计
  audit.py        # 只追加哈希链账本（可 verify 防篡改）
  tape_source.py  # 对接 duty_tape：验签挂载班卷 → RosterEntry；发行档案磁带
  fixtures.py     # 甲/乙/丁/丙/戊/己/壬/庚/辛 + 西/东/北/南柜的情景世界与 CSV 表
  scenarios.py    # 8 情景编排 + 94 条 Check
  report.py       # 中文报告渲染
  __main__.py     # python -m archive_center [demo|answer|check]
archive_demo.py   # 根目录可执行演示（python3 archive_demo.py）
tests/test_archive_center.py  # 11 个 unittest（含全情景验收与旧磁带集成）
examples/archive/ # 档案班卷/柜号/联系人 CSV（与 fixtures 同源，可供 ./duty-tape 发行）
```

## 运行

```bash
python3 -m unittest discover -s tests -v   # 旧 11 + 新 13，共 24 个测试
python3 archive_demo.py                   # 完整中文演练报告（8 情景 94 条检查），失败退出码 1
python3 -m archive_center answer           # 只看开场问题答案与主管解释
python3 -m archive_center check            # 逐条 PASS/FAIL 汇总
```

模块不写死状态目录：情景默认用内存世界与内存审计链；`ArchiveDesk(audit_path=...)`
可把哈希链账本落盘；班卷来源既可直接吃 CSV 文本，也可经 `tape_source` 走
`duty_tape.RecoveryTerminal` 验签挂载后读回（主批处理与两个班卷变异都走这条链路）。

