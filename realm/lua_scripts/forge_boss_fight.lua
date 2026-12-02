-- Addon Forge, boss_fight fixture (REQUIREMENTS.md FR-10.8, FR-10.13; SECURITY.md SC-014).
--
-- Steers Forge's own creature "Forge Test Boss" (entry 9500001, agent_scenarios/sql), which has
-- no AI script of its own. The fixture's bot asks with GM commands:
--
--   .forgeboss engage NAME    attack the character NAME, yell, cast the phase-1 spell
--   .forgeboss phase2 NAME    health just below 66%, yell, switch to the phase-2 spell
--   .forgeboss phase3 NAME    health just below 33%, yell, switch to the phase-3 spell
--
-- Only a GM character may ask, and only Forge's boss within 40 yards of it changes. Yells are in
-- the character's client language (deDE, otherwise English). The answer is a system message to
-- the asking character: "[ForgeBoss] <action> <n>" (n = bosses changed).
-- Kept and reviewed in this repository; Forge copies it into the realm's lua_scripts (FR-10.13).

local BOSS = 9500001
local RANGE = 40
local GM_RANK = 1                   -- SEC_MODERATOR and up
local PLAYER_EVENT_ON_COMMAND = 42
local CREATURE_EVENT_ON_LEAVE_COMBAT = 2
local CREATURE_EVENT_ON_DIED = 4
local CREATURE_EVENT_ON_REMOVE = 37
local LANG_UNIVERSAL = 0
local LOCALE_DEDE = 3               -- AzerothCore LocaleConstant; GetDbcLocale is the server's DBC language
local CAST_EVERY_MS = 6000

-- Rank-1 spells: little harm to the test character, three different schools.
local PHASES = {
    { spell = 116, health = nil,  enUS = "Phase one! Frost!",    deDE = "Phase eins! Frost!" },    -- Frostbolt
    { spell = 133, health = 0.65, enUS = "Phase two! Fire!",     deDE = "Phase zwei! Feuer!" },    -- Fireball
    { spell = 686, health = 0.32, enUS = "Phase three! Shadow!", deDE = "Phase drei! Schatten!" }, -- Shadow Bolt
}
local ACTIONS = { engage = 1, phase2 = 2, phase3 = 3 }

local phaseOf = {}                  -- creature GUIDLow -> phase

local function castPhaseSpell(eventId, delay, repeats, creature)
    local victim = creature:GetVictim()
    local phase = PHASES[phaseOf[creature:GetGUIDLow()] or 1]
    if victim then
        creature:CastSpell(victim, phase.spell, false)
    end
end

local function enterPhase(boss, target, number)
    local phase = PHASES[number]
    if phase.health then
        boss:SetHealth(math.max(1, math.floor(boss:GetMaxHealth() * phase.health)))
    end
    phaseOf[boss:GetGUIDLow()] = number
    boss:RemoveEvents()
    if number == 1 then
        boss:AttackStart(target)
    end
    boss:SendUnitYell(target:GetDbLocaleIndex() == LOCALE_DEDE and phase.deDE or phase.enUS, LANG_UNIVERSAL)
    castPhaseSpell(0, 0, 0, boss)
    boss:RegisterEvent(castPhaseSpell, CAST_EVERY_MS, 0)
end

local function onCommand(event, player, command)
    local action, name = string.match(command, "^forgeboss (%w+) (%a+)$")
    if not action and string.sub(command, 1, 9) ~= "forgeboss" then
        return                       -- every other command goes on as before
    end
    if not player or player:GetGMRank() < GM_RANK then
        return false
    end
    local number = action and ACTIONS[action]
    local target = number and #name >= 2 and #name <= 12 and GetPlayerByName(name)
    local changed = 0
    if target then
        for _, boss in ipairs(player:GetCreaturesInRange(RANGE, BOSS) or {}) do
            if boss:IsAlive() then
                enterPhase(boss, target, number)
                changed = changed + 1
            end
        end
    end
    player:SendBroadcastMessage("[ForgeBoss] " .. (number and action or "unknown") .. " " .. changed)
    return false                     -- handled: not an unknown command
end

local function onEnd(event, creature)
    creature:RemoveEvents()
    phaseOf[creature:GetGUIDLow()] = nil
end

RegisterPlayerEvent(PLAYER_EVENT_ON_COMMAND, onCommand)
RegisterCreatureEvent(BOSS, CREATURE_EVENT_ON_LEAVE_COMBAT, onEnd)
RegisterCreatureEvent(BOSS, CREATURE_EVENT_ON_DIED, onEnd)
RegisterCreatureEvent(BOSS, CREATURE_EVENT_ON_REMOVE, onEnd)
print("[ForgeBoss] loaded")
