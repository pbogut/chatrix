import { div } from "gpui-kit";
import { InputState, TextareaState, Textarea, h_flex } from "gpui-base";
import { details, perform } from "account";

const desktopNotifications = ["notificationsEnabled", "notificationBodyEnabled", "audioNotificationsEnabled"];
const recipients = "blacklistUnverifiedDevices";
const openId = "widgetOpenIDPermissions";
const timeline = [
  ["showRedactions", "hideRedactions"], ["showJoinLeaves", "hideJoinLeaves"],
  ["showDisplaynameChanges", "hideDisplaynameChanges"], ["showAvatarChanges", "hideAvatarChanges"],
  ["showReadReceipts", "hideReadReceipts"], ["showChatEffects", "showChatEffects"],
];
const settings = [
  [recipients, recipients],
  ...timeline,
  ["sendReadReceipts", "sendReadReceipts"],
  ["deviceNotificationsEnabled", "deviceNotificationsEnabled"],
  ...desktopNotifications.map(key => [key, key]),
  ["Notifications.alwaysShowBadgeCounts", "Notifications.alwaysShowBadgeCounts"],
  ["notificationSound", "notificationSound"],
  ["Widgets.pinned", "Widgets.pinned"],
  ["Widgets.layout", "Widgets.layout"],
  ["RightPanel.phasesGlobal", "RightPanel.phasesGlobal"],
  ["RightPanel.phases", "RightPanel.phases"],
  ["feature_hidebold", "feature_hidebold"],
  ["Notifications.showbold", "Notifications.showbold"],
  ["Notifications.tac_only_notifications", "Notifications.tac_only_notifications"],
  ["alwaysShowTimestamps", "alwaysShowTimestamps"],
  ["showTwelveHourTimestamps", "showTwelveHourTimestamps"],
  ["userTimezone", "userTimezone"],
  ["userTimezonePublish", "userTimezonePublish"],
  ["ircDisplayNameWidth", "ircDisplayNameWidth"],
  ["layout", "layout"],
  ["theme", "theme"],
  ["language", "language"],
  ["Performance.addSendMessageTimingMetadata", "Performance.addSendMessageTimingMetadata"],
  ["custom_themes", "custom_themes"],
  ["use_system_theme", "use_system_theme"],
  ["useCompactLayout", "useCompactLayout"],
  ["Images.size", "Images.size"],
  ["fontSizeDelta", "fontSizeDelta"],
  ["useSystemFont", "useSystemFont"],
  ["systemFont", "systemFont"],
  ["useBundledEmojiFont", "useBundledEmojiFont"],
  ["MessageComposerInput.showPollsButton", "MessageComposerInput.showPollsButton"],
  ["MessageComposerInput.showStickersButton", "MessageComposerInput.showStickersButton"],
  ["MessageComposerInput.useMarkdown", "MessageComposerInput.useMarkdown"],
  ["MessageComposerInput.suggestEmoji", "MessageComposerInput.dontSuggestEmoji"],
  ["MessageComposerInput.autoReplaceEmoji", "MessageComposerInput.autoReplaceEmoji"],
  ["MessageComposerInput.ctrlEnterToSend", "MessageComposerInput.ctrlEnterToSend"],
  ["MessageComposerInput.surroundWith", "MessageComposerInput.surroundWith"],
  ["MessageComposerInput.insertTrailingColon", "MessageComposerInput.insertTrailingColon"],
  ["scrollToBottomOnMessageSent", "scrollToBottomOnMessageSent"],
  ["autocompleteDelay", "autocompleteDelay"],
  ["crawlerSleepTime", "crawlerSleepTime"],
  ["enableEventIndexing", "enableEventIndexing"],
  ["readMarkerInViewThresholdMs", "readMarkerInViewThresholdMs"],
  ["readMarkerOutOfViewThresholdMs", "readMarkerOutOfViewThresholdMs"],
  ["autoplayGifs", "autoplayGifs"],
  ["autoplayVideo", "autoplayVideo"],
  ["TextualBody.enableBigEmoji", "TextualBody.disableBigEmoji"],
  ["sendTypingNotifications", "dontSendTypingNotifications"],
  ["showTypingNotifications", "showTypingNotifications"],
  ["ctrlFForSearch", "ctrlFForSearch"],
  ["SpotlightSearch.showNsfwPublicRooms", "SpotlightSearch.showNsfwPublicRooms"],
  ["SpotlightSearch.recentSearches", "SpotlightSearch.recentSearches"],
  ["mjolnirRooms", "mjolnirRooms"],
  ["mjolnirPersonalRoom", "mjolnirPersonalRoom"],
  ["breadcrumb_rooms", "breadcrumb_rooms"],
  ["breadcrumbs", "breadcrumbs"],
  ["useCustomFontSize", "useCustomFontSize"],
  ["recent_emoji", "recent_emoji"],
  ["room_directory_servers", "room_directory_servers"],
  ["RoomList.showSections", "RoomList.showSections"],
  ["RoomList.backgroundImage", "RoomList.backgroundImage"],
  ["RoomList.CustomSectionData", "RoomList.CustomSectionData"],
  ["RoomList.OrderedCustomSections", "RoomList.OrderedCustomSections"],
  ["RoomList.panelSize", "RoomList.panelSize"],
  ["RoomList.isPanelCollapsed", "RoomList.isPanelCollapsed"],
  ["RoomList.preferredSorting", "RoomList.preferredSorting"],
  ["RoomList.showMessagePreview", "RoomList.showMessagePreview"],
  ["Spaces.allRoomsInHome", "Spaces.allRoomsInHome"],
  ["Spaces.enabledMetaSpaces", "Spaces.enabledMetaSpaces"],
  ["releaseAnnouncementData", "releaseAnnouncementData"],
  ["Spaces.showPeopleInSpace", "Spaces.showPeopleInSpace"],
  ["developerMode", "developerMode"],
  ["enableWidgetScreenshots", "enableWidgetScreenshots"],
  [openId, openId],
  ["allowedWidgets", "allowedWidgets"],
  ["deviceClientInformationOptIn", "deviceClientInformationOptIn"],
  ["analyticsOptIn", "analyticsOptIn"],
  ["pseudonymousAnalyticsOptIn", "pseudonymousAnalyticsOptIn"],
  ["integrationProvisioning", "integrationProvisioning"],
  ["showHiddenEventsInTimeline", "showHiddenEventsInTimeline"],
  ["lowBandwidth", "lowBandwidth"],
  ["promptBeforeInviteUnknownUsers", "promptBeforeInviteUnknownUsers"],
  ["urlPreviewsEnabled", "urlPreviewsEnabled"],
  ["urlPreviewsEnabled_e2ee", "urlPreviewsEnabled_e2ee"],
  ["showMediaEventIds", "showMediaEventIds"],
  ["mediaPreviewConfig", "mediaPreviewConfig"],
  ["blockInvites", "blockInvites"],
  ["inviteRules", "inviteRules"],
  ["Pill.shouldShowPillAvatar", "Pill.shouldHidePillAvatar"],
  ["useOnlyCurrentProfiles", "useOnlyCurrentProfiles"],
  ["showCodeLineNumbers", "showCodeLineNumbers"],
  ["expandCodeByDefault", "expandCodeByDefault"],
  ["enableSyntaxHighlightLanguageDetection", "enableSyntaxHighlightLanguageDetection"],
];
const scopes = [["device", "Device"], ["roomDevice", "Room on this device"],
  ["personal", "Your account in this room"], ["account", "Account"], ["shared", "Shared room"],
  ["platform", "Platform"], ["config", "Deployment"]];
