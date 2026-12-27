-- Execute in Hammerspoon with dofile; no shortcuts or system state are changed.
local source = debug.getinfo(1, "S").source:sub(2)
local root = source:match("^(.*)/tests/test_logic.lua$") or "."
local logic = dofile(root .. "/hammerspoon/selection_logic.lua")
local english = dofile(root .. "/hammerspoon/english_lookup.lua")
local count = 0
local function check(ok, message)
  assert(ok, message); count = count + 1
end
check(logic.trim(" \nhello\t") == "hello", "trim")
check(logic.trim(" \n") == nil, "blank")
check(logic.trim("hello\0") == nil, "null")
check(logic.trim(string.rep("a", 2049)) == nil, "size limit")
local gap = string.rep(" ", 2046)
local exact = "中" .. gap .. "🙂"
check(logic.trim("\t" .. exact .. "\r\n") == exact, "preserve a long internal gap at the UTF-8 limit")
check(logic.trim(exact .. "x") == nil, "reject an oversized selection with internal whitespace")
check(logic.trim("a" .. string.rep(" ", 8192) .. "b") == nil, "reject a much longer gap")
check(logic.trim("x" .. string.rep("\t", 8192)) == "x", "strip trailing padding before size check")
check(logic.trim("a\255 ") == nil, "reject malformed UTF-8 after trimming")
local normalized, runs = english.normalize("  We’re" .. gap .. "HERE\t now\n")
check(normalized == "we're here now" and runs == 2, "collapse only internal runs and count them")
normalized, runs = english.normalize(" \t\r\n")
check(normalized == "" and runs == 0, "blank key has no internal runs")
-- Standalone Lua starts in C. Never change the desktop host's locale.
local ctype = not hs and os.setlocale(nil, "ctype")
if ctype then os.setlocale("en_US.UTF-8", "ctype") end
local padding = " \t\n\v\f\r"
local mixed = "印章 café 🐠"
check(logic.trim(padding .. mixed .. padding) == mixed, "ASCII whitespace at both ends")
check(logic.trim("印章") == "印章" and logic.trim("印章" .. padding) == "印章", "UTF-8 tail byte 0xA0")
normalized, runs = english.normalize(padding .. "印章" .. padding .. "CAFé 🐠" .. padding)
check(normalized == mixed and runs == 2, "preserve non-ASCII bytes and count only internal runs")
check(logic.wrap("印章 🐠", 10)[1] == "印章 🐠", "wrap keeps complete UTF-8 characters")
check(not logic.looksLikeSentence(("印章"):rep(5)), "UTF-8 continuation bytes are not separators")
if ctype then os.setlocale(ctype, "ctype") end
check(logic.hasChinese("hello 你好"), "Chinese")
check(not logic.hasChinese("definition"), "English is not Chinese")
check(logic.looksLikeSentence("I love you"), "short sentence without punctuation")
check(logic.looksLikeSentence("Idealists hope to improve the world."), "full sentence")
check(not logic.looksLikeSentence("in response to"), "personal phrase is not a sentence")
check(not logic.looksLikeSentence("idealists"), "word is not a sentence")
check(logic.shorten("你好🙂世界", 3) == "你好🙂…", "UTF-8 shorten")
local wrapped = logic.wrap("hello | 你好🙂世界 and a longwordlongwordlongword", 8)
check(#wrapped > 3, "wrap")
for _, line in ipairs(wrapped) do check(utf8.len(line) ~= nil, "UTF-8 wrap") end
for _, screen in ipairs({{x=0,y=30,w=1920,h=1050},{x=-1470,y=33,w=1470,h=923},
  {x=1920,y=-153,w=846,h=1474},{x=0,y=-1080,w=1920,h=1080}}) do
  local frame = logic.panelFrame({x=screen.x+screen.w-1,y=screen.y+screen.h-1},screen,410,380)
  check(frame.x >= screen.x and frame.y >= screen.y, "top-left contained")
  check(frame.x+frame.w <= screen.x+screen.w and frame.y+frame.h <= screen.y+screen.h, "bottom-right contained")
end
local cache = logic.cache(2, 10)
cache.put("a", 1, 0); cache.put("b", 2, 1)
check(cache.get("a", 2) == 1, "cache hit")
cache.put("c", 3, 3)
check(cache.get("b", 3) == nil, "LRU eviction")
check(cache.get("a", 10) == nil, "TTL boundary")
cache.clear(); check(cache.size() == 0, "cache clear")
-- This is the common pure-Lua entry for the standalone and desktop runners.
-- Run the session suite before reporting success, even when invoked via -E.
local runSession = assert(loadfile(root .. "/tests/test_word_session.lua", "t", _ENV))
local sessionChecks = runSession()
assert(type(sessionChecks) == "number" and sessionChecks > 0, "missing word session assertions")
print("Logic tests passed: " .. count)
