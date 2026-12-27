local source=debug.getinfo(1,"S").source:sub(2)
local root=source:match("^(.*)/tests/test_speech_logic.lua$")
local logic=dofile(root.."/hammerspoon/speech_logic.lua")
local count=0
local function check(value,message) assert(value,message);count=count+1 end
local jobs,states,nextId={}, {},0
local q=logic.queue({
 id=function()nextId=nextId+1;return "speech-"..nextId end,
 launch=function(request,event,exit)
  local job={request=request,event=event,exit=exit,cancelled=false}
  jobs[#jobs+1]=job;return job
 end,
 cancel=function(job)job.cancelled=true end,
 status=function(value)local copy={};for k,v in pairs(value)do copy[k]=v end;states[#states+1]=copy end,
})
local settings={language="en-GB",voiceIdentifier="com.apple.voice.compact.en-GB.Daniel",rate=.5}
-- Exercise the actual one-shot adapter without a desktop, disk writes or playback.
do
 local id=0
 local finish,poll,snapshot
 local events,phases,notices={},{},{}
 local env=setmetatable({
  require=function(name)return dofile(root.."/hammerspoon/"..name..".lua") end,
  io={open=function(path)
   if path:match("/speech%-progress%.json$") then
    return {read=function()return "{}" end,close=function()end}
   end
  end},
  hs={
   json={encode=function()return "{}" end,decode=function(line)return events[line] or snapshot end},
   fs={attributes=function()return true end},
   host={uuid=function()id=id+1;return "fast-"..id end},
   timer={doEvery=function(_,callback)poll=callback;return {stop=function()end} end},
   pathwatcher={new=function()return {start=function()end} end},
   task={new=function(_,callback,args)
    if args[1]=="--catalog" then return nil end
    check(args[1]=="--speak" and args[2]=="--progress-only","Use snapshot-only speech")
    finish=callback
    return {setInput=function()end,start=function()return true end}
   end},
  },
 },{__index=_ENV})
 local adapter=assert(loadfile(root.."/hammerspoon/selection_speech.lua","t",env))()
 local fast=adapter.new({directory="/fixture",
  onStatus=function(state)phases[#phases+1]=state.phase end,
  notice=function(message)notices[#notices+1]=message end,
 })
 fast.toggle("short")
 snapshot={requestId="previous",event="finished"}
 poll()
 snapshot={requestId="fast-1",event="finished",voice={identifier="selected"},rate=.43,fallbackReason="fallback"}
 finish(0,"") -- Finish before the next progress poll.
 local done=fast.status()
 check(done.phase=="stopped" and done.terminal=="finished","Terminal snapshot completes request")
 check(done.actualVoice and done.actualVoice.identifier=="selected" and done.rate==.43 and done.fallbackReason=="fallback",
  "Terminal snapshot preserves voice, rate and fallback")
 fast.toggle("again")
 finish(3,"")
 check(fast.status().error=="progressWriteFailed","Stale snapshot cannot mask a delivery failure")
 fast.toggle("conflicting")
 snapshot={requestId="fast-3",event="finished"}
 poll()
 finish(3,"")
 local failed=fast.status()
 check(failed.phase=="error" and failed.error=="progressWriteFailed" and not failed.terminal,
  "Delivery failure overrides a conflicting terminal snapshot")
 fast.toggle("mixed")
 snapshot={requestId="fast-4",event="started",fallbackReason="mixed fallback"}
 poll()
 local published,notified=#phases,#notices
 events.resolved={requestId="fast-4",event="resolved",fallbackReason="mixed fallback"}
 events.started=snapshot
 events.finished={requestId="fast-4",event="finished",fallbackReason="mixed fallback"}
 finish(0,"resolved\nstarted\nfinished\n")
 check(phases[published]=="playing" and #phases==published+1 and phases[#phases]=="stopped",
  "Old helper stdout must not move a playing request back to waiting")
 check(notices[notified]=="mixed fallback" and #notices==notified,"One fallback notice per request")

 local function screen(name,x,id)
  return {name=function()return name end,fullFrame=function()return {x=x} end,id=function()return id end}
 end
 local tablet=screen("OpenDisplay iPad",-3000,3)
 local screens={tablet}
 env.hs.screen={allScreens=function()return screens end}
 local selected
 env.hs.task.new=function(_,_,args)
  local display,settings
  for i,arg in ipairs(args) do
   if arg=="--settings" then settings=true end
   if arg=="--screen-id" then display=args[i+1] end
  end
  check(settings and display,"Settings must specify a display")
  return {start=function()selected=display;return true end}
 end
 check(not fast.openSettings() and not selected,"No virtual display fallback")
 screens={screen("Main",0,7),tablet,screen("Left",-1470,42)}
 check(fast.openSettings() and selected=="42","Route settings to the leftmost physical display")
end

q.submit("children",settings)
check(#jobs==1 and jobs[1].request.text=="children","Original plural preserved")
check(q.status().phase=="waiting","Pending synthesis state")
q.submit("children",settings)
check(jobs[1].cancelled and q.status().phase=="stopped","Same selection cancels waiting")
jobs[1].event({requestId=jobs[1].request.requestId,event="started"})
check(q.status().phase=="stopped","Late start ignored after cancellation")
jobs[1].exit(3)
check(#jobs==1 and q.status().phase=="stopped","Late failure cannot restart or override a cancelled request")
q.submit("went",settings)
check(jobs[2].request.text=="went","Original past form preserved")
q.submit("responses",settings)
check(jobs[2].cancelled and #jobs==2,"Wait for old process before replacement")
q.submit("comfortable",settings)
check(#jobs==2,"Intermediate replacement never starts")
jobs[2].exit(0)
check(#jobs==3 and jobs[3].request.text=="comfortable","Only latest replacement starts")
jobs[2].event({requestId=jobs[2].request.requestId,event="started"})
check(q.status().phase=="waiting","Old callback cannot mark new request playing")
jobs[3].event({requestId=jobs[3].request.requestId,event="started",voice={identifier=settings.voiceIdentifier,language="en-GB"},rate=.5,elapsedMs=25})
check(q.status().phase=="playing","Current request can play")
check(q.status().actualVoice.identifier==settings.voiceIdentifier,"Actual voice in status")
q.submit("comfortable",settings)
check(jobs[3].cancelled and q.status().phase=="stopped","Same selection stops playback")
jobs[3].exit(0)
q.submit("What I enjoy most is learning something new.",settings)
check(jobs[4].request.text=="What I enjoy most is learning something new.","Sentence forwarded intact")
q.dispose()
jobs[4].event({requestId=jobs[4].request.requestId,event="started"})
jobs[4].exit(0)
check(q.status().phase=="stopped" and #jobs==4,"Module stop invalidates late callbacks")
check(q.submit("responses",settings)==false,"Disposed controller cannot restart")
check(states[1] and states[1].phase=="waiting","Pending state published to the adapter")
for _,state in ipairs(states)do check(state.text==nil and state.selection==nil,"Status excludes selection text") end
local p,warning=logic.preferences({englishAccent="en-GB",voiceByLanguage={['en-GB']=settings.voiceIdentifier},rate=.5,userConfirmed=true})
check(p.englishAccent=="en-GB" and p.voiceByLanguage['en-GB']==settings.voiceIdentifier and p.userConfirmed,"Explicit preference retained")
local invalid,warning=logic.preferences({rate=185})
check(invalid.rate==.5 and warning~=nil,"NSSpeech rate cannot silently become AV rate")
check(logic.isEnglishAmbiguous("read") and logic.isEnglishAmbiguous("record") and logic.isEnglishAmbiguous("live"),"Context-dependent words marked")
check(not logic.isEnglishAmbiguous("children"),"Inflections do not get unrelated warnings")
print("Speech queue assertions passed: "..count)
