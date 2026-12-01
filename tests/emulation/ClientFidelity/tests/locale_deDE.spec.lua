-- A German world (FR-4.12): the emulation's own client texts are the deDE client's
-- (Interface\FrameXML\GlobalStrings.lua of locale-deDE.MPQ), and GetLocale answers deDE.
before_load(function() forge.locale("deDE") end)

local function listen(event)
    local got = {}
    local f = CreateFrame("Frame")
    f:RegisterEvent(event)
    f:SetScript("OnEvent", function(_, _, msg) table.insert(got, msg) end)
    return got
end

test("GetLocale and the client's own texts are German", function()
    expect(GetLocale()).toBe("deDE")
    expect(RANDOM_ROLL_RESULT).toBe("%1$s würfelt. Ergebnis: %2$d (%3$d-%4$d)")
    expect(ERR_NOT_IN_GROUP).toBe("Ihr seid in keiner Gruppe.")
    expect(TARGET_TOKEN_NOT_FOUND).toBe("<kein Ziel>")
end)

test("a roll is announced in German", function()
    local got = listen("CHAT_MSG_SYSTEM")
    forge.roll("Bot", 42, 1, 100)
    expect(got[1]).toBe("Bot würfelt. Ergebnis: 42 (1-100)")
end)
