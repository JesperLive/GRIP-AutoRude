-- Stub test of the nameplate scan of AutoRude.lua for Lua 5.1:  lua tests/test_autorude_scan.lua AutoRude.lua
-- The plates carry the field that Blizzard's code writes (unitToken), and not namePlateUnitToken, which no client sets.
local path = assert(arg and arg[1], "give the path of AutoRude.lua")
local realprint = print
local passed, failed = 0, 0
local function check(ok, name)
    if ok then
        passed = passed + 1
    else
        failed = failed + 1
        realprint("FAIL: " .. name)
    end
end

local function fresh(enabled)
    local env = { emotes = {}, units = {}, now = 100, events = {}, prints = {} }
    _G.print = function(s)
        env.prints[#env.prints + 1] = s
    end
    _G.SlashCmdList = {}
    _G.GRIP_AutoRude_DB = { enabled = enabled }
    _G.Enum = {
        AddOnRestrictionType = { Combat = 0, Encounter = 1 },
        AddOnRestrictionState = { Inactive = 0, Activating = 1, Active = 2 },
    }
    _G.C_RestrictedActions = {
        GetAddOnRestrictionState = function()
            return 0
        end,
    }
    _G.C_ChatInfo = {
        PerformEmote = function(name, target)
            env.emotes[#env.emotes + 1] = name .. ":" .. tostring(target)
            return false
        end,
    }
    _G.issecretvalue = function()
        return false
    end
    _G.GetTime = function()
        return env.now
    end
    _G.UnitExists = function(u)
        return env.units[u] ~= nil
    end
    _G.UnitIsPlayer = function(u)
        return env.units[u] ~= nil and env.units[u].player == true
    end
    _G.UnitFactionGroup = function(u)
        if u == "player" then
            return "Alliance"
        end
        return env.units[u] and env.units[u].faction
    end
    _G.UnitGUID = function(u)
        return env.units[u] and env.units[u].guid
    end
    _G.UnitTokenFromGUID = function(g)
        for u, x in pairs(env.units) do
            if x.guid == g then
                return u
            end
        end
    end
    _G.C_Timer = {
        NewTicker = function(_, fn)
            local t = { fn = fn }
            function t:Cancel()
                self.dead = true
            end
            env.ticker = t
            return t
        end,
    }
    _G.C_NamePlate = {
        GetNamePlates = function()
            local t = {}
            for u in pairs(env.units) do
                if u:find("^nameplate") then
                    t[#t + 1] = { unitToken = u }
                end
            end
            return t
        end,
    }
    _G.C_EventUtils = {
        IsEventValid = function()
            return true
        end,
    }
    _G.CreateFrame = function()
        local f = {}
        function f:SetScript(_, fn)
            env.on = fn
        end
        function f:RegisterEvent(e)
            env.events[e] = true
        end
        return f
    end
    assert(loadfile(path))("GRIP-AutoRude", {})
    function env.fire(ev, ...)
        env.on(nil, ev, ...)
    end
    function env.tick()
        env.now = env.now + 0.5
        if env.ticker and not env.ticker.dead then
            env.ticker.fn()
        end
    end
    return env
end
local function horde(guid)
    return { player = true, faction = "Horde", guid = guid }
end

-- the addon is off while two players of the other faction already have a nameplate
local e = fresh(false)
e.units.nameplate1 = horde("Player-1-A")
e.units.nameplate2 = { player = false, faction = "Horde", guid = "Creature-1" }
e.units.nameplate3 = { player = true, faction = "Alliance", guid = "Player-1-B" }
e.units.nameplate40 = horde("Player-1-C")
for u in pairs(e.units) do
    e.fire("NAME_PLATE_UNIT_ADDED", u)
end
check(#e.emotes == 0, "1 off: no emote")
SlashCmdList.GRIPAUTORUDE("on")
check(
    #e.emotes == 1,
    "2 /autorude on does the first emote at once at a plate that already shows, emotes: " .. #e.emotes
)
e.tick()
e.tick()
e.tick()
table.sort(e.emotes)
check(
    table.concat(e.emotes, " ") == "RUDE:nameplate1 RUDE:nameplate40",
    "3 both enemy players get one, nobody else: " .. table.concat(e.emotes, " ")
)
SlashCmdList.GRIPAUTORUDE("on")
e.tick()
check(#e.emotes == 2, "4 a second /autorude on gives no second emote")
-- on from the start: the login scan and the events give one emote, not two
e = fresh(true)
e.units.nameplate1 = horde("Player-2-A")
e.fire("PLAYER_ENTERING_WORLD")
e.fire("NAME_PLATE_UNIT_ADDED", "nameplate1")
e.tick()
e.tick()
check(#e.emotes == 1, "5 login scan and event: one emote, emotes: " .. #e.emotes)
-- a plate that shows at login and gets no event of its own: the login scan alone finds it
e = fresh(true)
e.units.nameplate7 = horde("Player-3-A")
e.fire("PLAYER_ENTERING_WORLD")
e.tick()
check(#e.emotes == 1, "5b the login scan alone, emotes: " .. #e.emotes)
-- no plates at all
e = fresh(false)
SlashCmdList.GRIPAUTORUDE("on")
check(#e.emotes == 0, "6 no plates")
realprint(string.format("AutoRude scan: %d passed, %d failed", passed, failed))
os.exit(failed == 0 and 0 or 1)
