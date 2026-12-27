local source = debug.getinfo(1, "S").source:sub(2)
local root = source:match("^(.*)/tests/[^/]+$") or "."
local sql = {OK=0, ROW=100, DONE=101, BUSY=5, OPEN_READONLY=1}
local calls, created, closed, batchSQL, fault = 0, 0, 0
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
      for i, hint in ipairs({...}) do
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
      if batch and fault and current == 2 then return sql.BUSY end
      return results[current] and sql.ROW or sql.DONE
    end,
    get_values = function()
      if batch and fault then return {2, "partial", "wrong"} end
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
    json={decode=function(s) assert(s ~= "partial"); return {{en="sea seal", zh=s}} end}},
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
cards.closeCorpus()
check(closed == created and not card()[1].blocks and calls == 0, "Close every prepared statement")
print("Word card example tests passed: " .. count)
