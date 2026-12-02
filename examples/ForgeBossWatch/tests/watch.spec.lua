-- Offline spec for ForgeBossWatch (FR-10.8): only the Forge test boss counts.
local function cast(source, spell)
    forge.fire("COMBAT_LOG_EVENT_UNFILTERED", 1, "SPELL_CAST_START", "0xF13090F561000001", source, 0x10a48,
               "0x0000000000000002", "Test", 0x511, spell, "Spell", 16)
end

test("the boss's casts, yells and death are recorded", function()
    cast("Forge-Testboss", 116)
    cast("Forge Test Boss", 133)
    forge.fire("CHAT_MSG_MONSTER_YELL", "Phase zwei! Feuer!", "Forge-Testboss")
    forge.fire("COMBAT_LOG_EVENT_UNFILTERED", 2, "UNIT_DIED", "0x0000000000000000", nil, 0x80000000,
               "0xF13090F561000001", "Forge-Testboss", 0x10a48)
    expect(ForgeBossWatch.casts[116]).toBe(true)
    expect(ForgeBossWatch.casts[133]).toBe(true)
    expect(ForgeBossWatch.yells).toBe(1)
    expect(ForgeBossWatch.died).toBe(true)
end)

test("another caster or yeller changes nothing", function()
    local yells, died = ForgeBossWatch.yells, ForgeBossWatch.died
    ForgeBossWatch.died = false
    cast("Hogger", 686)
    forge.fire("CHAT_MSG_MONSTER_YELL", "Grr!", "Hogger")
    forge.fire("COMBAT_LOG_EVENT_UNFILTERED", 3, "UNIT_DIED", "0x0", nil, 0, "0xF1", "Hogger", 0)
    expect(ForgeBossWatch.casts[686]).toBe(nil)
    expect(ForgeBossWatch.yells).toBe(yells)
    expect(ForgeBossWatch.died).toBe(false)
    expect(died).toBe(true)
end)
