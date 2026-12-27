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
    and a.change == b.change and a.dev == b.dev and a.ino == b.ino and a.mode == b.mode
end

local function readJSON(path, decode)
  local file = io.open(path, "r")
  if not file then return nil end
  local raw = file:read(maxBytes + 1); file:close()
  if not raw or #raw > maxBytes then return nil end
  local ok, data = pcall(decode or hs.json.decode, raw)
  return ok and data or nil
end

-- A watcher can miss an in-place edit whose size and timestamps have not changed.
local function withFile(path, read, ...)
  local file = io.open(path, "rb")
  if not file then return end
  local ok, value = pcall(read, file, ...)
  if file:close() and ok then return value end
end

local function indexDigest(file, path, source)
  -- Only accept the compact v1 header emitted by build_english_index.py.
  local prefix = file:read(4096)
  if not prefix or #prefix ~= 4096 then return end
  local marker = prefix:match('^{"schemaVersion":1,"source":".-","sourceMtime":%-?%d+,'
    .. '"sourceSize":%d+,"sourceSha256":"[0-9a-f]+","rows":%d+,"keys":%d+(),"entries":{')
  if not marker then return end
  local header = hs.json.decode(prefix:sub(1, marker - 1) .. "}")
  local digest = header.sourceSha256
  if header.schemaVersion == 1 and header.source == path and header.sourceSize == source.size
      and header.sourceMtime == math.floor(source.modification)
      and type(header.rows) == "number" and type(header.keys) == "number"
      and header.rows >= header.keys and header.keys > 0
      and type(digest) == "string" and #digest == 64 and digest:match("^[0-9a-f]+$") then
    return digest
  end
end

local function sourceDigest(file, remaining, checkTime)
  if remaining < 0 or remaining > maxSourceBytes or remaining % 1 ~= 0 then return end
  -- Do not keep reading a slow source on the event loop just to skip a
  -- background build. This check between chunks cannot interrupt a single I/O.
  local clock = checkTime and hs.timer and hs.timer.absoluteTime
  local deadline = clock and clock() + 16000000
  local hash = hs.hash.new("SHA256")
  while remaining > 0 do
    local n = math.min(remaining, 256 * 1024)
    local chunk = file:read(n)
    if not chunk or #chunk ~= n or not hash:append(chunk) then return end
    if clock and clock() >= deadline then return end
    remaining = remaining - n
  end
  local extra, err = file:read(1)
  if extra or err then return end
  return hash:finish():value():lower()
end

