-- GRIP - Auto Rude: this addon does the /rude emote at players of the opposite faction.
-- The game makes a nameplate only for a player that you can attack. Thus the addon gets players
-- from the nameplates, the target, the mouseover, the focus, the soft targets and the targets of units.
-- It does one emote for each player: the first immediately, then one in each 0.5 seconds at the maximum.
--
-- The addon also gets players who use /say or do an emote near you. When no unit token shows such a
-- player, the addon does the emote by name. A player who is too far gets an emote with no target.
-- The slash commands /autorude on and /autorude off start and stop the addon.
-- The source of the API facts is grip_hub, build 12.1.7.71319.

local addonName = ...

-- Stop here when the game does not have the emote API. Then the addon does not make its frame.
local PerformEmote = (C_ChatInfo and C_ChatInfo.PerformEmote) or DoEmote
if not PerformEmote then
    return
end

-- The addon examines each value from the game that can be secret with this function first.
-- The addon ignores a unit when a value about it is secret.
local IsSecret = issecretvalue or function()
    return false
end

-- The time in seconds between two emotes. The server limit is one emote in each 0.25 seconds.
local INTERVAL = 0.5

local PREFIX = "|cff00cc66GRIP-AutoRude:|r "

-- The GUIDs of the players that got the /rude. The addon does not keep this table in
-- SavedVariables, thus a login or a UI reload removes its entries.
local done = {}

-- An array of entries { unit = unit token at the sighting, guid = GUID, name = player name }.
-- Only an entry from the chat source has a name, and it has no unit token.
local queue = {}

local ticker = nil
-- The time from GetTime() of the last emote, or nil before the first emote.
local lastEmote = nil
local Process

-- Tells if the addon is on. The addon is on by default. It is off only after
-- the /autorude off command.
local function IsOn()
    return not (type(GRIP_AutoRude_DB) == "table" and GRIP_AutoRude_DB.enabled == false)
end

-- Tells if an addon restriction other than combat is active or starts. Then the emote must wait.
-- On a client that has no Combat type, the function examines each type.
-- If a value is secret, the function tells that a restriction is active.
--
-- The Combat restriction does not stop the emote. A measurement on 2026-12-09 showed this.
-- PerformEmote("RUDE", "target") from /run did the emote and gave the value "false".
-- At that time, the condition of the Combat type was Active. The condition of each other type
-- was Inactive.
local function Restricted()
    if not C_RestrictedActions or not Enum.AddOnRestrictionType or not Enum.AddOnRestrictionState then
        return false
    end
    local GetState = C_RestrictedActions.GetAddOnRestrictionState
    local IsActive = C_RestrictedActions.IsAddOnRestrictionActive
    if not GetState and not IsActive then
        return false
    end
    local inactive = Enum.AddOnRestrictionState.Inactive
    local combat = Enum.AddOnRestrictionType.Combat
    for _, kind in pairs(Enum.AddOnRestrictionType) do
        -- Do not examine the Combat type.
        if combat == nil or kind ~= combat then
            if GetState then
                local state = GetState(kind)
                if IsSecret(state) or state ~= inactive then
                    return true
                end
            else
                local active = IsActive(kind)
                if IsSecret(active) or active then
                    return true
                end
            end
        end
    end
    return false
end

-- Gives the GUID of the unit when the unit is a player of the opposite faction, else nil.
local function CandidateGuid(unit)
    local exists = UnitExists(unit)
    if IsSecret(exists) or not exists then
        return nil
    end
    local isPlayer = UnitIsPlayer(unit)
    if IsSecret(isPlayer) or not isPlayer then
        return nil
    end
    local mine = UnitFactionGroup("player")
    local theirs = UnitFactionGroup(unit)
    if IsSecret(mine) or IsSecret(theirs) or type(mine) ~= "string" or type(theirs) ~= "string" then
        return nil
    end
    if mine == "Neutral" or theirs == "Neutral" or mine == theirs then
        return nil
    end
    local guid = UnitGUID(unit)
    if IsSecret(guid) or type(guid) ~= "string" then
        return nil
    end
    return guid
end

-- Tells if the queue has an entry with this GUID.
local function Queued(guid)
    for _, entry in ipairs(queue) do
        if entry.guid == guid then
            return true
        end
    end
    return false
end

