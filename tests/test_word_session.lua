-- Pure Lua. Only synthetic task callbacks can supply selections or replies.
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/test_word_session.lua$") or "."
local logic = dofile(root .. "/hammerspoon/selection_logic.lua")
local hello = '{"text":"hello"}'
local ready = '{"ready":"word-session-v1"}'
local answer = '{"ok":true,"result":"释义"}'
local declined = '{"ok":false,"error":"dictionary_miss"}'
local count=0
local function check(value, message)
  if not value then error(message or "word session assertion failed", 2) end
  count=count+1
end
local function decode(s)
  if s == ready then return {ready="word-session-v1"} end
  if s == answer then return {ok=true, result="释义", engine="apple_dictionary"} end
  if s == declined then return {ok=false,error="dictionary_miss"} end
  if s == "badpos" then return {ok=true,result="释义",partsOfSpeech=42} end
  if s == "badtag" then return {ok=true,result="释义",partsOfSpeech={{}}} end
  if s == "badterm" then return {ok=true,result="释义",lookupTerm=42} end
  if s == "badmessage" then return {ok=false,message={}} end
  if s == "missingerror" then return {ok=false} end
  if s == "blankerror" then return {ok=false,error="  "} end
  if s == "blankresult" then return {ok=true,result="  "} end
  if s == "emptyresult" then return {ok=true,result=""} end
  if s == "objectpos" then return {ok=true,result="释义",partsOfSpeech={tag="noun"}} end
  if s == "validpos" then return {ok=true,result="释义",partsOfSpeech={"名词","动词"},lookupTerm="child"} end
  if s == "{}" then return {} end
  error("invalid frame")
end
local function stub()
  local function self(o) return o end
  return {start=self, stop=self, delete=self, enable=self, show=self, hide=self, level=self,
    behavior=self, clickActivating=self, mouseCallback=self, dispose=self, status=self}
