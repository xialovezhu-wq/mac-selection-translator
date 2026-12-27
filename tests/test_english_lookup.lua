-- Synthetic Hammerspoon environment. No real files, watchers or tasks are created.
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/test_english_lookup.lua$")
local csv, config, output = "/mock/bank.csv", "/mock/english-source.json", "/mock/english-index.json"
local limit = 16 * 1024 * 1024
local attrs = {[csv] = {size = 123, modification = 7, ino = 1}}
local raw = {[config] = "config"}
local starts, callbacks, finish, changed = 0, 0
local failStart, indexedSize = false, 123
local hs = {
  fs = {attributes = function(path) return attrs[path] end},
  json = {decode = function(value)
    if value == "config" then return {source = csv, python = "mock"} end
    assert(value == "good")
    return {schemaVersion = 1, source = csv, sourceSize = indexedSize, sourceMtime = 7, rows = 1,
      entries = {test = "hit"}}
  end},
  pathwatcher = {new = function(_, callback)
    changed = callback
    return {start = function(self) return self end}
  end},
  task = {new = function(_, callback)
    return {start = function()
      starts, finish = starts + 1, callback
      return not failStart
    end}
  end},
}
-- A deterministic hash double distinguishes equal-length content without real I/O.
local digest = string.rep("a", 64)
local header = '{"schemaVersion":1,"source":"' .. csv .. '","sourceMtime":7,"sourceSize":123,'
  .. '"sourceSha256":"' .. digest .. '","rows":1,"keys":1'
local prefix = (header .. ',"entries":{' .. string.rep("x", 4096)):sub(1, 4096)
local decode = hs.json.decode
hs.json.decode = function(value)
  if value == header .. "}" then
    return {schemaVersion=1, source=csv, sourceSize=123, sourceMtime=7,
      sourceSha256=digest, rows=1, keys=1}
  end
  return decode(value)
end
local original = string.rep("a", 123)
raw[csv] = original
local failHash, readError, openFiles = false, false, 0
hs.hash = {new = function(algorithm)
  assert(algorithm == "SHA256")
  local bytes = ""
  return {
    append = function(self, s)
      if failHash then return nil, "failure" end
      bytes = bytes .. s
      return self
    end,
    finish = function(self) return self end,
    value = function() return bytes == original and digest or string.rep("b", 64) end,
  }
end}
local ioMock = {open = function(path)
  if not raw[path] then return nil end
  local pos = 1
  openFiles = openFiles + 1
  return {read = function(_, n)
    assert(n == limit + 1 or n <= 256 * 1024)
    if path == csv and readError then error("synthetic read failure") end
    if pos > #raw[path] then return nil end
    local bytes = raw[path]:sub(pos, pos + n - 1)
    pos = pos + #bytes
    return bytes
  end, close = function() openFiles = openFiles - 1; return true end}
end}
attrs[csv].dev, attrs[csv].change = 1, 7
local env = setmetatable({hs = hs, io = ioMock}, {__index = _G})
local module = assert(loadfile(root .. "/hammerspoon/english_lookup.lua", "t", env))()
local lookup = module.new("/mock")
local function done() callbacks = callbacks + 1 end
local function ensure() lookup.ensureFresh(done) end
local function large()
  raw[output] = prefix
  attrs[output] = {size = limit + 1, modification = 9, ino = 2, dev = 1, change = 9}
  finish(0)
  assert(not lookup.status().ready and not lookup.status().refreshing and not lookup.lookup("test"))
end

ensure(); ensure()
assert(starts == 1 and callbacks == 0)
large()
for _ = 1, 12 do ensure() end
assert(starts == 1 and callbacks == 14)

