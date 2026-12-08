-- Offline spec for ForgeInstanceWatch (FR-10.23): the instance, the saved line and the lock.
local ICC = "Icecrown Citadel"
local inside, locks, asked = false, {}, 0

before_load(function()
    forge.stub("INSTANCE_SAVED", "You are now saved to this instance")
    forge.stub("RequestRaidInfo", function() asked = asked + 1 end)
    forge.stub("GetInstanceInfo", function()
        if inside then return ICC, "raid", 2, "25 Player", 25, 0, true end
        return nil, "none", 0, "", 0, 0, nil
    end)
    forge.stub("GetNumSavedInstances", function() return #locks end)
    forge.stub("GetSavedInstanceInfo", function(i)
        local l = locks[i]
        if not l then return nil, 0, nil, 0, false, false, 0, false, 0, "" end
        return l[1], l[2], 600000, l[3], true, false, 7, true, 25, ""
    end)
end)

test("entering a raid instance records it and asks for its lock", function()
    inside = true
    forge.fire("PLAYER_ENTERING_WORLD")
    expect(ForgeInstanceWatch.kind).toBe("raid")
    expect(ForgeInstanceWatch.difficulty).toBe(2)
    expect(ForgeInstanceWatch.players).toBe(25)
    expect(asked).toBe(1)
    forge.fire("UPDATE_INSTANCE_INFO")
    expect(ForgeInstanceWatch.locked).toBe(false)
end)

test("the saved line and the lock of this instance are recorded", function()
    forge.fire("CHAT_MSG_SYSTEM", "Hogger says hello")
    expect(ForgeInstanceWatch.saved).toBe(false)
    locks = { { ICC, 4321, 1 }, { "Naxxramas", 99, 2 } }   -- another difficulty, another raid
    forge.fire("UPDATE_INSTANCE_INFO")
    expect(ForgeInstanceWatch.locked).toBe(false)
    forge.fire("CHAT_MSG_SYSTEM", INSTANCE_SAVED)
    expect(ForgeInstanceWatch.saved).toBe(true)
    expect(asked).toBe(2)
    locks[3] = { ICC, 12345, 2 }
    forge.fire("UPDATE_INSTANCE_INFO")
    expect(ForgeInstanceWatch.locked).toBe(true)
    expect(ForgeInstanceWatch.lockID).toBe("7:12345")
end)