end
local function setup(opt, launchFails)
  local jobs, timers, selected, activated = {}, {}
  local keys, spoken = {}, {}
  local function bind(mods,key,run)
    local set={}
    for _,mod in ipairs(mods) do set[mod]=true end
    assert(#mods==3 and set.ctrl and set.alt and set.cmd, "Unexpected shortcut modifiers")
    assert(not keys[key], "Duplicate shortcut")
    keys[key]=run
    return stub()
  end
  local function reader()
    local speech=stub()
    function speech.toggle(...)
      spoken[#spoken+1]=table.pack(...)
      return true
    end
    return speech
  end
  local function task(_, done, stream, args)
    if not args then args, stream = stream, nil end
    if launchFails == "missing" and stream then return nil end
    local t = {done=done, original=done, stream=stream, args=args, writes={}}
    jobs[#jobs+1]=t
    function t:start()
      if launchFails and self.stream then return false end
      self.running=true
      return self
    end
    function t:isRunning() return self.running end
    function t:setCallback(fn) self.done=fn;return self end
    function t:terminate() self.running=false;self.killed=true end
    function t:setInput(data)
      if self.failWrite then error("broken pipe") end
      assert(not self.busy, "overwrote a pending frame")
      self.busy=true;self.writes[#self.writes+1]=data
      return self
    end
    function t:feed(chunk)
      if chunk:find("\n",1,true) then self.busy=false end
      return self.stream(self,chunk,"")
    end
    function t:exit(code)
      self.running=false
      self.original(code or 0,answer,"")
    end
    return t
  end
  local function later(delay, fn)
    local t={fire=fn,stop=function(self)self.stopped=true end}
    timers[delay]=t
    return t
  end
  local function yes()return true end
  local function none()end
  local app={pid=function()return 12 end,bundleID=function()return "test" end}
  local ax={setTimeout=none,attributeValue=function(self,key)
    if key=="AXFocusedUIElement" then return self end
    if key=="AXSelectedText" then return selected end
  end}
  local function frame()return {x=0,y=0,w=1000,h=800}end
  local hs={
    configdir="/synthetic",accessibilityState=yes,fs={attributes=yes},task={new=task},
    json={encode=function(req)return '{"text":"'..req.text..'"}' end,decode=decode},
    timer={doAfter=later,absoluteTime=function()return 100 end},
    application={frontmostApplication=function()return app end,
      watcher={activated=1,new=function(fn)activated=fn;return stub()end}},
    axuielement={applicationElement=function()return ax end},
    eventtap={isSecureInputEnabled=none,new=stub,event={types={}}},
    mouse={absolutePosition=function()return {x=100,y=100}end},
    hotkey={assignable=yes,new=bind,getHotkeys=function()return {}end},
    screen={allScreens=function()return {{frame=frame,fullFrame=frame}}end},
    canvas={windowLevels={},new=function()local c=stub();c.appendElements=none;return c end},
  }
  local modules={selection_logic=logic,selection_speech={new=reader},english_lookup={new=function()
    return {ensureFresh=function(fn)fn()end,lookup=none,stop=none,status=none}
  end}}
  local env=setmetatable({hs=hs,require=function(name)return assert(modules[name])end},{__index=_G})
  local m=assert(loadfile(root.."/hammerspoon/selection_translator.lua","t",env))()
  assert(m.start({helper="synthetic",reuseDictionaryHelper=opt}))
  if opt==nil then
    for i,text in ipairs({"children", "We read [[literal]] words."}) do
      selected=text
      check(keys.r and keys.r() and #spoken==i,"Read shortcut must issue one speech request")
      check(spoken[i].n==1 and spoken[i][1]==text,"Pass exactly one original string to speech")
    end
    selected=nil
  end
  local function query(word)selected=word;assert(keys.t and keys.t());return jobs[#jobs]end
  return m,jobs,timers,query,function()activated(nil,1)end
end
local function single(t,word)
  check(not t.stream and t.args[1]=="--input-bytes" and tonumber(t.args[2])==#t.writes[1])
  check(t.writes[1]=='{"text":"'..word..'"}')
  t:exit()
end
local function warm(t)
  check(t.args[1]=="--word-session" and #t.writes==0)
  check(t:feed(ready:sub(1,8)) and #t.writes==0)
  check(t:feed(ready:sub(9).."\n") and t.writes[1]==hello.."\n")
  check(t:feed(answer.."\n"))
end

local m,jobs,timers,query,activate=setup(nil)
single(jobs[1],"hello")
single(query("word"),"word")
check(#jobs==2 and m.status().last.state=="ok")
m.stop()

m,jobs,timers,query,activate=setup(true)
local t=jobs[1]
single(query("early"),"early") -- Cannot send input before the handshake.
warm(t)
local idle=timers[30]
query("survey")
local oldLoading,oldTimeout=timers[0.08],timers[15]
check(t.writes[2]=='{"text":"survey"}\n' and idle.stopped)
idle.fire() -- Even a queued stale timer must not kill the new request.
check(t.running and t:feed(answer:sub(1,14)) and not m.status().popupVisible)
check(t:feed(answer:sub(15).."\n") and m.status().last.state=="ok")
local resultLines=m.status().panel.lines
oldLoading.fire();oldTimeout.fire()
check(m.status().last.state=="ok" and m.status().panel.lines==resultLines, "late timers replaced success")
query("survey")
check(m.status().last.cached and #t.writes==2)
single(query("I like this."),"I like this.")
single(query("in response to"),"in response to")
query("students")
check(t.writes[3]=='{"text":"students"}\n')
single(query("other"),"other")
check(t.killed and not t:feed(answer.."\n"))
local before=#jobs
t:exit(1)
check(#jobs==before and m.status().last.state=="ok")
local replacement=jobs[#jobs-1]
warm(replacement)
query("again");activate()
check(replacement.killed and not replacement:feed(answer.."\n") and not m.status().popupVisible)
m.stop()

for _,fault in ipairs({"malformed","missing","double","huge","crash","broken pipe","badpos","badtag","badterm","badmessage"}) do
  m,jobs,timers,query=setup(true)
  t=jobs[1];warm(t)
  if fault=="broken pipe" then t.failWrite=true end
  query("word")
  if fault=="malformed" then t:feed("bad\n")
  elseif fault=="missing" then t:feed("{}\n")
  elseif fault=="double" then t:feed(answer.."\n"..answer.."\n")
  elseif fault=="huge" then t:feed(("a"):rep(1024*1024+1))
  elseif fault=="crash" then t:exit(1)
  elseif fault:match("^bad") then t:feed(fault.."\n") end
  check(not t.running and #jobs==2 and not timers[15].stopped, fault)
  t:exit(1)
  check(#jobs==2,"duplicate fallback")
  single(jobs[2],"word")
  check(m.status().last.state=="ok" and timers[15].stopped)
  m.stop()
end

-- A broken helper can also return a bad frame on the one-shot retry.
-- It must neither poison the cache nor prevent a clean retry of the same word.
for _,fault in ipairs({"badpos","badtag","badterm","badmessage","{}","missingerror","blankerror","blankresult","emptyresult","objectpos"}) do
  m,jobs,timers,query=setup(true)
  t=jobs[1];warm(t);query("sample")
  check(not t:feed(fault.."\n") and #jobs==2)
  jobs[2].original(0,fault,"")
  check(m.status().last.state=="helper_failed" and m.status().cacheEntries==0)
  check(#jobs==2 and timers[15].stopped)
  single(query("sample"),"sample")
  check(m.status().last.state=="ok" and not m.status().last.cached)
  m.stop()
end

m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);query("late")
check(t:feed(answer:sub(1,6)))
timers[15].fire()
check(t.killed and m.status().last.state=="timeout")
check(not t:feed(answer:sub(7).."\n") and #jobs==1)
m.stop()

m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);timers[30].fire()
check(t.killed)
single(query("restart"),"restart")
warm(jobs[2])
query("next");m.stop()
check(jobs[2].killed and not jobs[2]:feed(answer.."\n") and not m.status().running)

for _,fault in ipairs({"incompatible","timeout","launch"}) do
  m,jobs,timers,query=setup(true,fault=="launch")
  t=jobs[1]
  if fault=="launch" then single(jobs[2],"hello")
  elseif fault=="timeout" then timers[3].fire()
  else t:feed("{}\n") end
  check(#t.writes==0 and not t.running)
  local launches=#jobs
  single(query("safe"),"safe")
  check(#jobs==launches+1,"unsupported helper repeatedly probed")
  m.stop()
end
m,jobs,timers,query=setup(true,"missing")
single(jobs[1],"hello")
single(query("ordinary"),"ordinary")
check(#jobs==2 and m.status().last.state=="ok")
m.stop()

-- An unhealthy hello must not launch another worker for every selection.
for _,fault in ipairs({"hang","malformed","exit"}) do
  m,jobs,timers,query=setup(true)
  t=jobs[1]
  check(t:feed(ready.."\n") and t.writes[1]==hello.."\n")
  if fault=="hang" then timers[3].fire()
  elseif fault=="exit" then t:exit(1)
  else check(not t:feed("{}\n")) end
  for _,word in ipairs({"alpha","beta","gamma","delta","epsilon","zeta"}) do
    single(query(word),word)
  end
  check(#jobs==7 and m.status().last.state=="ok",fault)
  m.stop()
end

-- An ordinary miss is a valid reply. Inflected forms can change headword.
m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);query("unknown")
check(t:feed(declined.."\n") and m.status().last.state=="dictionary_miss")
check(m.status().cacheEntries==0 and #jobs==1)
query("children")
check(t:feed("validpos\n") and m.status().last.partOfSpeechAvailable)
check(m.status().cacheEntries==1 and #jobs==1)
m.stop()

-- Keep the stream busy beyond its idle timeout. Neither hello nor a cache
-- hit consumes a user reply. The last complete reply must still be delivered.
for _,last in ipairs({answer,declined}) do
  m,jobs,timers,query=setup(true)
  t=jobs[1];warm(t)
  for i=0,126 do
    local word="probe"..string.char(97+math.floor(i/26),97+i%26)
    assert(query(word)==t and t:feed(answer.."\n"), "retired before the limit")
  end
  query("probeaa")
  check(m.status().last.cached and #t.writes==128 and t.running)
  query("boundary")
  check(t:feed(last:sub(1,6)) and t.running and not m.status().popupVisible)
  check(not t:feed(last:sub(7).."\n") and t.killed and #jobs==1 and #t.writes==129)
  check(m.status().last.state==(last==answer and "ok" or "dictionary_miss"))
  query(last==answer and "boundary" or "probeaa")
  check(m.status().last.cached and #jobs==1, "retirement cleared cached results")
  single(query("restart"),"restart")
  check(#jobs==3 and m.status().last.state=="ok", "first lookup after retirement")
  local fresh=jobs[2]
  warm(fresh)
  query("next")
  t:exit(1)
  check(not t:feed(answer.."\n") and fresh.running and not m.status().popupVisible)
  check(fresh:feed(answer.."\n") and m.status().last.state=="ok" and #jobs==3)
  m.stop()
  check(fresh.killed)
end

-- The replacement query must cancel a one-shot retry from a broken stream.
m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);query("first")
t:feed(answer:sub(1,6));t:exit(1)
local retry=jobs[2]
local active=query("second")
check(retry.killed and #jobs==4)
retry:exit()
check(not t:feed(answer:sub(7).."\n") and not m.status().popupVisible)
single(active,"second")
check(m.status().last.state=="ok" and #jobs==4)
m.stop()
print("Word session lifecycle tests passed: "..count)
return count