local function complete(a)
  return a and type(a.size) == "number" and type(a.modification) == "number"
    and type(a.change) == "number" and type(a.dev) == "number" and type(a.ino) == "number"
    and (not a.mode or a.mode == "file")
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
  local initialOutput = hs.fs.attributes(indexPath)
  local config = readJSON(directory .. "/english-source.json")
  local index, watcher, task, pending, dirty = readJSON(indexPath, decodeIndex), nil, nil, {}, false
  local stopped = false
  local oversized, sourceRevision = nil, 0
  local obj = {}
  local sourceVersion, verifiedOutput

  -- Only hash on admission and relevant notifications. A failed read is not
  -- proof of a changed source and must not start an automatic retry loop.
  local function sameContent(source, output)
    local digest = withFile(config.source, sourceDigest, source.size)
    if not digest then return nil end
    return digest == index.sourceSha256 and sameVersion(source, hs.fs.attributes(config.source))
      and sameVersion(output, hs.fs.attributes(indexPath))
  end

  local function admit(source, output, changed)
    sourceVersion, verifiedOutput = nil, nil
    if type(index) ~= "table" or index.schemaVersion ~= 1 or type(index.entries) ~= "table"
        or index.source ~= config.source or not source or sourceTooLarge(source)
        or type(source.modification) ~= "number" or type(source.size) ~= "number"
        or (source.mode and source.mode ~= "file") then return false end
    if index.sourceSize ~= source.size or index.sourceMtime ~= math.floor(source.modification) then
      return false, true
    end
    local digest = index.sourceSha256
    if digest ~= nil and (type(digest) ~= "string" or #digest ~= 64 or not digest:match("^[0-9a-f]+$")) then
      return false
    end
    if digest and hs.hash and hs.hash.new then
      local matches = sameContent(source, output)
      if not matches then return false, matches == false end
      if complete(source) and complete(output) then verifiedOutput = output end
    elseif changed then
      -- Legacy indexes and hosts without SHA-256 cannot prove equivalence.
      return false, true
    end
    sourceVersion = source
    return true
  end

  local function fresh()
    if dirty or not config or not index then return false end
    local a = hs.fs.attributes(config.source)
    if sourceTooLarge(a) then index = nil; return false end
    return sameVersion(sourceVersion, a) and index.sourceSize == a.size
  end
  local function notify()
    local callbacks = pending; pending = {}
    for _,fn in ipairs(callbacks) do fn() end
  end
  local function build(retried)
    if task then return end
    if not config or stopped then notify(); return end
    dirty, oversized = true, nil
    local before, revision = hs.fs.attributes(config.source), sourceRevision
    if sourceTooLarge(before) then
      index, dirty = nil, false
      notify()
      return
    end
    local request
    request = hs.task.new(config.python, function(code)
      if stopped or task ~= request then return end
      task = nil
      local current = code == 0 and hs.fs.attributes(config.source)
      local output = code == 0 and hs.fs.attributes(indexPath)
      if sourceTooLarge(current) then
        index = nil
      elseif output and type(output.size) == "number" and output.size > maxBytes then
        -- Rebuilding unchanged inputs cannot make this index fit the read budget.
        index = nil
        if revision == sourceRevision and sameVersion(before, current)
            and complete(before) and complete(output) then
          local digest = withFile(indexPath, indexDigest, config.source, before)
          if digest then oversized = {source = before, output = output, digest = digest} end
        end
      else
        index = code == 0 and readJSON(indexPath, decodeIndex) or nil
      end
      -- An edit during a read may also have made the builder itself fail.
      local retry = code ~= 0 and revision ~= sourceRevision
      if index then
        local valid, stale = admit(current, output, revision ~= sourceRevision or not sameVersion(before, current))
        if not valid then index, retry = nil, stale end
      end
      if retry and not retried then return build(true) end
      dirty = false
      notify()
    end, {directory .. "/build_english_index.py", "--source", config.source, "--output", indexPath})
    task = request
    if not request or (not request:start() and task == request) then
      task, index, dirty = nil, nil, false
      notify()
    end
  end
  function obj.refresh(callback)
    if callback then pending[#pending+1] = callback end
    build(false)
  end
  function obj.ensureFresh(callback)
    if not config or stopped then callback(); return end
    if fresh() then callback(); return end
    if oversized and sameVersion(oversized.source, hs.fs.attributes(config.source))
        and sameVersion(oversized.output, hs.fs.attributes(indexPath))
        and withFile(indexPath, indexDigest, config.source, oversized.source) == oversized.digest
        and withFile(config.source, sourceDigest, oversized.source.size, true) == oversized.digest
        and sameVersion(oversized.source, hs.fs.attributes(config.source))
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
    watcher = hs.pathwatcher.new(folder, function(paths, flags)
      if stopped then return end
      local relevant = false
      for _,path in ipairs(paths) do if path == config.source then relevant = true; break end end
      for _,flag in ipairs(flags or {}) do
        if flag.mustScanSubDirs or flag.userDropped or flag.kernelDropped or flag.eventIdsWrapped
            or flag.rootChanged or flag.mount or flag.unmount then relevant = true; break end
      end
      if not relevant then return end
      sourceRevision = sourceRevision + 1
      if index and not dirty and verifiedOutput and sameVersion(verifiedOutput, hs.fs.attributes(indexPath)) then
        local source = hs.fs.attributes(config.source)
        if complete(source) and source.size == index.sourceSize and sameContent(source, verifiedOutput) then
          sourceVersion = source
          return
        end
      end
      obj.refresh()
    end):start()
    if not admit(hs.fs.attributes(config.source), initialOutput) then
      index = nil
      obj.refresh()
    end
  end
  return obj
end

return M