-- Puts the entry at the end of the queue. Then it does the first emote or starts the ticker.
local function AddEntry(entry)
    queue[#queue + 1] = entry
    if ticker ~= nil then
        return
    end
    -- Do the first emote immediately, because a mouseover or a soft target can go away in less
    -- than INTERVAL. The limit of one emote in each INTERVAL stays.
    if lastEmote == nil or GetTime() - lastEmote >= INTERVAL then
        Process()
    end
    if ticker == nil and #queue > 0 then
        ticker = C_Timer.NewTicker(INTERVAL, Process)
    end
end

-- Adds the unit to the queue when it is a player of the opposite faction that did not get the /rude.
local function Enqueue(unit)
    if not IsOn() then
        return
    end
    if IsSecret(unit) or type(unit) ~= "string" then
        return
    end
    local guid = CandidateGuid(unit)
    if guid == nil or done[guid] or Queued(guid) then
        return
    end
    AddEntry({ unit = unit, guid = guid })
end

-- A table from the English race name to "Alliance" or "Horde". The addon makes it one time.
-- A race with two factions, for example Pandaren, and a race with no faction get no faction.
local raceFactions = nil

local function RaceFaction(englishRace)
    if raceFactions == nil then
        raceFactions = {}
        local GetRaceInfo = C_CreatureInfo and C_CreatureInfo.GetRaceInfo
        local GetFactionInfo = C_CreatureInfo and C_CreatureInfo.GetFactionInfo
        if GetRaceInfo and GetFactionInfo then
            -- The race IDs are less than 256. The functions give nil for an unknown race ID.
            for raceID = 1, 255 do
                local race = GetRaceInfo(raceID)
                local faction = GetFactionInfo(raceID)
                local name = not IsSecret(race) and type(race) == "table" and race.clientFileString
                local tag = not IsSecret(faction) and type(faction) == "table" and faction.groupTag
                if not IsSecret(name) and type(name) == "string" and not IsSecret(tag) then
                    if
                        (tag ~= "Alliance" and tag ~= "Horde")
                        or (raceFactions[name] ~= nil and raceFactions[name] ~= tag)
                    then
                        raceFactions[name] = false
                    else
                        raceFactions[name] = tag
                    end
                end
            end
        end
    end
    return raceFactions[englishRace] or nil
end

-- Gives "Alliance" or "Horde" for the player with this GUID, else nil.
local function GuidFaction(guid)
    if not GetPlayerInfoByGUID then
        return nil
    end
    local _, _, _, englishRace = GetPlayerInfoByGUID(guid)
    if IsSecret(englishRace) or type(englishRace) ~= "string" then
        return nil
    end
    return RaceFaction(englishRace)
end

-- The chat source: a player who uses /say or does an emote near you. The arguments are the
-- second and the twelfth values of the CHAT_MSG_SAY, CHAT_MSG_EMOTE and CHAT_MSG_TEXT_EMOTE payload.
-- When no unit token shows the player, the entry has the name and no token. Then Process
-- does the emote by name.
local function OnChat(_, playerName, _, _, _, _, _, _, _, _, _, guid)
    if not IsOn() then
        return
    end
    if IsSecret(playerName) or IsSecret(guid) or type(playerName) ~= "string" or type(guid) ~= "string" then
        return
    end
    if UnitTokenFromGUID then
        local token = UnitTokenFromGUID(guid)
        if not IsSecret(token) and type(token) == "string" then
            Enqueue(token)
            return
        end
    end
    if playerName == "" or string.sub(guid, 1, 7) ~= "Player-" or done[guid] or Queued(guid) then
        return
    end
    local myGuid = UnitGUID("player")
    if IsSecret(myGuid) or guid == myGuid then
        return
    end
    local mine = UnitFactionGroup("player")
    if IsSecret(mine) or (mine ~= "Alliance" and mine ~= "Horde") then
        return
    end
    local theirs = GuidFaction(guid)
    if theirs == nil or theirs == mine then
        return
    end
    AddEntry({ unit = nil, guid = guid, name = playerName })
end

-- Gives a unit token that shows the player of the entry at this time, else nil.
-- The addon tries the token of the entry first. Then it gets a token from UnitTokenFromGUID.
local function CurrentToken(entry)
    if entry.unit ~= nil and CandidateGuid(entry.unit) == entry.guid then
        return entry.unit
    end
    if not UnitTokenFromGUID then
        return nil
    end
    local token = UnitTokenFromGUID(entry.guid)
    if IsSecret(token) or type(token) ~= "string" then
        return nil
    end
    if CandidateGuid(token) == entry.guid then
        return token
    end
    return nil
end

-- Does one emote at the maximum. The ticker starts this function one time in each INTERVAL.
-- AddEntry also starts it when the last emote is INTERVAL seconds ago or more.
function Process()
    if #queue == 0 then
        if ticker then
            ticker:Cancel()
        end
        ticker = nil
        return
    end
    -- When the addon is off, remove all entries and stop the ticker.
    if not IsOn() then
        queue = {}
        if ticker then
            ticker:Cancel()
        end
        ticker = nil
        return
    end
    -- Keep the entries while a restriction is active.
    if Restricted() then
        return
    end
    -- When no token shows the player of an entry from the chat source, do the emote by name.
    -- When the player is too far, the game does the emote with no target.
    -- When no token shows the player of an other entry, remove the entry but do not record the
    -- GUID in done. Then the player can go into the queue again when a token shows it.
    while #queue > 0 do
        local entry = table.remove(queue, 1)
        local unit = CurrentToken(entry) or entry.name
        if unit then
            -- PerformEmote gives the value "true" when the game prevents the emote and does no emote
            -- (ChatFrameEditBox.lua puts the value in "restricted"). Then put the entry at the
            -- front of the queue again. The ticker tries again after INTERVAL. A secret value or
            -- an other value counts as an emote, because the game can have done the emote. Thus
            -- the addon does not do a second emote at the same player.
            local restricted = PerformEmote("RUDE", unit)
            if not IsSecret(restricted) and restricted == true then
                table.insert(queue, 1, entry)
                return
            end
            done[entry.guid] = true
            lastEmote = GetTime()
            return
        end
    end
end

-- Examines each nameplate that shows at this time. The unit tokens of the nameplates are
-- nameplate1 to nameplate40, and Enqueue ignores a token that has no unit.
local function ScanPlates()
    for i = 1, 40 do
        Enqueue("nameplate" .. i)
    end
end

local handlers = {}

function handlers.ADDON_LOADED(name)
    if name ~= addonName then
        return
    end
    GRIP_AutoRude_DB = GRIP_AutoRude_DB or {}
    if GRIP_AutoRude_DB.enabled == nil then
        GRIP_AutoRude_DB.enabled = true
    end
end

function handlers.NAME_PLATE_UNIT_ADDED(unit)
    Enqueue(unit)
end

-- The game makes a nameplate only for a player that you can attack. For each other player,
-- the addon uses the target, the mouseover, the focus, the soft targets and the targets of units.
function handlers.PLAYER_TARGET_CHANGED()
    Enqueue("target")
end

function handlers.UPDATE_MOUSEOVER_UNIT()
    Enqueue("mouseover")
end

function handlers.PLAYER_FOCUS_CHANGED()
    Enqueue("focus")
end

function handlers.PLAYER_SOFT_ENEMY_CHANGED()
    Enqueue("softenemy")
end

function handlers.PLAYER_SOFT_FRIEND_CHANGED()
    Enqueue("softfriend")
end

function handlers.PLAYER_SOFT_INTERACT_CHANGED()
    Enqueue("softinteract")
end

function handlers.UNIT_TARGET(unit)
    if IsSecret(unit) or type(unit) ~= "string" then
        return
    end
    Enqueue(unit .. "target")
end

handlers.CHAT_MSG_SAY = OnChat
handlers.CHAT_MSG_EMOTE = OnChat
handlers.CHAT_MSG_TEXT_EMOTE = OnChat

-- Examine the nameplates, the target and the focus at login and after a loading screen.
function handlers.PLAYER_ENTERING_WORLD()
    ScanPlates()
    Enqueue("target")
    Enqueue("focus")
end

-- Starts or stops the addon. Each other text shows the condition of the addon.
local function SlashCommand(msg)
    msg = string.match(string.lower(msg or ""), "^%s*(.-)%s*$")
    if type(GRIP_AutoRude_DB) ~= "table" then
        GRIP_AutoRude_DB = {}
    end
    if msg == "on" then
        GRIP_AutoRude_DB.enabled = true
        print(PREFIX .. "the addon is on.")
        ScanPlates()
    elseif msg == "off" then
        GRIP_AutoRude_DB.enabled = false
        queue = {}
        if ticker then
            ticker:Cancel()
        end
        ticker = nil
        print(PREFIX .. "the addon is off.")
    else
        print(PREFIX .. "the addon is " .. (IsOn() and "on" or "off") .. ". Use /autorude on or /autorude off.")
    end
end

SLASH_GRIPAUTORUDE1 = "/autorude"
SlashCmdList["GRIPAUTORUDE"] = SlashCommand

local frame = CreateFrame("Frame")
frame:SetScript("OnEvent", function(_, event, ...)
    handlers[event](...)
end)
-- Use RegisterEvent only for a name that the client knows, because RegisterEvent causes an
-- error for an unknown name. Some clients do not know PLAYER_SOFT_ENEMY_CHANGED.
local IsEventValid = C_EventUtils and C_EventUtils.IsEventValid
for event in pairs(handlers) do
    if IsEventValid then
        if IsEventValid(event) then
            frame:RegisterEvent(event)
        end
    else
        pcall(frame.RegisterEvent, frame, event)
    end
end
