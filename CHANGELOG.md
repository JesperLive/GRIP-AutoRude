# Changelog

## \[v1.0.1\] - 2026-12-24

### Fixed

- `/autorude on` now also gives a `/rude` to the players of the opposite faction whose nameplates already show at that moment.

## \[v1.0.0\] - 2026-12-12

### Added

- The first release. The addon does the `/rude` emote one time at each player of the opposite faction near you.
- The addon also finds players that have no nameplate. The game makes a nameplate only for a player that you can attack. Thus the addon also examines your target, your mouseover, your focus, your soft targets and the targets of other units.
- The addon also finds players who use `/say` or do an emote near you. When no unit token shows such a player, the addon does the emote by the name of the player. A player who goes too far before the emote gets an emote with no target.
- The addon gets the faction of such a player from the race. A race with two factions, for example Pandaren, gives no faction. Thus such a player gets no emote from this source.
- The addon does not use `/yell`, because a yell goes farther than an emote. In WoW Forever, add-ons cannot read the combat log.
- Each player gets one `/rude` until the next login or UI reload. The addon does one emote in each 0.5 seconds at the maximum.
- The addon does the first emote immediately when the last emote is 0.5 seconds ago or more. Thus a short mouseover also gets its emote.
- At the time of the emote, the addon finds a unit token that shows the player at that time. When no token shows the player, the addon removes the player from the queue but does not record the emote. Thus the player can go into the queue again.
- When the game prevents the emote, the addon keeps the player in the queue and tries again.
- While an addon restriction is active, for example an encounter, the emotes wait. Combat does not stop the emotes.
- `/autorude on` and `/autorude off` start and stop the addon. The addon keeps the on or off value in its SavedVariables.
- The addon loads with no error on a client that does not have `PLAYER_SOFT_ENEMY_CHANGED` and the other soft target messages.
