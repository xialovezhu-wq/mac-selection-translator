local M = {}
local logic = require("selection_logic")

-- Short teaching examples for common readings that share a headword. The word
-- alone does not identify the current sentence's sense. Reading matches below
-- use the meaning recorded in the user's library, independently of list order.
local function sense(pos, gloss, usage, usageZh, blocks, matches)
  local paired = {}
  for _, pair in ipairs(blocks) do paired[#paired + 1] = {en=pair[1], zh=pair[2]} end
  return {pos=pos, gloss=gloss, usage={en=usage, zh=usageZh}, blocks=paired,
    exampleLabel="短例句", matches=matches}
end

local guides = {
  free = {
    sense("形容词", "免费的", "free admission", "免费入场",
      {{"Admission", "入场"}, {"is free.", "是免费的。"}}, {"免费"}),
    sense("形容词", "有空的", "be free on Friday", "周五有空",
      {{"On Friday", "周五"}, {"I’m free.", "我有空。"}}, {"有空","空闲"}),
    sense("形容词", "可自由做某事的", "be free to choose", "可以自由选择",
      {{"We are free to choose", "我们可以自由选择"}, {"our seats.", "自己的座位。"}}, {"自由做","自由选择","不受限制"}),
    sense("动词", "使……摆脱", "free sb from sth", "使某人摆脱某事",
      {{"Music", "音乐"}, {"frees me", "让我摆脱"}, {"from stress.", "压力。"}}, {"摆脱","解脱"}),
    sense("动词", "腾出", "free up time", "腾出时间",
      {{"This change", "这项改变"}, {"frees up time.", "腾出了时间。"}}, {"腾出"}),
    sense("副词", "免费地", "travel free", "免费乘车",
      {{"Children", "儿童"}, {"travel free.", "免费乘车。"}}, {"免费地"}),
    sense("形容词", "免受……的", "be free from pain", "免受疼痛",
      {{"She is now", "她现在"}, {"free from pain.", "已经不疼了。"}}, {"免受","免于"}),
    sense("形容词", "可以放心做", "feel free to ask", "尽管问",
      {{"Please", "请"}, {"feel free to ask.", "尽管问。"}}, {"尽管","请随意"}),
  },
  fine = {
    sense("形容词", "好的；身体好的", "feel fine", "感觉良好",
      {{"Today", "今天"}, {"I feel fine.", "我感觉很好。"}}, {"好的","良好","健康"}),
    sense("名词", "罚款", "pay a fine", "缴纳罚款",
      {{"The driver", "司机"}, {"paid a fine.", "交了罚款。"}}, {"罚款","罚金"}),
    sense("形容词", "细小的；精细的", "fine detail", "细微之处",
      {{"She noticed", "她注意到了"}, {"the fine detail.", "那个细微之处。"}}, {"细小","精细","细微"}),
    sense("动词", "处以罚款", "fine sb for speeding", "因超速处罚某人",
      {{"The court", "法院"}, {"fined the driver.", "对司机处以罚款。"}}, {"处以","对……罚款"}),
  },
  present = {
    sense("形容词", "在场的", "be present at a meeting", "出席会议",
      {{"Both students", "两名学生"}, {"were present.", "都到场了。"}}, {"在场","出席"}),
    sense("形容词", "目前的", "the present situation", "目前的情况",
      {{"We discussed", "我们讨论了"}, {"the present situation.", "目前的情况。"}}, {"目前","现在的","当前"}),
    sense("名词", "礼物", "a birthday present", "生日礼物",
      {{"He brought", "他带来了"}, {"a birthday present.", "一份生日礼物。"}}, {"礼物","礼品"}),
    sense("动词", "展示；陈述", "present the results", "展示结果",
      {{"They presented", "他们展示了"}, {"the results.", "结果。"}}, {"展示","呈现","陈述","提出"}),
    sense("名词", "现在", "at present", "目前",
      {{"At present,", "目前，"}, {"we have enough time.", "我们有足够的时间。"}}, {"当下","现在"}),
  },
  ["account for"] = {
    sense("动词短语", "占（一定比例）", "account for half the total", "占总数的一半",
      {{"Rent", "房租"}, {"accounts for", "占"}, {"half my income.", "我收入的一半。"}}, {"比例","占"}),
    sense("动词短语", "解释；说明原因", "account for a difference", "解释差异",
      {{"This", "这"}, {"accounts for", "解释了"}, {"the difference.", "这一差异。"}}, {"解释","原因","说明"}),
  },
  further = {
    sense("形容词", "进一步的；更多的", "further research", "进一步的研究",
      {{"We need", "我们需要"}, {"further research.", "进一步的研究。"}}, {"进一步的","更多的"}),
    sense("副词", "进一步；更远", "discuss it further", "进一步讨论此事",
      {{"Let's discuss it", "我们来讨论这件事"}, {"further.", "再深入一些。"}}, {"更远","程度"}),
    sense("动词", "促进；推进", "further a goal", "推进目标的实现",
      {{"The grant", "这笔资助"}, {"furthers our research.", "推动了我们的研究。"}}, {"促进","推进","推动"}),
  },
  feedback = {
    sense("名词", "反馈意见", "feedback on a draft", "对草稿的反馈",
      {{"She gave me", "她给了我"}, {"feedback", "反馈意见"}, {"on my draft.", "针对我的草稿。"}}, {"反馈","意见"}),
    sense("名词", "啸叫声", "microphone feedback", "麦克风啸叫",
      {{"We heard", "我们听到了"}, {"microphone feedback.", "麦克风的啸叫声。"}}, {"噪声","啸叫"}),
  },
}

local function trim(s)
  -- In some locales %s matches 0xA0, including the last byte of a UTF-8 character.
  local text = (s or ""):gsub("^[ \t\n\r\v\f]+", "")
  if text:find("^[ \t\n\r\v\f]", -1) then
    text = text:match("^(.*[^ \t\n\r\v\f])")
  end
  return text
end

local function lines(s)
  s = (s or ""):gsub("\\n", "\n"):gsub("\r", "\n"):gsub("　", " "):gsub("\x60", "")
  return s:gmatch("[^\n]+")
end

local function short(s, n)
  return s and s ~= "" and (utf8.len(s) or math.huge) <= n and s or nil
end

-- Omit internal record identifiers and path-like metadata from short notes.
local function hasMetadata(text)
  return text:find("%f[A-Z][A-Z][A-Z]+%-[A-Z][A-Z]+%f[^A-Z]")
    or text:find("/[%w_.%-]+/") or text:find("/[%w_%-]+%.%a%a+")
end

local function plainGloss(raw)
  -- Keep complete clauses, including negation. Never cut a word or a meaning
  -- in half merely to fit the window.
  for rawLine in lines(raw) do
    local line = trim(rawLine):gsub("^【.-】%s*", ""):gsub("^.-｜%s*", "")
    if hasMetadata(line) then line = "" end
    line = line:gsub("^%u%d+%s*：%s*", ""):gsub("^[a-z][a-z%. ]-：%s*", "")
    for _, prefix in ipairs({"名词","动词","形容词","副词","短语","本句义","本次语境"}) do
      line = line:gsub("^" .. prefix .. "：%s*", "")
    end
    local clause = trim((line:match("^(.-)。") or line))
    local simple = clause:match("^[%a'%s%-]+是%s*(.+)")
    if simple then
      simple = trim(simple):gsub("^动词", ""):gsub("^名词", "")
      local first = simple:match("^(.-)，") or simple:match("^(.-)；") or simple
      if short(first, 24) and logic.hasChinese(first) then return first end
    end
    if short(clause, 28) and logic.hasChinese(clause) then return clause end
    for _, marker in ipairs({"在这里表示","在此表示","在本句中指","本句指","作动词，","表示","在这里是","在此指","指的是"}) do
      local start = clause:find(marker, 1, true)
      if start then
        local tail = trim(clause:sub(start + #marker)):gsub("。$", "")
        tail = tail:match("^“(.-)”") or tail:match("^「(.-)」") or tail:match("^(.-)；") or tail
        if short(tail, 24) and logic.hasChinese(tail) then return tail end
      end
    end
    local first = trim(clause:match("^(.-)；"))
    if short(first, 24) and logic.hasChinese(first) then return first end
  end
end

local function hasHint(value, hint)
  return hint ~= "" and (value or ""):find(hint, 1, true) ~= nil
end

local function isUsefulNote(s)
  if not short(s, 46) or not logic.hasChinese(s) or hasMetadata(s) then return false end
  for _, marker in ipairs({"已掌握","掌握度","独立掌握","未观察","未见","未记录","本轮","原话",
      "capture","Capture","messages/","附件","助手","讲解后","用户","首译","复译","读成","译成了"}) do
    if hasHint(s, marker) then return false end
  end
  return not s:find("%d%d%d%d%-%d%d") and not s:find("%f[%a]m%d")
end

local function reviewHint(entry)
  local note = entry.review_note or ""
  for _, cue in ipairs({"下次：","下次","要点：","注意：","核实：","纠正："}) do
    local at = note:find(cue, 1, true)
    if at then
      local s = note:sub(at + #cue)
      s = trim((s:match("^(.-)。") or s:match("^([^\n]+)") or s))
      if isUsefulNote(s) then return s end
    end
  end
  for line in lines(note) do
    local s = trim(line:match("^(.-)。") or line)
    if isUsefulNote(s) then return s end
  end
end

local function originalPhrase(entry, term, selected)
  local function consider(text)
    local s = trim(text):gsub("[.,;:!?]+$", "")
    if not short(s, 55) or s:find("[^%a%s%-',’]") then return nil end
    local count, contains = 0, false
    for word in s:lower():gmatch("[%a'-]+") do
      count = count + 1
      if word == term or word == selected then contains = true end
    end
    if term:find(" ", 1, true) then contains = (" "..s:lower().." "):find(" "..term.." ", 1, true) ~= nil end
    if count >= 2 and count <= 7 and contains then return s end
  end
  for line in lines(entry.usage) do
    local phrase = consider(line:match("^([%a][%a%s%-',’]+)"))
    if phrase then return phrase end
  end
  return consider((entry.source_sentence or ""):match("^([^\n]+)"))
end

local function readingPart(entry, term)
  local first=(entry.meaning or ""):match("^[^\n]+") or ""
  for _,v in ipairs({{"^n%.","名词"},{"^noun","名词"},{"^名词","名词"},{"^v%.","动词"},
    {"^动词","动词"},{"^adj%.","形容词"},{"^形容词","形容词"},{"^adv%.","副词"},{"^副词","副词"}}) do
    if first:match(v[1]) then return v[2] end
  end
  if term:match("^%a+$") then
    local text=(" "..(entry.source_sentence or ""):lower().." "):gsub("[.,;:!?]", " ")
    if text:find(" the same "..term.." ",1,true) or text:find(" of the "..term.." ",1,true) then return "名词" end
  end
end

local function candidateFor(entry, senses, pos)
  local meaning = (entry.meaning or ""):match("^[^\n]+") or ""
  local best, score = nil, 0
  for i, s in ipairs(senses) do
    local hints = s.matches or {}
    if not s.matches then
      for hint in s.gloss:gsub("；", "\n"):gmatch("[^\n]+") do hints[#hints+1] = hint end
    end
    for _, hint in ipairs(hints) do
      if (not pos or pos == s.pos) and hasHint(meaning, hint) then
        local n = utf8.len(hint)
        if n > score then best, score = i, n end
      end
    end
  end
  return best
end

local corpus, sampleQuery, dictionary, dictionaryQuery
local batches = {}

function M.openCorpus(directory)
  M.closeCorpus()
  local localPath = directory .. "/offline-english.sqlite3"
  if hs.fs.attributes(localPath) then
    dictionary = hs.sqlite3.open(localPath, hs.sqlite3.OPEN_READONLY)
    if dictionary then
      dictionaryQuery = dictionary:prepare("SELECT canonical,gloss,parts,line_parts FROM entries WHERE word=?1")
        or dictionary:prepare("SELECT canonical,gloss,parts FROM entries WHERE word=?1")
    end
  end
  local path = directory .. "/short-examples.sqlite3"
  if not hs.fs.attributes(path) then return end
  corpus = hs.sqlite3.open(path, hs.sqlite3.OPEN_READONLY)
  if corpus then
    sampleQuery = corpus:prepare([[SELECT blocks, credit FROM examples
      WHERE examples MATCH ?1 AND instr(zh, ?2) > 0
      ORDER BY length(en), rowid LIMIT 1]])
  end
end

function M.closeCorpus()
  if dictionaryQuery then dictionaryQuery:finalize(); dictionaryQuery = nil end
  if dictionary then dictionary:close(); dictionary = nil end
  for _, query in pairs(batches) do query:finalize() end
  batches = {}
  if sampleQuery then sampleQuery:finalize(); sampleQuery = nil end
  if corpus then corpus:close(); corpus = nil end
end

function M.localEntry(text, withSize)
  if not dictionaryQuery then return end
  local key=trim(text):lower():gsub("’","'"):gsub("%s+"," ")
  dictionaryQuery:reset()
  local bound=dictionaryQuery:bind_values(key)
  local status=dictionaryQuery:step()
  if status~=hs.sqlite3.ROW then
    dictionaryQuery:reset()
    -- BUSY or another transient error is not a confirmed dictionary miss.
    if withSize==true and bound==hs.sqlite3.OK and status==hs.sqlite3.DONE then return nil,0 end
    return
  end
  local row=dictionaryQuery:get_values()
  dictionaryQuery:reset()
  local entry={ok=true,engine="local_dictionary",lookupTerm=row[1],result=row[2],
    lineParts=row[4] and hs.json.decode(row[4]), partsOfSpeech=hs.json.decode(row[3]) or {},partOfSpeechSource="dictionary",
    selectionKind=key:find(" ",1,true) and "phrase" or "word"}
  if withSize==true and bound==hs.sqlite3.OK then
    return entry,#row[1]+#row[2]+#row[3]+#(row[4] or "")
  end
  return entry
end

local function sampleHints(gloss)
  local parts = gloss:gsub("；", "\n"):gsub("、", "\n"):gmatch("[^\n]+")
  return function()
    for part in parts do
      local hint = trim(part):gsub("（.-）", ""):gsub("的$", ""):gsub("地$", "")
      -- %a can classify an individual byte of a Chinese character as a letter.
      if short(hint, 12) and logic.hasChinese(hint) and not hint:find("[A-Za-z]") then return hint end
    end
  end
end

local function oneSample(match, gloss)
  for hint in sampleHints(gloss) do
    sampleQuery:reset()
    if sampleQuery:bind_values(match, hint) == hs.sqlite3.OK and sampleQuery:step() == hs.sqlite3.ROW then
      local row = sampleQuery:get_values()
      sampleQuery:reset()
      return hs.json.decode(row[1]), row[2]
    end
  end
  sampleQuery:reset()
end

-- Aggregate only a winning key per hint, never the contents of all English hits.
-- Fixed-width length, sign group and hexadecimal rowid sort as length(en), rowid.
-- The decimal suffix keeps the full signed rowid for the join, even above 2^53.
local winner = "min(CASE WHEN instr(zh, ?) > 0 THEN sort_key END)"

local function sampleRows(match, hints, width)
  local batchQuery = batches[width]
  if not batchQuery then
    -- LIMIT -1 keeps this as a streaming subquery so overlapping hints
    -- share one sorting key per row without truncating the candidate set.
    batchQuery = corpus:prepare([[WITH hits AS (
      SELECT zh, printf('%08X%d%016llX:%lld', length(en), rowid >= 0, rowid, rowid) AS sort_key
      FROM examples WHERE examples MATCH ? LIMIT -1
    ), best(ids) AS (SELECT json_array(]]
      .. string.rep(winner, width, ",") .. [[) FROM hits)
      SELECT h.key+1, e.blocks, e.credit FROM best CROSS JOIN json_each(best.ids) AS h
      CROSS JOIN examples AS e WHERE e.rowid = substr(h.value, instr(h.value, ':')+1)]])
    if not batchQuery then return end
    batches[width] = batchQuery
  end
  if batchQuery:bind_values(match, table.unpack(hints, 1, width)) ~= hs.sqlite3.OK then
    batchQuery:reset()
    return
  end
  local rows = {}
  local status = batchQuery:step()
  while status == hs.sqlite3.ROW do
    local row = batchQuery:get_values()
    rows[row[1]] = row
    status = batchQuery:step()
  end
  batchQuery:reset()
  if status ~= hs.sqlite3.DONE then return end
  return rows
end

-- For a large card, each column belongs to one sense. Only ask for its
-- next hint if the previous one had no row, even when decoding would fail.
local function stagedSamples(match, hints, requests)
  local starts, picks = {}, {}
  for k, pair in ipairs(requests) do
    local i = pair[1]
    starts[i] = starts[i] or k
    if k - starts[i] >= 4 then return end
  end
  for rank = 0, 3 do
    local columns = {}
    for i, start in pairs(starts) do
      local pair = requests[start+rank]
      if not picks[i] and pair and pair[1] == i then columns[i] = hints[pair[2]] end
    end
    if not next(columns) then break end
    local rows = sampleRows(match, columns, 8)
    if not rows then return end
    for i, row in pairs(rows) do picks[i] = row end
  end
  return picks
end

local function batchSamples(match, senses)
  local hints, slots, requests, count = {}, {}, {}, 0
  local limit = 24
  for i, s in ipairs(senses) do
    if not s.blocks or #s.blocks == 0 then
      local start = #requests
      for hint in sampleHints(s.gloss) do
        if #requests == limit then
          -- Extend only for eight slots, four hints each, and at most
          -- 30 UTF-8 characters' worth of bytes per ordinary gloss.
          if limit == 32 or #senses > 8 then return end
          for _, item in ipairs(senses) do
            if type(item.gloss) ~= "string" or #item.gloss > 120 then return end
            if item.blocks and (type(item.blocks) ~= "table" or getmetatable(item.blocks) ~= nil) then return end
          end
          limit = 32
        end
        if not slots[hint] then hints[#hints+1] = hint; slots[hint] = #hints end
        requests[#requests+1] = {i, slots[hint]}
      end
      if #requests > start then count = count + 1 end
    end
  end
  -- Direct queries win for one or two senses. Pad unused parameters with
  -- NULL to share a bounded set of statements across larger cards.
  if count < 3 then return end
  if #requests > 24 then return stagedSamples(match, hints, requests) end
  local rows = sampleRows(match, hints, math.ceil(#hints / 8) * 8)
  if not rows then return end

  -- Resolve by the gloss's hint order, independent of the SQL result order.
  local picks = {}
  for _, pair in ipairs(requests) do
    local sense, slot = pair[1], pair[2]
    picks[sense] = picks[sense] or rows[slot]
  end
  return picks
end

local function dictionaryFallback(response)
  local senses, seen = {}, {}
  local pos = #(response.partsOfSpeech or {}) == 1 and response.partsOfSpeech[1] or ""
  if response.partOfSpeechSource == "system_tag" and pos ~= "" then pos = pos .. "（系统识别）" end
  local extra, lineIndex = {}, 0
  local function add(gloss, tag)
    local key = tag.."\0"..gloss
    if not seen[key] and short(gloss,30) and logic.hasChinese(gloss) then
      seen[key]=true
      senses[#senses+1]={gloss=gloss,pos=tag}
    end
  end
  for line in lines(response.result) do
    lineIndex=lineIndex+1
    local tag=(response.lineParts or {})[lineIndex] or pos
    local first=true
    for piece in line:gsub("；","\n"):gmatch("[^\n]+") do
      local gloss=trim(piece)
      if not gloss:match("^%[") then
        if first then add(gloss,tag) else extra[#extra+1]={gloss,tag} end
      end
      first=false
    end
  end
  for _,pair in ipairs(extra) do
    if #senses>=8 then break end
    add(pair[1],pair[2])
  end
  if #senses==0 and response.result and logic.hasChinese(response.result) then
    senses[1]={gloss=response.result,pos=pos}
  end
  return senses
end

function M.build(selected, response, entries)
  local term = (response.lookupTerm or selected):lower()
  local offline = response.lineParts and response or M.localEntry(selected)
  local primary = guides[selected:lower()] or guides[term] or response.senses
  local senses, parts, known = {}, {}, {}
  local function collect(tag)
    for name in (tag or ""):gsub("、","\n"):gmatch("[^\n]+") do
      if not known[name] then known[name]=true; parts[#parts+1]=name end
    end
  end
  local function append(s)
    senses[#senses+1]=s
    collect(s.pos)
  end
  if primary and #primary>0 then
    for _,s in ipairs(primary) do append(s) end
  else
    local source=response
    if response.engine=="local_dictionary" and offline and offline.lineParts then source=offline end
    for _,s in ipairs(dictionaryFallback(source)) do append(s) end
  end
  -- The native dictionary limits the number of examples. Include a sense
  -- for each additional class explicitly labelled by the bilingual lexicon.
  if offline and response.engine~="local_dictionary" then
    for _,s in ipairs(dictionaryFallback(offline)) do
      if s.pos~="" and not known[s.pos] then append(s) end
    end
  end
  if offline then for _,tag in ipairs(offline.partsOfSpeech) do collect(tag) end end
  if response.partOfSpeechSource~="system_tag" then
    for _,tag in ipairs(response.partsOfSpeech or {}) do collect(tag) end
  end
  local function signature(gloss, pos) return (pos or "").."\0"..gloss end
  local result, used, seenGloss = {}, {}, {}
  for _, entry in ipairs(entries or {}) do
    local pos = readingPart(entry,term)
    local idx = candidateFor(entry, senses, pos)
    local source = idx and senses[idx] or {}
    local gloss = idx and source.matches and source.gloss or plainGloss(entry.meaning) or source.gloss
    if gloss and not seenGloss[signature(gloss,pos or source.pos)] then
      local item = {gloss=gloss, pos=pos or source.pos, usage=source.usage, source=entry.source_sentence,
        blocks=source.blocks, exampleLabel=source.exampleLabel, learned=true, note=reviewHint(entry)}
      if not item.pos and #(response.partsOfSpeech or {}) == 1 then item.pos = response.partsOfSpeech[1] end
      if idx then used[idx] = true end
      if not source.matches then
        local phrase = originalPhrase(entry, term, selected:lower())
        if phrase then item.usage = {en=phrase} end
      end
      if item.note == gloss or item.note == term.." = "..gloss or (item.usage and item.usage.en == item.note) then item.note = nil end
      seenGloss[signature(gloss,item.pos)] = true; result[#result+1] = item
    end
  end
  for i, s in ipairs(senses) do
    if not used[i] and not seenGloss[signature(s.gloss,s.pos)] then
      result[#result+1] = {gloss=s.gloss,pos=s.pos,usage=s.usage,blocks=s.blocks,exampleLabel=s.exampleLabel}
      seenGloss[signature(s.gloss,s.pos)] = true
    end
  end
  local match = sampleQuery and term:find("^[A-Za-z][A-Za-z '%-]*$") and '"' .. term .. '"'
  local picks = match and #result >= 3 and batchSamples(match, result)
  for i, s in ipairs(result) do
    if not s.blocks or #s.blocks == 0 then
      local row = picks and picks[i]
      if row then
        s.blocks, s.credit = hs.json.decode(row[2]), row[3]
      elseif match and not picks then
        s.blocks, s.credit = oneSample(match, s.gloss)
      else
        s.blocks = nil
      end
      if s.blocks then s.exampleLabel = "短例句" end
    end
    if not s.usage then
      for _, b in ipairs(s.blocks or {}) do
        if b.en:lower():find(term, 1, true) and b.en:find(" ") then
          s.usage = {en=b.en:gsub("[.,!?]+$", ""), zh=b.zh:gsub("。$", "")}
          break
        end
      end
    end
  end
  for _,s in ipairs(result) do collect(s.pos) end
  -- Avoid listing the generic verb label alongside its more precise forms.
  local specificVerb=known["及物动词"] or known["不及物动词"]
  local specificArticle=known["定冠词"] or known["不定冠词"]
  for i=#parts,1,-1 do
    if (parts[i]=="动词" and specificVerb) or (parts[i]=="冠词" and specificArticle) then
      table.remove(parts,i)
    end
  end
  result.parts=parts
  return #result > 0 and result or nil
end


local function wordsWithOffsets(s)
  local out={}
  local ascii=s:gsub("’","'")
  local i=1
  while true do
    local a,b=ascii:find("[%a%d]+['%-]?[%a%d]*",i)
    if not a then break end
    local nextWord=ascii:find("[%a%d]",b+1)
    out[#out+1]={word=ascii:sub(a,b):lower(),a=a,b=b,tail=trim(ascii:sub(b+1,(nextWord or (#ascii+1))-1))}
    i=b+1
  end
  return out,ascii
end

local function lexicalSpan(tokens,term)
  local target=wordsWithOffsets(term)
  if #target==0 then return end
  for i=1,#tokens-#target+1 do
    local same=true
    for j,t in ipairs(target) do
      if tokens[i+j-1].word~=t.word or (j<#target and tokens[i+j-1].tail~="") then same=false;break end
    end
    if same then return i,i+#target-1 end
  end
end

-- Keep at most 64 keys and 32 KiB of raw key/value data for this card only.
local function cardLookup()
  local entries,slots,bytes={},64,32768
  return function(text)
    local cached=entries[text]
    if cached~=nil then return cached or nil end
    local entry,size=M.localEntry(text,slots>0)
    if size and #text+size<=bytes then
      entries[text]=entry or false
      slots,bytes=slots-1,bytes-#text-size
    end
    return entry
  end
end

local function phraseAt(tokens,first,last,selected,lookup)
  for size=math.min(5,#tokens),2,-1 do
    for a=math.max(1,last-size+1),math.min(first,#tokens-size+1) do
      local parts={}
      for j=a,a+size-1 do
        if j>a and tokens[j-1].tail~="" then break end
        parts[#parts+1]=tokens[j].word
      end
      if #parts==size then
        local term=table.concat(parts," ")
        local info=lookup(term)
        if info and info.lookupTerm:lower()==term then return term,a,a+size-1,info end
      end
    end
  end
  return selected,first,last
end

local function literalChunks(tokens,s,a,b)
  local function tail(i)
    local punct=tokens[i].tail:match("^[,.!?;:]+") or ""
    return tokens[i].b+#punct
  end
  local function block(lo,hi) return {en=trim(s:sub(tokens[lo].a,tail(hi))),zh=""} end
  local left,right=a,b
  local introduces=tokens[b].tail:find(",",1,true)
  if not introduces then
    while left>1 and a-left<3 and tokens[left-1].tail=="" do left=left-1 end
  end
  local available=math.max(1,9-(b-left+1))
  while right<#tokens and right-b<math.min(available,5) and (right==b or tokens[right].tail=="") do
    local nextWord=tokens[right+1].word
    if introduces and right>b+1 and ({often=true,usually=true,always=true,is=true,was=true,has=true,can=true})[nextWord] then break end
    right=right+1
  end
  local blocks={}
  if left<a then blocks[#blocks+1]=block(left,a-1) end
  local focus=#blocks+1;blocks[focus]=block(a,b)
  if right>b then blocks[#blocks+1]=block(b+1,right) end
  if #blocks==3 and blocks[1].en:lower():match("^an? ") and tokens[b+1] and tokens[b+1].word=="of" then
    return {{en=block(left,b).en,zh=""},blocks[3]},1
  end
  return blocks,focus
end

local origin={reading="阅读所学",bank="词库记录",draft="作文实写",revision="作文实改",habit="已选写法",
  practice="作文练用",coached="随课选练"}

local function personalSense(selected,response,c,rowSenses,lookup)
  local term=(response.lookupTerm or selected):lower()
  local sentence=c.sentence or ""
  local tokens,s=wordsWithOffsets(sentence)
  local a,b=lexicalSpan(tokens,selected)
  if not a then a,b=lexicalSpan(tokens,term) end
  if not a and not term:find(" ",1,true) then
    for i,t in ipairs(tokens) do
      local info=lookup(t.word)
      if info and info.lookupTerm:lower()==term then a,b=i,i;break end
    end
  end
  local form=c.form or ""
  local specific=form~="" and lexicalSpan(wordsWithOffsets(form),selected)~=nil
  if not specific and form~="" and (form:lower()==term or form:lower()==selected:lower()) then specific=true end
  local focus=specific and form or selected
  if utf8.len(focus)>65 or focus:find("[^%a%s'-]") then specific=false;focus=selected end
  local savedForm
  if specific and focus:find(" ",1,true) and selected:lower()~=focus:lower()
      and (c.meaning or "")=="" and not lookup(focus) then
    savedForm=focus; focus=selected; specific=false
  end
  local fa,fb=lexicalSpan(tokens,focus)
  local phraseInfo
  if fa then a,b=fa,fb end
  local confirmed=specific and plainGloss(c.meaning) or nil
  if not confirmed and a and (not specific or focus:lower()==selected:lower()) then
    local resolved,ra,rb,info=phraseAt(tokens,a,b,focus,lookup)
    if info and (not specific or (c.meaning or "")=="") then focus,a,b,phraseInfo=resolved,ra,rb,info end
  end
  local lexical=not confirmed and (phraseInfo or lookup(focus))
  local gloss=confirmed or (lexical and dictionaryFallback(lexical)[1] or {}).gloss or (rowSenses[1] or {}).gloss
  if not gloss then return end
  local blocks,focusIndex
  if a then blocks,focusIndex=literalChunks(tokens,s,a,b) end
  local exactBlock=blocks and focusIndex and trim(blocks[focusIndex].en:lower():gsub("[.,!?;:]$",""))==focus:lower()
  if exactBlock and (confirmed or (focus:find(" ",1,true) and lexical)) then blocks[focusIndex].zh=gloss end
  local label=origin[c.kind] or "个人记录"
  local tag=label.." · "..c.day
  local usage
  local pattern=specific and originalPhrase({usage=c.usage or ""},term,selected:lower()) or nil
  if savedForm then usage={en=savedForm}
  elseif pattern then usage={en=pattern}
  elseif focus:find(" ",1,true) then usage={en=focus}
  elseif not blocks and c.usage and isUsefulNote(c.usage) then usage={en=focus,zh=c.usage} end
  local note=(isUsefulNote(c.note) and c.note) or reviewHint({review_note=c.note})
  local kind=(c.kind=="revision" and "本人当次改句" or c.kind=="draft" and "本人当时原句" or c.kind=="habit" and "已选表达" or "学过的原句")
  return {gloss=gloss,usage=usage,source=sentence,blocks=blocks,focusIndex=focusIndex,term=focus,
    needsAlignment=blocks and #blocks>1 or nil,confirmedGloss=exactBlock and (confirmed or (phraseInfo and gloss)) or nil,
    pos=specific and readingPart({meaning=c.meaning},term) or nil, learned=true,
    origin=tag,day=c.day,exampleLabel=kind.."片段",note=note,historyId=c.id},confirmed
end

-- Check the whole tail once. Skipping a duplicate in the middle can change
-- which later sense or page sees a transient dictionary error.
local function sameMeaningToEnd(contacts,first)
  if getmetatable(contacts)~=nil or getmetatable(first)~=nil then return false end
  for i=2,#contacts do
    local c=contacts[i]
    if type(c)~="table" or getmetatable(c)~=nil or c.form~=first.form or c.meaning~=first.meaning
        or type(c.day)~="string" or type(c.sentence or "")~="string"
        or type(c.usage or "")~="string" or type(c.note or "")~="string" then return false end
  end
  return true
end

function M.withHistory(senses,selected,response,contacts,page)
  if not page and (not contacts or not contacts[1]) then return senses end
  local base=senses or {}
  local result,used={parts=base.parts},{}
  local lookup=M.localEntry
  if dictionaryQuery and contacts and (contacts[2] or (contacts[1] and page and page.sentence)) then
    lookup=cardLookup()
  end
  for i,c in ipairs(contacts or {}) do
    local match,confirmed=personalSense(selected,response,c,base,lookup)
    if match then
      local signature=match.term:lower().."\0"..match.gloss
      if not used[signature] then
        result[#result+1]=match;used[signature]=true
      end
      if #result>=2 then break end
      if i==1 and confirmed and page==nil and sameMeaningToEnd(contacts,c) then break end
    end
  end
  if page and page.blocks and #page.blocks>0 then
    local heading=page.meaning:gsub("，$",""):gsub("。$","")
    table.insert(result,1,{gloss=heading,term=page.form,usage={en=page.form},origin="当前课页词块",
      source=page.sentence,blocks=page.blocks,exampleLabel="当前原句节选",focusIndex=page.focusIndex})
  elseif page and page.sentence then
    local current=personalSense(selected,response,{form="",kind="draft",day="",sentence=page.sentence,id=0},base,lookup)
    if current then
      current.origin=page.origin or "当前课页";current.exampleLabel="当前原句节选"
      table.insert(result,1,current)
    end
  end
  if #result==0 then return senses end
  for _,s in ipairs(base) do
    if not s.learned or not result[1].historyId and not result[2] then
      if not s.learned or s.gloss~=result[1].gloss then result[#result+1]=s end
    elseif s.gloss~=result[1].gloss and s.gloss~=(result[2] or {}).gloss then
      result[#result+1]=s
    end
  end
  return result
end

return M