lookup.refresh(done)
assert(starts == 2)
changed({csv}) -- An event during a build invalidates even a matching stat.
large(); ensure()
assert(starts == 3)
large(); changed({csv})
assert(starts == 4)
attrs[csv] = {size = 123, modification = 7, ino = 3, dev = 1, change = 7}
large(); ensure() -- Replaced during build.
assert(starts == 5)
large()
attrs[csv] = {size = 123, modification = 7, ino = 4, dev = 1, change = 7}
ensure() -- Replaced after build.
assert(starts == 6)
large()
attrs[output] = nil
ensure()
assert(starts == 7)
finish(1); ensure() -- Failed build must not suppress retries.
assert(starts == 8)
attrs[output], raw[output] = {size = limit, modification = 10}, "broken"
finish(0); ensure() -- Exactly at the budget, decode errors remain retryable.
assert(starts == 9)
raw[output] = "good"
finish(0); ensure()
assert(starts == 9 and callbacks == 22 and lookup.status().ready and lookup.lookup("TEST") == "hit")
failStart = true
lookup.refresh(done)
assert(callbacks == 23 and not lookup.status().refreshing)
failStart = false
ensure(); finish(0)
assert(starts == 11 and callbacks == 24 and lookup.status().ready)

-- A previous build can leave a matching index on disk. The CSV limit still applies.
indexedSize = limit + 1
attrs[csv].size = indexedSize
local calls, completed = starts, callbacks
lookup = module.new("/mock")
assert(not lookup.status().ready and not lookup.lookup("test") and lookup.status().rows == 0)
assert(starts == calls and not lookup.status().refreshing)
lookup.refresh(function() done(); ensure() end)
changed({csv})
assert(starts == calls and callbacks == completed + 2)

-- At exactly the limit, refresh normally. Grow while two clients are waiting.
attrs[csv].size, indexedSize = limit, limit
ensure(); ensure()
assert(starts == calls + 1 and callbacks == completed + 2)
attrs[csv].size = limit + 1
changed({csv}); ensure()
assert(starts == calls + 1 and callbacks == completed + 2)
finish(0)
assert(callbacks == completed + 5)
-- Restore before the next read or watcher event. A late completion must not restore stale entries.
attrs[csv] = {size = limit, modification = 7, ino = 5}
assert(not lookup.lookup("test") and not lookup.status().refreshing)
ensure(); finish(0)
assert(starts == calls + 2 and callbacks == completed + 6 and lookup.lookup("test") == "hit")

-- A missing or unknown stat must not latch a refusal.
local function retry(stat)
  local attempts, replies = starts, callbacks
  attrs[csv] = stat
  ensure()
  assert(starts == attempts + 1 and lookup.status().refreshing)
  finish(1)
  assert(callbacks == replies + 1)
end
retry(nil)
retry({modification = 7})
for _, size in ipairs({"16777217", 0, limit + 0.5, math.huge}) do
  retry({size = size, modification = 7})
end
attrs[csv] = {size = 123, modification = 7}
indexedSize = 123
ensure(); finish(0)
assert(lookup.status().ready and lookup.lookup("test") == "hit")

attrs[csv] = {size = 123, modification = 7, ino = 4, dev = 1, change = 7}
-- Exercise missing evidence and same-stat changes. Each must retry and drain both clients.
local function retryWith(change)
  lookup.refresh()
  large()
  change()
  local attempts, replies = starts, 0
  local function reply() replies = replies + 1 end
  lookup.ensureFresh(reply); lookup.ensureFresh(reply)
  assert(starts == attempts + 1 and replies == 0 and openFiles == 0)
  raw[csv], raw[output], failHash, readError = original, "good", false, false
  attrs[output] = {size = 4, modification = 10}
  finish(0)
  assert(replies == 2 and lookup.lookup("test") == "hit" and openFiles == 0)
end
retryWith(function() raw[csv] = string.rep("b", 123) end)
retryWith(function() raw[csv] = original:sub(2) end)
retryWith(function() raw[csv] = original .. "x" end)
retryWith(function() raw[csv] = nil end)
retryWith(function() raw[output] = prefix:gsub("sourceSha256", "sourceMissing") end)
retryWith(function() raw[output] = prefix:sub(1, 100) end)
retryWith(function() readError = true end)
retryWith(function() failHash = true end)
-- A slow read must yield to the asynchronous builder, even with a matching digest.
local now = 0
hs.timer = {absoluteTime = function() now = now + 17000000; return now end}
retryWith(function() end)
hs.timer = nil
lookup.refresh()
attrs[output], raw[output] = {}, "broken"
finish(0)
assert(not lookup.status().ready and not lookup.status().refreshing)
local attempts = starts
ensure()
assert(starts == attempts + 1)
finish(1)
assert(openFiles == 0)
print("Oversized index evidence tests passed")
print("English index refresh tests passed")
