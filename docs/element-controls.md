# Element settings controls

Baseline: Element Desktop 1.12.25. The [registry](element-settings.md) gives the storage levels for each key. The scope below is where the dialog writes. A test describes what to observe; a script name identifies an automated check.

## User settings > Appearance

Sources: [Appearance tab][appearance], [theme selector][theme], [layout switcher][layout] and [font scaling][font].

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Match system theme | On by default | Device, if the OS reports a theme | Change the OS theme with the room open. The room and settings should follow. Turn it off and repeat; the selected theme should stay put. |
| Theme | Light by default when not following the system; dark, light high contrast and configured themes when available | Device override; individual choices disabled while following system | Change the background and foreground in an open room. Compare both choices after restart and on a second device. `--windows` checks light, dark and restart. |
| Add custom theme | URL, initially empty | Custom themes Labs feature; list saved to account | Import a theme with a unique name and color, select it and inspect the room. An invalid response must leave the previous list available. |
| Cancel theme import | Action after opening the URL editor | Dialog only | Type a URL and cancel. Reopen: the field is empty and the list is unchanged. |
| Delete custom theme | One action per imported theme | Account, same Labs prerequisite | Remove the active theme. Check fallback on this device and disappearance from the other device's theme list. |
| Message layout | Modern by default; Bubbles or IRC | Device override, with account and deployment fallbacks | Modern combines consecutive messages by one sender; Bubbles draws a background; IRC puts the sender beside the message. `--element-appearance` checks the latter two in chat and restarts in Bubbles. |
| Compact layout | Off by default | Device, enabled only for Modern | Measure the vertical distance between two messages before and after toggling. Switch to IRC and back; the Modern choice should survive. |
| Font size | 9 through 18 in one-pixel steps, then 20 through 36 in two-pixel steps; defaults to the platform font size | Device | At the minimum and maximum, inspect the preview, the room and line wrapping. Reset to the labeled default, restart, then compare another device. |
| Show / hide advanced | Initially collapsed | Dialog only, requires the advanced-settings UI feature | Expand to reach font settings; collapse without changing the selected font. |
| Use bundled emoji font | On by default | Device, advanced section | Compare a supported emoji with the bundled face and with an OS face that has different glyphs; ordinary letters should not change. |
| Use a system font | Off by default | Device, advanced section | Enable an installed font, then disable it. Check the preview and chat return to the app font. |
| System font name | Initially empty | Device, editable only with system font enabled | Compare a proportional face to a monospace face in a line containing `iiiiWWWW`; reopen settings and check the stored name. |
| Image size in the timeline | Default or Large; initially Default | Account | `--element-appearance` changes to Large in Element, measures the same decoded picture in Chatrix, restores Default in Chatrix and reopens the control in Element. |

## User settings > Sidebar > Spaces to show

Source: [Sidebar tab][sidebar]. Element writes both settings to `im.vector.web.settings`. Changing one group must preserve the other entries in `Spaces.enabledMetaSpaces`.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Home | On by default; can re-enable a previously disabled Home | Account; disabled once checked | Start with Home off in account data, enable it, then check a DM and an ungrouped room appear there. |
| Show all rooms | Off by default | Account; requires Home | `--element-sidebar` enables it in Element and checks a space child appears in Chatrix's Home. Disable in Chatrix. Check Home keeps the DM and ungrouped room after restart. |
| Rooms outside of a space | Off by default | Account | `--element-sidebar` enables the group in Chatrix, checks the Element checkbox and reopens Chatrix. The group must contain the ungrouped room and exclude both the DM and the space child. |
| Video rooms and conferences | Off by default | Account; requires the video rooms feature. A configured guest call service changes the description. | `--element-sidebar` checks the control is absent without the prerequisite, then enables the group in Element. Only the joined call room appears in Chatrix, including after restart. Disable in Chatrix and check the Element checkbox and unrelated account settings. |

[appearance]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/AppearanceUserSettingsTab.tsx
[theme]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/ThemeChoicePanel.tsx
[layout]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/LayoutSwitcher.tsx
[font]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/FontScalingPanel.tsx
[sidebar]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/SidebarUserSettingsTab.tsx
