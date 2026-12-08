-- GRIP - Auto Rude: this addon does the /rude emote at players of the opposite faction.
-- When a nameplate of such a player shows, the addon adds the player to a queue.
-- It does the emote one time for each player, with one emote in each second at the maximum.
-- The slash commands /autorude on and /autorude off start and stop the addon.
-- The source of the API facts is grip_hub, build 12.1.7.71319.

local addonName = ...;

-- Stop here when the game does not have the emote API. Then the addon does not make its frame.
local PerformEmote = (C_ChatInfo and C_ChatInfo.PerformEmote) or DoEmote;
if not PerformEmote then
	return;
end

-- The addon examines each value from the game that can be secret with this function first.
-- The addon ignores a unit when a value about it is secret.
local IsSecret = issecretvalue or function()
	return false;
end;

-- The time in seconds between two emotes. The server limit is one emote in each 0.25 seconds.
local INTERVAL = 1;

local PREFIX = "|cff00cc66GRIP-AutoRude:|r ";

-- The GUIDs of the players that got the /rude. The addon does not keep this table in
-- SavedVariables, thus a login or a UI reload removes its entries.
local done = {};

-- An array of entries { unit = nameplate unit token, guid = GUID }.
local queue = {};

local ticker = nil;
local Process;

-- Tells if the addon is on. The addon is on by default. It is off only after
-- the /autorude off command.
local function IsOn()
	return not (type(GRIP_AutoRude_DB) == "table" and GRIP_AutoRude_DB.enabled == false);
end

-- Tells if an addon restriction is active or starts. Then the emote must wait.
-- If a value is secret, the function tells that a restriction is active.
local function Restricted()
	if not C_RestrictedActions or not Enum.AddOnRestrictionType or not Enum.AddOnRestrictionState then
		return false;
	end
	local GetState = C_RestrictedActions.GetAddOnRestrictionState;
	local IsActive = C_RestrictedActions.IsAddOnRestrictionActive;
	if not GetState and not IsActive then
		return false;
	end
	local inactive = Enum.AddOnRestrictionState.Inactive;
	for _, kind in pairs(Enum.AddOnRestrictionType) do
		if GetState then
			local state = GetState(kind);
			if IsSecret(state) or state ~= inactive then
				return true;
			end
		else
			local active = IsActive(kind);
			if IsSecret(active) or active then
				return true;
			end
		end
	end
	return false;
end

-- Gives the GUID of the unit when the unit is a player of the opposite faction, else nil.
local function CandidateGuid(unit)
	local exists = UnitExists(unit);
	if IsSecret(exists) or not exists then
		return nil;
	end
	local isPlayer = UnitIsPlayer(unit);
	if IsSecret(isPlayer) or not isPlayer then
		return nil;
	end
	local mine = UnitFactionGroup("player");
	local theirs = UnitFactionGroup(unit);
	if IsSecret(mine) or IsSecret(theirs) or type(mine) ~= "string" or type(theirs) ~= "string" then
		return nil;
	end
	if mine == "Neutral" or theirs == "Neutral" or mine == theirs then
		return nil;
	end
	local guid = UnitGUID(unit);
	if IsSecret(guid) or type(guid) ~= "string" then
		return nil;
	end
	return guid;
end

-- Adds the unit to the queue when it is a player of the opposite faction that did not get the /rude.
local function Enqueue(unit)
	if not IsOn() then
		return;
	end
	if IsSecret(unit) or type(unit) ~= "string" then
		return;
	end
	local guid = CandidateGuid(unit);
	if guid == nil or done[guid] then
		return;
	end
	for _, entry in ipairs(queue) do
		if entry.guid == guid then
			return;
		end
	end
	queue[#queue + 1] = { unit = unit, guid = guid };
	if ticker == nil then
		ticker = C_Timer.NewTicker(INTERVAL, Process);
	end
end

-- Removes each entry of the queue that has this nameplate unit token.
local function Dequeue(unit)
	if IsSecret(unit) or type(unit) ~= "string" then
		return;
	end
	for i = #queue, 1, -1 do
		if queue[i].unit == unit then
			table.remove(queue, i);
		end
	end
end

-- Does one emote at the maximum. The ticker starts this function one time in each INTERVAL.
function Process()
	if #queue == 0 then
		if ticker then
			ticker:Cancel();
		end
		ticker = nil;
		return;
	end
	-- When the addon is off, remove all entries and stop the ticker.
	if not IsOn() then
		queue = {};
		if ticker then
			ticker:Cancel();
		end
		ticker = nil;
		return;
	end
	-- Keep the entries while a restriction is active.
	if Restricted() then
		return;
	end
	local entry = table.remove(queue, 1);
	-- Stop when the token shows a different unit or no unit at this time.
	if CandidateGuid(entry.unit) ~= entry.guid then
		return;
	end
	done[entry.guid] = true;
	PerformEmote("RUDE", entry.unit);
end

-- Examines each nameplate that shows at this time.
local function ScanPlates()
	for _, plate in ipairs(C_NamePlate.GetNamePlates()) do
		local token = plate.namePlateUnitToken;
		if not IsSecret(token) and type(token) == "string" then
			Enqueue(token);
		end
	end
end

local handlers = {};

function handlers.ADDON_LOADED(name)
	if name ~= addonName then
		return;
	end
	GRIP_AutoRude_DB = GRIP_AutoRude_DB or {};
	if GRIP_AutoRude_DB.enabled == nil then
		GRIP_AutoRude_DB.enabled = true;
	end
end

function handlers.NAME_PLATE_UNIT_ADDED(unit)
	Enqueue(unit);
end

function handlers.NAME_PLATE_UNIT_REMOVED(unit)
	Dequeue(unit);
end

-- Examine the nameplates that show at login and after a loading screen.
function handlers.PLAYER_ENTERING_WORLD()
	ScanPlates();
end

-- Starts or stops the addon. Each other text shows the condition of the addon.
local function SlashCommand(msg)
	msg = string.match(string.lower(msg or ""), "^%s*(.-)%s*$");
	if type(GRIP_AutoRude_DB) ~= "table" then
		GRIP_AutoRude_DB = {};
	end
	if msg == "on" then
		GRIP_AutoRude_DB.enabled = true;
		print(PREFIX .. "the addon is on.");
		ScanPlates();
	elseif msg == "off" then
		GRIP_AutoRude_DB.enabled = false;
		queue = {};
		if ticker then
			ticker:Cancel();
		end
		ticker = nil;
		print(PREFIX .. "the addon is off.");
	else
		print(PREFIX .. "the addon is " .. (IsOn() and "on" or "off") .. ". Use /autorude on or /autorude off.");
	end
end

SLASH_GRIPAUTORUDE1 = "/autorude";
SlashCmdList["GRIPAUTORUDE"] = SlashCommand;

local frame = CreateFrame("Frame");
frame:SetScript("OnEvent", function(_, event, ...)
	handlers[event](...);
end);
for event in pairs(handlers) do
	frame:RegisterEvent(event);
end
