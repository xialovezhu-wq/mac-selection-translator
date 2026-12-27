local source = debug.getinfo(1, "S").source:sub(2)
local root = source:match("^(.*)/tests/[^/]+$") or "."
local env = setmetatable({
  require = function(name)
    assert(name == "selection_logic")
    return dofile(root .. "/hammerspoon/selection_logic.lua")
  end,
}, {__index = _G})
local cards = assert(loadfile(root .. "/hammerspoon/word_card.lua", "t", env))()

local count = 0
local function check(value, message)
  assert(value, message)
  count = count + 1
end

local response = {lookupTerm="seal", result="海豹；印章", partsOfSpeech={"名词"}}
local base = assert(cards.build("seal", response))
check(#base == 2 and base[1].gloss == "海豹" and base[2].gloss == "印章", "Both senses retain their final UTF-8 character")
check(cards.withHistory(base, "seal", response, {}) == base, "Empty history keeps the base card")

local records = {
  {id=4, kind="reading", day="D2", sentence="We saw a seal.", form="seal", meaning="海豹"},
  {id=3, kind="draft", day="D2", sentence="The seal swam.", form="seal", meaning="海豹"},
  {id=2, kind="draft", day="D1", sentence="A seal was missing.", form="seal", meaning="印章"},
}
local list = cards.withHistory(base, "seal", response, records)
check(list[1].historyId == 4 and list[2].historyId == 2, "Keep the first source for each distinct sense")
check(list[1].blocks[list[1].focusIndex].zh == "海豹", "Align the confirmed gloss to the selected word")
check(list[3].gloss == base[1].gloss and list.parts[1] == "名词" and not base[1].learned, "Keep dictionary entries separate")
local page = {sentence="The seal moved.", origin="示例"}
local current = cards.withHistory(base, "seal", response, records, page)
check(current[1].origin == "示例" and current[2].historyId == 4, "The current context comes first")
local filtered = cards.build("seal", response, {{meaning="DOC-REF-42 标签\n动物", review_note="文档 tmp/source.txt"}})
check(filtered[1].gloss == "动物" and not filtered[1].note, "Omit record labels and file paths")
for _, note in ipairs({"messages/42 辨义", "注意：看 messages/3", "消息 messages/77.md"}) do
  local private = cards.build("seal", response, {{meaning="海豹", review_note=note}})
  check(not private[1].note, "Do not expose a message locator in a review hint")
end
local plain = cards.build("seal", response, {{meaning="动物", review_note="and/or 的用法"}})
check(plain[1].note == "and/or 的用法", "A slash alone does not make a path")

-- Opening a directory with no dictionary must release the previous one.
local closed, finalized = 0, 0
local query = {finalize=function() finalized=finalized+1 end}
env.hs = {
  fs={attributes=function(path) return path == "first/offline-english.sqlite3" end},
  sqlite3={OPEN_READONLY=1, open=function(_, flags)
    assert(flags == 1)
    return {prepare=function() return query end, close=function() closed=closed+1 end}
  end},
}
cards.openCorpus("first")
cards.openCorpus("empty")
check(closed == 1 and finalized == 1 and not cards.localEntry("seal"), "Changing directories releases the old query")
cards.closeCorpus()
check(closed == 1 and finalized == 1, "Repeated close is safe")
print("Word card core tests passed: " .. count)
