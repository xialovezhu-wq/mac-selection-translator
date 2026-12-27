-- Pure Lua. Only synthetic task callbacks can supply selections or replies.
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/test_word_session.lua$")
local logic = dofile(root .. "/hammerspoon/selection_logic.lua")
local hello = '{"text":"hello"}'
local ready = '{"ready":"word-session-v1"}'
local answer = '{"ok":true,"result":"释义"}'
local function decode(s)
  if s == ready then return {ready="word-session-v1"} end
  if s == answer then return {ok=true, result="释义", engine="apple_dictionary"} end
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
  local function task(_, done, stream, args)
    if not args then args, stream = stream, nil end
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
    hotkey={assignable=yes,new=stub,getHotkeys=function()return {}end},
    screen={allScreens=function()return {{frame=frame,fullFrame=frame}}end},
    canvas={windowLevels={},new=function()local c=stub();c.appendElements=none;return c end},
  }
  local modules={selection_logic=logic,selection_speech={new=stub},english_lookup={new=function()
    return {ensureFresh=function(fn)fn()end,lookup=none,stop=none,status=none}
  end}}
  local env=setmetatable({hs=hs,require=function(name)return assert(modules[name])end},{__index=_G})
  local m=assert(loadfile(root.."/hammerspoon/selection_translator.lua","t",env))()
  assert(m.start({helper="synthetic",reuseDictionaryHelper=opt}))
  local function query(word)selected=word;assert(m.translate());return jobs[#jobs]end
  return m,jobs,timers,query,function()activated(nil,1)end
end
local function single(t,word)
  assert(not t.stream and t.args[1]=="--input-bytes" and tonumber(t.args[2])==#t.writes[1])
  assert(t.writes[1]=='{"text":"'..word..'"}')
  t:exit()
end
local function warm(t)
  assert(t.args[1]=="--word-session" and #t.writes==0)
  assert(t:feed(ready:sub(1,8)) and #t.writes==0)
  assert(t:feed(ready:sub(9).."\n") and t.writes[1]==hello.."\n")
  assert(t:feed(answer.."\n"))
end

local m,jobs,timers,query,activate=setup(nil)
single(jobs[1],"hello")
single(query("word"),"word")
assert(#jobs==2 and m.status().last.state=="ok")
m.stop()

m,jobs,timers,query,activate=setup(true)
local t=jobs[1]
single(query("early"),"early") -- Cannot send input before the handshake.
warm(t)
local idle=timers[30]
query("survey")
assert(t.writes[2]=='{"text":"survey"}\n' and idle.stopped)
idle.fire() -- Even a queued stale timer must not kill the new request.
assert(t.running and t:feed(answer:sub(1,14)) and not m.status().popupVisible)
assert(t:feed(answer:sub(15).."\n") and m.status().last.state=="ok")
query("survey")
assert(m.status().last.cached and #t.writes==2)
single(query("I like this."),"I like this.")
single(query("in response to"),"in response to")
query("students")
assert(t.writes[3]=='{"text":"students"}\n')
single(query("other"),"other")
assert(t.killed and not t:feed(answer.."\n"))
local before=#jobs
t:exit(1)
assert(#jobs==before and m.status().last.state=="ok")
local replacement=jobs[#jobs-1]
warm(replacement)
query("again");activate()
assert(replacement.killed and not replacement:feed(answer.."\n") and not m.status().popupVisible)
m.stop()

for _,fault in ipairs({"malformed","missing","double","huge","crash","broken pipe"}) do
  m,jobs,timers,query=setup(true)
  t=jobs[1];warm(t)
  if fault=="broken pipe" then t.failWrite=true end
  query("word")
  if fault=="malformed" then t:feed("bad\n")
  elseif fault=="missing" then t:feed("{}\n")
  elseif fault=="double" then t:feed(answer.."\n"..answer.."\n")
  elseif fault=="huge" then t:feed(("a"):rep(1024*1024+1))
  elseif fault=="crash" then t:exit(1) end
  assert(not t.running and #jobs==2 and not timers[15].stopped, fault)
  t:exit(1)
  assert(#jobs==2,"duplicate fallback")
  single(jobs[2],"word")
  assert(m.status().last.state=="ok" and timers[15].stopped)
  m.stop()
end

m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);query("late")
assert(t:feed(answer:sub(1,6)))
timers[15].fire()
assert(t.killed and m.status().last.state=="timeout")
assert(not t:feed(answer:sub(7).."\n") and #jobs==1)
m.stop()

m,jobs,timers,query=setup(true)
t=jobs[1];warm(t);timers[30].fire()
assert(t.killed)
single(query("restart"),"restart")
warm(jobs[2])
query("next");m.stop()
assert(jobs[2].killed and not jobs[2]:feed(answer.."\n") and not m.status().running)

for _,fault in ipairs({"incompatible","timeout","launch"}) do
  m,jobs,timers,query=setup(true,fault=="launch")
  t=jobs[1]
  if fault=="launch" then single(jobs[2],"hello")
  elseif fault=="timeout" then timers[3].fire()
  else t:feed("{}\n") end
  assert(#t.writes==0 and not t.running)
  local count=#jobs
  single(query("safe"),"safe")
  assert(#jobs==count+1,"unsupported helper repeatedly probed")
  m.stop()
end
print("Word session lifecycle tests passed")
