local source = debug.getinfo(1, "S").source:sub(2)
local root = source:match("^(.*)/tests/[^/]+$") or "."
local sql = {OK=0, ROW=100, DONE=101, BUSY=5, OPEN_READONLY=1}
local calls, created, closed, batchSQL, fault = 0, 0, 0
local invalid, rounds
local function prepare(_, query)
  created = created + 1
  local batch
  local results, current
  return {
    bind_values = function(_, phrase, ...)
      assert(phrase == '"sea seal"')
      batch = select("#", ...) > 1
      if batch then batchSQL = query end
      results, current, calls = {}, 0, calls + 1
      -- Return hits in reverse order, with holes for missing hints.
      if batch and rounds then
        assert(select("#", ...) == 8, "Keep wide cards on the eight-slot statement")
        rounds[#rounds+1] = {...}
      end
      for i = 1, select("#", ...) do
        local hint = select(i, ...)
        if hint == "海豹" or hint == "动物" then
          local row = {hint, "credit-" .. hint}
          if batch then table.insert(row, 1, i) end
          table.insert(results, 1, row)
        end
      end
      return sql.OK
    end,
    step = function()
      current = current + 1
      if batch and (fault == true or fault == calls) and current == 2 then return sql.BUSY end
      return results[current] and sql.ROW or sql.DONE
    end,
    get_values = function()
      if batch and (fault == true or fault == calls) then return {2, "partial", "wrong"} end
      return results[current]
    end,
    reset = function() end,
    finalize = function() closed = closed + 1 end,
  }
end
function sql.open(_, mode)
  assert(mode == sql.OPEN_READONLY)
  return {prepare=prepare, close=function() end}
end
local env = setmetatable({
  require = function(name)
    assert(name == "selection_logic")
    return dofile(root .. "/hammerspoon/selection_logic.lua")
  end,
  hs = {sqlite3=sql, fs={attributes=function(p) return p:match("short%-examples%.sqlite3$") end},
    json={decode=function(s)
      assert(s ~= "partial")
      if s ~= invalid then return {{en="sea seal", zh=s}} end
    end}},
}, {__index=_G})
local cards = assert(loadfile(root .. "/hammerspoon/word_card.lua", "t", env))()
cards.openCorpus("synthetic")
local response = {senses={
  {gloss="缺失、海豹（动物）的、动物"}, {gloss="动物"}, {gloss="海豹"},
  {gloss="无匹配"}, {gloss="已有", blocks={{en="saved", zh="原有"}}},
}}
local function card()
  calls = 0
  return cards.build("sea seal", response)
end
local count = 0
local function check(ok, message)
  assert(ok, message)
  count = count + 1
end
local result = card()
check(batchSQL and calls == 1, "Expected one search for the entire card")
if ... == "--query" then io.write(batchSQL); return end
check(result[1].blocks[1].zh == "海豹" and result[1].credit == "credit-海豹", "Use the first matching hint, not SQL row order")
check(result[2].blocks[1].zh == "动物" and result[2].credit == "credit-动物", "Take the selected row’s own credit")
check(result[3].blocks[1].zh == "海豹" and result[3].blocks ~= result[1].blocks, "Decode shared hits separately")
check(not result[4].blocks and result[5].blocks and result[5].blocks[1].zh == "原有", "Preserve existing blocks")
fault = true
check(card()[1].credit == "credit-海豹" and calls > 1, "Discard partial rows and retry directly")
fault = false
check(card()[1].credit == "credit-海豹" and calls == 1, "Recover after a busy statement")
local wide = {senses={}}
for i = 1, 8 do
  wide.senses[i] = {pos="tag"..i, gloss="缺失、海豹（动物）的、动物、其他"}
end
wide.senses[1].gloss = "动物、海豹、其他、备选"
wide.senses[8].gloss = "未见、缺失、未知、海豹"
local function largeCard()
  calls, rounds = 0, {}
  return cards.build("sea seal", wide)
end
invalid = "动物"
local many = largeCard()
check(#many == 8 and calls == 4 and #rounds == 4, "Search large cards by hint priority")
check(many[1].credit == "credit-动物" and not many[1].blocks and not rounds[2][1],
      "A winning row stops later lookups even when its blocks do not decode")
check(many[2].blocks[1].zh == "海豹" and many[2].blocks ~= many[3].blocks and not rounds[3][2]
      and many[8].credit == "credit-海豹", "Preserve slots, separate mutable blocks and the last hint")
invalid, fault = nil, 2
check(largeCard()[2].credit == "credit-海豹" and calls > 4, "Discard partial later rounds")
fault = false
check(largeCard()[8].credit == "credit-海豹" and calls == 4, "Retry after a failed round")
wide.senses[8].gloss = "未见、未知、海豹"
wide.senses[1].gloss = "动物、海豹、其他、备选、第五"
check(largeCard()[1].credit == "credit-动物" and #rounds == 0, "Keep oversized senses on the direct path")
wide.senses[1].gloss = "动物（"..("很长"):rep(25).."）"
check(largeCard()[1].credit == "credit-动物" and #rounds == 0, "Limit the raw gloss size")
wide.senses[1].gloss = "动物"
wide.senses[9] = {gloss="海豹"}
check(largeCard()[9].credit == "credit-海豹" and #rounds == 0, "Do not exceed eight slots")
wide.senses[9] = nil
local reads = 0
wide.senses[8].blocks = setmetatable({{en="saved", zh="原有"}}, {
  __metatable=false, __len=function() reads = reads + 1; return 1 end,
})
check(largeCard()[8].blocks[1].zh == "原有" and reads == 1, "Do not rescan dynamic blocks")
wide.senses[8].blocks = {{en="saved", zh="原有"}}
check(largeCard()[8].blocks[1].zh == "原有" and calls == 2, "Preserve preexisting examples at 25 hints")
cards.closeCorpus()
check(closed == created and not card()[1].blocks and calls == 0, "Close every prepared statement")
print("Word card example tests passed: " .. count)
