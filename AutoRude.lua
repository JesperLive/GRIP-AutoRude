-- GRIP - Auto Rude: this addon does the /rude emote at players of the opposite faction.
-- The game makes a nameplate only for a player that you can attack. Thus the addon gets players
-- from the nameplates, the target, the mouseover, the focus, the soft targets and the targets of units.
-- It does one emote for each player: the first immediately, then one in each second at the maximum.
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

-- An array of entries { unit = unit token at the sighting, guid = GUID }.
local queue = {};

local ticker = nil;
-- The time from GetTime() of the last emote, or nil before the first emote.
local lastEmote = nil;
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
	if ticker ~= nil then
		return;
	end
	-- Do the first emote immediately, because a mouseover or a soft target can go away in less
	-- than INTERVAL. The limit of one emote in each INTERVAL stays.
	if lastEmote == nil or GetTime() - lastEmote >= INTERVAL then
		Process();
	end
	if ticker == nil and #queue > 0 then
		ticker = C_Timer.NewTicker(INTERVAL, Process);
	end
end

-- Gives a unit token that shows the player of the entry at this time, else nil.
-- The addon tries the token of the entry first. Then it gets a token from UnitTokenFromGUID.
local function CurrentToken(entry)
	if CandidateGuid(entry.unit) == entry.guid then
		return entry.unit;
	end
	if not UnitTokenFromGUID then
		return nil;
	end
	local token = UnitTokenFromGUID(entry.guid);
	if IsSecret(token) or type(token) ~= "string" then
		return nil;
	end
	if CandidateGuid(token) == entry.guid then
		return token;
	end
	return nil;
end

-- Does one emote at the maximum. The ticker starts this function one time in each INTERVAL.
-- Enqueue also starts it when the last emote is INTERVAL seconds ago or more.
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
	-- When no token shows the player of an entry at this time, remove the entry but do not
	-- record the GUID in done. Then the player can go into the queue again when a token shows it.
	while #queue > 0 do
		local entry = table.remove(queue, 1);
		local unit = CurrentToken(entry);
		if unit then
			done[entry.guid] = true;
			lastEmote = GetTime();
			PerformEmote("RUDE", unit);
			return;
		end
	end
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

-- The game makes a nameplate only for a player that you can attack. For each other player,
-- the addon uses the target, the mouseover, the focus, the soft targets and the targets of units.
function handlers.PLAYER_TARGET_CHANGED()
	Enqueue("target");
end

function handlers.UPDATE_MOUSEOVER_UNIT()
	Enqueue("mouseover");
end

function handlers.PLAYER_FOCUS_CHANGED()
	Enqueue("focus");
end

function handlers.PLAYER_SOFT_ENEMY_CHANGED()
	Enqueue("softenemy");
end

function handlers.PLAYER_SOFT_FRIEND_CHANGED()
	Enqueue("softfriend");
end

function handlers.PLAYER_SOFT_INTERACT_CHANGED()
	Enqueue("softinteract");
end

function handlers.UNIT_TARGET(unit)
	if IsSecret(unit) or type(unit) ~= "string" then
		return;
	end
	Enqueue(unit .. "target");
end

-- Examine the nameplates, the target and the focus at login and after a loading screen.
function handlers.PLAYER_ENTERING_WORLD()
	ScanPlates();
	Enqueue("target");
	Enqueue("focus");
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
-- Use RegisterEvent only for a name that the client knows, because RegisterEvent causes an
-- error for an unknown name. Some clients do not know PLAYER_SOFT_ENEMY_CHANGED.
local IsEventValid = C_EventUtils and C_EventUtils.IsEventValid;
for event in pairs(handlers) do
	if IsEventValid then
		if IsEventValid(event) then
			frame:RegisterEvent(event);
		end
	else
		pcall(frame.RegisterEvent, frame, event);
	end
end