const roomScopes = new Set(["roomDevice", "personal", "shared"]);

const display = value => typeof value === "object" ? JSON.stringify(value) : String(value);

function settingDefinition([name, key], definition) {
  const {type, minimum, maximum, choices} = definition;
  const parts = ["Type: " + type, "Default: " + JSON.stringify(definition.default)];
  if (minimum != null && maximum != null) parts.push(`Range: ${minimum} to ${maximum}`);
  if (choices) parts.push("Choices: " + choices.map(value => JSON.stringify(value)).join(", "));
  if (name !== key) parts.push("Inverse of " + key);
  return parts.join(" · ");
}

function timelineDefinition([name, key], data, state) {
  const locked = name === "showChatEffects" && state.reducedMotion;
  const levels = ["device", "roomDevice", "personal", "account", "config"];
  if (name !== "showReadReceipts") levels.push("shared");
  const value = scope => {
    const stored = data[scope]?.[key];
    return stored == null ? null : name === key ? stored : !stored;
  };
  return {
    timeline:true, type:"boolean", scopes:levels, default:true, locked,
    lockReason:locked ? "Chat effects are off while your system requests reduced motion." : null,
    global:!locked && (value("global") ?? true), effective:!locked && (value("effective") ?? true),
    ...Object.fromEntries(levels.map(scope => [scope, value(scope)])),
  };
}

