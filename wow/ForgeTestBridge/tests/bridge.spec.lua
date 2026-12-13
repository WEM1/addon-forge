-- The bridge's SDK report contract, checked offline before any client run.

-- Errors these tests feed into the handler on purpose: the client's default handler (which the
-- bridge chains to) reports them too (FR-4.15); check that, then take them back.
local function expectedErrors(n)
    local errors = forge.errors()
    expect(#errors).toBe(n)
    for i = #errors, 1, -1 do table.remove(errors, i) end
end

test("RunJSON returns a complete v5 report with frames, chat, events and watched values", function()
    local frame = CreateFrame("Frame", "ProbeWindow", UIParent)
    local label = frame:CreateFontString(nil, "OVERLAY", "GameFontNormal")   -- the client needs a font
    label:SetText("Ready")
    ForgeTestBridge:RegisterFrame("ProbeWindow", frame)
    ForgeTestBridge:RegisterFrame("ProbeLabel", label)
    ProbeDB = { history = { { item = "Abyssal Crest" } } }
    DEFAULT_CHAT_FRAME:AddMessage("ProbeAddon: loaded")
    forge.fire("LOOT_OPENED")

    local encoded = ForgeTestBridge:RunJSON("smoke", "abc123", { "ProbeDB.history.1.item", "ProbeDB.history" })
    expect(encoded).toContain('"completed":true')
    expect(encoded).toContain('"schemaVersion":5')
    expect(encoded).toContain('"bridgeVersion":5')
    expect(encoded).toContain('"name":"bridge_loaded"')
    expect(encoded).toContain('"status":"passed"')
    expect(string.find(encoded, '"error":"nil"', 1, true)).toBeNil()
    expect(encoded).toContain('"ProbeWindow":{')
    expect(encoded).toContain('"text":"Ready"')
    expect(encoded).toContain('"ProbeAddon: loaded"')
    expect(encoded).toContain('"LOOT_OPENED":1')
    expect(encoded).toContain('"ProbeDB.history.1.item":"Abyssal Crest"')
    expect(encoded).toContain('"ProbeDB.history":"<table>"')
    expect(encoded).toContain('"counts":{"ProbeDB.history":1}')
end)

test("FR-5.2 v5 counts a watched table's array entries, capped, and only for tables", function()
    ProbeCount = { list = {}, big = {}, text = "x" }
    for i = 1, 1500 do ProbeCount.big[i] = i end
    expect(ForgeTestBridge:Count("ProbeCount.list")).toBe(0)
    expect(ForgeTestBridge:Count("ProbeCount.big")).toBe(1001)
    expect(ForgeTestBridge:Count("ProbeCount.text")).toBeNil()
    expect(ForgeTestBridge:Count("ProbeCount.none")).toBeNil()
    expect(ForgeTestBridge:Count("Probe[1]")).toBeNil()
    local encoded = ForgeTestBridge:RunJSON("smoke", "count1", { "ProbeCount.big", "ProbeCount.text" })
    expect(encoded).toContain('"counts":{"ProbeCount.big":1001}')
end)

test("FR-8.2 the bridge keeps a whole chat line with its channel, player and item links", function()
    -- Live run 12871ab90cda (2026-12-13): cut at 240 characters, RaidLedger's roll announcement lost its end.
    local line = "|Hchannel:RAID|h[Schlachtzug]|h |Hplayer:Forgetesters:1234:RAID|h[Forgetesters]|h: " .. string.rep("x", 251) .. " end"
    ForgeTestBridge.chat = {}
    DEFAULT_CHAT_FRAME:AddMessage(line)
    local kept = ForgeTestBridge.chat[#ForgeTestBridge.chat]
    expect(kept).toBe(line)
end)

test("FR-16.17 the bridge counts every chat line, also after its buffer drops old ones", function()
    local before = ForgeTestBridge.chatTotal
    for i = 1, 45 do DEFAULT_CHAT_FRAME:AddMessage("line " .. i) end
    expect(ForgeTestBridge.chatTotal).toBe(before + 45)
    expect(#ForgeTestBridge.chat).toBe(40)
    expect(ForgeTestBridge.chat[40]).toBe("line 45")
end)

test("RunJSON rejects unsafe suite names", function()
    expect(ForgeTestBridge:RunJSON("smoke; x", "1")).toContain('"completed":false')
end)

test("Read never calls functions and refuses odd paths", function()
    ProbeFn = function() error("must not be called") end
    expect(ForgeTestBridge:Read("ProbeFn")).toBe("<function>")
    expect(ForgeTestBridge:Read("Probe[1]")).toBeNil()
end)

test("repeated handler errors are stored once with a count", function()
    local handler = geterrorhandler()
    for _ = 1, 500 do handler("ChatFrame.lua:3330: Usage: ChatFrame1EditBox:SetText(\"text\")") end
    handler("Core.lua:9: different")
    expectedErrors(501)
    local encoded = ForgeTestBridge:RunJSON("smoke", "dedupe1", {})
    local _, copies = string.gsub(encoded, "ChatFrame.lua:3330", "")
    expect(copies).toBe(2)   -- once in errors, once as the errorCounts key
    expect(encoded).toContain(':500')
    expect(encoded).toContain("Core.lua:9: different")
end)


test("an error's source is the first addon on its stack, not a name in the message (FR-6.13)", function()
    local source = ForgeTestBridge.errorSource
    local stack = "Interface\\AddOns\\ForgeTestBridge\\Core.lua:228: in function <...>\n"
        .. "Interface\\AddOns\\Blizzard_Calendar\\Blizzard_Calendar.lua:90: in function 'x'\n"
        .. "Interface\\AddOns\\RaidLedger\\Core.lua:12: in function <...>\n"
    expect(source(stack)).toBe("RaidLedger")
    expect(source("Interface\\AddOns\\Blizzard_Calendar\\Blizzard_Calendar.lua:9: in main chunk\n"))
        .toBe("Blizzard_Calendar")
    expect(source("Interface\\FrameXML\\ChatFrame.lua:3330: in function <...>\n")).toBeNil()
    expect(source(nil)).toBeNil()
    -- The handler records the source with the message; a fake path in the message changes nothing.
    local handler = geterrorhandler()
    handler("Interface\\AddOns\\OtherAddon\\x.lua:1: not mine")
    expectedErrors(1)
    local encoded = ForgeTestBridge:RunJSON("smoke", "sources1", {})
    expect(encoded).toContain('"errorSources"')
    expect(encoded).toContain('"schemaVersion":5')
end)
