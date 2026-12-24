# GRIP - Auto Rude

A WoW addon. It does the `/rude` emote one time at each player of the opposite faction near you.

Part of GRIP (Gameplay Refinement & Interface Platform) by Sataana.

## How the addon operates

The game has no function that gives all the players near you. An addon can see a player only through a unit token or through a chat message. The game makes a nameplate only for a player that you can attack. Thus the addon examines a unit from each of these sources:

- a nameplate that shows (`NAME_PLATE_UNIT_ADDED`)
- your target (`PLAYER_TARGET_CHANGED`)
- your mouseover (`UPDATE_MOUSEOVER_UNIT`)
- your focus (`PLAYER_FOCUS_CHANGED`)
- your soft targets (`PLAYER_SOFT_ENEMY_CHANGED`, `PLAYER_SOFT_FRIEND_CHANGED` and `PLAYER_SOFT_INTERACT_CHANGED`)
- the target of an other unit (`UNIT_TARGET`)

The addon uses only the items of this list that the game client has. Some clients do not have the three soft target items. At login and after a loading screen, the addon also examines each nameplate that shows, your target and your focus.

The addon also examines each player who uses `/say` or does an emote near you (`CHAT_MSG_SAY`, `CHAT_MSG_EMOTE` and `CHAT_MSG_TEXT_EMOTE`). It does not examine `/yell`, because a yell goes farther than an emote. When a unit token shows the player, the addon uses that token. When no unit token shows the player, the addon gets the faction from the race of the player. Then it does the emote by the name of the player.

A player who goes too far before the emote gets an emote with no target. For a race with two factions, for example Pandaren, the addon cannot find the faction. Thus such a player gets no emote from the chat source.

In WoW Forever, add-ons cannot read the combat log. Thus the addon cannot use it to find players.

The addon adds the unit to a queue when:

- the unit is a player
- the faction of the unit and your faction are Alliance or Horde, and they are different
- the unit did not get the `/rude` from you after the last login or UI reload

When the last emote is 0.5 seconds ago or more, the addon does the emote immediately. Thus a short mouseover also gets its emote. After that, a ticker does one emote in each 0.5 seconds at the maximum. Each player gets one `/rude` until the next login or UI reload. While an addon restriction other than combat is active (for example an encounter), the queue waits. Combat does not stop the emotes.

At the time of the emote, the addon finds a unit token that shows the player at that time. When no token shows the player, the addon removes the player from the queue but does not record the emote. Thus the player can go into the queue again. A player from the chat source is different: the addon does the emote by name. When the game prevents the emote, the addon puts the player at the front of the queue and tries again at the next tick.

The addon uses `C_ChatInfo.PerformEmote("RUDE", unit)`, the same function as the `/rude` command. For a player from the chat source with no unit token, it uses the name of the player as `unit`. When the game does not have this function, the addon uses `DoEmote`. The game writes the emote line in the chat. The addon writes a chat line only after a slash command.

## Slash command

- `/autorude on` starts the addon. The addon then examines each nameplate that shows.
- `/autorude off` stops the addon and removes all units from the queue.
- `/autorude` with no text shows if the addon is on or off.

The addon keeps the on or off value in its SavedVariables (`GRIP_AutoRude_DB`). The addon is on by default.

## What you must do

Show the nameplates of enemy players. The game makes a nameplate only for a player that you can attack. For a player that you cannot attack, target the player, put the mouse on the player, or set the player as your focus. An example is a player of the opposite faction with no PvP flag. The addon also sees a player who uses `/say` or does an emote near you. The addon cannot see a player that no unit token and no chat message shows.

## Tests

`lua tests/test_autorude_scan.lua AutoRude.lua` with Lua 5.1, from the root of the repository. The test has stubs of the parts of Blizzard's UI code that the addon meets. It is not in the package.

## Release

A `v*` tag starts `.github/workflows/release.yml`. The BigWigs packager uploads to CurseForge when the repository has the `CF_API_KEY` secret, and to Wago when it has the `WAGO_API_TOKEN` secret. The packager does not upload WoW Forever files to WoWInterface, so the workflow step "Upload to WoWInterface" sends the zip to the WoWInterface update API. That step needs the `WOWI_API_TOKEN` secret and the `WOWI_ADDON_ID` repository variable, the id of the addon page on WoWInterface. When one of the two has no value, the step writes a notice and does not upload. The API cannot make an addon page, so the first upload is manual; then set `WOWI_ADDON_ID`.

## Licence

All rights reserved. See [LICENSE](LICENSE).