export class SettingsExplorer {
  constructor(room) {
    this.room = room;
    this.focusFilter = true;
    this.query = InputState.new({placeholder:"Filter settings"});
    this.query.on("change", (_, cx) => { this.expanded = null; cx.notify(); });
    this.query.on("submit", (_, cx) => {
      if (this.busy || this.setting || this.roomRevision == null) return;
      const matches = this.matches();
      if (matches.length === 1) { this.setting = matches[0]; cx.notify(); }
    });
  }
  matches() {
    const extra = Object.keys(this.definitions).filter(key => key.startsWith("UIFeature.") || key.startsWith("Electron.") || key.startsWith("debug_")).map(key => [key, key]);
    const query = this.query.value().toLowerCase();
    return settings.concat(extra).filter(([name]) => name.toLowerCase().includes(query));
  }
  canEdit(definition, scope, state) {
    return definition?.scopes.includes(scope) && !definition.locked && scope !== "config"
      && !(definition.timeline && this.timelineError)
      && (scope !== "shared" || this.data?.canPublish)
      && !(state.guest && ["account", "personal", "shared"].includes(scope));
  }
  startEdit(setting, scope, cx) {
    this.setting = setting;
    this.scope = scope;
    this.expanded = null;
    this.edit = TextareaState.new({value:JSON.stringify(this.value(scope))});
    this.edit.focus();
    cx.notify();
  }
  load(cx) {
    this.busy = true; this.error = ""; cx.notify();
    const revision = details(this.room).roomStateRevision;
    cx.spawn(async cx => {
      try {
        const [roomSettings, recipients, placements, permissions, approvals] = await Promise.all([
          this.readRoomSettings(),
          perform("recipientSettings", this.room),
          perform("widgetPlacementSettings", this.room, "read", "", ""),
          perform(openId).catch(error => ({type:"widgetOpenId", locked:true, scopes:["device"], default:{allow:[], deny:[]},
            lockReason:"Could not read widget permissions: " + error})),
          perform("allowedWidgets", this.room, "read", ""),
        ]);
        Object.assign(this, {recipients, placements, openId:permissions, approvals});
        this.applyRoomSettings(revision, roomSettings);
      }
      catch (e) { this.error = String(e.message || e); }
      this.busy = false; cx.notify();
    });
  }
  readRoomSettings() {
    return Promise.allSettled([
      perform("roomTimelineSettings", this.room, "read", "", ""),
      perform("notificationSettings", this.room, "read", "", ""),
    ]);
  }
  applyRoomSettings(revision, [timeline, alerts]) {
    this.roomRevision = revision;
    this.timelineError = this.notificationError = "";
    if (timeline.status === "fulfilled") this.data = timeline.value;
    else this.timelineError = "Could not read timeline settings: " + timeline.reason;
    if (alerts.status === "fulfilled") this.notifications = alerts.value;
    else {
      this.notificationError = "Could not read notification settings: " + alerts.reason;
      for (const setting of Object.values(this.notifications ?? {})) {
        setting.locked = true;
        setting.lockReason = this.notificationError;
      }
    }
  }
  refreshRoomSettings(revision, cx) {
    const previous = this.data, notifications = this.notifications;
    if (this.roomRevision == null || this.busy || this.refreshing || this.roomRevision === revision) return;
    // The toolbox can inspect a different room from the open conversation.
    // Refresh its cached state without remounting the input or replacing unsaved JSON.
    this.refreshing = true;
    cx.spawn(async cx => {
      try {
        const results = await this.readRoomSettings();
        if (this.busy || this.data !== previous || this.notifications !== notifications) return;
        this.applyRoomSettings(revision, results);
      } finally {
        this.refreshing = false;
        cx.notify();
      }
    });
  }
  value(scope, setting = this.setting) {
    const definition = this.definitions[setting[0]];
    // A room-only setting can have a null global value and a nonempty room value.
    if (scope === "global" && definition && !("global" in definition)) return definition.effective;
    return definition?.[scope] ?? null;
  }
  levels(page, button, label, definition, state) {
    for (const room of [false, true]) {
      const levels = scopes.filter(([scope]) => roomScopes.has(scope) === room && definition.scopes.includes(scope));
      if (!levels.length) continue;
      page.child(div().font_semibold().child(room ? "Room overrides" : "Global overrides"));
      for (const [scope, title] of levels) {
        const writable = this.canEdit(definition, scope, state);
        const text = `${title}: ${JSON.stringify(this.value(scope))} · ${writable ? "Editable" : "Read only"}`;
        page.child(h_flex().items_center().gap(8)
          .child(label(text).role("status").accessibility_label(text).flex_1().min_w(0))
          .when(writable && !this.edit, el => el.child(button("edit-setting-" + scope, "Edit " + title,
            cx => this.startEdit(this.setting, scope, cx)))));
      }
    }
    return page;
  }
  save(cx) {
    const [name, key] = this.setting, scope = this.scope;
    const state = details(this.room), definition = state.scopedSettings[name] ?? this.definitions[name];
    let value;
    try {
      if (!this.canEdit(definition, scope, state))
        throw new Error(definition?.lockReason || "This setting is no longer editable.");
      value = JSON.parse(this.edit.value());
      if (value !== null && definition?.type === "integer") {
        if (!Number.isInteger(value) || value < definition.minimum || value > definition.maximum)
          throw new Error(`Enter an integer from ${definition.minimum} to ${definition.maximum}, or null to inherit`);
      } else if (value !== null && definition?.type === "sound") {
        if (value !== false && (typeof value !== "object" || Array.isArray(value)))
          throw new Error("Enter a sound object, false or null");
      } else if (value !== null && definition?.type === "palettes") {
        if (!Array.isArray(value)) throw new Error("Enter an array of palettes or null to inherit");
      } else if (value !== null && definition?.type === "widgetOpenId") {
        if (!Array.isArray(value.allow) || !Array.isArray(value.deny))
          throw new Error("Enter allow and deny arrays, or null to forget all decisions");
      } else if (value !== null && definition?.type === "panelHistory") {
        if (typeof value.isOpen !== "boolean" || !Array.isArray(value.history))
          throw new Error("Enter a boolean isOpen and an array of history cards or null to reset");
      } else if (value !== null && definition?.type === "widgetLayout") {
        if (typeof value !== "object" || Array.isArray(value)) throw new Error("Enter a widget layout object or null to inherit");
      } else if (value !== null && definition?.type === "sectionData") {
        if (typeof value !== "object" || Array.isArray(value)) throw new Error("Enter a section map or null to inherit");
      } else if (value !== null && ["roomIds", "serverNames", "sectionOrder"].includes(definition?.type)) {
        if (!Array.isArray(value) || value.some(id => typeof id !== "string")) throw new Error("Enter an array of strings or null to inherit");
      } else if (value !== null && definition?.type === "emojiHistory") {
        if (!Array.isArray(value)) throw new Error("Enter an array of emoji and totals or null to inherit");
      } else if (value !== null && definition?.type === "inviteRules") {
        if (typeof value.allBlocked !== "boolean" || Object.keys(value).length !== 1)
          throw new Error("Enter an object with one boolean allBlocked field or null to reset");
      } else if (value !== null && definition?.type === "mediaPolicy") {
        if (typeof value !== "object" || Array.isArray(value)) throw new Error("Enter a media policy object or null to inherit");
      } else if (value !== null && definition?.type === "booleanMap") {
        if (typeof value !== "object" || Array.isArray(value) || Object.values(value).some(v => typeof v !== "boolean"))
          throw new Error("Enter an object with boolean values or null to inherit");
      } else if (value !== null && definition?.type === "string") {
        if (typeof value !== "string") throw new Error("Enter a quoted string or null to inherit");
        if (name === "mjolnirPersonalRoom" && !value) throw new Error("Enter a Matrix room ID or null to reset");
      } else if (value !== null && definition?.type === "enum") {
        if (!definition.choices.includes(value)) throw new Error("Choose a listed value or null to inherit");
      } else if (value !== null && typeof value !== "boolean") throw new Error("Enter true, false or null to inherit");
    } catch (e) { this.error = String(e.message || e); cx.notify(); return; }
    const stored = value == null ? "" : display(name === key ? value : !value);
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (name === recipients) {
          if (scope === "roomDevice") {
            await perform("roomAccess", this.room, "recipients", value === null ? "inherit" : value ? "verified" : "all");
            this.recipients = await perform("recipientSettings", this.room);
          } else if (value === null) await perform("trustedRecipientsOnly");
          else await perform("trustedRecipientsOnly", value);
        } else if (name === "allowedWidgets") {
          this.approvals = await perform(name, this.room, scope, JSON.stringify(value));
        } else if (name === openId) {
          this.openId = await perform(name, JSON.stringify(value));
        } else if (name === "RightPanel.phasesGlobal") {
          await perform(name, JSON.stringify(value));
        } else if (name === "RightPanel.phases") {
          await perform(name, this.room, JSON.stringify(value));
        } else if (this.notifications?.[name]) {
          this.notifications = await perform("notificationSettings", this.room, scope, key, JSON.stringify(value));
        } else if (this.placements[name]) {
          this.placements = await perform("widgetPlacementSettings", this.room, scope, key, JSON.stringify(value));
        } else if (name === "Electron.autoLaunch") {
          await perform("startup", value ?? definition.default);
        } else if (scope === "platform" || name.startsWith("debug_")) {
          if (value === null) await perform("windowPreference", name);
          else await perform("windowPreference", name, value);
        } else if (name === "showMediaEventIds") {
          await perform(name, JSON.stringify(value));
        } else if (name === "blockInvites") {
          await perform("stableInviteBlock", value ?? false);
        } else if (name === "inviteRules") {
          await perform("legacyInviteBlock", value?.allBlocked ?? false);
        } else if (name === "mediaPreviewConfig") {
          await perform(name, scope === "personal" ? this.room : "", JSON.stringify(value));
        } else if (name === "urlPreviewsEnabled" && scope === "roomDevice") {
          await perform("roomUrlPreviews", this.room, value);
        } else if (name === "ircDisplayNameWidth") {
          const room = scope === "roomDevice" ? this.room : "";
          if (value === null) await perform(name, room);
          else await perform(name, room, value);
        } else if (name === "RoomList.panelSize" || name === "RoomList.isPanelCollapsed") {
          if (value === null) await perform(name);
          else await perform(name, value);
        } else if (name === "language") {
          if (value === null) await perform(name);
          else await perform(name, value);
        } else if (name === "enableEventIndexing") {
          if (value === null) await perform("eventIndexing");
          else await perform("eventIndexing", value);
        } else if (name === "crawlerSleepTime") {
          if (value === null) await perform("crawlerDelay");
          else await perform("crawlerDelay", stored);
        } else if (name === "deviceNotificationsEnabled") {
          if (value === null) await perform("sessionNotifications", state.device);
          else await perform("sessionNotifications", state.device, value);
        } else if (desktopNotifications.includes(name)) {
          if (value === null) await perform("desktopNotifications", name);
          else await perform("desktopNotifications", name, value);
        } else if (name === "pseudonymousAnalyticsOptIn") {
          await perform("analyticsConsent", value, state.device);
        } else if (name === "integrationProvisioning") {
          await perform(name, stored);
        } else if (name === "Spaces.showPeopleInSpace") {
          if (value === null) await perform("spacePeople", this.room);
          else await perform("spacePeople", this.room, value);
        } else if (name === "systemFont") {
          await perform("appearance", key, JSON.stringify(value));
        } else if (!definition.timeline) {
          await perform(scope === "device" ? "appearance" : "accountPreference", key, stored);
        } else if (scope === "account" || scope === "device") {
          if (scope === "account") await perform("accountPreference", key, stored);
          else await perform("roomTimelineSettings", "", scope, key, stored);
          this.data = await perform("roomTimelineSettings", this.room, "read", "", "");
        } else {
          this.data = await perform("roomTimelineSettings", this.room, scope, key, stored);
        }
        this.edit = null;
      } catch (e) { this.error = String(e.message || e); }
      this.busy = false; cx.notify();
    });
  }
  render(page, button, label, field, state, close) {
    this.definitions = {...state.scopedSettings, ...this.placements, ...this.notifications, [recipients]:this.recipients,
      [openId]:this.openId, allowedWidgets:this.approvals};
    page.child(div().font_semibold().child("Settings explorer"))
      .child(button("back-tools", "Back to developer tools", close).disabled(!!this.busy));
    if (this.error) page.child(label(this.error));
    if (this.timelineError) page.child(label(this.timelineError));
    if (this.notificationError) page.child(label(this.notificationError));
    if (this.busy) return page.child(label("Loading settings…"));
    if (this.roomRevision == null) return page.child(button("retry-settings", "Retry settings", cx => this.load(cx)));
    if (this.data) for (const setting of timeline) this.definitions[setting[0]] = timelineDefinition(setting, this.data, state);
    if (!this.edit) page.child(button("refresh-settings", "Refresh settings", cx => this.load(cx)));
    if (this.setting) {
      const definition = this.definitions[this.setting[0]];
      const back = () => button("back-settings-list", "Back to settings list", cx => {
        this.setting = this.edit = this.expanded = null;
        this.focusFilter = true;
        cx.notify();
      });
      if (!definition) return page.child(label("This setting is no longer available.")).child(back());
      const global = "Value: " + display(this.value("global")), effective = "Value in this room: " + display(this.value("effective"));
      const summary = settingDefinition(this.setting, definition);
      page.child(label("Setting: " + this.setting[0]))
        .child(label(summary).role("status").accessibility_label(summary))
        .when(this.setting[0] === "notificationSound", el => el.child(label("Enter a sound with name, audio MIME type in type, size in bytes and an mxc:// URL in url. Use false for the standard sound or null to inherit.")))
        .when(definition?.scopes.length === 1 && definition.scopes[0] === "config", el => el.child(label("Only the deployment can change this setting.")))
        .when(this.setting[0] === "Performance.addSendMessageTimingMetadata", el => el.child(label("Share the send start time and a separate response time event with the room for messages and attachments.")))
        .when(this.setting[0] === "Spaces.enabledMetaSpaces", el => el.child(label('Replace the group list with an object such as {"home-space":true,"orphans-space":true}. Omitted groups are hidden. "video-rooms-space" requires video rooms.')))
        .when(this.setting[0] === "releaseAnnouncementData", el => el.child(label('Each true flag hides an announcement. Set "room_list_section" to false to see Introducing Sections again. With a device override, Ok dismisses it only here.')))
        .when(this.setting[0] === "RoomList.panelSize" && !definition.locked, el => el.child(label(`Expanded width in pixels, from ${definition.minimum} to ${definition.maximum}. Use null for the layout width.`)))
        .when(this.setting[0] === "RoomList.isPanelCollapsed", el => el.child(label("Narrow windows collapse the room list temporarily without changing this choice.")))
        .when(this.setting[0] === "RoomList.backgroundImage", el => el.child(label("Stored for compatibility. Enter a Matrix media URL starting with mxc://. Element 1.12.25 does not paint this image behind the room list.")))
        .when(this.setting[0] === "RoomList.CustomSectionData", el => el.child(label('Replace section definitions, for example {"element.io.section.work":{"tag":"element.io.section.work","name":"Work"}}. Include the tag in RoomList.OrderedCustomSections to show it.')))
        .when(this.setting[0] === "RoomList.OrderedCustomSections", el => el.child(label('List each custom tag once, for example ["element.io.section.work","chats"]. Chats comes last if omitted. Favourites and Low priority stay pinned.')))
        .when(this.setting[0] === "Notifications.alwaysShowBadgeCounts", el => el.child(label("Stored for compatibility. Element 1.12.25 does not use this value when drawing badges.")))
        .when(["feature_hidebold", "Notifications.showbold"].includes(this.setting[0]), el =>
          el.child(label("Notifications.showbold is the inverse of feature_hidebold. With no override, quiet activity appears in the room list.")))
        .when(this.setting[0] === "notificationsEnabled", el => el.child(label("Without a device or deployment setting, banners follow the account notification rule.")))
        .when(this.setting[0] === "deviceNotificationsEnabled", el => el.child(label("This controls banners and sounds for this session. Other sessions can also change it.")))
        .when(this.setting[0] === "deviceClientInformationOptIn", el => el.child(label("Record each session's application name, version and web address when available. This choice is independent of analytics consent.")))
        .when(this.setting[0] === "analyticsOptIn", el => el.child(label("Legacy choice. True asks whether to continue and false hides the prompt. Neither sends analytics.")))
        .when(this.setting[0] === "pseudonymousAnalyticsOptIn" && !!state.analyticsHost, el => el.child(label(`True shares room visits with ${state.analyticsOwner} at ${state.analyticsHost} using a random account ID. False declines. Null clears consent and stops reporting.`)))
        .when(this.setting[0] === "fontSizeDelta", el => el.child(label(`Text size: ${16 + definition.effective} px. Enter a change from the 16 px default.`)))
        .when(this.setting[0] === "systemFont", el => el.child(label("Set useSystemFont to true to apply this list of font families.")))
        .when(this.setting[0] === "userTimezone", el => el.child(label('Enter a timezone such as "Asia/Tokyo". An empty string or null uses the system clock.')))
        .when(this.setting[0] === "userTimezonePublish", el => el.child(label("Turning this on shares this device's timezone on your public Matrix profile. Turning it off or resetting it withdraws that publication.")))
        .when(this.setting[0] === "theme" && this.definitions.use_system_theme.effective, el => el.child(label("Following the desktop. Turn off use_system_theme to use the saved theme.")))
        .when(this.setting[0] === "custom_themes", el => el.child(label('Each palette needs a unique name. Example: [{"name":"Fern","colors":{"sidebar-color":"#21483b"}}]. Select it in Appearance. Use [] to hide inherited palettes or null to restore them.')))
        .when(this.setting[0] === "urlPreviewsEnabled_e2ee", el => el.child(label("Enabling previews in encrypted rooms sends those links to your homeserver.")))
        .when(this.setting[0] === "showMediaEventIds", el => el.child(label("Replace this device’s media choices by event ID. True shows a preview, false hides it. Use null to clear all choices.")))
        .when(this.setting[0] === "Widgets.pinned", el => el.child(label("Legacy map of widget IDs to booleans. A pin applies only when neither a personal nor a shared placement chooses a container.")))
        .when(this.setting[0] === openId, el => el.child(label("Allow lets a widget verify your Matrix ID without asking again. Deny blocks verification. Each key encodes the room or user ID, two colons and the widget template URL. Use null to ask again.")))
        .when(this.setting[0] === "allowedWidgets", el => el.child(label("True allows loading a widget without asking again. False withdraws approval. Use widget event IDs. A nonempty room account map replaces this device's map. Null clears the selected map.")))
        .when(this.setting[0] === "RightPanel.phasesGlobal", el => el.child(label("Stored for compatibility. Element keeps this history separate and does not use it to open a room's panel.")))
        .when(definition?.type === "panelHistory", el => el.child(label('Example: {"isOpen":true,"history":[{"phase":"MemberList"}]}. The last card opens. Use RoomSummary, MemberList, FilePanel, PinnedMessages, Extensions or ThreadPanel. Timeline shows chat beside a maximised widget. Widget needs state.widgetId and ThreadView needs state.threadHeadEventId.')))
        .when(this.setting[0] === "Widgets.layout", el => el.child(label('Replace placements with an object such as {"widgets":{"garden":{"container":"top"}}}. Use top, right or center. If the room has a shared layout, overrides must match its event ID.')))
        .when(this.setting[0] === "blockInvites", el => el.child(label("Block new invitations with the Matrix 1.18 rule. Reset leaves older invitation rules intact.")))
        .when(this.setting[0] === "inviteRules", el => el.child(label('Use {"allBlocked":true} to block new invitations with MSC4155. Reset removes the wildcard and keeps individual rules.')))
        .when(this.setting[0] === "SpotlightSearch.recentSearches", el => el.child(label("Enter up to ten distinct room IDs, newest first. Clearing searches keeps your recently viewed rooms.")))
        .when(this.setting[0] === "mjolnirRooms", el => el.child(label("Enter distinct moderation list room IDs. This changes which lists you follow without joining or leaving rooms.")))
        .when(this.setting[0] === "mjolnirPersonalRoom", el => el.child(label("Enter the ID of your private list room. New personal rules are published there. Reset keeps its rules and subscriptions.")))
        .when(this.setting[0] === "breadcrumb_rooms", el => el.child(label("Enter up to twenty distinct room IDs, newest first. Use [] to clear visits or null to inherit any legacy list.")))
        .when(this.setting[0] === "breadcrumbs", el => el.child(label("Stored for compatibility. Element 1.12.25 shows recently viewed rooms in search regardless of this switch.")))
        .when(this.setting[0].startsWith("debug_"), el => el.child(label("Write diagnostic counts or activity to the local console. No message text, account details or passwords are included.")))
        .when(this.setting[0] === "useCustomFontSize", el => el.child(label("Stored for compatibility. Element 1.12.25 uses fontSizeDelta to size text regardless of this switch.")))
        .when(this.setting[0] === "Electron.autoLaunch", el => el.child(label("Start Chatrix when you log in to this desktop. Disabled or null removes the startup entry.")))
        .when(this.setting[0] === "Electron.enableHardwareAcceleration", el => el.child(label("Restart Chatrix to change the renderer.")))
        .when(this.setting[0] === "recent_emoji", el => el.child(label('Enter up to 100 entries, newest first, such as [{"emoji":"🌻","total":3}]. Older clients’ counts still apply when higher.')))
        .when(this.setting[0] === "room_directory_servers", el => el.child(label("Enter a list of server names. Your homeserver checks each new directory before saving. Reset keeps directories supplied by your deployment.")))
        .when(this.setting[0] === "mediaPreviewConfig", el => el.child(label('Use "on" or "off" for invite_avatars and "on", "private" or "off" for media_previews. Omitted fields inherit. These choices sync across devices.')))
        .when(this.setting[0] === recipients, el => el.child(label("Only send encrypted messages to verified devices. Room overrides are available in encrypted chats.")))
        .when(this.setting[0] === "crawlerSleepTime", el => el.child(label("Milliseconds between history downloads. The minimum wait is 100 ms.")))
        .when(this.setting[0] === "enableEventIndexing", el => el.child(label("Index messages for local search across rooms. Security & Privacy controls whether the index survives restart.")))
        .when(!!definition?.locked, el => el.child(label(definition.lockReason || (this.setting[0] === "sendReadReceipts"
          ? (state.privateReceiptsSupported === false ? "This homeserver only supports public read receipts." : "Checking private receipt support…")
          : "Widgets are disabled by this deployment."))));
      if (this.edit) {
        const indexing = this.setting[0] === "enableEventIndexing";
        const restart = indexing || this.setting[0] === "language" || (this.setting[0] === recipients && this.scope === "device");
        const scopeName = "Scope: " + scopes.find(([scope]) => scope === this.scope)[1];
        page.child(label(scopeName).role("status").accessibility_label(scopeName))
          .when(this.scope === "shared" && !this.data.canPublish, el =>
            el.child(label("Your role cannot change the room's timeline defaults.")))
          .when(this.setting[0] === recipients, el => el.child(label("True restricts delivery to verified devices. False allows unverified devices. Room choices take precedence.")))
          .when(indexing, el => el.child(label("False stops local indexing and deletes this device’s saved search index and key. True or null enables search without changing your storage choice.")))
          .when(restart, el => el.child(label("Changing the device default restarts Chatrix with your saved draft.")))
          .child(label("Value as JSON. Use null to inherit."))
          .child(Textarea.new(this.edit).w_full().h(80).p(7))
          .child(button("save-setting", restart ? "Apply and restart" : "Save setting value", cx => this.save(cx))
            .disabled(!this.canEdit(definition, this.scope, state)))
          .child(button("cancel-setting", "Cancel setting edit", cx => { this.edit = null; this.error = ""; cx.notify(); }));
        return this.levels(page, button, label, definition, state);
      }
      page.child(label(global).role("status").accessibility_label(global))
        .child(label(effective).role("status").accessibility_label(effective))
        .child(back());
      return this.levels(page, button, label, definition, state);
    }
    page.child(field("Filter settings", this.query).id("settings-filter")
      .on_size_change(() => {
        if (this.focusFilter && !this.setting) { this.focusFilter = false; this.query.focus(); }
      }));
    const matches = this.matches();
    if (!matches.length) page.child(label("No matching settings"));
    for (const setting of matches) {
      const [name] = setting;
      const editable = scopes.filter(([scope]) => this.canEdit(this.definitions[name], scope, state));
      page.child(h_flex().gap(6)
        .child(button(name, name, cx => { this.setting = setting; cx.notify(); }).flex_1().min_w(0))
        .when(editable.length > 0, row => row.child(button("edit-" + name, this.expanded === name ? "Cancel" : "Edit", cx => {
          if (editable.length === 1) return this.startEdit(setting, editable[0][0], cx);
          this.expanded = this.expanded === name ? null : name;
          cx.notify();
        }).accessibility_label((this.expanded === name ? "Cancel editing: " : "Edit setting: ") + name))))
        .when(this.expanded === name, el => el.child(h_flex().gap(6).flex_wrap().children(editable.map(([scope, title]) =>
          button("edit-setting-" + scope, "Edit " + title, cx => this.startEdit(setting, scope, cx))))))
        .child(label("Value: " + display(this.value("global", setting)) + " · In this room: " + display(this.value("effective", setting))));
    }
    return page;
  }
}
