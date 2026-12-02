-- Addon Forge, boss_loot fixture (REQUIREMENTS.md FR-10.19, FR-10.13; SECURITY.md SC-014).
--
-- Icecrown Citadel's boss chests carry GO_FLAG_NOT_SELECTABLE (0x10) in gameobject_template_addon;
-- inside the instance its script clears the flag when the boss dies. The fixture spawns a chest in
-- the open world, so its bot asks this script to clear the flag the same way:
--
--   .forgechest unlock
--
-- Only a GM character may ask, and only Forge's own chest entries within 30 yards of it change: the
-- flag is cleared on the live object, nothing is created, deleted or written to a database. The
-- answer is a system message to that character: "[ForgeChest] unlocked <n>".
-- Kept and reviewed in this repository; Forge copies it into the realm's lua_scripts (FR-10.13).

local CHESTS = {
    201873, -- Gunship Armory, Alliance, 10 normal
    202178, -- Gunship Armory, Horde, 10 normal
    202239, -- Deathbringer's Cache, 10 normal
    201959, -- Cache of the Dreamwalker, 10 normal
}
local GAMEOBJECT_FLAGS = 9          -- update field (AzerothCore UpdateFields.h)
local GO_FLAG_NOT_SELECTABLE = 0x10
local RANGE = 30
local GM_RANK = 1                   -- SEC_MODERATOR and up
local PLAYER_EVENT_ON_COMMAND = 42

local function onCommand(event, player, command)
    if command ~= "forgechest unlock" then
        return                       -- every other command goes on as before
    end
    if not player or player:GetGMRank() < GM_RANK then
        return false
    end
    local unlocked = 0
    for _, entry in ipairs(CHESTS) do
        for _, chest in ipairs(player:GetGameObjectsInRange(RANGE, entry) or {}) do
            chest:RemoveFlag(GAMEOBJECT_FLAGS, GO_FLAG_NOT_SELECTABLE)
            unlocked = unlocked + 1
        end
    end
    player:SendBroadcastMessage("[ForgeChest] unlocked " .. unlocked)
    return false                     -- handled: not an unknown command
end

RegisterPlayerEvent(PLAYER_EVENT_ON_COMMAND, onCommand)
print("[ForgeChest] loaded")
