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

local function readJSON(path)
  local file = io.open(path, "r")
  if not file then return nil end
  local raw = file:read(maxBytes + 1); file:close()
  if not raw or #raw > maxBytes then return nil end
  local ok, data = pcall(hs.json.decode, raw)
  return ok and data or nil
end

function M.normalize(text)
  return text:lower():gsub("’", "'"):gsub("‘", "'"):gsub("^%s+", "")
    :gsub("%s+$", ""):gsub("%s+", " ")
end

function M.new(directory)
  local indexPath = directory .. "/english-index.json"
  local config = readJSON(directory .. "/english-source.json")
  local index, watcher, task, pending, dirty = readJSON(indexPath), nil, nil, {}, false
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
        index = code == 0 and readJSON(indexPath) or nil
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
