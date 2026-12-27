local M = {}
local maxBytes = 16 * 1024 * 1024

-- Keep the CSV limit in sync with build_english_index.py.
local maxSourceBytes = 16 * 1024 * 1024
local function sourceTooLarge(attrs)
  local size = attrs and attrs.size
  return type(size) == "number" and size > maxSourceBytes and size % 1 == 0
end

local function sameVersion(a, b)
  return a and b and a.size == b.size and a.modification == b.modification
    and a.change == b.change and a.dev == b.dev and a.ino == b.ino
end

local function readJSON(path, decode)
  local file = io.open(path, "r")
  if not file then return nil end
  local raw = file:read(maxBytes + 1); file:close()
  if not raw or #raw > maxBytes then return nil end
  local ok, data = pcall(decode or hs.json.decode, raw)
  return ok and data or nil
end

function M.normalize(text)
  -- Collapse runs before case folding. Locale-aware lower() and %s can damage UTF-8.
  local key, runs = text:gsub("^[ \t-\r]+", ""):gsub("[ \t-\r]+", " ")
  if key:byte(-1) == 32 then key, runs = key:sub(1, -2), runs - 1 end
  if not key:find("[\128-\255]") then return key:lower(), runs end
  return key:gsub("[A-Z]+", string.lower):gsub("’", "'"):gsub("‘", "'"), runs
end

-- LuaSkin's conversion of many nested arrays/dictionaries gets progressively
-- slower. Batch only the compact v1 format emitted by build_english_index.py.
-- A delimiter is a candidate, never a parser: the native decoder must accept
-- every whole batch, and every boundary must agree with the unique key count.
local batchKeys = 8
local function decodeBatches(raw)
  if #raw < 4096 or raw:sub(-4) ~= "}]}}" then return end
  local _, header, keys = raw:find(',"keys":(%d+),"entries":{')
  keys = tonumber(keys)
  if not header or keys < 32 then return end

  -- A field ending in }], looks like a key boundary. Check the total before
  -- copying slices so a late stray marker cannot cause two full conversions.
  local ends, cursor = {}, header + 1
  for n = 1, keys do
    local boundary = raw:find('}],"', cursor, true)
    if (boundary == nil) ~= (n == keys) then return end
    if n % batchKeys == 0 or not boundary then
      ends[#ends+1] = boundary and boundary + 1 or #raw - 2
    end
    cursor = boundary and boundary + 3 or #raw
  end

  local index = hs.json.decode(raw:sub(1, header) .. "}}")
  if index.schemaVersion ~= 1 or index.keys ~= keys then return end
  local entries, first, count = {}, header + 1, 0
  for i, last in ipairs(ends) do
    local group = hs.json.decode("{" .. raw:sub(first, last) .. "}")
    for key, matches in pairs(group) do
      if entries[key] or type(matches) ~= "table" or not matches[1] then return end
      entries[key], count = matches, count + 1
    end
    if count ~= math.min(i * batchKeys, keys) then return end
    first = last + 2
  end
  index.entries = entries
  return index
end

local function decodeIndex(raw)
  local ok, index = pcall(decodeBatches, raw)
  if ok and index then return index end
  return hs.json.decode(raw)
end

function M.new(directory)
  local indexPath = directory .. "/english-index.json"
  local config = readJSON(directory .. "/english-source.json")
  local index, watcher, task, pending, dirty = readJSON(indexPath, decodeIndex), nil, nil, {}, false
  local stopped = false
  local oversized, sourceRevision = nil, 0
  local obj = {}
  local function fresh()
    if dirty or not config or not index then return false end
    local a = hs.fs.attributes(config.source)
    if sourceTooLarge(a) then index = nil; return false end
    return a and index.source == config.source and index.sourceSize == a.size
      and index.sourceMtime == math.floor(a.modification)
  end
  local function notify()
    local callbacks = pending; pending = {}
    for _,fn in ipairs(callbacks) do fn() end
  end
  function obj.refresh(callback)
    if callback then pending[#pending+1] = callback end
    if task then return end
    if not config or stopped then notify(); return end
    dirty, oversized = true, nil
    local before, revision = hs.fs.attributes(config.source), sourceRevision
    if sourceTooLarge(before) then
      index, dirty = nil, false
      notify()
      return
    end
    task = hs.task.new(config.python, function(code)
      task = nil
      if stopped then return end
      local current = code == 0 and hs.fs.attributes(config.source)
      local output = code == 0 and hs.fs.attributes(indexPath)
      if sourceTooLarge(current) then
        index = nil
      elseif output and output.size > maxBytes then
        -- Rebuilding unchanged inputs cannot make this index fit the read budget.
        index = nil
        if revision == sourceRevision and sameVersion(before, current) then
          oversized = {source = before, output = output}
        end
      else
        index = code == 0 and readJSON(indexPath, decodeIndex) or nil
      end
      dirty = false
      notify()
    end, {directory .. "/build_english_index.py", "--source", config.source, "--output", indexPath})
    if not task or not task:start() then
      task, index, dirty = nil, nil, false
      notify()
    end
  end
  function obj.ensureFresh(callback)
    if not config or stopped then callback(); return end
    if fresh() then callback(); return end
    if oversized and sameVersion(oversized.source, hs.fs.attributes(config.source))
        and sameVersion(oversized.output, hs.fs.attributes(indexPath)) then
      callback(); return
    end
    obj.refresh(callback)
  end
  function obj.lookup(text)
    if not fresh() or not index or index.schemaVersion ~= 1 then return nil end
    return index.entries[M.normalize(text)]
  end
  function obj.status()
    return {connected = config ~= nil, ready = fresh() and true or false,
      rows = index and index.rows or 0, keys = index and index.keys or 0, refreshing = task ~= nil}
  end
  function obj.stop()
    stopped = true
    if watcher then watcher:stop(); watcher = nil end
    if task then task:setCallback(nil):terminate(); task = nil end
    index, pending = nil, {}
  end
  if config and hs.fs.attributes(config.source) then
    local folder = config.source:match("^(.*)/[^/]+$")
    watcher = hs.pathwatcher.new(folder, function(paths)
      for _,path in ipairs(paths) do
        if path == config.source then
          sourceRevision = sourceRevision + 1
          obj.refresh()
          break
        end
      end
    end):start()
    if not fresh() then obj.refresh() end
  end
  return obj
end

return M
