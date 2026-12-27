local root=debug.getinfo(1,"S").source:sub(2):match("^(.*)/tests/[^/]+$") or "."
local logic=dofile(root.."/hammerspoon/selection_logic.lua")
local sql={OK=0,ROW=100,DONE=101,BUSY=5}
local rows={otter="水獭"}
local key,failOnce,calls,steps
local stmt={}
function stmt:bind_values(word) key=word;return sql.OK end
function stmt:step()
  steps=steps+1
  if key==failOnce then failOnce=nil;return sql.BUSY end
  return rows[key] and sql.ROW or sql.DONE
end
function stmt:get_values() return {key,rows[key],"[]"} end
function stmt:reset() end
function stmt:finalize() end
function sql.open()
  return {prepare=function()return stmt end,close=function()end}
end

-- Do not replace Hammerspoon globals or open an installed database.
local env=setmetatable({
  hs={sqlite3=sql,json={decode=function()return {} end},
      fs={attributes=function(p)return p:match("offline%-english%.sqlite3$") end}},
  require=function(name)assert(name=="selection_logic");return logic end
},{__index=_G})
local cards=assert(loadfile(root.."/hammerspoon/word_card.lua","t",env))()
cards.openCorpus("synthetic")
local direct=cards.localEntry
cards.localEntry=function(...)
  calls=calls+1
  return direct(...)
end

local count=0
local function check(ok, message)
  assert(ok, message)
  count=count+1
end

local contacts={}
for i=1,40 do
  contacts[i]={id=i,day="2026-01-01",kind=i%2==1 and "draft" or "reading",
    form="otter",sentence="A sea otter swam."}
end
local base={{gloss="基础释义"}}
local function card(history)
  calls,steps=0,0
  local result=cards.withHistory(base,"otter",{lookupTerm="otter"},history,nil)
  assert(calls==steps,"dictionary reader calls should agree with SQL statements")
  return result
end
check(card({})==base and calls==0, "No reads for an empty history")
check(card({contacts[1]})[1].gloss=="水獭" and calls>1, "Probe phrases before the single word")
local single=calls
local result=card(contacts)
check(result[1].historyId==1 and result[1].origin:find("作文实写",1,true), "Preserve the most recent source")
check(result[1].gloss=="水獭" and calls==single,"same card should reuse hits and misses")
contacts[2].meaning="另一条已记录的释义"
result=card(contacts)
check(result[2].historyId==2 and result[2].gloss==contacts[2].meaning, "Keep a distinct sense from an identical sentence")
contacts[2].meaning=nil

-- Dictionary updates must be visible on the next card, including previous misses.
rows.otter="新的释义"
check(card(contacts)[1].gloss=="新的释义", "Read the changed dictionary entry")
rows["sea otter"]="海獭"
check(card(contacts)[1].gloss=="海獭", "A missed phrase can become a hit on the next card")
failOnce="sea otter"
result=card(contacts)
check(result[1].gloss=="新的释义" and result[2].gloss=="海獭","retry a transient error")
rows["sea otter"]=nil
check(card(contacts)[1].gloss=="新的释义", "A removed phrase must not survive its card")

rows.otter=string.rep("大",12000)
card({contacts[1],contacts[2]})
check(calls==single+1, "Oversized entries bypass the cache while repeated misses still reuse it")
cards.closeCorpus()
print("Word card lookup tests passed: "..count)
