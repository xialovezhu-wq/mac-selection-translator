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
function stmt:get_values() return {key=="otters" and "otter" or key,rows[key],"[]"} end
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
local function card(history,page)
  calls,steps=0,0
  local result=cards.withHistory(base,"otter",{lookupTerm="otter"},history,page)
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

local record={id=42,day="D1",kind="reading",form="otter",meaning="名词：已核义",sentence="A sea otter swam."}
local known=card({record})[1]
check(calls==0 and known.term=="otter" and known.confirmedGloss=="已核义" and
      known.blocks[known.focusIndex].zh=="已核义", "An aligned gloss needs no dictionary probes")
rows.otters="复数"
record.sentence="Two otters swam."
local plural=card({record})[1]
check(plural.blocks and plural.blocks[plural.focusIndex].en=="otters" and plural.gloss=="已核义",
      "A known meaning still needs inflection matching")
record.sentence="A sea otter swam."
for _,meaning in ipairs({"English only","DOC-REF-12 标签"}) do
  record.meaning=meaning
  check(card({record})[1].gloss=="新的释义", "An unusable gloss must fall back to the word")
end
record.form,record.meaning="other","已核义"
check(card({record})[1].gloss=="海獭", "A mismatched form cannot override a phrase")
record.form,record.meaning="river otter",""
local saved=card({record})[1]
check(saved.usage and saved.usage.en=="river otter" and saved.term=="sea otter",
      "An unverified saved form can coexist with a matched phrase")
check(card({}, {sentence=record.sentence})[1].gloss=="海獭", "An unlabelled page still resolves phrases")

local repeated={}
for i=1,40 do
  repeated[i]={id=i,day="D"..i,kind="reading",form="otter",meaning="水獭",
    sentence="Group"..i.." studied otters here."}
end
local first=card({repeated[1]})[1]
local probes=calls
local compact=card(repeated)
check(probes>0 and calls==probes and compact[1].historyId==1 and compact[1].source==first.source
      and compact[1].blocks[compact[1].focusIndex].en=="otters",
      "Only the first of identical confirmed meanings needs inflection matching")
repeated[1].sentence="An otter sleeps."
repeated[40].meaning="另一义项"
failOnce="otters"
local distinct=card(repeated)
check(distinct[2].historyId==40 and distinct[2].blocks and distinct[2].blocks[distinct[2].focusIndex].en=="otters",
      "A later meaning must still see the retry after a transient failure")
local proxy=setmetatable({}, {__index=repeated,__metatable=false})
check(card(proxy)[2].historyId==40, "A proxy may expose more records than its length")
repeated[40].meaning="水獭"
failOnce="otters"
local current=card(repeated,{sentence="Otters swim."})
check(current[1].blocks and current[1].blocks[current[1].focusIndex].en=="Otters" and current[2].historyId==1,
      "Keep the original lookup order when a page still needs matching")
local other={day="D2",id=2,sentence="A sea otter swam."}
local one={day="D1",id=1,sentence="An otter sleeps."}
one.form,one.meaning,other.form,other.meaning="otter","水獭","sea otter","水獭"
check(card({one,other})[2].term=="sea otter","The same gloss may belong to another form")
for _,fields in ipairs({{"otter",""},{"other","水獭"}}) do
  one.form,other.form=fields[1],fields[1]
  one.meaning,other.meaning=fields[2],fields[2]
  check(card({one,other})[2].term=="sea otter" and card({other,one})[2].term=="otter",
        "A displayed phrase gloss is not a confirmed meaning for the whole history")
end

rows["sea otter"]=nil
check(card(contacts)[1].gloss=="新的释义", "A removed phrase must not survive its card")

rows.otter=string.rep("大",12000)
card({contacts[1],contacts[2]})
check(calls==single+1, "Oversized entries bypass the cache while repeated misses still reuse it")
cards.closeCorpus()
print("Word card lookup tests passed: "..count)
