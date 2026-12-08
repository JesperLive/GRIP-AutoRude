# GRIP - Auto Rude

A WoW addon. It does the `/rude` emote one time at each player of the opposite faction in nameplate range.

Part of GRIP (Gameplay Refinement & Interface Platform) by Sataana.

## How the addon operates

The game sends `NAME_PLATE_UNIT_ADDED` when a nameplate shows. The addon then examines the unit. It adds the unit to a queue when:

- the unit is a player
- the faction of the unit and your faction are Alliance or Horde, and they are different
- the unit did not get the `/rude` from you after the last login or UI reload

When the nameplate goes away, the game sends `NAME_PLATE_UNIT_REMOVED`, and the addon removes the unit from the queue. At login and after a loading screen, the addon also examines each nameplate that shows.

A ticker does one emote in each second at the maximum. Each player gets one `/rude` until the next login or UI reload. While an addon restriction is active (for example combat or an encounter), the queue waits.

The addon uses `C_ChatInfo.PerformEmote("RUDE", unit)`, the same function as the `/rude` command. When the game does not have this function, the addon uses `DoEmote`. The game writes the emote line in the chat. The addon writes a chat line only after a slash command.

## Slash command

- `/autorude on` starts the addon. The addon then examines each nameplate that shows.
- `/autorude off` stops the addon and removes all units from the queue.
- `/autorude` with no text shows if the addon is on or off.

The addon keeps the on or off value in its SavedVariables (`GRIP_AutoRude_DB`). The addon is on by default.

## What you must do

Show the nameplates of enemy players. The addon cannot see a player that has no nameplate.

## Release

A `v*` tag starts `.github/workflows/release.yml`. The BigWigs packager uploads to CurseForge when the repository has the `CF_API_KEY` secret, and to Wago when it has the `WAGO_API_TOKEN` secret. The workflow gives the packager no WoWInterface token. Thus the packager does not upload to WoWInterface. Upload the zip from the GitHub release to WoWInterface manually.

## Licence

All rights reserved. See [LICENSE](LICENSE).
