-- Exercise the current native call boundary without playback or user settings.
local root = assert(debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/[^/]+$"))
local cases = {"children", "She’s reading. [rate 300]…", "One\nTwo"}
local function noop() end
local function chain(self) return self end
for _, text in ipairs(cases) do
  local encoded, receipt, callback
  local calls, starts = 0, 0
  local hs = {
    fs={attributes=function() return true end},
    host={uuid=function() return "sample" end},
    json={
      encode=function(row) encoded=row; return "encoded" end,
      decode=function() return receipt end,
    },
    pathwatcher={new=function() return {start=chain,stop=noop} end},
    timer={doEvery=function() return {stop=noop} end},
    task={new=function(_, done, args)
      if args[1]=="--catalog" then return nil end
      assert(args[1]=="--speak")
      callback=done
      return {
        setInput=function(_, ...)
          calls=calls+1
          assert(select("#",...)==1 and (...)=="encoded\n", "expected exactly one complete input frame")
        end,
        start=function() starts=starts+1; return true end
      }
    end}
  }
  local files = {open=function(path)
    if receipt and path:match("/speech%-progress%.json$") then
      return {read=function() return "status" end,close=noop}
    end
  end}
  local env=setmetatable({hs=hs,io=files,require=function(name)
    return dofile(root.."/hammerspoon/"..name..".lua")
  end},{__index=_ENV})
  local module=assert(loadfile(root.."/hammerspoon/selection_speech.lua","t",env))()
  local speech=module.new({directory="/fixture"})
  speech.toggle(text)
  assert(calls==1 and starts==1, "expected one input and one request")
  assert(encoded.text==text and encoded.requestId=="sample", "the request changed the selection")
  receipt={requestId=encoded.requestId,event="finished"}
  callback(0,"")
  assert(speech.status().terminal=="finished" and speech.status().phase=="stopped")
end
print("Speech request cases passed: "..#cases)
