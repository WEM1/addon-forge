-- ForgeInstanceWatch: records the raid instance the player is in and the lock the
-- server gives at a boss kill, as a raid addon would see them (REQUIREMENTS.md
-- FR-10.23). The acceptance plan reads ForgeInstanceWatch with global_equals.
ForgeInstanceWatch = { kind = "none", difficulty = 0, players = 0, saved = false, locked = false, lockID = "",
                       lockDifficulty = 0 }

-- The instance's difficulty arrives with the world (SMSG_INSTANCE_DIFFICULTY); read it again on every
-- later instance event, as the minimap's difficulty flag does.
local function readInstance()
    local w = ForgeInstanceWatch
    local name, kind, difficulty, _, players = GetInstanceInfo()
    w.name, w.kind, w.difficulty, w.players = name, kind or "none", difficulty or 0, players or 0
end

local frame = CreateFrame("Frame")
frame:RegisterEvent("PLAYER_ENTERING_WORLD")
frame:RegisterEvent("PLAYER_DIFFICULTY_CHANGED")
frame:RegisterEvent("CHAT_MSG_SYSTEM")
frame:RegisterEvent("UPDATE_INSTANCE_INFO")
frame:SetScript("OnEvent", function(_, event, message)
    local w = ForgeInstanceWatch
    if event == "PLAYER_ENTERING_WORLD" or event == "PLAYER_DIFFICULTY_CHANGED" then
        readInstance()
        if w.kind == "raid" then RequestRaidInfo() end
    elseif event == "CHAT_MSG_SYSTEM" then
        -- The first boss kill binds the player: the client shows INSTANCE_SAVED.
        if INSTANCE_SAVED and message == INSTANCE_SAVED then
            w.saved = true
            RequestRaidInfo()
        end
    else
        readInstance()
        for i = 1, (GetNumSavedInstances() or 0) do
            local name, low, _, difficulty, locked, _, high, isRaid = GetSavedInstanceInfo(i)
            if name and name == w.name and isRaid and locked and (low or 0) > 0 then
                w.lockDifficulty = difficulty
                if difficulty == w.difficulty then w.locked, w.lockID = true, (high or 0) .. ":" .. low end
            end
        end
    end
end)
