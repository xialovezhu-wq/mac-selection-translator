-- Run with dofile in Hammerspoon. Only the JSON decoder is real.
local root = debug.getinfo(1, "S").source:sub(2):match("^(.*)/tests/test_english_index_batches.lua$")
local decode = hs.json.decode
local raw, calls, fault, finish
local source = "/fixture/source.csv"
local mock = {
  json = {decode = function(text)
    if text == "config" then return {source = source, python = "mock"} end
    calls[#calls+1] = #text
    if #calls == fault then error("synthetic batch failure") end
    return decode(text)
  end},
  fs = {attributes = function(path)
    if path == source then return {size = 7, modification = 8} end
    if path == "/fixture/english-index.json" and raw then return {size = #raw} end
  end},
  task = {new = function(_, callback)
    finish = callback
    return {start = function() return true end}
  end},
  pathwatcher = {new = function() return {start = function(self) return self end} end},
}
local files = {open = function(path)
  local body = path == "/fixture/english-source.json" and "config" or raw
  return {read = function(_, limit)
    assert(limit == 16 * 1024 * 1024 + 1)
    return body
  end, close = function() end}
end}
local env = setmetatable({hs = mock, io = files}, {__index = _G})
local module = assert(loadfile(root .. "/hammerspoon/english_lookup.lua", "t", env))()
local function open(text, failAt)
  raw, calls, fault, finish = text, {}, failAt, nil
  return module.new("/fixture")
end

local function fixture(n)
  local parts = {}
  for i = 1, n do
    local row = [=[{"id":"new","meaning":"例句 \"quote\" \\path\nbrace }],\" and [brackets]","source_sentence":"A synthetic line.","last_seen":"2026-01-01"}]=]
    if i == 8 then row = row .. ',{"id":"old","meaning":"另一个义项"}' end
    local key = i == 9 and [=[a\"b\\c]=] or "word" .. i
    parts[i] = '"' .. key .. '":[' .. row .. ']'
  end
  return '{"schemaVersion":1,"source":"' .. source .. '","sourceMtime":8,"sourceSize":7,'
    .. '"rows":' .. (n+1) .. ',"keys":' .. n .. ',"entries":{' .. table.concat(parts,",") .. '}}'
end

local large = fixture(41)
local index = open(large)
assert(index.status().ready and index.status().keys == 41 and index.status().rows == 42)
assert(#calls > 2 and math.max(table.unpack(calls)) < #large)
local matches = index.lookup("  WORD8 ")
assert(#matches == 2 and matches[1].id == "new" and matches[2].id == "old")
assert(index.lookup([=[a"b\c]=])[1].meaning == matches[1].meaning)
assert(index.lookup("word41") and not index.lookup("word42"))

local small = fixture(2)
index = open(small)
assert(index.lookup("word1") and #calls == 1 and calls[1] == #small)
raw, calls = large, {}
index.refresh()
finish(0)
assert(index.lookup("word41") and #calls > 2 and calls[#calls] < #large)

-- Even after earlier batches succeeded, the original decoder gets the
-- complete file on a failed batch, an ambiguous delimiter or a count error.
local function fallback(text, failAt)
  local obj = open(text, failAt)
  assert(obj.status().ready and obj.lookup("word41") and calls[#calls] == #text)
  return obj
end
fallback(large, 3)
fallback((large:gsub('"keys":41', '"keys":42')))
fallback((large:gsub('"word2":', '"word1":')))
fallback((large:gsub('"word19":', '"word1":')))
fallback((large:gsub('"entries":', '"entries": ')))
fallback((large:gsub('A synthetic line%.', 'A synthetic line }],', 1)))

-- A literal delimiter in the last key used to force a full parse after
-- many successful groups. It must be identified before the first decode.
local ambiguous = large:gsub('"word41":%[{"id":"new"', '"word41":[{"id":"end }],"', 1)
index = fallback(ambiguous)
assert(#calls == 1 and index.lookup("word41")[1].id == "end }],")
assert(fallback((large:gsub('"keys":41', '"keys":40'))).status().ready and #calls == 1)

-- A large multi-sense key alone must not disable batching or lose records.
local extra = {}
for i = 1, 12 do
  extra[i] = '{"id":"' .. i .. '","meaning":"' .. string.rep("x", 100000) .. '"}'
end
local mixed = large:gsub('"word41":%[', '"word41":[' .. table.concat(extra, ",") .. ',', 1)
index = open(mixed)
local values = index.lookup("word41")
assert(index.status().ready and #calls > 2 and math.max(table.unpack(calls)) < #mixed)
assert(#values == 13 and #values[1].meaning == 100000 and values[13].id == "new")

local badHeader = large:gsub('"rows":42', '"rows":oops', 1)
index = open(badHeader)
assert(not index.status().ready and not index.lookup("word1") and calls[#calls] == #badHeader)
local broken = large:gsub('"word24":', '"word24":!', 1)
index = open(broken)
assert(not index.status().ready and not index.lookup("word1") and calls[#calls] == #broken)
index = open(string.rep(" ", 16 * 1024 * 1024 + 1))
assert(not index.status().ready and #calls == 0)
index = open(nil)
assert(not index.status().ready and #calls == 0)
print("English index batch tests passed")
