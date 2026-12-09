# Changelog

## \[Unreleased\]

### Changed

- The addon also finds players that have no nameplate. The game makes a nameplate only for a player that you can attack. Thus the addon also examines your target, your mouseover, your focus, your soft targets and the targets of other units.
- The addon does the first emote immediately when the last emote is one second ago or more. Thus a short mouseover also gets its emote. The limit of one emote in each second stays.
- At the time of the emote, the addon finds a unit token that shows the player at that time. When no token shows the player, the addon removes the player from the queue but does not record the emote. Thus the player can go into the queue again.
- The addon loads with no error on a client that does not have `PLAYER_SOFT_ENEMY_CHANGED` and the other soft target messages.

## \[v1.0.0\] - 2026-12-08

### Added

- The first release. The addon does the `/rude` emote one time at each player of the opposite faction in nameplate range.
- Each player gets one `/rude` until the next login or UI reload. The addon does one emote in each second at the maximum.
- While an addon restriction is active, for example combat or an encounter, the emotes wait.
- `/autorude on` and `/autorude off` start and stop the addon. The addon keeps the on or off value in its SavedVariables.
