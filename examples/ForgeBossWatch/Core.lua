-- ForgeBossWatch: records what Forge's test boss does, as a boss addon would see it
-- (REQUIREMENTS.md FR-10.8). The acceptance plan reads ForgeBossWatch with global_equals.
-- The boss is not the player's target, so UNIT_SPELLCAST_START never fires for it in
-- 3.3.5a; its casts reach addons through the combat log.
local BOSS = { ["Forge Test Boss"] = true, ["Forge-Testboss"] = true }

ForgeBossWatch = { casts = {}, yells = 0, died = false }

local frame = CreateFrame("Frame")
frame:RegisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
frame:RegisterEvent("CHAT_MSG_MONSTER_YELL")
frame:SetScript("OnEvent", function(_, event, ...)
    if event == "CHAT_MSG_MONSTER_YELL" then
        local _, sender = ...
        if BOSS[sender] then ForgeBossWatch.yells = ForgeBossWatch.yells + 1 end
        return
    end
    local _, subevent, _, sourceName, _, _, destName, _, spellId = ...
    if subevent == "SPELL_CAST_START" and BOSS[sourceName] and type(spellId) == "number" then
        ForgeBossWatch.casts[spellId] = true
    elseif subevent == "UNIT_DIED" and BOSS[destName] then
        ForgeBossWatch.died = true
    end
end)
