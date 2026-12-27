-- Synthetic Hammerspoon environment. No real files, watchers or tasks are created.
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/test_english_lookup.lua$")
local csv, config, output = "/mock/bank.csv", "/mock/english-source.json", "/mock/english-index.json"
local limit = 16 * 1024 * 1024
local attrs = {[csv] = {size = 123, modification = 7, ino = 1}}
local raw = {[config] = "config"}
local starts, callbacks, finish, changed = 0, 0
local failStart = false
local hs = {
  fs = {attributes = function(path) return attrs[path] end},
  json = {decode = function(value)
    if value == "config" then return {source = csv, python = "mock"} end
    assert(value == "good")
    return {schemaVersion = 1, source = csv, sourceSize = 123, sourceMtime = 7,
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
local ioMock = {open = function(path)
  if not raw[path] then return nil end
  return {read = function(_, n) assert(n == limit + 1); return raw[path] end,
    close = function() end}
end}
local env = setmetatable({hs = hs, io = ioMock}, {__index = _G})
local lookup = assert(loadfile(root .. "/hammerspoon/english_lookup.lua", "t", env))().new("/mock")
local function done() callbacks = callbacks + 1 end
local function ensure() lookup.ensureFresh(done) end
local function large()
  attrs[output] = {size = limit + 1, modification = 9, ino = 2}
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
attrs[csv] = {size = 123, modification = 7, ino = 3}
large(); ensure() -- Replaced during build.
assert(starts == 5)
large()
attrs[csv] = {size = 123, modification = 7, ino = 4}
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
print("English index refresh tests passed")
