# 用 Lua 生成英汉词卡

`hammerspoon/word_card.lua` 可将调用方的查词结果和用例整理为义项列表。示例在仓库根目录使用 Lua 5.3 或更新版本执行。无需启动 Hammerspoon、安装语言包或准备个人记录。

```lua
package.path = "./hammerspoon/?.lua;" .. package.path
local cards = require("word_card")
local response = {lookupTerm="seal", result="海豹；印章", partsOfSpeech={"名词"}}
local base = assert(cards.build("seal", response))
local records = {{
  id=1, day="D1", kind="reading", form="seal",
  meaning="海豹", sentence="We saw a seal."
}}
local list = cards.withHistory(base, "seal", response, records)
print(list[1].gloss, list[1].blocks[list[1].focusIndex].en)
```

示例输出“海豹”和“seal.”。单独运行 `lua -E tests/test_word_card_core.lua` 可验证合成数据下的义项、出处和资源释放。

- `build(selected, response, entries)` 接受 UTF-8 选词、成功的词典响应和可省略的用例数组。响应可提供中文 `result` 或带 `gloss` 的 `senses`。提供 `lineParts` 时也要传 `partsOfSpeech` 数组。没有可用义项时可能返回 `nil`。
- `withHistory(base, selected, response, contacts, page)` 按传入顺序选取最多两条词形和释义组合不同的历史记录，再保留基础义项。每条记录要带 `day` 字符串，建议传入唯一的 `id`。可省略当前语境 `page`。若传入非空的 `page.blocks`，请同时提供 `meaning`、`form` 和从 1 开始的 `focusIndex`。返回的 `source` 和 `historyId` 可能包含输入原文和标识，请按原记录的可见范围使用。
- 可选的 `openCorpus(directory)` 需要 Hammerspoon 的文件、SQLite 和 JSON 接口。只读打开指定目录内已有的 `offline-english.sqlite3` 和 `short-examples.sqlite3`，切换目录会先关闭原连接。使用完调用 `closeCorpus()`。仓库不附带数据库，也不自动取用配置和历史。

本模块供代码直接调用。默认安装器、热键、浮窗和当前设备的词库接入方式保持原样。
