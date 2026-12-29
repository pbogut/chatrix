import { View, div, image, svg } from "gpui-kit";
import { Button, Checkbox, Input, InputState, Radio, ScrollHandle, Textarea, TextareaState, Toggle, v_flex, h_flex } from "gpui-base";
import { LoginCode, VerificationCode, scanQrImage, messageSource, exportRoomName, roomExportLocks, saveRoomExport, cancelRoomExport, roomExportProgress } from "account";
import { details, perform, closeSettings, chooseAvatar, chooseRoomSound, thumbnail, transferRoomKeys, roomAccess, stageRecoveryKey, roomPollHistory, downloadDiagnostics, sendDiagnostics, checkUpdates } from "account";
import { sendSourceEdit, composerInfo, leaveSearchKey, confirmDeviceFingerprint, confirmEmailInvite, sendFeedback } from "account";
import { TextView } from "gpui-base";
import { RoomState } from "./room-state.js";
import { authorisedSpaces, ManageSpaces } from "./allowed-spaces.js";
import { pollCard, pollStatus } from "./poll-card.js";
import { SettingsExplorer } from "./settings-explorer.js";
import { KeyboardPage } from "./keyboard.js";
import { SettingsTabs } from "./settings-tabs.js";
import { RoomTabs, askToJoin, offersPeople } from "./room-tabs.js";
import { BridgePage } from "./bridge-page.js";
import { sidebarSettings } from "./sidebar.js";
import { securitySettings } from "./security.js";
import { sessionHeader, sessionTile } from "./session-tile.js";
import { SessionFilter } from "./session-filter.js";
import { SessionOptions } from "./session-menu.js";
import { linkNewDevice, sessionAdvice, sessionDetails, sessionLink, sessionTrust } from "./session-details.js";
import { sessionSelection, translator } from "./language.js";
import { canCreateKnockRoom, checkRoomAddress, hasLocalAddress, passwordStrength, sessionActivity, timezones } from "account";
import { widgetPermission, answerWidget } from "account";
import { imageViewer } from "account";
import { ImageViewer } from "./image-viewer.js";

const permissionNames = {
  users_default: "Default role", events_default: "Send messages", state_default: "Change settings",
  invite: "Invite people", kick: "Remove users", ban: "Ban users", redact: "Remove other people's messages",
  "notifications.room": "Notify everyone",
};
const eventNames = {
  "m.room.avatar": "Change picture", "m.room.name": "Change name",
  "m.room.topic": "Change topic", "m.room.canonical_alias": "Publish addresses", "m.space.child": "Manage space contents",
  "m.room.history_visibility": "Change history visibility", "m.room.power_levels": "Change permissions",
  "m.room.tombstone": "Upgrade room", "m.room.server_acl": "Change server ACLs", "m.room.pinned_events": "Pin messages",
  "m.room.encryption": "Enable encryption", "m.reaction": "Send reactions", "m.room.redaction": "Remove own messages",
  "org.matrix.msc3401.call": "Start calls", "org.matrix.msc3401.call.member": "Join calls", "im.vector.modular.widgets": "Modify widgets",
};

function permissionName(id) {
  if (!id.startsWith("event/")) return permissionNames[id];
  const type = id.slice(6);
  return Object.hasOwn(eventNames, type) ? eventNames[type] : `Send ${type} events`;
}

function currentPermission(roles, target) {
  const latest = roles.fields[target.id], old = target.threshold;
  return latest && latest.level === old.level && latest.inherited === old.inherited &&
    latest.affected.length === old.affected.length && latest.affected.every((id, i) => id === old.affected[i]);
}

// All is another view of the same overrides. Use the saved level, not the
// proposed value or the current search filter, to identify the section.
function roleSection(member, roles) {
  if (member.overrideOrder == null || member.level === roles.defaultLevel) return "all";
  return member.level > roles.defaultLevel ? "privileged" : "muted";
}

function noExplicitAdmin(roles, id, level) {
  return level !== 100 && !roles.users.some(m => m.id !== id && m.overrideOrder != null && m.level === 100);
}

function currentRoleEdit(roles, target, edit) {
  const member = roles.users.find(m => m.id === target.id);
  return roles.editable && !!member?.editable && member.level === target.level &&
    (member.overrideOrder != null) === (target.overrideOrder != null) &&
    (!edit || (roles.maximum === edit.maximum && roles.defaultLevel === edit.defaultLevel &&
      noExplicitAdmin(roles, edit.id, edit.level) === edit.noAdmin));
}

const accountNotifications = "Account notifications";
const notificationGroups = ["Default notification level", "Activity and mentions", "Reset notification rules"];

const sessionFilters = {
  Verified: {
    advice:"For best security, remove any session that you don't recognize or use anymore.",
    empty:"No verified sessions found.",
  },
  Unverified: {
    advice:"Verify the sessions you recognize to keep your messages secure. Remove any you don't recognize or no longer use.",
    prerequisite:"Verify your current session before verifying others. Sign out sessions you don't recognise.",
    empty:"No unverified sessions found.",
  },
  Inactive: {
    advice:"Consider removing old sessions (90 days or older) you don't use anymore.",
    empty:"No inactive sessions found.",
  },
};

function matchesSessionFilter(device, filter) {
  if (filter === "Inactive") return !!device.lastSeen && device.lastSeen < Date.now() - 90 * 86400000;
  if (filter === "Verified") return device.verified;
  if (filter === "Unverified") return !device.verified;
  return true;
}

function offersDirectory(access, space) {
  return askToJoin(access) || (space && access?.join === "public");
}

function reasonPreview(reason, expanded) {
  if (expanded || reason.length <= 120) return reason;
  // Keep a surrogate pair that straddles the boundary in the hidden part.
  return reason.slice(0, 120).replace(/[\uD800-\uDBFF]$/, "") + "…";
}

function requestRow(m, decide, {colors:c, fontDelta}, statusLabel, reveal) {
  const {ui, reason, fallback} = m;
  const photo = m.avatar && thumbnail(m.avatar);
  const long = reason?.length > 120;
  const toggle = ui.expanded ? "See less" : "See more";
  const action = (name, title, icon) => {
    const disabled = !m[name] || m.pending || !!ui.status;
    return Button.new(name + "-" + m.event).accessibility_label(title + " " + m.id).tooltip(title)
      .flex_none().w(32).h(32).rounded(16).border(1).border_color(c.border).text_color(c.text)
      .when(name === "approve", el => el.border_color(c.text).bg(c.text).text_color(c.background))
      .disabled(disabled).when(disabled, el => el.opacity(0.4))
      .when(!disabled, el => el.cursor_pointer().hover(el => el.border(2).border_color(c.accent))
        .focus(el => el.border(3).border_color(c.accent)))
      .on_click((event, cx) => {
        // A fast sync can move the next request under the second click.
        if (event.click_count > 1) return;
        decide(cx, m, name);
      })
      .child(svg(`shipped/icons/${icon}.svg`).w(18).h(18));
  };
  const {width, height} = window.viewport_size();
  const narrow = width < 840;
  const avatar = photo ? image(photo).w(42).h(42).rounded(21).flex_none()
    : h_flex().flex_none().w(42).h(42).rounded(21).items_center().justify_center()
      .bg(fallback.background).text_color(fallback.foreground).font_bold().text_size(24).child(fallback.initial);
  // scroll_to_item aligns oversized rows at the top. Keep controls there
  // when the name and Matrix ID alone would fill most of the panel.
  const controlsFirst = ui.identityHeight > height / 2;
  const identity = v_flex().id("identity-" + m.event).min_w(0)
    .on_size_change((size, cx) => {
      ui.identityHeight = size.height;
      if (controlsFirst !== (size.height > height / 2)) cx.notify();
    })
    .child(h_flex().flex_wrap().gap_x(4).items_center()
      .child(div().max_w_full().font_semibold().role("paragraph").accessibility_label(m.name).child(m.name))
      .when(!!m.time, row => row.child(statusLabel(m.time).text_size(15 + fontDelta))))
    .child(statusLabel(m.id).line_height(`${19.5 + fontDelta}px`));
  const actions = h_flex().flex_none().gap(12)
    .child(action("deny", "Deny", "close")).child(action("approve", "Approve", "check"));
  const controls = h_flex().flex_wrap().items_center().gap(8)
    .when(long, el => el.child(Button.new("reason-" + m.event).accessibility_label(toggle + " " + m.id)
      .font_semibold().underline().cursor_pointer().py(4).hover(el => el.bg(c.selected)).focus(el => el.bg(c.selected))
      .on_click((_, cx) => { ui.expanded = !ui.expanded; reveal(cx); }).child(toggle)))
    .when(narrow, el => el.child(div().flex_1()).child(actions));
  const row = (narrow ? v_flex() : h_flex().items_start().gap(16))
    .id("request-" + m.event).flex_none().mb(8).role("group").accessibility_label("Join request " + m.id)
    .text_size(15 + fontDelta).line_height(`${22.5 + fontDelta}px`)
    .on_key_up(({key}, cx) => { if (key === "tab") reveal(cx); });
  const body = narrow ? row : v_flex().flex_1().min_w(0);
  if ((narrow || long) && controlsFirst) body.child(controls.mb(4));
  body.child(narrow ? h_flex().gap(12).items_start().child(avatar).child(identity.flex_1()) : identity);
  // Even the first 120 characters can span several screens of line breaks.
  if ((narrow || long) && !controlsFirst) body.child(controls.mt(4));
  if (reason) body.child(statusLabel(reasonPreview(reason, ui.expanded)).mt(8).text_size(15 + fontDelta).text_color(c.text));
  if (ui.status) body.child(statusLabel(ui.status));
  if (ui.error) body.child(statusLabel(ui.error).text_color(c.criticalText));
  return narrow ? row : row.child(avatar).child(body).child(actions);
}

function searchByNameOrAddress(entries, text) {
  if (!text.trim()) return entries;
  const query = leaveSearchKey(text);
  if (!query) return [];
  const matches = [];
  for (const entry of entries) {
    entry.searchKeys.forEach((value, field) => {
      const offset = value.indexOf(query);
      if (offset >= 0) matches.push({entry, offset, field});
    });
  }
  // Prefer earlier matches, then the name over an address. Show each result once.
  matches.sort((a, b) => a.offset - b.offset || a.field - b.field);
  return [...new Set(matches.map(match => match.entry))];
}

function eligibleMember(roles, own, m) {
  return roles.editable && m?.joined && m.id !== own && m.editable && m.level !== null && m.level <= roles.defaultLevel;
}

function stalePick(roles, own, group) {
  if (!group.size) return;
  const members = new Map(roles.users.map(m => [m.id, m]));
  for (const [id, previous] of group) {
    const m = members.get(id);
    if (!eligibleMember(roles, own, m) || m.level !== previous) return id;
  }
}

export default class Account extends View {
  init(_props, cx) {
    const initial = details(), room = initial.settingsRoom;
    const t = translator(initial.scopedSettings.language.effective);
    this.server = InputState.new({placeholder: t("Optional server name or URL")});
    this.user = InputState.new({placeholder: "@name:matrix.org"});
    this.password = InputState.new({placeholder: t("Account password")});
    this.key = InputState.new({placeholder: "Recovery key"});
    this.displayName = InputState.new({placeholder: "Display name"});
    this.roomName = InputState.new();
    this.topic = InputState.new();
    this.mediaFocus = {off:cx.focus_handle(), on:cx.focus_handle()};
    this.roomTabs = new RoomTabs(cx, (cx, name) => this.openRoomTab(cx, name));
    cx.bind_keys([{keystroke:"escape", action:"cancel-spaces", context:"ChatrixManageSpaces"}]);
    this.displayName.on("change", (_, cx) => cx.notify());
    this.displayName.on("submit", (_, cx) => {
      if (this.editor?.target === "account" && this.fields.canName) this.saveDisplayName(cx);
    });
    for (const input of [this.roomName, this.topic]) {
      input.on("change", (_, cx) => {
        this.clearResolvedProfileError();
        cx.notify();
      });
    }
    this.address = InputState.new({placeholder: "name"});
    this.alternativeAddress = InputState.new({placeholder: "name:server"});
    for (const input of [this.address, this.alternativeAddress]) {
      input.on("change", (_, cx) => {
        if (!this.aliasPage) return;
        this.aliasCheck = null; this.error = ""; cx.notify();
      });
    }
    this.address.on("submit", (_, cx) => this.addAddress(cx, true));
    this.alternativeAddress.on("submit", (_, cx) => this.addAddress(cx, false));
    this.roleQuery = InputState.new({placeholder: "Filter by name"});
    this.roleQuery.on("change", (_, cx) => cx.notify());
    this.grantQuery = InputState.new({placeholder: "Name or Matrix ID"});
    this.grantQuery.on("change", (_, cx) => { this.suggestion = null; cx.notify(); });
    this.grantQuery.on("submit", (_, cx) => this.pickSuggestion(cx));
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"grant-" + key, context:"ChatrixGrantSearch",
    })));
    this.leaveQuery = InputState.new();
    this.leaveQuery.on("change", (_, cx) => cx.notify());
    this.level = InputState.new({placeholder: "Power level"});
    this.font = InputState.new({placeholder: "Noto Sans"});
    this.delays = [
      ["autocompleteDelay", "Autocomplete delay"],
      ["readMarkerInViewThresholdMs", "Read marker lifetime in view"],
      ["readMarkerOutOfViewThresholdMs", "Read marker lifetime offscreen"],
    ].map(([key, title]) => ({key, title, input:InputState.new({placeholder:"Milliseconds"})}));
    this.sessionName = InputState.new({placeholder: t("Session name")});
    this.sessionName.on("change", (_, cx) => {
      const input = this.sessionName, text = input.value();
      if (this.sessionEdit?.failed) {
        this.sessionEdit.failed = false;
        cx.notify();
      }
      if (text.length <= 100 || !this.sessionEdit || text === this.sessionEdit.name) return;
      // Match the HTML field's UTF-16 limit. Trim the insertion, not the
      // existing suffix, and never leave half a surrogate pair.
      const {end} = input.selected_range();
      let start = end - (text.length - 100);
      if (start < 0) return;
      if (/[\uDC00-\uDFFF]/.test(text[start])) start--;
      input.set_selected_range({start, end});
      input.replace("");
    });
    this.sessionName.on("submit", (_, cx) => this.saveSessionName(cx));
    this.loginCheck = InputState.new({placeholder: "00"});
    this.loginMismatch = cx.focus_handle();
    this.loginCheck.on("change", (_, cx) => cx.notify());
    this.loginCheck.on("submit", (_, cx) => this.submitLoginCheck(cx));
    this.emailInput = InputState.new({placeholder: "name@example.org"});
    this.phoneInput = InputState.new({placeholder: "Phone number"});
    this.phoneCountry = InputState.new({placeholder: "e.g. GB"});
    this.directoryAddress = InputState.new({placeholder: "https://identity.example.org"});
    this.emailCode = InputState.new({placeholder: t("Verification code")});
    this.emailInput.on("submit", (_, cx) => {
      if (this.resetPage && !this.resetEmail) this.requestReset(cx);
      else this.requestIdentifier(cx, "emailAddresses");
    });
    this.phoneInput.on("submit", (_, cx) => this.requestIdentifier(cx, "phoneNumbers"));
    this.phoneCountry.on("submit", (_, cx) => this.requestIdentifier(cx, "phoneNumbers"));
    const dismissResetWarning = (_, cx) => {
      if (this.confirmReset) { this.confirmReset = false; cx.notify(); }
    };
    this.emailCode.on("change", (event, cx) => {
      if (this.identifierPage) cx.notify();
      else dismissResetWarning(event, cx);
    });
    this.emailCode.on("submit", (_, cx) => {
      if (this.passwordForm() === "reset") this.submitPassword(cx);
      else this.confirmIdentifier(cx);
    });
    this.keyword = InputState.new({placeholder: "New keyword"});
    this.selectedDevices = new Set();
    this.sessionsScroll = ScrollHandle.new();
    this.filterMenu = new SessionFilter(cx);
    this.currentOptions = new SessionOptions(cx, "current-session-options");
    this.otherOptions = new SessionOptions(cx, "other-sessions-options");
    this.expandedDevices = new Set();
    this.password.set_masked(true);
    this.newPassword = InputState.new();
    this.repeatPassword = InputState.new();
    this.newPassword.set_masked(true);
    this.repeatPassword.set_masked(true);
    const updateStrength = cx => {
      if (!this.passwordForm()) return;
      this.confirmReset = false;
      if (this.strength && !this.strength.allowed) this.error = "";
      this.clearStrength();
      if (this.newPassword.value()) {
        this.error = ""; this.info = "";
        this.strengthTimer = cx.timer.after(200, cx => this.checkStrength(cx, false));
      }
      cx.notify();
    };
    this.newPassword.on("change", (_, cx) => updateStrength(cx));
    this.repeatPassword.on("change", dismissResetWarning);
    this.user.on("change", (_, cx) => {
      if (this.passwordForm() === "register") updateStrength(cx);
    });
    this.newPassword.on("submit", (_, cx) => this.submitPassword(cx));
    this.repeatPassword.on("submit", (_, cx) => this.submitPassword(cx));
    this.key.set_masked(true);
    this.key.on("change", (_, cx) => { if (this.recovering) cx.notify(); });
    this.password.on("submit", (_, cx) => {
      if (this.identifierPage) this.confirmIdentifier(cx);
      else if (this.passwordPage) this.submitPassword(cx);
      else if (!details().user && !this.resetPage && !this.registrationPage) this.login(cx);
    });
    this.guestAuthentication = initial.guest ? initial.authentication : null;
    if (!initial.user && initial.authentication === "register") this.registrationPage = true;
    this.widgetPermission = widgetPermission();
    if (this.widgetPermission) {
      this.widgetChoices = new Set(this.widgetPermission.requested);
      this.rememberWidget = this.widgetPermission.kind === "capabilities";
    }
    this.source = messageSource();
    if (imageViewer(initial.presentation.autoplayGifs, 0)) this.viewer = new ImageViewer(cx);
    this.commandInfo = composerInfo();
    this.toolbox = this.commandInfo?.developerTools;
    const picture = initial.avatarSettings ? {chooseAvatar:"account", id:"", title:"My profile"}
      : room?.tab === "avatar" ? {chooseAvatar:"room", id:room.id, title:room.space ? "Space settings" : "Room settings"}
      : this.commandInfo;
    if (picture?.chooseAvatar) {
      const {chooseAvatar: target, id, title} = picture;
      this.commandInfo = null;
      this.busy = true;
      cx.spawn(async cx => {
        try {
          await this.loadEditor(target, id, title);
          if (!this.fields.canAvatar) throw new Error("You cannot change this picture");
          this.draft = await this.pickAvatar();
          if (!this.draft) closeSettings();
        } catch (e) { this.error = String(e); }
        if (target === "room") this.settingsBack.focus();
        this.busy = false; cx.notify();
      });
    }
    if (this.commandInfo?.leave) {
      this.leave = this.commandInfo.leave;
      this.leaveChildren = new Set();
    }
    if (this.commandInfo?.upgrade) {
      this.upgradeCommand = this.commandInfo;
      this.commandInfo = null;
      this.version = this.upgradeCommand.upgrade;
      this.versionPage = true;
      this.confirmUpgrade = true;
      this.inviteAfterUpgrade = this.version.offerInvites;
    }
    if (this.commandInfo?.reportEndpoint) {
      this.openReport(this.commandInfo.reportEndpoint, cx);
      this.report.context.set_value(this.commandInfo.text);
    }
    this.exportName = exportRoomName();
    this.exportLocks = roomExportLocks();
    this.exportFormat = this.exportLocks.format ?? "Html";
    this.exportRange = this.exportLocks.range ?? "Timeline";
    this.exportFiles = this.exportLocks.includeAttachments ?? false;
    this.exportCount = InputState.new();
    this.exportCount.set_value(String(this.exportLocks.numberOfMessages ?? 100));
    this.exportSize = InputState.new();
    this.exportSize.set_value(String(this.exportLocks.sizeMb ?? 8));
    this.settingsBack = cx.focus_handle();
    if (this.source) {
      cx.bind_keys([{keystroke:"escape", action:"close-source", context:"ChatrixMessageSource"}]);
      this.sourceBackground = cx.focus_handle();
      this.settingsBack.focus();
    }
    this.pollRow = cx.focus_handle();
    this.pollFilter = cx.focus_handle();
    this.bridgeRetry = cx.focus_handle();
    this.accountNotificationLink = cx.focus_handle();
    this.soundLink = cx.focus_handle();
    this.labControls = new Map(["new-notification-settings", "reset-notification-lab", "bridge-lab",
      "reset-bridge-lab", "mjolnir-lab", "reset-mjolnir"].map(id => [id, cx.focus_handle()]));
    this.settingsScroll = ScrollHandle.new();
    this.securityEncryption = cx.focus_handle();
    this.shortcuts = new KeyboardPage();
    const page = open => (cx, p) => {
      if (this.settingsNavigationLocked()) return;
      if (this.encryption) {
        // Only the explicit Back link preserves the previous Sessions filter.
        if (this.encryption.from === "Sessions") this.leaveSessions();
        this.encryption = null;
        this.error = this.info = "";
      }
      if (this.sessionPage) this.leaveSessions();
      if (this.about) this.leaveHelp();
      if (this.labs || this.policyPage) this.leaveConditionalTab();
      if (this.notificationsPage) {
        this.leaveNotifications();
        // A tab switch leaves the room editor too. Only the explicit back
        // link returns to the room and its independent notification rule.
        if (this.roomNotifications) {
          this.roomNotifications = null;
          this.editor = this.draft = null;
        }
      }
      if (this.preferences) {
        this.zoneSearch = this.timelinePage = null;
        this.mediaSafetyPage = false;
        this.languagesOpen = this.spellingLanguages = this.spellingDictionary = false;
      }
      if (this.security) {
        this.leaveSecuritySubpage();
        this.security = null;
      }
      if (this.appearance || this.sidebar || this.preferences) this.error = this.info = "";
      this.appearance = this.sidebar = this.preferences = this.keyboard = false;
      this.settingsBack.focus();
      open(cx, p);
    };
    this.openAccount = page(cx => this.settingsTabs.focus(0, cx));
    // Help's Back button keeps focus on Back to chat on the Account page.
    this.backFromHelp = page(cx => cx.notify());
    this.openPreferences = page((cx, p) => {
      for (const {key, input} of this.delays) input.set_value(String(p[key]));
      // Ctrl+/ retains GPUI scroll positions while the dialog covers chat.
      this.settingsScroll.scroll_to_y(0);
      this.error = this.info = "";
      this.preferences = true; cx.notify();
    });
    this.openKeyboard = page(cx => {
      this.keyboard = true;
      this.shortcuts.scroll.scroll_to_y(0);
      cx.notify();
    });
    const sessions = page(cx => {
      this.sessionPage = true;
      this.run(cx, "listSessions");
    });
    this.openSecurity = page(cx => {
      this.managerPage = false;
      this.settingsScroll.scroll_to_y(0);
      this.error = this.info = "";
      // This optional read must not block navigation or overwrite a later visit.
      const security = this.security = {loading:true};
      cx.notify();
      cx.spawn(async cx => {
        try { security.offlineDevice = await perform("offlineDevice"); }
        catch (err) { security.error = String(err.message ?? err); }
        security.loading = false;
        if (this.security === security) cx.notify();
      });
    });
    const labs = page(cx => {
      this.labs = ScrollHandle.new();
      cx.notify();
    });
    const policies = page(cx => {
      this.policyPage = {
        address:InputState.new({placeholder:"#list:server"}),
        pattern:InputState.new({placeholder:"@bot:* or example.org"}),
        scroll:ScrollHandle.new(),
      };
      cx.notify();
    });
    this.settingsTabs = new SettingsTabs(cx, [
      {name:"Account", icon:"account", open:this.openAccount},
      {name:"Sessions", icon:"devices", request:true, open:sessions},
      {name:"Appearance", icon:"visible", open:page((cx, p) => {
        this.appearance = true; this.fontOptions = false; this.showSizes = false;
        this.font.set_value(p.systemFont); cx.notify();
      })},
      {name:"Notifications", icon:"notifications", request:true, open:page(cx => this.openNotifications(cx))},
      {name:"Preferences", icon:"preferences", open:this.openPreferences},
      {name:"Keyboard", icon:"keyboard", open:this.openKeyboard},
      {name:"Sidebar", icon:"sidebar", open:page(cx => { this.sidebar = true; cx.notify(); })},
      {name:"Security & Privacy", icon:"lock", open:this.openSecurity},
      {name:"Encryption", icon:"key", request:true, open:page(cx => this.openEncryption(cx))},
      {name:"Labs", icon:"labs", visible:s => s.labsVisible, open:labs},
      {name:"Ignored users", icon:"ban", visible:s => s.mjolnir, open:policies},
      {name:"Help & About", icon:"help", request:true, open:page(cx => {
        this.about = {scroll:ScrollHandle.new()};
        this.run(cx, "about");
      })},
    ]);
    if (initial.keyboardSettings) this.openKeyboard(cx);
    else if (initial.accountSettings && initial.user && !initial.guest) {
      if (initial.labsSettings && initial.labsVisible) labs(cx);
      else if (initial.mjolnirSettings && initial.mjolnir) policies(cx);
      else this.openAccount(cx);
    }
    this.managerPage = initial.managerPage;
    this.stickersPage = initial.stickersPage;
    if (initial.sessionSettings && !initial.guest) {
      this.linkDevice = initial.linkDeviceSettings;
      sessions(cx);
    }
    if (initial.securitySettings && !initial.guest) this.openSecurity(cx);
    if (initial.feedbackSettings) {
      const comment = TextareaState.new();
      comment.on("change", (_, cx) => cx.notify());
      this.feedback = {comment, contact:false};
      this.run(cx, "about");
    }
    if (initial.manageAccountSettings) {
      this.busy = true;
      cx.spawn(async cx => {
        try {
          const account = await perform("editProfile", "account", "", "read");
          if (!account.manageAccount) throw new Error("This homeserver does not provide an account management page.");
          cx.open_url(account.manageAccount);
          closeSettings();
        } catch (error) { this.error = String(error.message || error); }
        this.busy = false; cx.notify();
      });
    }
    if (room?.tab === "leave") this.run(cx, "leaveOptions", room.id);
    else if (room?.tab === "developer") this.toolbox = {room:room.id};
    else if (room && room.tab !== "avatar") this.edit(cx, "room", room.id, room.space ? "Space settings" : "Room settings", room.tab);
  }
  login(cx) {
    this.run(cx, "login", this.server.value(), this.user.value(), this.password.value());
  }
  pollAnswers(add, room, row, vote, button, statusLabel, t, colors) {
    const poll = row.poll;
    const detail = this.pollDetail;
    const current = poll.answers.filter(a => a.selected).map(a => a.id);
    const pending = detail.sending || (vote && !vote.failed && vote.choices);
    const choices = detail.choices;
    const submit = (cx, answers) => {
      if (this.pollDetail !== detail || detail.sending || pending) return;
      detail.sending = answers;
      detail.choices = detail.error = null;
      cx.notify();
      cx.spawn(async cx => {
        try { await perform("voteFromHistory", room, row.eventId, row.voteKey, answers); }
        catch { detail.error = answers; }
        finally { detail.sending = null; cx.notify(); }
      });
    };
    add(div().font_semibold().child(row.body));
    for (const [i, answer] of poll.answers.entries()) {
      const selected = pending ? pending.includes(answer.id) : choices ? choices.has(answer.id) : answer.selected;
      const votes = answer.votes == null ? "" : " · " + t(answer.votes === 1 ? "1 vote" : "{count} votes", {count:answer.votes});
      const text = (selected ? "Selected: ✓ " : "") + answer.text + votes;
      add(button("vote-" + i, text, cx => {
        if (this.pollDetail !== detail || pending || detail.sending) return;
        if (!choices) {
          if (!answer.selected) submit(cx, [answer.id]);
          return;
        }
        if (!choices.delete(answer.id) && choices.size < poll.maxSelections) choices.add(answer.id);
        cx.notify();
      }).disabled(!!pending || (!choices && selected)));
    }
    add(statusLabel(pollStatus(poll, t)));
    if (pending) {
      add(statusLabel("Sending vote…"));
      return;
    }
    const failed = detail.error || (vote?.failed && vote.choices);
    if (!choices && failed) {
      add(statusLabel("Could not send vote").text_color(colors.criticalText));
      add(button("retry-vote", "Retry vote", cx => submit(cx, failed)));
    }
    if (poll.maxSelections > 1) {
      add(button("multiple-answers", choices ? "Cancel" : "Choose multiple answers", cx => {
        detail.choices = choices ? null : new Set(current);
        cx.notify();
      }));
      if (choices) {
        const changed = choices.size !== current.length || current.some(id => !choices.has(id));
        add(statusLabel(`Choose up to ${poll.maxSelections} answers`));
        add(button("submit-vote", "Submit vote", cx => submit(cx, [...choices])).disabled(!choices.size || !changed));
      }
    }
  }
  edit(cx, target, id, title, tab = "general") {
    if (this.busy) return;
    this.loadingEditor = title;
    this.busy = true; this.error = ""; this.info = ""; cx.notify();
    cx.spawn(async cx => {
      try { await this.loadEditor(target, id, title, tab === "security"); }
      catch (e) { this.error = String(e); }
      this.loadingEditor = null;
      this.busy = false;
      // The editor can open even if the subsequent encryption check fails.
      if (this.editor?.target === "room") {
        if (tab === "notifications" && !this.fields.space) return this.openRoomTab(cx, "Notifications", true);
        if (tab === "bridges" && !this.fields.space) return this.openRoomTab(cx, "Bridges", true);
        if (tab === "polls" && !this.fields.space) return this.openRoomTab(cx, "Polls", true);
        if (tab === "advanced" && details(id).advancedSettings) this.readVersion(cx);
        if (tab === "topic" && this.fields.canTopic) {
          this.editor.topicFirst = true;
          this.topic.focus();
        } else if (tab === "general" && this.fields.space && this.fields.canName) this.roomName.focus();
        else this.settingsBack.focus();
      }
      cx.notify();
    });
  }
  async loadEditor(target, id, title, security) {
    this.fields = await perform("editProfile", target, id, "read");
    this.editor = {target, id, title};
    if (target === "room") {
      this.editor.synced = {...this.fields};
      this.editor.superseded = new Set();
      this.roomTabs.body.scroll_to_y(0);
      this.accessPage = security;
      this.advancedAccess = false;
      this.addressCheck = null;
      this.roomName.set_value(this.fields.name);
      this.topic.set_value(this.fields.topic);
    } else this.displayName.set_value(this.fields.name || "");
    this.draft = null;
    if (security && !this.fields.space && roomAccess(id)?.encrypted == null)
      await perform("roomAccess", id, "read", "");
  }
  openRoomTab(cx, name, back = false) {
    if (this.busy || this.editor?.target !== "room" || this.editor.savingMedia) return;
    if (this.pollsPage) {
      // Stop paging before a new visit can start, even in the same room.
      this.busy = true;
      cx.spawn(async cx => {
        try { await perform("closePollHistory"); }
        catch (e) { this.error = String(e); return; }
        finally { this.busy = false; cx.notify(); }
        this.pollsPage = this.pollDetail = null;
        this.openRoomTab(cx, name, back);
      });
      return;
    }
    const id = this.editor.id;
    if (name === "People" && !offersPeople(this.fields, roomAccess(id))) name = "General";
    // Keep the profile draft and the editor's target across page changes.
    // Retire the previous page before starting another read or switching tabs.
    this.versionPage = this.version = this.confirmUpgrade = null;
    this.membership = null;
    this.rolesPage = this.roles = this.permissions = this.roleUser = this.confirmRole = this.roleGroup = null;
    this.pendingRoles = null;
    this.roomNotifications = this.soundPage = this.chosenSound = null;
    this.bridgePage?.release();
    this.bridgePage = null;
    this.accessPage = name === "Security & Privacy";
    this.addressCheck = null;
    this.advancedAccess = false;
    this.error = this.info = "";
    this.roomTabs.body.scroll_to_y(0);
    if (back || (!["General", "People", "Roles & Permissions", "Notifications", "Bridges", "Polls", "Advanced"].includes(name) && !this.accessPage)) this.settingsBack.focus();
    else if (name === "General" && this.fields.space && this.fields.canName) this.roomName.focus();
    else this.roomTabs.focusPage(name, cx);
    switch (name) {
      case "Security & Privacy":
        this.allowed = null;
        this.confirmEncryption = null;
        if (!this.fields.space && roomAccess(id)?.encrypted == null)
          return this.run(cx, "roomAccess", id, "read", "");
        break;
      case "People": return this.openMembership(cx, false);
      case "Voice & Video": this.callPage = true; break;
      case "Roles & Permissions":
        this.pendingRoles = new Map();
        this.roleFilter = "all"; this.roleQuery.set_value("");
        return this.readRoles(cx, "memberRoles");
      case "Notifications":
        this.roomNotifications = {revision:details(id).pushRulesRevision};
        return this.readRoomNotifications(cx);
      case "Bridges":
        this.bridgePage = new BridgePage(id);
        break;
      case "Polls":
        this.pollsPage = {past:false};
        return this.run(cx, "openPollHistory", id);
      case "Advanced": return this.readVersion(cx);
    }
    cx.notify();
  }
  readVersion(cx, mode = "read") {
    if (this.busy && mode === "refresh") return;
    const id = this.editor.id;
    const page = this.versionPage = {loading:true, revision:details(id).roomStateRevision};
    if (mode === "refresh") page.previousReplacement = roomAccess(id)?.tombstone?.replacementRoom;
    this.version = null; this.confirmUpgrade = false;
    this.error = this.info = "";
    cx.notify();
    cx.spawn(async cx => {
      try {
        const result = await perform("roomVersion", id, mode, "");
        if (this.versionPage !== page) return;
        page.ahead = mode === "refresh" && result.canUpgrade !== roomAccess(id)?.canUpgrade;
        this.version = result;
      } catch (e) {
        if (this.versionPage !== page) return;
        this.error = String(e);
      }
      page.loading = false;
      cx.notify();
    });
  }
  syncUpgradePower(cx, access, revision) {
    const page = this.versionPage, v = this.version;
    if (page.checking || page.revision === revision || v.tombstoned || v.successor || !v.recommended) return;
    page.revision = revision;
    if (!page.ahead || v.canUpgrade === access.canUpgrade) {
      page.ahead = false;
      v.canUpgrade = access.canUpgrade;
      return;
    }
    // A revision can belong to another room. If Refresh saw a grant or
    // revocation before sync, resolve the disagreement at the server.
    page.checking = true;
    cx.spawn(async cx => {
      let allowed = false;
      try { allowed = await perform("roomVersion", v.id, "permission", ""); }
      catch { /* Stay read-only until Refresh or the next sync. */ }
      if (this.versionPage !== page || this.version !== v) return;
      page.checking = false;
      v.canUpgrade = allowed;
      cx.notify();
    });
  }
  refreshProfile(cx, revision) {
    const editor = this.editor, f = this.fields;
    if (this.busy || editor.reading || editor.revision === revision) return;
    editor.reading = true;
    cx.spawn(async cx => {
      try {
        const latest = await perform("editProfile", "room", editor.id, "read");
        if (this.editor !== editor || this.busy || this.rolesPage) return;
        // A successful PUT can precede its sync echo. A correction can
        // even arrive before the first save echoes back.
        for (const [key, input] of [["name", this.roomName], ["topic", this.topic], ["avatar", null]]) {
          if (editor.synced[key] === latest[key] && editor.synced.events[key] === latest.events[key]) continue;
          if (editor.superseded.has(latest.events[key])) continue;
          if (input && input.value() !== latest[key]) {
            if (!this.textChanged(key, input.value()) || !this.textChanged(key, input.value(), latest)) {
              input.set_value(latest[key]);
            }
          }
          if (key === "avatar" && (this.draft === latest.publishedDraft || (this.draft === "" && !latest.avatar))) {
            this.draft = null;
          }
          if (key === "name") f.hasName = latest.hasName;
          f[key] = latest[key];
          f.events[key] = latest.events[key];
        }
        f.canName = latest.canName;
        f.canTopic = latest.canTopic;
        editor.synced = latest;
        editor.revision = revision;
        this.clearResolvedProfileError();
      } catch (e) {
        editor.revision = revision;
        if (this.editor === editor && !this.busy && !this.rolesPage && !this.error) this.error = String(e);
      } finally { editor.reading = false; cx.notify(); }
    });
  }
  textChanged(key, value, fields = this.fields) {
    if (value === fields[key]) return false;
    if (key === "topic") return true;
    // An unnamed space shows a fallback such as its full alias.
    return fields.space ? fields.hasName || value !== "" : value.trim() !== fields.name;
  }
  profileChanges() {
    const changes = [];
    const name = this.roomName.value();
    if (this.textChanged("name", name)) changes.push(["name", name]);
    if (this.draft !== null) changes.push(["avatar", this.draft]);
    if (this.textChanged("topic", this.topic.value())) changes.push(["topic", this.topic.value()]);
    return changes;
  }
  clearResolvedProfileError() {
    const failed = this.editor?.failed;
    if (failed && failed.message === this.error && !this.profileChanges().some(([key]) => key === failed.field)) {
      this.error = "";
      this.editor.failed = null;
    }
  }
  changedDisplayName() {
    const saved = this.fields.name || "", input = this.displayName.value();
    return input !== saved && input.trim() !== saved ? input.trim() : null;
  }
  saveDisplayName(cx) {
    const name = this.changedDisplayName();
    if (name !== null) this.update(cx, ["name", name]);
  }
  update(cx, ...changes) {
    if (this.busy) return;
    this.busy = true; this.error = ""; this.info = ""; cx.notify();
    cx.spawn(async cx => {
      const saved = [];
      const labels = {name:"name", avatar:"picture", topic:this.fields.space ? "description" : "topic"};
      try {
        for (const [field, value] of changes) {
          const result = await perform("editProfile", this.editor.target, this.editor.id, field, value);
          if (this.editor.target === "room") {
            const previous = this.fields.events[field];
            if (previous && previous !== result.event) this.editor.superseded.add(previous);
            this.fields.events = {...this.fields.events, [field]:result.event};
            this.fields[field] = field === "topic" ? value : result.value;
            if (field === "name") {
              this.fields.hasName = result.value !== "";
              this.roomName.set_value(result.value);
            }
          } else if (field === "avatar") this.fields.avatar = result;
          else {
            this.fields.name = value.trim();
            if (this.editor.target === "account") this.displayName.set_value(this.fields.name);
          }
          if (field === "avatar") this.draft = null;
          saved.push(labels[field]);
          cx.notify();
        }
        this.info = "Saved";
      } catch (e) {
        this.error = String(e);
        if (this.editor.target === "room") {
          const pending = changes.slice(saved.length).map(([field]) => labels[field]);
          const reason = String(e.message ?? e).replace(/^`account\.perform`: /, "");
          this.error = (saved.length ? `Saved: ${saved.join(", ")}. ` : "") +
            `Not saved: ${pending.join(", ")}. ${reason}`;
          this.editor.failed = {field:changes[saved.length][0], message:this.error};
        }
      }
      this.busy = false; cx.notify();
    });
  }
  pickAvatar() {
    return chooseAvatar(this.editor.target === "room" && !this.fields.space);
  }
  choose(cx) {
    if (this.busy) return;
    this.busy = true; this.info = ""; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (this.editor.target === "account") await perform("checkAccountAvatar");
        this.draft = (await this.pickAvatar()) || this.draft;
      } catch (e) { this.error = String(e.message ?? e).replace(/^`account\.chooseAvatar`: /, ""); }
      this.busy = false; cx.notify();
    });
  }
  passwordForm() {
    if (this.passwordPage) return "change";
    if (this.resetPage && this.resetEmail) return "reset";
    if (this.registrationPage && this.passwordRegistration && !this.registrationChallenge) return "register";
    return null;
  }
  requestReset(cx) {
    this.run(cx, "requestPasswordReset", this.server.value(), this.emailInput.value());
  }
  clearStrength() {
    this.strengthTimer?.cancel();
    this.strengthTimer = null;
    this.strength = null;
    this.strengthRequest = null;
  }
  clearNewPassword() {
    this.clearStrength();
    this.newPassword.set_value("");
    this.repeatPassword.set_value("");
  }
  checkStrength(cx, submit) {
    const form = this.passwordForm();
    if (!form || this.busy || !this.newPassword.value()) return;
    this.clearStrength();
    const request = this.strengthRequest = {};
    if (submit) { this.busy = true; cx.notify(); }
    cx.spawn(async cx => {
      try {
        const result = await passwordStrength(this.newPassword.value(), form, form === "register" ? this.user.value() : "");
        if (this.strengthRequest === request && this.passwordForm() === form) this.strength = result;
      } catch (error) {
        if (this.strengthRequest === request) this.error = String(error.message ?? error);
      } finally {
        if (submit) this.busy = false;
        if (this.strengthRequest === request && submit && this.strength) this.submitPassword(cx);
        cx.notify();
      }
    });
  }
  submitPassword(cx, confirmLogout = false) {
    const form = this.passwordForm();
    if (!form || this.busy) return;
    // Repeated Enter in a masked field must never accept the sign-out warning.
    if (form === "reset" && this.confirmReset && !confirmLogout) return;
    const next = this.newPassword.value();
    const t = translator(details().scopedSettings.language.effective);
    const invalid = (field, message) => {
      this.info = ""; this.error = t(message);
      field.focus(); cx.notify();
    };
    if (form === "change" && !this.password.value()) return invalid(this.password, "Enter your current password");
    if (form === "reset" && this.resetEmail.needsCode && !this.emailCode.value().trim())
      return invalid(this.emailCode, "Enter the verification code");
    if (!next) return invalid(this.newPassword, "Enter a new password");
    if (!this.strength) return this.checkStrength(cx, true);
    if (!this.strength.allowed) return invalid(this.newPassword, "Choose a stronger password");
    if (!this.repeatPassword.value()) return invalid(this.repeatPassword, "Repeat your new password");
    if (next !== this.repeatPassword.value()) return invalid(this.repeatPassword, "Enter the same new password twice");
    if (form === "register") {
      this.run(cx, "register", this.passwordRegistration, this.user.value(), next);
    } else if (form === "reset") {
      if (this.logoutAfterReset && !this.confirmReset) {
        this.error = ""; this.confirmReset = true; cx.notify(); return;
      }
      this.run(cx, "finishPasswordReset", next, this.emailCode.value(), !!this.logoutAfterReset);
    } else this.run(cx, "changePassword", this.password.value(), next);
  }
  requestIdentifier(cx, page) {
    if (this.busy || this.identifierPage !== page || !this.identifiers?.editable || this.identifiers.pending) return;
    const phone = page === "phoneNumbers";
    const address = (phone ? this.phoneInput : this.emailInput).value();
    if (address) this.run(cx, page, "request", address, phone ? this.phoneCountry.value() : "");
  }
  confirmIdentifier(cx) {
    const pending = this.identifiers?.pending;
    if (this.busy || !this.identifierPage || !this.identifiers?.editable || !pending) return;
    const code = this.emailCode.value().trim();
    if (!pending.needsCode || code) this.run(cx, this.identifierPage, "confirm", pending.address, this.password.value(), code);
  }
  transfer(cx, exporting) {
    if (this.busy) return;
    const passphrase = this.key.value();
    if (!passphrase || (exporting && passphrase !== this.repeatPassword.value())) {
      this.error = exporting ? "Enter the same file passphrase twice" : "Enter the file passphrase";
      cx.notify(); return;
    }
    this.busy = true; this.error = ""; this.info = ""; cx.notify();
    cx.spawn(async cx => {
      try { this.info = await transferRoomKeys(exporting, passphrase) || "Cancelled"; }
      catch (err) { this.error = String(err.message ?? err); }
      this.key.set_value(""); this.repeatPassword.set_value(""); this.busy = false; cx.notify();
    });
  }
  openDirectory(cx) {
    if (this.busy) return;
    this.directoryEntry = null;
    this.directoryPage = true;
    this.run(cx, "directoryVisibility", this.editor.id);
  }
  readRoomNotifications(cx) {
    const id = this.editor.id, sound = this.soundPage;
    const page = sound || this.roomNotifications;
    if (this.busy || page.loading) return;
    const revision = page.revision;
    const current = () => page === (this.soundPage || this.roomNotifications)
      && (sound || revision === details(id).pushRulesRevision);
    this.error = "";
    page.loading = true; cx.notify();
    cx.spawn(async cx => {
      try {
        const result = await perform(sound ? "roomSound" : "roomNotifications", id, "read");
        // A sync received during Refresh already supplied a newer selection.
        if (current()) page.value = result;
      } catch (err) {
        if (current()) this.error = String(err.message ?? err);
      } finally {
        page.loading = false; cx.notify();
      }
    });
  }
  openNotifications(cx) {
    if (this.busy) return;
    this.showNotifications(cx);
    this.notificationsEnabled = null;
    this.accountRulesRevision = details().pushRulesRevision;
    this.run(cx, "accountNotifications", "read");
  }
  showNotifications(cx, page = accountNotifications) {
    if (this.settingsNavigationLocked()) return;
    this.notificationsPage = page;
    this.notificationTargets = null;
    this.error = this.info = "";
    this.settingsBack.focus();
    cx.notify();
  }
  leaveNotifications() {
    this.notificationsPage = this.notificationsEnabled = this.notificationTargets = null;
    this.keyword.set_value("");
    this.error = this.info = "";
  }
  leaveConditionalTab() {
    this.labs?.release();
    this.policyPage?.address.release();
    this.policyPage?.pattern.release();
    this.policyPage?.scroll.release();
    this.labs = this.policyPage = null;
    this.error = this.info = "";
  }
  leaveHelp() {
    // An update check can still hold the old page after navigation.
    delete this.about.token;
    this.about = null;
    this.error = this.info = "";
  }
  openReport(endpoint, cx) {
    this.report = {endpoint, issue:InputState.new(), context:InputState.new()};
    this.info = ""; this.error = ""; cx.notify();
  }
  restoreReportFocus() {
    if (this.versionPage && !this.accessUpgrade && !this.upgradeCommand) this.roomTabs.body.scroll_to_y(0);
    if (this.about || (this.versionPage && !this.upgradeCommand)) this.settingsBack.focus();
  }
  submitReport(cx) {
    if (this.busy) return;
    const report = this.report, form = report || this.feedback;
    this.busy = true; this.info = ""; this.error = ""; form.policy = null; cx.notify();
    cx.spawn(async cx => {
      try {
        const result = report
          ? await sendDiagnostics(report.issue.value(), report.context.value())
          : await sendFeedback(form.comment.value(), form.contact);
        if (result.sent) {
          this.report = null;
          if (!report) this.commandInfo = {title:"Feedback sent", text:"Thank you for your feedback."};
          else if (this.commandInfo || this.feedback) this.commandInfo = {title:"Report sent", text:"The collector accepted your diagnostic report."};
          else {
            this.info = "Report sent";
            this.restoreReportFocus();
          }
        } else {
          this.error = result.error; form.policy = result.policy;
        }
      } catch (error) { this.error = String(error); }
      this.busy = false; cx.notify();
    });
  }
  startRoom(cx, isPublic, encrypted) {
    if (this.busy) return;
    const draft = this.newRoom = {
      name:InputState.new({placeholder:"Room name"}), topic:InputState.new({placeholder:"Room topic"}),
      address:InputState.new({placeholder:"Room address"}), join:isPublic ? "public" : "invite",
      listKnock:isPublic, encrypted, advanced:false, blockRemote:!details().defaultFederate,
    };
    for (const input of [draft.name, draft.topic, draft.address]) {
      input.on("change", (_, cx) => {
        if (this.newRoom === draft) this.roomEdited(cx);
      });
    }
    this.confirmPublic = false; this.confirmEncryption = null;
    draft.name.focus(); this.roomEdited(cx);
    cx.spawn(async cx => {
      try { draft.canKnock = await canCreateKnockRoom(); }
      catch { draft.canKnock = false; }
      if (this.newRoom === draft) cx.notify();
    });
  }
  roomEdited(cx) {
    this.newRoom.check = null;
    this.error = ""; this.info = ""; cx.notify();
  }
  createRoom(cx, draft, encrypted) {
    if (this.busy || draft.check || this.newRoom !== draft) return;
    const name = draft.name.value(), topic = draft.topic.value();
    if (!name.trim()) {
      this.error = "Enter a room name"; draft.name.focus(); cx.notify(); return;
    }
    const submit = (cx, aliasOrListing) =>
      this.run(cx, "createRoom", name, draft.join, encrypted, topic, aliasOrListing, !draft.blockRemote);
    if (draft.join !== "public") return submit(cx, draft.listKnock);
    const address = draft.address.value();
    // The check is cancellable. Only lock the form once we send createRoom.
    const check = draft.check = {};
    this.error = ""; cx.notify();
    cx.spawn(async cx => {
      let error = null;
      try { await checkRoomAddress(address); }
      catch (err) { error = String(err.message ?? err); }
      if (this.newRoom !== draft || draft.check !== check) return;
      draft.check = null;
      if (!roomAccess(this.editor.id)) return;
      if (error !== null) {
        this.error = error; draft.address.focus(); cx.notify(); return;
      }
      submit(cx, address);
    });
  }
  openAliases(cx) {
    if (this.busy) return;
    this.aliasCheck = this.addressCheck = null;
    this.aliases = null; this.aliasPage = true; this.aliasRemoval = null; this.localAddressesOpen = false;
    this.address.set_value(""); this.alternativeAddress.set_value("");
    this.run(cx, "roomAddresses", this.editor.id, "read", "published");
  }
  aliasAccess(id, guest) {
    if (guest || !this.aliasPage || this.editor?.id !== id) return null;
    const access = roomAccess(id);
    return this.fields.space && access?.join !== "public" ? null : access;
  }
  addAddress(cx, local) {
    if (this.busy || this.aliasCheck || !this.aliasPage || !this.aliases || !this.editor) return;
    const id = this.editor.id, input = local ? this.address : this.alternativeAddress;
    const available = () => {
      const access = this.aliasAccess(id, details().guest);
      return access && (local ? this.localAddressesOpen : access.canEditCanonicalAlias);
    };
    if (!available()) return;
    const address = input.value(), check = this.aliasCheck = {local};
    this.error = ""; cx.notify();
    cx.spawn(async cx => {
      let error;
      try {
        if (local) await checkRoomAddress(address);
        else await checkRoomAddress(address, id);
      } catch (e) { error = String(e.message ?? e); }
      if (this.aliasCheck !== check) return;
      this.aliasCheck = null;
      if (!available() || input.value() !== address) { cx.notify(); return; }
      if (error !== undefined) { this.error = error; input.focus(); cx.notify(); return; }
      this.run(cx, "roomAddresses", id, local ? "add" : "advertise", address);
    });
  }
  openMembership(cx, banned) {
    if (this.busy) return;
    this.membership = { banned, rows:[], revision:null, loading:false, unban:null };
    this.error = ""; cx.notify();
  }
  settingsNavigationLocked() {
    // Reads can finish after a tab switch. Keep saves and device actions on their originating page.
    return !!((this.sessionPage || this.appearance || this.sidebar || this.notificationsPage || this.preferences
      || this.security || this.encryption || this.about || this.labs || this.policyPage)
      && this.busy && !this.refreshingSessions && !this.readingNotifications && !this.readingEncryption && !this.readingHelp);
  }
  openEncryption(cx, from = "Account") {
    if (this.busy) return;
    this.encryption = {from};
    this.settingsBack.focus();
    this.run(cx, "encryptionStatus");
  }
  finishEncryptionStep(cx) {
    const refresh = this.verifySession || !this.encryption.status;
    if (this.recoveryKey) this.recoveryKey = stageRecoveryKey(false);
    this.confirmRecoveryKey = this.rotate = this.recovering = this.recoveryFailed = false;
    this.verifySession = this.deleteStorage = this.confirmRecipientChange = false;
    this.identityWarning = this.keyFiles = null;
    this.key.set_value("");
    this.password.set_value("");
    this.repeatPassword.set_value("");
    this.error = this.info = "";
    this.settingsBack.focus();
    if (refresh && !this.busy) this.run(cx, "encryptionStatus");
    else cx.notify();
  }
  backFromEncryption(cx) {
    if (this.settingsNavigationLocked()) return;
    const {from, status} = this.encryption;
    if (from === "Account") return this.openAccount(cx);
    this.encryption = null;
    this.error = this.info = "";
    if (from === "Sessions") {
      this.sessionPage = true;
      this.sessions = null;
      // Refresh as soon as the outstanding status read, if any, finishes.
      this.sessionTrustRevision = null;
      this.settingsBack.focus();
    } else {
      // During a refresh the shortcut is disabled. Start a new visit focused on Back.
      if (this.busy) return this.openSecurity(cx);
      if (status) this.security = {loading:false, error:status.offlineError, offlineDevice:status.offlineDevice};
      else this.openSecurity(cx);
      this.securityEncryption.focus();
    }
    cx.notify();
  }
  leaveSecuritySubpage() {
    this.mediaSafetyPage = this.analyticsDetails = this.confirmSearchStorage = false;
    this.manageSearch = this.discoveryPage = null;
    this.disconnectServer = this.directoryReview = this.unshare = this.addressStatus = this.shareEntry = null;
    this.directoryAddress.set_value("");
    this.phoneCountry.set_value("");
    this.emailCode.set_value("");
    this.error = this.info = "";
  }
  reviewDirectory(cx, address, previous, lookup = false) {
    const page = this.discoveryPage;
    if (!page || page.loading || this.busy) return;
    const current = () => this.discoveryPage === page && details().identityServer === previous;
    this.error = this.info = "";
    page.loading = true;
    cx.notify();
    cx.spawn(async cx => {
      try {
        const result = await perform("reviewIdentityServer", address);
        if (current()) {
          this.directoryReview = {result, previous, lookup};
          this.settingsScroll.scroll_to_y(0);
          this.settingsBack.focus();
        }
      } catch (err) {
        if (current()) this.error = String(err.message ?? err);
      } finally {
        page.loading = false;
        if (this.discoveryPage === page) cx.notify();
      }
    });
  }
  leaveSessions() {
    this.sessionRefresh?.cancel();
    this.sessionRefresh = null;
    this.sessionPage = false;
    this.sessions = this.sessionEdit = null;
    this.sessionName.set_value("");
    this.currentOptions.open = this.otherOptions.open = this.filterMenu.open = false;
    this.sessionsScroll.scroll_to_y(0);
    this.sessionFilter = "All";
    this.expandedDevices.clear();
    this.selectedDevices.clear();
    this.linkDevice = this.manualLink = false;
    this.resetLoginCheck();
    this.password.set_value("");
    this.error = this.info = "";
  }
  editSessionName(device) {
    this.sessionEdit = {id:device.id, name:device.name || ""};
    this.sessionName.set_value(this.sessionEdit.name);
    this.sessionName.focus();
  }
  saveSessionName(cx) {
    if (!this.sessionEdit || this.sessionHelp || this.busy) return;
    const name = this.sessionName.value();
    if (name === this.sessionEdit.name) {
      this.sessionEdit = null;
      cx.notify();
    } else {
      this.sessionEdit.failed = false;
      this.run(cx, "renameSession", this.sessionEdit.id, name);
    }
  }
  applySessions(devices) {
    this.sessions = devices;
    const listed = new Map(devices.map(d => [d.id, d]));
    for (const id of this.expandedDevices) if (!listed.has(id)) this.expandedDevices.delete(id);
    for (const id of this.selectedDevices) {
      const d = listed.get(id);
      if (!d || d.current || d.manageSession || !matchesSessionFilter(d, this.sessionFilter)) this.selectedDevices.delete(id);
    }
    if (this.sessionEdit) {
      const target = listed.get(this.sessionEdit.id);
      if (!target || (!target.current && !matchesSessionFilter(target, this.sessionFilter))) this.sessionEdit = null;
      else if ((target.name || "") !== this.sessionEdit.name) this.editSessionName(target);
    }
  }
  resetLoginCheck() {
    this.focusedLoginStep = null;
    this.checkSubmitted = false;
    this.loginCheck.set_value("");
  }
  submitLoginCheck(cx) {
    if (this.busy || this.checkSubmitted || details().loginQr?.phase !== "enterCode") return;
    const code = this.loginCheck.value();
    if (/^[0-9]{2}$/.test(code)) this.run(cx, "checkLoginCode", code);
  }
  scheduleSessionRefresh(cx, delay) {
    // run() notifies the view, which is only allowed after render.
    if (this.sessionRefresh) return;
    this.sessionRefresh = cx.timer.after(delay, cx => {
      this.sessionRefresh = null;
      if (this.sessionPage && !this.sessionEdit && !this.sessionVerification && !this.endDevices) {
        this.run(cx, "listSessions");
      }
    });
  }
  openGrant(roles) {
    this.confirmRole = null;
    this.grantOwn = details().user;
    this.roleGroup = new Map();
    this.suggestion = null;
    this.level.set_value(String(roles.defaultLevel));
    this.grantQuery.set_value("");
    this.grantQuery.focus();
  }
  grantMatches() {
    const query = this.grantQuery.value().trim().replace(/^@/, "");
    if (!query) return [];
    // A display name can be another member's ID. Never let it displace
    // an exact ID or substitute for a member who cannot be selected.
    const eligible = this.roles.users.filter(m => eligibleMember(this.roles, this.grantOwn, m));
    if (query.includes(":")) {
      const exact = eligible.find(m => m.id === "@" + query);
      return exact ? [exact] : [];
    }
    for (const m of eligible) m.searchKeys ??= [leaveSearchKey(m.name), leaveSearchKey(m.id.slice(1))];
    return searchByNameOrAddress(eligible, query).slice(0, 5);
  }
  pickSuggestion(cx, id = this.suggestion) {
    if (!this.roleGroup || this.confirmRole || this.busy) return;
    const matches = this.grantMatches();
    const m = id == null ? matches[0] : matches.find(m => m.id === id);
    if (!m) return;
    if (!this.roleGroup.delete(m.id)) this.roleGroup.set(m.id, m.level);
    this.error = "";
    this.grantQuery.set_value(""); this.grantQuery.focus(); cx.notify();
  }
  updateMemberRoles(roles) {
    this.permissions = null;
    this.roles = roles;
    for (const [section, review] of this.pendingRoles) {
      if (!currentRoleEdit(roles, review.member, review.edit)) {
        this.pendingRoles.delete(section);
        if (!this.membership) this.error = "Power levels changed. Review the current roles before trying again.";
      }
    }
  }
  updatePermissions(permissions) {
    this.permissions = permissions;
    // Recheck each target on return to Member roles. Revoking the editor's
    // access invalidates all pending reviews even if access returns later.
    if (!permissions.editable || permissions.maximum !== this.roles.maximum ||
        permissions.defaultLevel !== this.roles.defaultLevel) this.pendingRoles.clear();
  }
  returnToRoles(cx) {
    this.roleUser = this.confirmRole = this.roleGroup = null;
    this.roomTabs.body.scroll_to_y(0);
    this.settingsBack.focus();
    cx.notify();
  }
  readRoles(cx, action, mode = "open", state = details(this.editor.id)) {
    if (this.busy) return;
    const id = this.editor.id;
    // A tab switch, even away and back to the same list, retires this read.
    const page = this.rolesPage = {reading:true, loading:mode !== "sync", revision:state.roomStateRevision};
    if (page.loading) {
      this.error = "";
      if (this.roles) this.settingsBack.focus();
      this.roomTabs.body.scroll_to_y(0);
      cx.notify();
    }
    cx.spawn(async cx => {
      try {
        const result = mode === "refresh" ? await perform(action, id, "refresh") : await perform(action, id);
        if (this.rolesPage !== page) return;
        if (mode === "sync") {
          const previous = this.permissions || this.roles;
          const target = this.roleUser;
          const changed = target && (this.permissions ? !currentPermission(result, target) :
            !currentRoleEdit(result, target, this.confirmRole?.edit));
          // Invalidate a stale review, but keep the picks and proposed level.
          const stale = this.roleGroup && stalePick(result, state.user, this.roleGroup);
          if ((target || this.roleGroup && this.confirmRole) && (changed || stale || !result.editable ||
              result.maximum !== previous.maximum || result.defaultLevel !== previous.defaultLevel)) {
            if (this.roleGroup) {
              this.confirmRole = null;
              if (result.editable) this.grantQuery.focus();
              else this.settingsBack.focus();
            } else this.returnToRoles(cx);
            this.error = "Power levels changed. Review the current roles before trying again.";
          }
        }
        if (action === "permissions") this.updatePermissions(result);
        else this.updateMemberRoles(result);
        if (mode === "open") this.roleQuery.set_value("");
      } catch (e) {
        if (this.rolesPage !== page) return;
        // A failed manual read may have superseded a sync with new powers.
        const error = String(e.message ?? e);
        if (page.loading) page.revision = null;
        else {
          // A sync failure leaves us unable to validate any outstanding
          // review. Require Refresh before offering the list again.
          this.roles = this.permissions = null;
          this.pendingRoles.clear();
          this.roleQuery.set_value("");
          if (this.membership) page.error = error;
          else this.returnToRoles(cx);
        }
        if (!this.membership) this.error = error;
      } finally {
        page.reading = page.loading = false;
        if (this.rolesPage === page) cx.notify();
      }
    });
  }
  run(cx, action, ...args) {
    if (this.busy) return;
    this.checkingLoginQr = action === "grantLoginQr";
    if (action === "grantLoginQr" || action === "cancelLoginQr") this.resetLoginCheck();
    // Retire any in-flight sync read and recheck after the write.
    if (this.rolesPage && !this.membership) this.rolesPage = {revision:null};
    const notificationRead = (action === "accountNotifications" && args[0] === "read")
      || (action === "notificationTargets" && !args.length) ? {} : null;
    this.readingNotifications = notificationRead;
    const notificationPage = this.notificationsPage;
    this.readingEncryption = action === "encryptionStatus";
    const encryption = this.encryption;
    const about = this.about;
    this.readingHelp = !!about && (action === "about" || action === "revealAccessToken");
    if (action === "listSessions") {
      this.refreshingSessions = true;
      this.sessionRefresh?.cancel();
      this.sessionRefresh = null;
      this.sessionTrustRevision = details().sessionTrustRevision;
    }
    this.error = ""; this.info = ""; this.busy = true; cx.notify();
    cx.spawn(async cx => {
      try {
        const result = action === "scanQrImage" ? await scanQrImage(...args) : await perform(action, ...args);
        if (notificationRead && this.readingNotifications !== notificationRead) return;
        if (action === "launchManager") {
          if (!result?.terms) closeSettings();
          else {
            this.managerTerms = result.terms;
            this.acceptedManagerTerms = new Set();
          }
        }
        if (action === "launchPicker") closeSettings();
        if (action === "analyticsConsent" && details("").analyticsPrompt) closeSettings();
        if (action === "reviewLogout") this.logoutReview = result;
        if (action === "logout") { this.logoutReview = null; this.editor = null; this.sessionPage = false; }
        if (action === "browserLogin" || action === "authorizeLoginQr" || action === "pollPermalink") cx.open_url(result);
        if (action === "checkLoginCode") {
          this.checkSubmitted = true;
          this.loginCheck.set_value("");
        }
        if (action === "prepareRegistration") {
          if (result.homeserver) this.passwordRegistration = result.homeserver;
          else cx.open_url(result);
        }
        if (action === "resetIdentity") this.resetChallenge = result;
        let status = action === "encryptionStatus" ? result : null;
        if ((action === "resetIdentity" && !result) || ["recover", "enableRecovery", "changeRecoveryKey", "keyStorage"].includes(action)) {
          // The write is complete. Clear private fields before the user can leave during refresh.
          this.readingEncryption = true;
          encryption.status = null;
          this.finishEncryptionStep(cx);
          status = await perform("encryptionStatus");
        }
        if (status && this.encryption === encryption) {
          encryption.status = status;
          this.resetChallenge = status.resetChallenge;
          if (action === "resetIdentity") this.info = "Identity reset. Set up recovery and verify your other sessions again.";
          if (action === "recover") this.info = "Recovery complete.";
          if (action === "enableRecovery" || action === "changeRecoveryKey") this.info = "Recovery key saved";
        }
        if (action === "crawlerDelay" && this.manageSearch) this.manageSearch.input.set_value(String(details().crawlerDelay ?? 3000));
        if (action === "appearance") {
          const delay = this.delays.find(({key}) => key === args[0]);
          if (delay) delay.input.set_value(String(details().presentation[delay.key]));
        }
        if (action === "disconnectIdentityServer") { this.disconnectServer = null; this.addressStatus = null; }
        if (action === "addressSharingStatus") {
          this.addressStatus = {url:this.directoryReview.previous, review:this.directoryReview.result, entries:result};
          this.directoryReview = null;
        }
        if (action === "unshareAddress") {
          const entry = this.addressStatus?.entries.find(e => e.medium === args[1] && e.address === args[2]);
          if (entry && this.addressStatus.url === args[0]) entry.shared = false;
          this.unshare = null; this.info = "Address no longer shared";
        }
        if (action === "requestAddressSharing") this.shareEntry.requested = true;
        if (action === "publishAddress" || action === "cancelAddressSharing") {
          if (action === "publishAddress") {
            const entry = this.addressStatus?.entries.find(e => e.medium === args[0] && e.address === args[1]);
            if (entry && this.addressStatus.url === this.shareEntry.url) entry.shared = true;
            this.info = "Address shared";
          }
          this.shareEntry = null; this.emailCode.set_value("");
        }
        if (action === "connectIdentityServer") {
          this.directoryReview = null; this.addressStatus = null; this.directoryAddress.set_value("");
          this.info = "Identity server connected";
        }
        if (this.discoveryPage && !this.shareEntry) this.settingsBack.focus();
        if (action === "directoryVisibility") this.directoryEntry = result;
        if (action === "roomNotifications") {
          this.roomNotifications.value = result;
          this.editor.retryMute = false;
        }
        if (action === "roomTimelineSettings" && this.timelinePage) this.timelinePage.settings = result;
        if (action === "serversInRoom") this.serversInRoom = result;
        if (action === "roomSound") { this.soundPage.value = result; this.chosenSound = null; }
        if (action === "accountNotifications" && this.notificationsPage === notificationPage) this.notificationsEnabled = result;
        if (action === "testNotification") this.info = result;
        if (action === "subscribePolicy") this.policyPage?.address.set_value("");
        if (action === "editPersonalRule" && args[1]) this.policyPage?.pattern.set_value("");
        if (action === "notificationTargets" && this.notificationsPage === notificationPage) this.notificationTargets = result;
        if (["notificationKeyword", "groupedNotification"].includes(action) && args[0] === "add") this.keyword.set_value("");
        if (action === "emailAddresses" || action === "phoneNumbers") {
          if (args[0] === "cancel") this.identifiers.pending = null;
          else this.identifiers = result;
          this.removeIdentifier = null;
          this.emailCode.set_value("");
          if (["request","confirm","cancel"].includes(args[0]))
            (action === "phoneNumbers" ? this.phoneInput : this.emailInput).set_value("");
        }
        if (action === "markAllRead") this.info = result ? `Marked ${result} room${result === 1 ? "" : "s"} as read` : "No unread rooms";
        if (action === "sessionNotifications" && this.sessionPage && this.sessions) {
          this.sessions = this.sessions.map(d => d.id === args[0] ? {...d, notifications:args[1]} : d);
        }
        if (action === "membershipDecision" && this.membership) {
          this.membership.rows = this.membership.rows.filter(r => r.event !== args[2]);
          this.membership.revision = null;
        }
        if (action === "roomAccess" && args[1] === "restricted") this.allowed = null;
        if (action === "roomAccess" && args[1] === "recipients" && this.editor?.id === args[0])
          this.fields.trustedRecipientOverride = args[2] === "inherit" ? null : args[2] === "verified";
        if (action === "roomVersion" && args[1] === "visit") closeSettings();
        else if (action === "roomVersion") {
          this.version = result; this.confirmUpgrade = false;
          if (args[1] === "reviewAccess") {
            this.confirmUpgrade = true; this.inviteAfterUpgrade = result.offerInvites;
          }
          if (args[1] === "upgradeAccess" && !result.inviteError && !result.linkError) {
            await perform("roomVersion", result.id, "visit", result.successor);
            await this.loadEditor("room", result.successor, "Room settings", true);
            this.versionPage = false; this.accessUpgrade = null; this.addressCheck = null;
          }
          if (args[1] === "relink" && !result.linkError) this.info = "Space links updated";
        }
        if (action === "memberRoles" || action === "grantMemberRoles" || action === "permissions") {
          if (action === "permissions") this.updatePermissions(result);
          else this.updateMemberRoles(result);
          if (action === "grantMemberRoles") this.openGrant(result);
          else this.returnToRoles(cx);
        }
        if (["visitRoom", "visitPredecessor", "createRoom", "showPollInRoom", "showBridgeUser"].includes(action)) closeSettings();
        if (action === "leaveOptions") { this.leave = result; this.leaveChildren = new Set(); this.pickChildren = false; }
        if (action === "leaveSelection") {
          if (!result) closeSettings();
          else { this.leave.pending = result; this.error = result.message; }
        }
        if (action === "resumeRoomQueue" || action === "discardFailed") {
          this.leave.pending = null;
          this.info = action === "resumeRoomQueue" ? "Retrying sends. Wait for delivery before leaving."
            : "Failed send deleted. Check your selection before leaving.";
        }
        if (action === "confirmOwnRole") closeSettings();
        if (action === "roomAddresses") {
          if (!this.aliases && result.local?.length === 0) this.localAddressesOpen = true;
          this.aliases = result;
          if (args[1] === "add") this.address.set_value("");
          if (args[1] === "advertise") this.alternativeAddress.set_value("");
          this.aliasRemoval = null;
        }
        if (action === "login" || action === "guestLogin") closeSettings();
        if (action === "register" || action === "continueRegistration") {
          this.registrationChallenge = result;
          if (!result) closeSettings();
        }
        if (action === "cancelRegistration") {
          this.registrationPage = false; this.passwordRegistration = false; this.registrationChallenge = null;
          this.clearNewPassword();
        }
        if (action === "requestPasswordReset") this.resetEmail = result;
        if (action === "finishPasswordReset" || action === "cancelPasswordReset") {
          this.resetEmail = null; this.resetPage = false; this.logoutAfterReset = false; this.confirmReset = false;
          this.clearNewPassword(); this.emailCode.set_value("");
          if (action === "finishPasswordReset") {
            this.info = translator(details().scopedSettings.language.effective)("Password reset. Sign in with your new password.");
          }
        }
        if (action === "changePassword") this.info = translator(details().scopedSettings.language.effective)("Password changed");
        if (action === "deactivate") {
          this.deactivation = result;
          if (!result) { this.editor = null; this.info = "Account deactivated"; }
        }
        if ((action === "verifySession" || action === "verifyCurrentSession") && this.sessionPage) {
          this.sessionVerification = {device:args[0], flow:result, current:action === "verifyCurrentSession"};
        }
        if (action === "listSessions" && this.sessionPage) this.applySessions(result);
        if (action === "about") {
          if (this.feedback) {
            this.feedback.links = result;
            this.feedback.comment.focus();
          } else if (about && this.about === about) about.data = result;
        }
        if (action === "revealAccessToken" && about && this.about === about) about.token = result;
        if (action === "endSessions" || action === "renameSession") {
          if (action === "renameSession") this.sessionEdit = null;
          else { this.endDevices = null; this.selectedDevices.clear(); }
          this.sessions = null;
          this.applySessions(await perform("listSessions"));
        }
      } catch (err) {
        if (notificationRead && this.readingNotifications !== notificationRead) return;
        if (action === "discardFailed" && this.leave?.pending?.failed === args[1])
          this.leave.pending = null;
        // A mute override can sync before removal of the previous rule fails.
        if (action === "roomNotifications") this.editor.retryMute = args[1] === "mute";
        if ((action !== "listSessions" || this.sessionPage) && (!this.readingNotifications || this.notificationsPage === notificationPage)
          && (!this.readingEncryption || this.encryption === encryption)
          && (!this.readingHelp || this.about === about))
          this.error = String(err.message ?? err);
        if (action === "createRoom" && this.newRoom?.join === "public") this.newRoom.address.focus();
        if (action === "roomVersion" && args[1] === "upgrade") {
          // A lost response can mean the server already created the room.
          this.version = null; this.confirmUpgrade = false;
          this.roomTabs.body.scroll_to_y(0);
          this.settingsBack.focus();
        }
        if ((action === "memberRoles" || action === "permissions") && args.length > 1) {
          this.returnToRoles(cx);
        }
        if (action === "grantMemberRoles") {
          this.confirmRole = null; this.grantQuery.focus();
        }
        if (action === "roomAddresses" && this.aliasPage) {
          if (args[1] === "add") this.address.focus();
          if (args[1] === "advertise") this.alternativeAddress.focus();
        }
        // A successful rename closes the editor before reloading the list.
        // A failed reload belongs to the page, not the name field.
        if (action === "renameSession" && this.sessionEdit?.id === args[0]) {
          this.sessionEdit.failed = true;
          this.error = "";
          if (!this.sessionHelp) this.sessionName.focus();
        }
        if (action === "endSessions" && this.endDevices && this.error.endsWith(": the homeserver rejected the current password")) {
          this.error = translator(details().scopedSettings.language.effective)("The homeserver rejected your password. Try again.");
          this.password.focus();
        }
        if (action === "finishPasswordReset") {
          this.confirmReset = false;
          if (this.resetEmail.needsCode) {
            // The verification service can accept a single-use code even if
            // the subsequent password change fails on the homeserver.
            try {
              const pending = await perform("pendingPasswordReset");
              if (!pending.needsCode) {
                this.resetEmail = {...pending, codeAccepted:true};
                this.emailCode.set_value("");
              } else {
                if (this.error.endsWith(": verification code rejected"))
                  this.error = translator(details().scopedSettings.language.effective)("Verification code rejected");
                this.emailCode.focus();
              }
            } catch { /* Leave the original error visible. */ }
          }
        }
        if (action === this.identifierPage && args[0] === "confirm" && this.identifiers?.pending?.needsCode) {
          // The SMS delegate may have accepted the code before the homeserver
          // rejected the password. Reopen only the step that still needs input.
          try {
            this.identifiers = await perform(action, "list");
            if (!this.identifiers.pending?.needsCode) this.emailCode.set_value("");
          } catch { /* Keep the original error and allow a manual refresh. */ }
        }
        if (action === "listSessions" && this.sessionPage) {
          // Hide stale actions immediately. Only a previously loaded list
          // gets one retry, so persistent failures don't loop.
          if (this.sessions && !this.sessionEdit) this.scheduleSessionRefresh(cx, 2000);
          this.sessions = null;
        }
        if (action === "keyStorage" && this.deleteStorage) {
          // Removing the offline device can succeed even if disabling backup fails.
          encryption.status = null;
        }
        if (action === "recover" && this.recovering) {
          this.recoveryFailed = this.error.endsWith(": RECOVERY_KEY_UNAVAILABLE");
          if (!this.recoveryFailed) this.encryption.status = null;
          this.error = this.recoveryFailed ? "Unable to recover keys. Check your recovery key."
            : this.error.endsWith(": RECOVERY_OFFLINE_DEVICE") ? "Keys recovered. Try again to collect messages from your offline device."
            : "Recovery did not finish. Check your connection and try again.";
        }
      }
      if (action === "roomAccess" && args[1] === "encryption") this.confirmEncryption = null;
      // Rust checks QR support before requesting /devices. A failed list
      // must not prevent linking, and a failed grant must not clear the list.
      if (action === "listSessions" && this.linkDevice && this.sessionPage) {
        this.linkDevice = false;
        if (details().loginQrAvailability === "ready") {
          this.refreshingSessions = false;
          this.resetLoginCheck();
          cx.notify();
          try { await perform("grantLoginQr"); }
          catch (err) { this.error = String(err.message ?? err); }
        } else this.manualLink = true;
      }
      this.refreshingSessions = false;
      this.readingNotifications = false;
      this.readingEncryption = false;
      this.readingHelp = false;
      this.checkingLoginQr = false;
      this.password.set_value(""); this.key.set_value(""); this.busy = false;
      if (action === "changePassword" || action === "register") this.clearNewPassword();
      cx.notify();
    });
  }
  render(cx) {
    const id = this.settingsExplorer?.room || this.editor?.id || "";
    const s = this.notificationsPage ? details(id, true) : this.policyPage ? details(id, "policies") : details(id), v = s.verification ?? {};
    if ((this.labs && !s.labsVisible) || (this.policyPage && !s.mjolnir)) {
      // Developer mode can change on another device. Discard the hidden page
      // now and move focus after GPUI has mounted the Account panel.
      this.leaveConditionalTab();
      cx.timer.after(0, cx => this.settingsTabs.focus(0, cx));
    }
    const p = s.presentation, c = p.colors;
    const roomSettings = this.editor?.target === "room" ? roomAccess(this.editor.id) : null;
    if (this.versionPage && !this.upgradeCommand && !this.busy) {
      if (!roomSettings && !this.versionPage.left) {
        this.versionPage = {left:true};
        this.version = null;
        this.error = "You are no longer in this room.";
      } else if (this.version && !this.accessUpgrade) {
        // A live successor takes precedence over the old synced tombstone
        // until sync delivers a different one, including a redaction.
        if (this.versionPage.previousReplacement !== roomSettings.tombstone?.replacementRoom)
          this.versionPage.previousReplacement = undefined;
        this.syncUpgradePower(cx, roomSettings, s.roomStateRevision);
      }
      if (!this.version?.canUpgrade || roomSettings?.tombstone ||
          (this.accessUpgrade && (!roomSettings?.canJoinRule || !roomSettings.canUpgrade))) this.confirmUpgrade = false;
    }
    if (this.rolesPage && !roomSettings && !this.busy && !this.rolesPage.left) {
      this.rolesPage = {left:true};
      this.membership = this.roles = this.permissions = null;
      this.pendingRoles.clear();
      this.error = "You are no longer in this room.";
      this.returnToRoles(cx);
    }
    // Keep checking pending reviews while the nested ban list is open.
    if (this.rolesPage && this.roles && !this.busy && !this.rolesPage.reading &&
        this.rolesPage.revision !== s.roomStateRevision) {
      this.readRoles(cx, this.permissions ? "permissions" : "memberRoles", "sync", s);
    }
    if ((this.membership && !this.membership.banned && !offersPeople(this.fields, roomSettings)) ||
        (this.bridgePage && (!s.bridgeState || !roomSettings))) {
      this.membership = null;
      this.bridgePage?.release();
      this.bridgePage = null;
      this.error = "";
      cx.timer.after(0, cx => {
        this.roomTabs.body.scroll_to_y(0);
        this.roomTabs.focusPage("General", cx);
      });
    }
    const language = s.scopedSettings.language;
    const t = translator(language.effective);
    const label = text => div().text_size(13 + p.fontDelta).text_color(c.muted).child(text);
    const statusLabel = text => label(text).role("status").accessibility_label(text);
    const field = (title, input, disabled = false) => v_flex().gap(3).child(label(title)).child(
       Input.new(input).w_full().h(36).p(7).rounded(5).bg(c.field).text_color(c.text).disabled(disabled));
    const passwordFields = (title, repeat) => v_flex().gap(8)
      .child(field(t(title), this.newPassword, !!this.busy))
      .when(!!this.strength, el => {
        const {score, strong, allowed, hint} = this.strength;
        const text = t("Password strength: {score}/4", {score}) + " · " +
          t(strong ? "Strong" : allowed ? "Weak, but allowed" : hint);
        return el.child(label(text).role("status").accessibility_label(text));
      })
      .child(field(t(repeat), this.repeatPassword, !!this.busy));
    const makeButton = (id, title, action, contents = title) => Button.new(id).justify_start().rounded(6).p(7)
      .bg(c.button).text_color(c.buttonText).focus(el => el.bg(c.selected).text_color(c.text))
      .when(id === "back-settings" || id === "back-general",
        el => el.track_focus(this.settingsBack))
      .accessibility_label(title).cursor_pointer()
      .on_click((_e, cx) => action(cx)).child(contents);
    const accountButton = (id, title, action) => makeButton(id, title, action).disabled(!!(this.busy || this.discoveryPage?.loading));
    const loginQrButton = (id, title, action, disabled = false) => {
      const unavailable = !!this.busy || disabled;
      return makeButton(id, title, action).disabled(unavailable)
        .when(unavailable, el => el.cursor_default().opacity(0.5));
    };
    const button = this.appearance || this.sidebar || this.notificationsPage || this.preferences || this.security
      || this.encryption || this.about || this.labs || this.policyPage || this.editor?.savingMedia
      ? accountButton : makeButton;
    const signOut = () => accountButton("logout", t("Sign out"), cx => this.run(cx, "reviewLogout"));
    const languageMenu = el => {
      const names = {en:"English", pl:"Polski"};
      return el.child(button("language", t("Application language") + ": " + names[language.effective], cx => {
        this.languagesOpen = !this.languagesOpen; cx.notify();
      }).disabled(!!this.busy))
        .when(this.languagesOpen, menu => menu
          .child(label(t("Changing language restarts Chatrix.")))
          .child(h_flex().flex_wrap().gap(6).children(language.choices.map(code =>
            button("language-" + code, names[code], cx => this.run(cx, "language", code))
              .disabled(this.busy || language.device === code))))
          .when(language.device != null, box => box.child(button("inherit-language",
            t("Use default language") + ": " + names[language.config ?? language.default],
            cx => this.run(cx, "language")).disabled(!!this.busy))));
    };
    if (this.viewer) return this.viewer.render(p, label);
    if (this.widgetPermission) {
      const {name, room, origin, kind, requested = []} = this.widgetPermission;
      const openId = kind === "openId";
      const answer = allow => answerWidget(allow, JSON.stringify([...this.widgetChoices]), this.rememberWidget);
      if (kind === "managerIdentity" || kind === "ownPower") {
        const role = kind === "ownPower";
        return v_flex().p(20).gap(8).size_full().bg(c.panel).text_color(c.text)
          .child(div().font_semibold().child(role ? "Change your own power level?" : "Share proof of your Matrix ID with this manager page?"))
          .child(label(origin)).child(label("Room: " + room))
          .child(label(role ? `The manager wants to set your power level to ${this.widgetPermission.level}. You may lose the ability to change it back.`
            : "The page will receive a new OpenID token for this request."))
          .child(button("deny-manager-request", "Cancel", () => answer(false)))
          .child(button("allow-manager-request", role ? "Change my power level" : "Share identity", () => answer(true)));
      }
      const titles = {
        "org.matrix.msc2762.send.event":"Send events", "org.matrix.msc2762.receive.event":"Read events",
        "org.matrix.msc2762.send.state_event":"Change room state", "org.matrix.msc2762.receive.state_event":"Read room state",
      };
      return v_flex().id("widget-permissions").size_full().overflow_y_scrollbar().p(20).gap(8).bg(c.panel).text_color(c.text)
        .child(div().font_semibold().child(openId ? "Allow this widget to verify your identity?" : "Approve widget permissions"))
        .child(label(name + " · " + origin)).child(label("Room: " + room))
        .when(openId, el => el.child(label("Continue to share proof of your Matrix ID with this widget.")))
        .children(requested.map((cap, i) => {
          const colon = cap.indexOf(":");
          const title = titles[cap.slice(0, colon)];
          return button("capability-" + i, (title ? title + ": " + cap.slice(colon + 1) : cap) +
            (this.widgetChoices.has(cap) ? " · selected" : " · off"), cx => {
            if (!this.widgetChoices.delete(cap)) this.widgetChoices.add(cap);
            cx.notify();
          });
        }))
        .child(button("remember-widget", (openId ? "Remember this" : "Remember my selection for this widget") +
          (this.rememberWidget ? ": on" : ": off"), cx => { this.rememberWidget = !this.rememberWidget; cx.notify(); }))
        .child(button("decline-widget", openId ? "Cancel" : "Decline all", () => answer(false)))
        .child(button("approve-widget", openId ? "Continue" : "Approve", () => answer(true)));
    }
    const accountAndDevice = (el, key, title, name, invertedKey) => {
      const setting = s.scopedSettings[key];
      const storedKey = invertedKey || key;
      const next = value => String(invertedKey ? value : !value);
      el.child(button(key, title + (setting.accountEffective ? ": on" : ": off"),
        cx => this.run(cx, "accountPreference", storedKey, next(setting.accountEffective))));
      if (setting.account != null) el.child(button("reset-" + key, "Restore default " + name,
        cx => this.run(cx, "accountPreference", storedKey, "")));
      el.child(button("device-" + key, title + " on this device: " + (setting.effective ? "on" : "off"),
        cx => this.run(cx, "appearance", storedKey, next(setting.effective))));
      if (setting.device != null) el.child(button("inherit-" + key, "Use account " + name,
        cx => this.run(cx, "appearance", storedKey, "")));
      return el;
    };
    const developerModeControls = el => accountAndDevice(el, "developerMode", "Developer mode", "developer mode");
    if (this.toolbox) {
      const {room, thread} = this.toolbox;
      const page = v_flex().id("developer-tools").size_full().overflow_y_scrollbar().p(16).gap(8).bg(c.panel).text_color(c.text)
        .child(div().font_semibold().child("Developer tools"))
        .child(label("Room ID: " + room)).child(button("copy-room", "Copy room ID", cx => cx.write_to_clipboard(room)))
        .when(!!thread, el => el.child(label("Thread root ID: " + thread))
          .child(button("copy-thread", "Copy thread root ID", cx => cx.write_to_clipboard(thread))))
        .child(button("close-tools", "Close", () => closeSettings()));
      if (this.stateExplorer) {
        return this.stateExplorer.render(page, button, label, field, cx => { this.stateExplorer = null; cx.notify(); });
      } else if (this.settingsExplorer) {
        this.settingsExplorer.refreshRoomSettings(s.roomStateRevision, cx);
        return this.settingsExplorer.render(page, button, label, field, s, cx => { this.settingsExplorer = null; cx.notify(); });
      } else if (this.serversInRoom) {
        page.child(div().font_semibold().child("Servers in room"));
        for (const [server, count] of Object.entries(this.serversInRoom)) {
          page.child(div().child(server + ": " + count + (count === 1 ? " joined user" : " joined users")));
        }
        page.child(button("back-tools", "Back to developer tools", cx => { this.serversInRoom = null; cx.notify(); }));
      } else {
        page.child(button("servers", "View servers in room", cx => this.run(cx, "serversInRoom", room)).disabled(!!this.busy))
          .child(button("settings-explorer", "Settings explorer", cx => {
            this.settingsExplorer = new SettingsExplorer(room);
            this.settingsExplorer.load(cx);
          }).disabled(!!this.busy))
          .child(button("room-state", "Explore room state", cx => {
            this.stateExplorer = new RoomState(room);
            this.stateExplorer.load(cx, "exploreRoomState");
          }).disabled(!!this.busy))
          .map(developerModeControls)
          .when(!s.scopedSettings.enableWidgetScreenshots.locked, el => accountAndDevice(el,
            "enableWidgetScreenshots", "Enable widget screenshots on supported widgets", "widget screenshots"))
          .child(button("hidden-events", "Show hidden events in timeline: " + (p.showHiddenEventsInTimeline ? "on" : "off"),
            cx => this.run(cx, "appearance", "showHiddenEventsInTimeline", String(!p.showHiddenEventsInTimeline))).disabled(!!this.busy))
          .child(button("low-bandwidth", "Disable bandwidth-heavy features: " + (p.lowBandwidth ? "on" : "off"),
            cx => this.run(cx, "appearance", "lowBandwidth", String(!p.lowBandwidth))).disabled(!!this.busy))
          .child(label("Skip avatar downloads, outgoing typing, online presence and automatic read updates on this device. Encrypted chat stays available."));
      }
      return page.when(!!this.error, el => el.child(label(this.error)));
    }
    if (this.commandInfo && !this.report && !this.leave) {
      const {title, text, html, help, thread} = this.commandInfo;
      const page = v_flex().id("command-result").size_full().overflow_y_scrollbar().p(16).gap(8).bg(c.panel).text_color(c.text)
        .child(div().font_semibold().child(title));
      const close = button("close-command", "Close", () => closeSettings());
      if (this.commandInfo.fingerprint) {
        page.child(label("Compare this fingerprint with Encryption settings on the device you want to verify."))
          .child(div().child("Device: " + this.commandInfo.device))
          .child(div().child(this.commandInfo.fingerprint))
          .when(!!this.error, el => el.child(label(this.error)))
          .child(button("verify-fingerprint", "Verify session", cx => {
            if (this.busy) return;
            this.busy = true; this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                await confirmDeviceFingerprint();
                this.commandInfo = {title:"Session verified", text:"Verified device " + this.commandInfo.device};
              } catch (e) { this.error = String(e); }
              this.busy = false; cx.notify();
            });
          }).disabled(!!this.busy))
          .child(button("cancel-verification", "Cancel", () => closeSettings()).disabled(!!this.busy));
      } else if (this.commandInfo.emailInvite) {
        const {address, directory, connect} = this.commandInfo.emailInvite;
        page.child(label(`Your homeserver will send ${address} and the room details to ${directory.url}.`))
          .child(label("Chatrix will identify your Matrix account to that server."))
          .when(connect, el => el.child(label("This will connect your account to the default identity server.")))
          .children(directory.terms.map((term, i) => button("invite-term-" + i, term.name + " · " + term.version,
            cx => cx.open_url(term.url))))
          .when(!!this.error, el => el.child(label(this.error)))
          .child(button("confirm-email-invite", directory.terms.length ? "Agree and invite" : "Send email invitation", cx => {
            if (this.busy) return;
            this.busy = true; this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                await confirmEmailInvite();
                this.commandInfo = {title:"Invitation sent", text:"Invited " + address};
              } catch (e) { this.error = String(e); }
              this.busy = false; cx.notify();
            });
          }).disabled(!!this.busy))
          .child(button("cancel-email-invite", "Cancel", () => closeSettings()).disabled(!!this.busy));
      } else if (this.commandInfo.selfRole) {
        const {room, user, level, effective} = this.commandInfo.selfRole;
        page.child(label(`Your power level in this room will be ${effective}. You may lose the ability to change it back.`))
          .when(!!this.error, el => el.child(label(this.error)))
          .child(button("confirm-own-role", "Change my power level", cx => this.run(cx, "confirmOwnRole", room, user, effective,
            ...(level == null ? [] : [level]))).disabled(!!this.busy))
          .child(button("cancel-own-role", "Cancel", () => closeSettings()).disabled(!!this.busy));
      } else if (help) {
        page.child(close);
        const group = (title, rows) => {
          page.child(div().font_semibold().child(title));
          for (const [command, description] of rows) {
            page.child(h_flex().gap(12).child(div().w(250).child(command)).child(div().flex_1().child(description)));
          }
        };
        group("Messages", [
          ["/plain <message>", "Send plain text."], ["/html <message>", "Send formatted HTML."],
          ["/spoiler <message>", "Hide text until the reader reveals it."],
          ["/rainbow <message>", "Send text in rainbow colors."], ["/rainbowme <action>", "Send an emote in rainbow colors."],
          ["/me <action>", "Send an emote."], ["/shrug, /tableflip, /unflip, /lenny", "Send an emoticon with optional text."],
          ["//<text>", "Send a literal slash."],
        ]);
        group("Actions", [
          ["/query @user:server", "Open a direct chat."], ["/msg @user:server [message]", "Open a direct chat and optionally send text."],
          ["/ignore @user:server", "Hide new messages from this user."], ["/unignore @user:server", "Show their new messages again."],
        ]);
        if (!thread) group("Effects", ["confetti", "fireworks", "rainfall", "snowfall", "spaceinvaders", "hearts"]
          .map(name => ["/" + name + " [message]", "Send " + (name === "spaceinvaders" ? "space invaders" : name) + " to the room."]));
        if (!thread) group("Room and profile", [
          ["/join, /j <room>", "Join a room by ID, alias or link."],
           ["/goto, /view <room>", "Open a room or preview it before joining."],
          ["/part [#room:server]", "Review leaving this room or another joined room."],
          ["/invite @user:server [reason]", "Invite someone to this room."],
          ...(this.commandInfo.widgets ? [["/addwidget <url or iframe>", "Add a custom widget to this room."]] : []),
          ...(this.commandInfo.emailInvites ? [["/invite email@example.org", "Review an invitation through an identity server."]] : []),
          ["/nick <name>", "Change your account display name."], ["/myroomnick <name>, /roomnick <name>", "Change your name in this room."],
          ["/myavatar, /myroomavatar, /roomavatar [mxc_url]", "Set your account, room profile or room picture. Omit the URL to choose a file."],
          ["/roomname <name>", "Rename this room."], ["/topic [topic]", "Read or change the room topic."],
          ["/upgraderoom <version> [@creator:server ...]", "Review a room upgrade and any additional creators."],
          ["/converttodm, /converttoroom", "Change whether this room appears under People."],
          ["/remove, /kick @user:server [reason]", "Remove a member or withdraw an invitation."],
          ["/ban @user:server [reason]", "Ban a user."], ["/unban @user:server", "Lift a ban."],
        ]);
        if (this.commandInfo.canChangeRoles) group("Power levels", [
          ["/op @user:server [level]", "Set a member's power level. The default is 50."],
          ["/deop @user:server", "Remove the member's power level override."],
        ]);
        group("Advanced", [
          ["/help", "List commands."], ["/whois @user:server", "View a profile."],
          ["/devtools", "Open developer tools for this room or thread."],
          ...(this.commandInfo.reporting ? [["/rageshake, /bugreport [description]", "Review a diagnostic report."]] : []),
          ...(!thread ? [["/discardsession", "Start a new outbound encryption session on your next send."]] : []),
          ...(!thread ? [["/verify <device-id> <fingerprint>", "Verify a session on your own account."]] : []),
        ]);
      } else {
        page.child(html ? TextView.html("room-topic", html).scrollable(false).text_color(c.text) : div().child(text)).child(close);
      }
      return page;
    }
    if (this.exportName != null) {
      const locks = this.exportLocks;
      return v_flex().id("chat-export").size_full().overflow_y_scrollbar().p(16).gap(8).bg(c.panel).text_color(c.text).text_size(16 + p.fontDelta)
        .child(div().font_semibold().child("Export chat: " + this.exportName))
        .child(label("Messages that this device can decrypt will be readable in the file."))
        .when(locks.format == null, el => el.child(h_flex().flex_wrap().gap(6).children([["Html","HTML"], ["PlainText","Plain text"], ["Json","JSON"]].map(([value, name]) =>
          button("format-" + value, name, cx => { this.exportFormat = value; this.info = ""; cx.notify(); })
            .disabled(!!this.busy).when(this.exportFormat === value, el => el.child(" ✓"))))))
        .when(locks.range == null, el => el.child(label("Export range"))
          .child(h_flex().flex_wrap().gap(6).children([["Timeline","Current timeline"], ["LastNMessages","Last number of messages"], ["Beginning","From the beginning"]].map(([value, name]) =>
          button("range-" + value, name, cx => { this.exportRange = value; this.info = ""; cx.notify(); })
            .disabled(!!this.busy).when(this.exportRange === value, el => el.child(" ✓"))))))
        .when(this.exportRange === "LastNMessages" && locks.numberOfMessages == null, el => el.child(label("Number of messages")).child(Input.new(this.exportCount)
          .disabled(!!this.busy).h(36).w(160).p(7).bg(c.field).text_color(c.text)))
        .when(locks.includeAttachments == null, el => el.child(button("include-files", "Include attachments: " + (this.exportFiles ? "on" : "off"), cx => {
          this.exportFiles = !this.exportFiles; this.info = ""; cx.notify();
        }).disabled(!!this.busy)))
        .when(this.exportFiles && locks.sizeMb == null, el => el.child(label("Total attachment size limit (MB)")).child(Input.new(this.exportSize)
          .disabled(!!this.busy).h(36).w(160).p(7).bg(c.field).text_color(c.text)))
        .child(button("save-export", "Save chat export", cx => {
          if (this.busy) return;
          this.busy = true; this.error = ""; this.info = ""; cx.notify();
          cx.spawn(async cx => {
            try {
              const result = await saveRoomExport(this.exportFormat, this.exportRange, this.exportCount.value(), !!this.exportFiles, this.exportSize.value());
              this.info = result === null ? "Export cancelled" : `Exported ${result.events} events` +
                (this.exportFiles ? `. Attachments saved: ${result.files}. Skipped: ${result.omitted}.` : "");
            } catch (e) { this.error = String(e); }
            this.confirmStopExport = false; this.busy = false; cx.notify();
          });
        }).disabled(!!this.busy))
        .when(this.busy && !this.confirmStopExport, el => el.child(button("cancel-export", "Cancel export", cx => {
          this.confirmStopExport = true; cx.notify();
        })))
        .when(this.busy && this.confirmStopExport, el => el.child(label("Stop exporting this room?"))
          .child(button("continue-export", "Continue export", cx => { this.confirmStopExport = false; cx.notify(); }))
          .child(button("stop-export", "Stop export", () => cancelRoomExport())))
        .when(this.busy || !!this.info || !!this.error, el => el.child(label(this.busy ? roomExportProgress() || "Exporting…" : this.error || this.info)))
        .child(button("close-export", "Close", () => closeSettings()).disabled(!!this.busy));
    }
    if (this.source) {
      const source = this.source;
      if (this.editContent) {
        const backToSource = () => {
          this.editContent = null;
          this.error = "";
          this.settingsBack.focus();
        };
        return v_flex().id("edit-source").size_full().overflow_y_scrollbar().p(16).gap(8).bg(c.panel).text_color(c.text)
          .child(div().font_semibold().child("Edit event source"))
          .child(label("Room: " + source.room))
          .child(field("Event type", this.editType))
          .when(!!this.editStateKey, el => el.child(field("State key", this.editStateKey)))
          .child(label("Event content (JSON)"))
          .child(Textarea.new(this.editContent).h(250).w_full().p(7).bg(c.field).text_color(c.text).disabled(!!this.busy))
          .child(button("send-source", "Send event", cx => {
            if (this.busy) return;
            this.busy = true; this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                this.sentSource = await sendSourceEdit(this.editType.value(), this.editStateKey?.value() ?? null, this.editContent.value());
                backToSource();
              } catch (e) { this.error = String(e); }
              this.busy = false; cx.notify();
            });
          }).disabled(!!this.busy))
          .child(button("cancel-source-edit", "Back to source", cx => { backToSource(); cx.notify(); }).disabled(!!this.busy))
          .when(!!this.error, el => el.child(label(this.error)));
      }
      const copy = (name, value) => button("copy-" + name, "Copy " + name, cx => cx.write_to_clipboard(value));
      const section = (name, value, open) => v_flex().gap(4)
        .child(button(name, (open ? "Hide " : "Show ") + name, cx => {
          this.sourceSections ??= {}; this.sourceSections[name] = !open; cx.notify();
        }))
        .when(open, el => el.child(copy(name, value)).child(div().child(value)));
      return v_flex().id("source-scroll").size_full().overflow_y_scrollbar().p(16).gap(8)
        .key_context("ChatrixMessageSource").track_focus(this.sourceBackground).tab_stop(false)
        .on_action("close-source", () => closeSettings())
        .bg(c.panel).text_color(c.text).text_size(16 + p.fontDelta)
        .child(h_flex().items_center().child(div().flex_1().font_semibold().child("View source"))
           .when(!!source.editor && !this.sentSource, el => el.child(button("edit-source", "Edit source", cx => {
             this.editType = InputState.new(); this.editType.set_value(source.editor.type);
             this.editStateKey = null;
             if (source.editor.stateKey != null) {
               this.editStateKey = InputState.new(); this.editStateKey.set_value(source.editor.stateKey);
             }
             this.editContent = TextareaState.new(); this.editContent.set_value(JSON.stringify(source.editor.content, null, 2));
             this.error = ""; cx.notify();
           })))
           .child(button("close-source", "Close", () => closeSettings()).track_focus(this.settingsBack)))
         .when(!!this.sentSource, el => el.child(label("Event sent: " + this.sentSource)))
        .child(label("Room ID: " + source.room)).child(copy("room ID", source.room))
        .child(label("Event ID: " + source.event)).child(copy("event ID", source.event))
        .when(!!source.thread, el => el.child(label("Thread root ID: " + source.thread)).child(copy("thread root ID", source.thread)))
        .when(source.encrypted && !source.decrypted, el => el.child(label("Decrypted event source unavailable")))
        .when(!!source.decrypted, el => el.child(section("decrypted event source", source.decrypted, this.sourceSections?.["decrypted event source"] ?? true)))
        .when(!!source.original, el => el.child(section("original event source", source.original, this.sourceSections?.["original event source"] ?? !source.encrypted)))
        .when(!!source.cached, el => el.child(label(source.error)).child(section("cached event source", source.cached, this.sourceSections?.["cached event source"] ?? true)));
    }
    const pairing = (chooseDevice = true) => {
      const panel = v_flex().gap(8).child(div().font_semibold().child(t("Device pairing")));
      if (chooseDevice) panel.child(accountButton("devices", t("Find my other devices"), cx => this.run(cx, "devices")))
        .children(s.devices.map(id => v_flex().gap(4)
          .child(accountButton("pair-" + id, t("Verify with {id}", {id}), cx => this.run(cx, "pair", id)))
          .when(s.canPairQr, row => row.child(accountButton("qr-" + id, t("Pair by QR with {id}", {id}), cx => this.run(cx, "pairQr", id))))));
      const status = {chooseQr:"Choose how to verify", showQr:"Scan this code with your other device",
        confirmScan:"Did you scan this code on your other device?", unsupported:"No compatible verification method"};
      if (v.phase) {
        const text = `${t("Verification")}: ${t(status[v.phase] || v.phase)} · ${v.peer} ${v.device ?? ""}`.trim();
        panel.child(label(text).role("status").accessibility_label(text));
      }
      if (v.phase === "requested") panel.child(button("accept", t("Accept verification request"), cx => this.run(cx, "accept", v.id)));
      if (v.phase === "chooseQr") {
        if (v.showQr) panel.child(button("show-qr", t("Show verification QR code"), cx => this.run(cx, "showVerificationQr", v.id)));
        if (v.scanQr) panel.child(button("scan-qr", t("Scan verification image"), cx => this.run(cx, "scanQrImage", v.id)));
      }
      if (v.phase === "showQr") panel.child(VerificationCode.new("verification-code", {}));
      if (v.phase === "confirmScan") panel.child(button("confirm-qr", t("Yes, I scanned it"), cx => this.run(cx, "confirm", v.id)));
      if (v.phase === "compare") panel.child(label(t("Compare on both devices:")))
        .child(div().text_size(19).child((v.emoji ?? []).join(" "))).child(div().child(v.numbers.join("   ")))
        .child(button("confirm", t("They match"), cx => this.run(cx, "confirm", v.id)));
      if (["requested","waiting","compare","chooseQr","showQr","confirmScan"].includes(v.phase)) panel.child(button("cancel", t("Cancel verification"), cx => this.run(cx, "cancel", v.id)));
      return panel;
    };
    const accountPreviewControls = () => {
      const current = s.accountMediaPreviews ?? "on";
      const options = [["Always hide", "off"], ["In private rooms", "private"], ["Always show", "on"]];
      return v_flex().gap(4).child(label("Timeline media previews"))
        .child(h_flex().flex_wrap().gap(5).children(options.map(([name, value]) =>
          button("preview-" + value, (current === value ? "✓ " : "") + name, cx => this.run(cx, "mediaPreviews", "", value)))))
        .when(!!s.accountMediaPreviews, el => el.child(button("reset-media", "Use default media setting",
          cx => this.run(cx, "mediaPreviews", "", ""))));
    };
    const roomPreviewControls = () => {
      const editor = this.editor, account = s.accountMediaPreviews ?? "on";
      const current = s.roomMediaPreviews ?? account;
      const disabled = !!(s.guest || this.busy);
      const save = (cx, value) => {
        if (s.guest || this.busy || value === current) return;
        this.busy = editor.savingMedia = true;
        editor.mediaError = "";
        cx.notify();
        cx.spawn(async cx => {
          try { await perform("mediaPreviews", editor.id, value); }
          catch { editor.mediaError = "Could not save this room's media setting. Try again."; }
          this.busy = editor.savingMedia = false;
          cx.notify();
        });
      };
      const title = "Show media in timeline";
      const group = v_flex().role("radio_group").accessibility_label(title).text_size(15 + p.fontDelta)
        .child(div().font_medium().child(title)).child(label("You can reveal hidden media in the timeline."));
      // Private-only has no matching room choice. Tab enters on Always hide.
      for (const [value, name] of [["off", "Always hide"], ["on", "Always show"]]) {
        const checked = value === current;
        group.child(Radio.new("preview-" + value).checked(checked).accessibility_label(name)
          .set_position(value === "off" ? 1 : 2, 2).track_focus(this.mediaFocus[value])
          .tab_stop(value === (current === "on" ? "on" : "off")).disabled(s.guest)
          .flex().items_center().gap(12).min_h(34.5).rounded(4)
          .focus(row => row.bg(c.selected))
          .when(!disabled, el => el.cursor_pointer().hover(row => row.bg(c.field))
            .on_change((_, cx) => save(cx, value))
            .on_key_down(({keystroke}, cx) => {
              if (!["up", "down", "left", "right"].includes(keystroke)) return;
              cx.stop_propagation();
              const next = value === "on" ? "off" : "on";
              this.mediaFocus[next].focus();
              save(cx, next);
            }))
          .child(div().flex_none().w(20).h(20).rounded(10).border(checked ? 7 : 1)
            .border_color(checked ? c.brand : c.secondaryIcon))
          .child(name));
      }
      return v_flex().gap(4)
        .child(div().text_size(20 + p.fontDelta).font_semibold().child("Moderation and safety")).child(group)
        .when(!s.roomMediaPreviews, el => el.child(statusLabel("Using account setting: " +
          ({private:"In private rooms", off:"Always hide", on:"Always show"})[account])))
        .when(!!s.roomMediaPreviews, el => el.child(button("reset-media", "Use account setting", cx => {
          this.mediaFocus[account === "on" ? "on" : "off"].focus();
          save(cx, "");
        }).disabled(disabled)))
        .when(!!editor.savingMedia, el => el.child(statusLabel("Saving media setting…")))
        .when(!!editor.mediaError, el => el.child(statusLabel(editor.mediaError).text_color(c.criticalText)));
    };
    const homeRoomControls = el => accountAndDevice(el, "Spaces.allRoomsInHome", "Show all rooms in Home", "rooms in Home");
    const displayNavigation = (title = t("Back to settings"), back = this.openAccount) => h_flex().flex_wrap().gap(8)
      .child(makeButton("back-settings", title, back).disabled(this.settingsNavigationLocked()))
      .child(makeButton("back-chat", t("Back to chat"), () => closeSettings())
        .disabled(!!(this.sidebar || this.preferences || this.security || this.about || this.labs || this.policyPage) && this.settingsNavigationLocked()));
    const displayPage = (id, title, back) => v_flex()
      .id(id).h_full().gap(8).pr(14).overflow_y_scrollbar()
      .when(!!(this.preferences || this.security), el => el.track_scroll(this.settingsScroll))
      .child(displayNavigation(title, back));
    const openSubpage = open => cx => {
      if (this.settingsNavigationLocked()) return;
      this.error = this.info = "";
      this.settingsScroll.scroll_to_y(0);
      open();
      this.settingsBack.focus();
      cx.notify();
    };
    let settingsTab, roomTab;
    let inlineError = false;
    const notificationPanel = () => {
      settingsTab = "Notifications";
      inlineError = !!(this.busy || this.error);
      const nested = this.notificationsPage !== accountNotifications;
      const back = nested ? "Back to notifications" : this.roomNotifications ? "Back to room notifications" : t("Back to settings");
      const locked = this.settingsNavigationLocked();
      const goBack = cx => {
        if (this.settingsNavigationLocked()) return;
        if (nested) this.showNotifications(cx);
        else if (this.roomNotifications) {
          // A pending account read must not lock the restored room or
          // complete a later visit to the same account page.
          if (this.readingNotifications) {
            this.readingNotifications = null;
            this.busy = false;
          }
          this.leaveNotifications();
          this.accountNotificationLink.focus();
          this.roomTabs.body.scroll_to_item(this.roomNotifications.accountIndex);
          cx.notify();
        } else this.openAccount(cx);
      };
      return v_flex().id("notifications-" + this.notificationsPage).h_full().gap(8).pr(14).overflow_y_scrollbar()
        .child(h_flex().flex_wrap().gap(8)
          .child(makeButton("back-settings", back, goBack).disabled(locked))
          .child(makeButton("back-chat", t("Back to chat"), () => closeSettings()).disabled(locked)))
        .child(h_flex().gap(8).items_center().child(div().font_semibold().child(this.notificationsPage))
          .when(!!this.busy, el => el.child(statusLabel(t("Working…")))))
        .when(!!this.error, el => el.child(statusLabel(this.error.replace(/^`account\.perform`: /, "")).text_color(c.criticalText)));
    };
    const preferenceSubpage = (id, title = "Back to Preferences") => {
      settingsTab = "Preferences";
      return displayPage(id, title, cx => this.openPreferences(cx, p));
    };
    const backToSecurity = openSubpage(() => this.leaveSecuritySubpage());
    const securitySubpage = (id, title = "Back to Security & Privacy") => {
      settingsTab = "Security & Privacy";
      return displayPage(id, title, backToSecurity);
    };
    const confirmIndex = openSubpage(() => { this.confirmSearchStorage = {id:s.searchResetId}; });
    const cancelIndex = () => button("cancel-search-storage", "Cancel",
      openSubpage(() => { this.confirmSearchStorage = false; })).track_focus(this.settingsBack);
    // Both the summary and Manage show the latest statistics from this visit.
    const searchStats = () => {
      const page = this.security.index ??= {};
      if (page.loading || page.revision === s.searchCrawl.revision) return page;
      page.loading = true;
      page.revision = s.searchCrawl.revision;
      cx.spawn(async cx => {
        try { page.stats = await perform("searchIndexStats"); page.error = ""; }
        catch (e) { page.error = String(e); }
        finally {
          page.loading = false;
          if (this.security?.index === page) cx.notify();
        }
      });
      return page;
    };
    let content = v_flex().w(this.sessionPage ? 678 : 460).max_w_full().p(20).gap(8).text_color(c.text).text_size(16 + p.fontDelta)
       .child(div().text_size(23 + p.fontDelta).font_semibold().child(this.editor?.target === "room"
         ? this.editor.title : t(this.sessionPage ? "Sessions" : s.user ? "Account settings" : "Sign in to Chatrix")));
    if (!s.ready) content.child(label(t("Restoring session…")));
    else if (s.analyticsAvailable && (s.analyticsPrompt || this.analyticsDetails) && s.user) {
      if (!s.analyticsPrompt) content = securitySubpage("security-analytics");
      content.child(div().font_semibold().child("Usage analytics"))
        .child(label(`${s.analyticsOwner} uses ${s.analyticsHost} to count room visits. Chatrix sends a random account ID, app version, platform and whether the room is a DM.`))
        .child(label("Messages, room names and Matrix IDs are excluded. You can turn analytics off in Security & Privacy."))
        .when(!!s.privacyPolicyUrl, el => el.child(button("analytics-policy", "Privacy policy", cx => cx.open_url(s.privacyPolicyUrl))))
        .when(s.analyticsPrompt && s.analyticsConsent == null, el => el
          .child(button("analytics-enable", "Enable analytics", cx => this.run(cx, "analyticsConsent", true, s.device)))
          .when(s.legacyAnalytics === true, row => row.child(button("analytics-stop", "Stop sending analytics", cx => this.run(cx, "analyticsConsent", false, s.device)))))
        .when(s.analyticsPrompt, el => el.child(button("analytics-close", "Close", () => closeSettings()).disabled(this.busy)));
    } else if (this.stickersPage && s.user) {
      const picker = s.stickerPicker;
      content.child(div().font_semibold().child(picker ? picker.name : "No stickers yet"))
        .when(!!picker, el => el.child(label(picker.origin || "Unsupported sticker picker URL"))
          .child(button("choose-sticker", "Choose a sticker", cx => this.run(cx, "launchPicker")).disabled(this.busy || !picker.origin)))
        .child(button("manage-stickers", picker ? "Manage stickers" : "Add some now", cx => { this.stickersPage = false; cx.notify(); }))
        .child(button("cancel-stickers", "Cancel", () => closeSettings()).disabled(this.busy));
    }
    else if (this.managerPage && s.user) {
      const dest = s.managerDestination;
      if (s.widgetEditExpired) this.widgetEditExpired = true;
      if (this.widgetEditExpired) {
        content.child(label("The widget or your permissions changed. Open Extensions to review it again."));
      } else if (!dest) {
        content.child(div().font_semibold().child("Integrations not allowed"))
          .child(label("No integration manager is configured for this account."));
      } else if (!s.integrationProvisioning) {
        content.child(div().font_semibold().child("Integrations are disabled"))
          .child(label("Enable the integration manager in Security & Privacy to add extensions."))
          .child(button("manager-settings", "Settings", this.openSecurity).disabled(this.busy));
      } else if (this.managerTerms) {
        content.child(div().font_semibold().child("Integration manager terms"))
          .child(label("Review the policies for " + dest.api + "."))
          .children(this.managerTerms.map((term, i) => v_flex().gap(4)
            .child(button("read-term-" + i, term.name + " · " + term.version, cx => cx.open_url(term.url)))
            .child(button("accept-term-" + i, (this.acceptedManagerTerms.has(i) ? "Accepted: " : "Accept: ") + term.name, cx => {
              if (!this.acceptedManagerTerms.delete(i)) this.acceptedManagerTerms.add(i);
              cx.notify();
            }).disabled(this.busy))))
          .child(button("submit-terms", "Next", cx => this.run(cx, "launchManager", JSON.stringify(this.managerTerms)))
            .disabled(this.busy || this.acceptedManagerTerms.size !== this.managerTerms.length));
      } else {
        content.child(div().font_semibold().child(dest.widget ? "Edit widget: " + dest.widget : "Connect to integration manager"))
          .child(label("Share proof of your Matrix ID with " + dest.api + " and open " + dest.ui + " for this room?"))
          .child(label("The manager can read room information, manage widgets and change integration, bot and plumbing settings. It can invite or remove people and change their power levels in this room. Your room permissions apply."))
          .child(button("connect-manager", this.busy ? "Connecting to manager…" : "Connect to manager",
            cx => this.run(cx, "launchManager")).disabled(this.busy));
      }
      content.child(button("cancel-manager", dest && s.integrationProvisioning ? "Cancel" : "OK", () => closeSettings()).disabled(this.busy));
    }
    else if (s.loginQr) {
      const step = s.loginQr.phase;
      const focusOnce = target => () => {
        if (this.focusedLoginStep === step || details().loginQr?.phase !== step) return;
        this.focusedLoginStep = step;
        target.focus();
      };
      content.child(div().font_semibold().child(t("Sign in with QR code")));
      if (step === "review") content.child(label("Homeserver: " + s.loginQr.server))
        .child(label("QR connection: " + s.loginQr.rendezvous))
        .child(loginQrButton("start-login-qr", "Sign in to this homeserver", cx => this.run(cx, "startLoginQr")));
      if (step === "checkCode") content.child(label("Enter this check code on your signed-in device:"))
        .child(div().role("status").accessibility_label("Check code: " + s.loginQr.code)
          .text_size(26).font_semibold().child(s.loginQr.code))
        .child(label("If the code was rejected, cancel this sign-in before scanning a new QR image."));
      if (step === "providerCode") content.child(label("Compare this code if your account provider asks:"))
        .child(div().role("status").accessibility_label("Provider code: " + s.loginQr.code)
          .text_size(24).font_semibold().child(s.loginQr.code));
      if (step === "starting") content.child(label("Connecting to your homeserver…"));
      if (step === "show") content.child(label("Scan this code on the device you want to sign in."))
        .child(LoginCode.new("login-qr", {}));
      if (step === "enterCode") {
        const title = t("2-digit code");
        const valid = /^[0-9]{2}$/.test(this.loginCheck.value());
        content.child(div().font_semibold().child(t("Enter the number shown on your other device")))
          .child(label(t("This will verify that the connection to your other device is secure.")))
          .child(label(title))
          .child(div().id("login-check").on_size_change(focusOnce(this.loginCheck))
            .child(Input.new(this.loginCheck).accessibility_label(title).w_full().h(36).p(7)
              .rounded(5).bg(c.field).text_color(c.text).disabled(!!this.checkSubmitted)))
          .child(loginQrButton("check-login-code", t("Continue"), cx => this.submitLoginCheck(cx),
            !valid || !!this.checkSubmitted));
      }
      if (step === "codeMismatch") {
        inlineError = this.checkingLoginQr;
        const message = this.checkingLoginQr ? "Checking QR sign-in availability…"
          : "The check code was incorrect. If the new device is still waiting, choose Cancel QR sign-in there. "
          + "Then show a new QR code here and scan it on the new device.";
        // A held Enter from the check field must not activate the retry.
        content.child(statusLabel(message).id("login-mismatch")
          .track_focus(this.loginMismatch).tab_stop(false).on_size_change(focusOnce(this.loginMismatch)))
          .child(loginQrButton("retry-login-qr", "Show new QR code", cx => {
            if (details().loginQr?.phase === step) this.run(cx, "grantLoginQr");
          }));
      }
      if (step === "authorize") content.child(label("Approve the new session with your account provider."))
        .child(loginQrButton("approve-login", "Open account provider", cx => this.run(cx, "authorizeLoginQr")));
      if (step === "syncing") content.child(label("Verifying the new session and transferring encryption keys…"));
      if (step === "complete") content.child(label("New device signed in and verified."));
      if (step === "failed") content.child(label(s.loginQr.message));
      content.child(loginQrButton("cancel-login-qr", ["failed","complete"].includes(step) ? "Done" : "Cancel QR sign-in",
        cx => this.run(cx, "cancelLoginQr")));
    } else if (!s.user && s.browserLoginUrl) {
      content.child(label("Finish signing in with your homeserver in the browser."))
        .child(button("reopen-browser", "Reopen browser", cx => cx.open_url(s.browserLoginUrl)))
        .child(button("cancel-browser", "Cancel", cx => this.run(cx, "cancelBrowserLogin")));
    } else if (!s.user && this.registrationPage) {
      content.child(div().font_semibold().child("Create account"));
      const challenge = this.registrationChallenge;
      if (!this.passwordRegistration) {
        content.child(field("Homeserver", this.server))
          .child(button("check-registration", "Continue", cx => this.run(cx, "prepareRegistration", this.server.value(), this.user.value())));
      } else if (!challenge) {
        content.child(label(t("Homeserver") + ": " + this.passwordRegistration)).child(field(t("Username"), this.user, !!this.busy))
          .child(passwordFields("Password", "Repeat password"))
          .child(button("register", t("Register"), cx => this.submitPassword(cx)).disabled(!!this.busy));
      } else {
        if (challenge.token) content.child(field("Registration token", this.password));
        else content.child(label("Complete the homeserver's registration step in your browser."))
          .child(button("register-browser", "Open verification page", cx => cx.open_url(challenge.url)));
        content.child(button("register-continue", "Continue", cx => this.run(cx, "continueRegistration", this.password.value())));
      }
      content.child(button("register-cancel", "Back to sign in", cx => this.run(cx, "cancelRegistration")));
    } else if (!s.user && this.resetPage) {
      content.child(div().font_semibold().child(t("Reset password")));
      if (!this.resetEmail) content.child(field(t("Homeserver"), this.server, !!this.busy))
        .child(field(t("Account email"), this.emailInput, !!this.busy))
        .child(button("request-reset", t("Send reset email"), cx => this.requestReset(cx)).disabled(!!this.busy));
      else {
        const pending = this.resetEmail;
        const prompt = t(pending.needsCode ? "Enter the code sent to {address}" :
          pending.codeAccepted ? "Code accepted for {address}" : "Follow the reset link sent to {address}", {address:pending.address});
        content.child(label(prompt).role("status").accessibility_label(prompt))
          .when(pending.needsCode, el => el.child(field(t("Verification code"), this.emailCode, !!this.busy)))
          .child(passwordFields("New password", "Repeat password"))
          .child(button("reset-sessions", t(this.logoutAfterReset ? "Sign out other sessions: on" : "Sign out other sessions: off"), cx => {
            this.logoutAfterReset = !this.logoutAfterReset; this.confirmReset = false; cx.notify();
          }).disabled(!!this.busy))
          .when(this.confirmReset, el => el.child(label(t("Other devices will be signed out and may lose access to encrypted history without recovery."))))
          .child(this.confirmReset
            ? button("confirm-reset", t("Confirm reset and sign out other devices"), cx => this.submitPassword(cx, true)).disabled(!!this.busy)
            : button("finish-reset", t("Set password"), cx => this.submitPassword(cx)).disabled(!!this.busy));
      }
      content.child(button("cancel-reset", t("Back to sign in"), cx => this.run(cx, "cancelPasswordReset")).disabled(!!this.busy));
    } else if (!s.user) content.child(field(t("Homeserver"), this.server)).child(field(t("Matrix ID"), this.user))
      .child(field(t("Password"), this.password)).child(button("login", t("Sign in"), cx => this.login(cx)))
       .child(button("browser-login", t("Sign in with browser"), cx => this.run(cx, "browserLogin", this.server.value(), this.user.value())))
        .child(loginQrButton("qr-login", t("Scan a login QR image"), cx => this.run(cx, "scanQrImage")))
        .when(s.guestsEnabled, el => el.child(button("guest-login", t("Continue as guest"), cx => this.run(cx, "guestLogin", this.server.value()))))
      .when(s.registrationEnabled, el => el.child(button("create-account", t("Create account"), cx => {
        if (this.busy) return;
        this.registrationPage = true; this.password.set_value(""); this.repeatPassword.set_value(""); this.error = ""; this.info = ""; cx.notify();
      })))
      .when(s.passwordResetEnabled, el => el.child(button("forgot-password", t("Forgot password?"), cx => {
        if (this.busy) return;
        if (!this.server.value() && this.user.value().startsWith("@")) this.server.set_value(this.user.value().split(":").slice(1).join(":"));
        this.resetPage = true; this.emailInput.set_value(""); this.password.set_value(""); this.error = ""; this.info = ""; cx.notify();
      }))).when(s.loginLanguageSelector, languageMenu);
    else if (s.guest) {
      const next = this.guestAuthentication === "register" ? "create an account"
        : !this.guestAuthentication && s.registrationEnabled ? "sign in or create an account" : "sign in";
      content.child(div().font_semibold().child("Guest session"))
        .child(label("You are browsing as " + s.user))
        .child(label("End this guest session to " + next + "."))
        .child(button("back-chat", this.guestAuthentication ? "Cancel" : "Back to chat", () => closeSettings()))
        .child(button("end-guest", this.guestAuthentication ? "Continue to " + next : "End guest session", cx => this.run(cx, "logout")));
    }
    else if (this.logoutReview) {
      const warning = t("You may lose encrypted messages. Chatrix could not confirm a recoverable backup or another verified session.");
      content.child(div().font_semibold().child(t("Sign out of this device?")))
        .child(label(t("This removes the local session and its room keys.")))
        .when(!this.logoutReview.recoverable, el => el
          .child(label(warning).role("status").accessibility_label(warning))
          .child(button("setup-recovery", t("Review recovery"), cx => {
            if (this.busy) return;
            if (this.sessionPage) this.leaveSessions();
            this.logoutReview = null; this.editor = null;
            this.openEncryption(cx);
          }).disabled(!!this.busy)))
        .child(button("confirm-logout", t("Confirm sign out of this device"), cx => this.run(cx, "logout")).disabled(!!this.busy))
        .child(button("cancel-logout", t("Cancel"), cx => {
          if (!this.busy) { this.logoutReview = null; this.error = ""; cx.notify(); }
        }).disabled(!!this.busy));
    } else if (this.appearance) {
      const set = (cx, key, value) => this.run(cx, "appearance", key, String(value));
      const synced = (cx, key, value) => this.run(cx, "accountPreference", key, String(value));
      const images = s.scopedSettings["Images.size"];
      const sizes = [9,10,11,12,13,14,15,16,17,18,20,22,24,26,28,30,32,34,36];
      settingsTab = "Appearance";
      content = v_flex().id("appearance-page").h_full().gap(8).pr(14).overflow_y_scrollbar()
        .child(displayNavigation())
        .child(label("Theme"))
        .child(button("system-theme", `Match system theme: ${p.theme === "system" ? "on" : "off"}`, cx => set(cx, "use_system_theme", p.theme !== "system")))
        .when(p.theme !== "system", el => el.child(h_flex().flex_wrap().gap(8).children(
          [["Light", "light"], ["Dark", "dark"], ["High contrast", "light-high-contrast"],
            ...p.customThemes.map(name => [name, "custom-" + name])].map(([name, value]) =>
            button(value, (p.preferredTheme === value ? "✓ " : "") + name, cx => set(cx, "theme", value)))))
          .when(!p.themeInherited, el => el.child(button("inherit-theme", "Inherit theme", cx => set(cx, "theme", "")))))
        .child(label("Message layout"))
        .child(h_flex().gap(8).children([["Modern","group"], ["Bubbles","bubble"], ["IRC","irc"]].map(([name,value]) =>
          button(value, (p.layout === value ? "✓ " : "") + name, cx => set(cx, "layout", value)))))
        .when(!p.layoutInherited, el => el.child(button("inherit-layout", "Use account layout", cx => set(cx, "layout", ""))))
        .when(p.layout === "group", el => el.child(button("density", p.compact ? "Compact layout: on" : "Compact layout: off", cx => set(cx, "useCompactLayout", !p.compact))))
        .child(label("Timeline image size · account"))
        .child(h_flex().gap(8).children([["Default", "normal"], ["Large", "large"]].map(([name, value]) =>
          button(value, (images.accountEffective === value ? "✓ " : "") + name, cx => synced(cx, "Images.size", value)))))
        .when(!p.imageSizeInherited, el => el.child(button("inherit-image-size", "Use deployment image size", cx => synced(cx, "Images.size", ""))))
        .when(images.device != null, el => el.child(label("Image size on this device: " + (images.device === "large" ? "Large" : "Default")))
          .child(button("reset-device-images", "Use account image size", cx => set(cx, "Images.size", ""))))
        .child(button("choose-size", `Text size: ${16 + p.fontDelta} px`, cx => {
          this.showSizes = !this.showSizes; cx.notify();
        }))
        .when(this.showSizes, el => el.child(h_flex().flex_wrap().gap(4).children(sizes.map(size =>
          button("size-" + size, size === 16 ? "16 (default)" : String(size), cx => {
            this.showSizes = false; set(cx, "fontSizeDelta", size - 16);
          })))))
        .child(div().p(8).rounded(6).bg(p.layout === "bubble" ? c.selected : c.field)
          .text_size(15 + p.fontDelta).child("This is how your messages will look."))
        .when(s.advancedSettings, el => el.child(button("font-options", this.fontOptions ? "Hide advanced" : "Show advanced", cx => {
          this.fontOptions = !this.fontOptions; cx.notify();
        })).when(this.fontOptions, el => el.child(button("bundled-emoji", `Bundled emoji font: ${p.useBundledEmojiFont ? "on" : "off"}`,
          cx => set(cx, "useBundledEmojiFont", !p.useBundledEmojiFont)))
          .child(button("system-font", `Use a system font: ${p.useSystemFont ? "on" : "off"}`,
          cx => set(cx, "useSystemFont", !p.useSystemFont)))
          .when(p.useSystemFont, el => el.child(field("Font family", this.font))
            .child(button("save-font", "Apply font", cx => set(cx, "systemFont", JSON.stringify(this.font.value())))))))
        .child(button("reset-appearance", "Reset device appearance", cx => {
          this.font.set_value(""); set(cx, "reset", "");
        }));
    } else if (this.identifierPage) {
      const page = this.identifierPage, phone = page === "phoneNumbers";
      const title = phone ? "Phone numbers" : "Email addresses";
      content.child(button("back-profile", "Back to profile", cx => { if (!this.busy) {
        this.identifierPage = null; this.removeIdentifier = null; this.password.set_value(""); this.emailCode.set_value("");
        this.error = ""; this.info = ""; cx.notify();
      } }))
        .child(div().font_semibold().child(title));
      if (this.identifiers) {
        if (!this.identifiers.addresses.length) content.child(label("No " + title.toLowerCase() + " on your account"));
        for (const address of this.identifiers.addresses) {
          const target = phone ? "+" + address : address;
          content.child(label(target));
          if (!this.identifiers.editable) continue;
          if (this.removeIdentifier === address) {
            const prompt = `Remove ${target} from your Matrix account?`;
            content.child(label(prompt).role("status").accessibility_label(prompt))
              .child(button("confirm-removal", "Confirm removal", cx => {
                if (this.removeIdentifier === address) this.run(cx, page, "remove", address);
              }).accessibility_label("Confirm removal of " + target).disabled(!!this.busy))
              .child(button("cancel-removal", "Cancel", cx => { this.removeIdentifier = null; cx.notify(); }).disabled(!!this.busy));
          } else content.child(button("remove-" + address, "Remove", cx => { this.removeIdentifier = address; cx.notify(); })
            .accessibility_label("Remove " + target).disabled(!!this.busy));
        }
        if (this.identifiers.editable) {
          const pending = this.identifiers.pending;
          if (pending) {
            const instruction = pending.needsCode ? "Enter the code sent to " : phone
              ? "Confirm your account to add " : "Follow the verification link sent to ";
            content.child(label(instruction + pending.address))
              .when(pending.needsCode, el => el.child(field("Verification code", this.emailCode, !!this.busy)))
              .child(field("Current password if required", this.password, !!this.busy))
              .child(button("finish-validation", "Continue", cx => this.confirmIdentifier(cx))
                .disabled(!!this.busy || (pending.needsCode && !this.emailCode.value().trim())));
          } else if (phone) {
            content.child(field("Country (two-letter code)", this.phoneCountry, !!this.busy)).child(field("National number", this.phoneInput, !!this.busy))
              .child(button("add-phone", "Add number", cx => this.requestIdentifier(cx, page)).disabled(!!this.busy));
          } else content.child(field("New email address", this.emailInput, !!this.busy))
            .child(button("add-email", "Add email", cx => this.requestIdentifier(cx, page)).disabled(!!this.busy));
        }
        if (this.identifiers.pending) content.child(button("cancel-verification", "Cancel verification",
          cx => this.run(cx, page, "cancel")).disabled(!!this.busy));
      }
      content.child(button("refresh-identifiers", "Refresh", cx => this.run(cx, page, "list")));
    } else if (this.notificationsPage === "Email notifications") {
      content = notificationPanel();
      if (this.notificationTargets) {
        const { emails, targets } = this.notificationTargets;
        if (!emails.length) content.child(label("No email addresses on this account"));
        for (const email of emails) content.child(button("email-" + email.address, `${email.address}: ${email.enabled ? "on" : "off"}`,
          cx => this.run(cx, "notificationTargets", email.address, !email.enabled)));
        if (targets.length) content.child(div().font_semibold().child("Push targets"));
        for (const target of targets) content.child(label(target.app + " · " + target.device));
      }
      content.child(button("refresh-targets", "Refresh", cx => this.run(cx, "notificationTargets")));
    } else if (notificationGroups.includes(this.notificationsPage)) {
      const group = s.notificationGroups;
      const prefs = group?.settings;
      const change = (cx, key, value) => this.run(cx, "groupedNotification", key, String(value));
      const toggle = (key, name) => button("group-" + key, `${name}: ${prefs[key] ? "on" : "off"}`,
        cx => change(cx, key, !prefs[key]));
      content = notificationPanel();
      if (!prefs) content.child(label("Waiting for notification rules…"));
      else if (group.pending && this.notificationsPage !== "Reset notification rules") {
        content.child(label("Your account has individual push rules. Combine the message, mention, activity and keyword rules to use these settings. Room overrides stay in place."))
          .child(button("proceed", "Proceed", cx => change(cx, "proceed", "")));
      } else if (this.notificationsPage === "Default notification level") {
        const selected = prefs.rooms ? "all" : prefs.people ? "people" : "mentions";
        for (const [key, name] of [["all","All messages"],["people","People, mentions and keywords"],["mentions","Mentions and keywords only"]]) {
          content.child(button("level-" + key, (selected === key ? "✓ " : "") + name, cx => change(cx, "level", key)));
        }
        content.child(label("Play a sound for"))
          .child(prefs.people ? toggle("peopleSound", "People") : label("People: off (direct messages are quiet)"))
          .child(toggle("mentionSound", "Mentions and keywords")).child(toggle("callSound", "Calls"));
      } else if (this.notificationsPage === "Activity and mentions") {
        content.child(toggle("invites", "Invitations")).child(toggle("activity", "Room activity"))
          .child(toggle("notices", "Bot notices")).child(toggle("userMentions", "Mentions of me"))
          .child(toggle("roomMentions", "Room mentions")).child(label("Keywords"))
          .child(field("New keyword", this.keyword, !!this.busy)).child(button("add-word", "Add keyword", cx => change(cx, "add", this.keyword.value())));
        if (prefs.words.length) content.child(toggle("keywordMentions", "Notify for keywords"));
        for (const word of prefs.words) content.child(h_flex().gap(8).items_center().child(div().child(word))
          .child(button("remove-" + word, "Remove", cx => change(cx, "remove", word))));
      } else {
        content.child(label("Restore the account's default message, sound and activity rules and remove its keywords. Per-room settings stay in place."))
          .child(button("reset-rules", "Confirm reset", cx => change(cx, "reset", "")));
      }
    } else if (this.notificationsPage === "Keyword notifications") {
      content = notificationPanel();
      const keywords = s.keywordSettings;
      if (keywords) {
        content.child(field("New keyword", this.keyword, !!this.busy))
          .child(button("add-keyword", "Add keyword", cx => this.run(cx, "notificationKeyword", "add", this.keyword.value())));
        if (keywords.words.length) content.child(label("Notify for keywords: " + keywords.mode))
          .child(h_flex().gap(8).children(["Off", "On", "Noisy"].map(mode =>
            button("keyword-" + mode, mode, cx => this.run(cx, "notificationKeyword", "mode", mode)))));
        for (const word of keywords.words) content.child(h_flex().gap(8).items_center().child(div().child(word))
          .child(button("remove-" + word, "Remove", cx => this.run(cx, "notificationKeyword", "remove", word))));
      } else content.child(label("Waiting for notification rules…"));
    } else if (this.notificationsPage === "Message notifications" || this.notificationsPage === "Mentions and events") {
      content = notificationPanel();
      const names = this.notificationsPage === "Mentions and events"
        ? {".m.rule.contains_user_name":"My username", ".m.rule.contains_display_name":"My display name",
           ".m.rule.roomnotif":"Room mentions", ".m.rule.invite_for_me":"Invitations", ".m.rule.call":"Incoming calls",
           ".m.rule.suppress_notices":"Bot notices", ".m.rule.tombstone":"Room upgrades"}
        : {".m.rule.room_one_to_one":"Direct messages", ".m.rule.encrypted_room_one_to_one":"Encrypted direct messages",
           ".m.rule.message":"Group messages", ".m.rule.encrypted":"Encrypted group messages"};
      for (const [id, name] of Object.entries(names)) {
        const current = s.messageNotificationModes?.[id];
        if (!current) continue;
        content.child(label(name + ": " + current)).child(h_flex().gap(8).children(["Off", "On", "Noisy"].map(mode =>
          button(id + mode, mode, cx => this.run(cx, "messageNotificationMode", id, mode)))));
      }
      if (!s.messageNotificationModes) content.child(label("Waiting for notification rules…"));
    } else if (this.notificationsPage) {
      const grouped = s.groupedNotifications;
      if (!this.busy && this.accountRulesRevision !== s.pushRulesRevision) {
        this.accountRulesRevision = s.pushRulesRevision;
        this.notificationsEnabled = s.syncedNotificationsEnabled;
      }
      content = notificationPanel()
        .when(this.notificationsEnabled != null && (!grouped || s.notificationGroups && !s.notificationGroups.pending), el => el.child(button("account-notifications",
          "Notifications for this account: " + (this.notificationsEnabled ? "on" : "off"),
          cx => grouped ? this.run(cx, "groupedNotification", "account", String(!this.notificationsEnabled))
            : this.run(cx, "accountNotifications", this.notificationsEnabled ? "off" : "on"))))
        .when(grouped && s.notificationGroups?.pending, el => el.child(label("Review your existing notification rules before changing account delivery.")))
        .when(!grouped && this.notificationsEnabled && s.deviceNotificationsEnabled != null, el => el
          .child(button("device-notifications", `Notifications for this device: ${s.deviceNotificationsEnabled ? "on" : "off"}`,
            cx => this.run(cx, "sessionNotifications", s.device, !s.deviceNotificationsEnabled))))
        .when(grouped || (this.notificationsEnabled && s.deviceNotificationsEnabled), el => el
          .child(button("desktop-notifications", `Desktop notifications: ${s.desktopNotifications.notificationsEnabled ? "on" : "off"}`,
            cx => this.run(cx, "desktopNotifications", "notificationsEnabled", !s.desktopNotifications.notificationsEnabled)))
          .when(s.desktopNotifications.overridden, el => el.child(button("reset-desktop-notifications", "Use default banner setting",
            cx => this.run(cx, "desktopNotifications", "notificationsEnabled"))))
          .child(button("audible-notifications", `Audible notifications: ${s.desktopNotifications.audioNotificationsEnabled ? "on" : "off"}`,
            cx => this.run(cx, "desktopNotifications", "audioNotificationsEnabled", !s.desktopNotifications.audioNotificationsEnabled)))
          .child(button("notification-preview", `Message preview: ${s.desktopNotifications.notificationBodyEnabled ? "on" : "off"}`,
            cx => this.run(cx, "desktopNotifications", "notificationBodyEnabled", !s.desktopNotifications.notificationBodyEnabled))))
        .when(grouped, el => el.children(notificationGroups.map(name =>
          button(name, name, cx => this.showNotifications(cx, name)))))
        .when(this.notificationsEnabled && !grouped, el => el
          .child(button("message-rules", "Message rules", cx => this.showNotifications(cx, "Message notifications")))
          .child(button("mention-rules", "Mentions and events", cx => this.showNotifications(cx, "Mentions and events")))
          .child(button("keyword-rules", "Keywords", cx => this.showNotifications(cx, "Keyword notifications"))))
        .when(grouped || this.notificationsEnabled, el => el.child(button("notification-targets", "Email and push targets", cx => {
          if (this.busy) return;
          this.showNotifications(cx, "Email notifications"); this.run(cx, "notificationTargets");
        })))
        .when(s.hasUnreadRooms, el => el.child(button("mark-all-read", "Mark all as read", cx => this.run(cx, "markAllRead"))))
        .child(button("list-activity", "Show all room list activity: " + (p.showRoomActivity ? "on" : "off"),
          cx => this.run(cx, "appearance", "Notifications.showbold", String(!p.showRoomActivity))))
        .when(!p.roomActivityInherited, el => el.child(button("list-default", "Use default room list activity",
          cx => this.run(cx, "appearance", "Notifications.showbold", ""))))
        .child(button("thread-activity", "Only show notifications in the thread activity centre: " + (p.threadNotificationsOnly ? "on" : "off"),
          cx => this.run(cx, "appearance", "Notifications.tac_only_notifications", String(!p.threadNotificationsOnly))))
        .when(!p.threadActivityInherited, el => el.child(button("thread-filter-default", "Reset thread filter",
          cx => this.run(cx, "appearance", "Notifications.tac_only_notifications", ""))))
        .child(button("refresh-account-notifications", "Refresh", cx => this.run(cx, "accountNotifications", "read")))
        .child(button("test-notification", "Test notification on this device", cx => this.run(cx, "testNotification")));
    } else if (this.policyPage) {
      settingsTab = "Ignored users";
      const page = this.policyPage;
      const viewed = s.policyLists.find(list => !list.personal && list.id === page.view);
      if (page.view && !viewed) {
        page.view = null;
        page.scroll.scroll_to_item(0);
      }
      const show = (cx, personal = false, view = null) => {
        if (this.settingsNavigationLocked()) return;
        this.error = this.info = "";
        page.personal = personal;
        page.view = view;
        page.scroll.scroll_to_y(0);
        this.settingsBack.focus();
        cx.notify();
      };
      if (page.personal) {
        const rules = s.policyLists.find(list => list.personal)?.rules || [];
        content = displayPage("personal-list", "Back to lists", show)
          .child(div().font_semibold().child("Personal ban list"))
          .child(label("The first rule creates a private room called My Ban List. Stay in the room to keep using its rules."))
          .child(field("Server or user ID to ignore", page.pattern, !!this.busy))
          .child(button("add-rule", "Ignore", cx => this.run(cx, "editPersonalRule", page.pattern.value(), true)))
          .when(!rules.length, el => el.child(label("Your list has no rules.")))
          .children(rules.map(r => h_flex().items_center().gap(8)
            .child(label(r.entity)).child(button("remove-" + r.event, "Remove", cx => this.run(cx, "editPersonalRule", r.event, false)))));
      } else if (viewed) {
        content = displayPage("list-rules", "Close", show)
          .child(div().font_semibold().child("Ban list rules: " + viewed.name));
        for (const kind of ["server", "user"]) {
          const rules = viewed.rules.filter(r => r.kind === kind);
          content.child(div().font_semibold().child(kind === "server" ? "Server rules" : "User rules"))
            .when(!rules.length, el => el.child(label("None")))
            .children(rules.map(r => label(r.entity)));
        }
      } else {
        const shared = s.policyLists.filter(list => !list.personal);
        content = displayPage("ignored-users")
          .child(button("personal", "Personal ban list", cx => show(cx, true)))
          .child(div().child("Subscribed lists"))
          .child(label("Subscribing joins the list room and hides messages that match its rules. Unsubscribing leaves the room."))
          .child(field("Room ID or address of ban list", page.address, !!this.busy))
          .child(button("subscribe", "Subscribe", cx => this.run(cx, "subscribePolicy", page.address.value(), true)))
          .when(!shared.length, el => el.child(label("You are not subscribed to any lists.")));
        for (const list of shared) {
          content.child(div().font_semibold().child(list.name)).child(label(list.id))
            .child(h_flex().gap(8)
              .child(button("rules-" + list.id, "View rules", cx => show(cx, false, list.id)))
              .child(button("stop-" + list.id, "Unsubscribe", cx => this.run(cx, "subscribePolicy", list.id, false))));
        }
      }
      content.track_scroll(page.scroll);
    } else if (this.labs) {
      settingsTab = "Labs";
      content = displayPage("labs-page").track_scroll(this.labs);
      // Developer mode can hide a focused switch while a beta keeps Labs open.
      const visible = new Set();
      const labButton = (id, name, action) => {
        visible.add(id);
        return button(id, name, action).track_focus(this.labControls.get(id));
      };
      if (s.notificationLab) content
        .child(label("Use grouped controls for direct messages, mentions, keywords and other notifications on this device."))
        .child(labButton("new-notification-settings", "New notification settings: " + (s.groupedNotifications ? "on" : "off"),
          cx => this.run(cx, "desktopNotifications", "feature_notification_settings2", !s.groupedNotifications)))
        .when(s.groupedOverride, el => el.child(labButton("reset-notification-lab", "Use deployment default",
          cx => this.run(cx, "desktopNotifications", "feature_notification_settings2"))));
      else content.child(label("No beta settings are available in this version of Chatrix."));
      if (s.labsFlags) content
        .child(s.bridgeStateLocked ? label("Bridge information: " + (s.bridgeState ? "on" : "off") + " (set by deployment)") :
          labButton("bridge-lab", "Bridge information: " + (s.bridgeState ? "on" : "off"),
            cx => this.run(cx, "appearance", "feature_bridge_state", String(!s.bridgeState))))
        .when(!s.bridgeStateLocked && !s.bridgeStateInherited, el => el.child(labButton("reset-bridge-lab", "Reset bridge information",
          cx => this.run(cx, "appearance", "feature_bridge_state", ""))))
        .child(s.mjolnirLocked ? label("New ways to ignore people: " + (s.mjolnir ? "on" : "off") + " (set by deployment)") :
          labButton("mjolnir-lab", "New ways to ignore people: " + (s.mjolnir ? "on" : "off"), cx =>
            this.run(cx, "appearance", "feature_mjolnir", String(!s.mjolnir))))
        .when(!s.mjolnirLocked && !s.mjolnirInherited, el => el.child(labButton("reset-mjolnir", "Reset moderation feature",
          cx => this.run(cx, "appearance", "feature_mjolnir", ""))));
      for (const [id, handle] of this.labControls) {
        if (!visible.has(id) && handle.is_focused()) cx.timer.after(0, cx => {
          if (this.labs && handle.is_focused()) { this.settingsBack.focus(); cx.notify(); }
        });
      }
    } else if (this.mediaSafetyPage) {
      content = this.preferences ? preferenceSubpage("preferences-safety") : securitySubpage("security-safety");
      content.child(div().font_semibold().child("Moderation and safety"))
        .child(button("invite-avatars", s.hideInviteAvatars ? "Show invitation avatars" : "Hide invitation avatars",
          cx => this.run(cx, "inviteAvatars", s.hideInviteAvatars ? "on" : "off")))
        .child(accountPreviewControls())
        .child(s.invitesBlocked == null ? label("Invitation controls are unavailable on this homeserver.") :
          button("block-invites", s.invitesBlocked ? "Allow new invitations" : "Block new invitations",
            cx => this.run(cx, "blockInvites", !s.invitesBlocked)));
    } else if (this.discoveryPage) {
      const url = s.identityServer;
      if (!this.busy) {
        // A change on a second device invalidates decisions about the old directory.
        if (this.directoryReview?.previous !== url) this.directoryReview = null;
        if (this.disconnectServer !== url) this.disconnectServer = null;
        if (this.unshare?.url !== url) this.unshare = null;
        if (this.addressStatus?.url !== url) this.addressStatus = null;
      }
      const review = this.directoryReview;
      // Only the directory editor belongs in the tab panel. Keep consent,
      // verification and removal decisions in their own app-owned view.
      if (review || this.shareEntry || this.unshare || this.disconnectServer) {
        content.child(button("back-settings", "Back to Security & Privacy", cx => {
          if (this.busy) return;
          const cancel = this.shareEntry;
          backToSecurity(cx);
          if (cancel) this.run(cx, "cancelAddressSharing");
        }));
      } else content = securitySubpage("security-discovery");
      content.child(div().font_semibold().child("Discovery"))
        .child(label(url || "No identity server connected"));
      if (review && review.previous === url) {
        const server = review.result;
        content.child(div().font_semibold().child((review.lookup ? "Check address sharing at " : "Use ") + server.url + "?"))
          .child(label(review.lookup ? "This shares your Matrix ID and looks up hashes of the email addresses and phone numbers on your account. It does not publish them."
            : "Connecting shares your Matrix ID with this server. It does not share any email addresses or phone numbers."))
          .when(!!url && url !== server.url, el => el.child(label("Addresses shared with " + url + " may remain discoverable there.")))
          .when(!server.terms.length, el => el.child(label("This identity server publishes no terms of service.")))
          .children(server.terms.map((term, i) => button("policy-" + i, term.name + " · " + term.version, cx => cx.open_url(term.url))))
          .child(review.lookup ? button("check-sharing", "Agree and check sharing", cx => this.run(cx, "addressSharingStatus", JSON.stringify(server)))
            : button("connect", server.terms.length ? "Agree and connect" : "Connect without terms",
              cx => this.run(cx, "connectIdentityServer", url || "", JSON.stringify(server))))
          .child(button("cancel-connect", "Cancel", openSubpage(() => { this.directoryReview = null; })));
      } else if (this.shareEntry && (this.shareEntry.url !== url || !this.addressStatus)) {
        content.child(label("The identity server changed."))
          .child(button("cancel-share", "Cancel", cx => this.run(cx, "cancelAddressSharing")));
      } else if (url && this.shareEntry?.url === url) {
        const {medium, address, requested} = this.shareEntry;
        const phone = medium === "msisdn";
        content.child(div().font_semibold().child("Share " + address + "?"));
        if (requested) {
          content.child(label(phone ? "Enter the code sent to your phone to publish this number." : "Follow the verification link in your email before publishing."))
            .when(phone, el => el.child(field("Verification code", this.emailCode)))
            .child(button("publish-address", "Publish address", cx => this.run(cx, "publishAddress", medium, address, this.emailCode.value())));
        } else {
          content.child(label(`Send ${address} to ${url} for verification. After you publish it, people can use it to find your Matrix ID.`))
            .when(phone, el => el.child(field("Country (two-letter code)", this.phoneCountry)))
            .child(button("verify-address", "Request verification", cx => this.run(cx, "requestAddressSharing", JSON.stringify(this.addressStatus.review),
              medium, address, this.phoneCountry.value())));
        }
        content.child(button("cancel-share", "Cancel", cx => this.run(cx, "cancelAddressSharing")));
      } else if (url && this.unshare?.url === url) {
        const {medium, address} = this.unshare;
        content.child(label(`Stop sharing ${address} with ${url}? It will stay on your Matrix account.`))
          .child(button("confirm-unshare", "Confirm stop sharing", cx => this.run(cx, "unshareAddress", url, medium, address)))
          .child(button("cancel-unshare", "Cancel", openSubpage(() => { this.unshare = null; })));
      } else if (url && this.disconnectServer === url) {
        content.child(label("Disconnecting stops this account from using this identity server. Email addresses and phone numbers you already shared may still be discoverable there."))
          .child(button("confirm-disconnect", "Confirm disconnect", cx => this.run(cx, "disconnectIdentityServer", url)))
          .child(button("cancel-disconnect", "Cancel", openSubpage(() => { this.disconnectServer = null; })));
      } else {
        if (url) {
          content.child(button("review-sharing", "Check address sharing", cx => this.reviewDirectory(cx, url, url, true)));
          if (this.addressStatus?.url === url) {
            const entries = this.addressStatus.entries;
            if (!entries.length) content.child(label("No email addresses or phone numbers on this account."));
            for (const entry of entries) {
              content.child(label(`${entry.address}: ${entry.shared ? "Shared" : "Not shared"}`));
              if (entry.shared) content.child(button("unshare-" + entry.address, "Stop sharing " + entry.address,
                openSubpage(() => { this.unshare = {...entry, url}; })));
              else content.child(button("share-" + entry.address, "Share " + entry.address, openSubpage(() => {
                this.shareEntry = {...entry, url}; this.emailCode.set_value("");
              })));
            }
          }
        }
        content.child(field("Identity server address", this.directoryAddress, !!(this.busy || this.discoveryPage.loading)))
          .child(button("check-directory", "Check server", cx => this.reviewDirectory(cx, this.directoryAddress.value(), url)))
          .when(!!url, el => el.child(button("disconnect", "Disconnect identity server",
            openSubpage(() => { this.disconnectServer = url; }))));
      }
    } else if (this.security?.resetIndex && this.security.resetIndex.id === s.searchResetId) {
      const review = this.security.resetIndex;
      content.child(div().font_semibold().child("Reset the encrypted search index?"))
        .child(label("Chatrix will delete only this session’s search index and its search key, then restart and save a new encrypted index on this device."))
        .child(label("Your messages, Matrix room keys, drafts and search settings stay intact. Results may be incomplete while Chatrix indexes saved messages and downloads older history."))
        .child(button("reset-event-store", "Reset event store", cx => {
          if (this.security?.resetIndex === review) this.run(cx, "resetSearchIndex", review.id);
        }).bg(c.criticalText).text_color(c.background))
        .child(button("cancel-index-reset", "Cancel", openSubpage(() => {
          if (this.security?.resetIndex === review) this.security.resetIndex = null;
        })).track_focus(this.settingsBack));
    } else if (this.security && this.confirmSearchStorage && this.confirmSearchStorage.id === s.searchResetId
      && !s.scopedSettings.enableEventIndexing.effective) {
      content.child(div().font_semibold().child("Enable local message search?"))
        .child(label("Chatrix will restart and index incoming messages in memory, including decrypted messages."))
        .child(button("apply-indexing", "Apply and restart", cx => this.run(cx, "eventIndexing", true)))
        .child(cancelIndex());
    } else if (this.security && this.confirmSearchStorage && this.confirmSearchStorage.id === s.searchResetId) {
      const review = this.confirmSearchStorage;
      const remove = s.persistentSearch || !!s.searchStorageError;
      content.child(div().font_semibold().child(remove ? "Remove the encrypted search index?" : "Save a search index on this device?"))
        .child(label(remove ? "Chatrix will restart and delete the index. Your messages and room keys stay on this device."
          : "Chatrix will restart and index saved messages, then download up to three months of history for local search."))
        .child(button("apply-search-storage", "Apply and restart", cx => {
          if (this.confirmSearchStorage === review) this.run(cx, "searchStorage", !remove, review.id);
        }))
        .child(cancelIndex());
    } else if (this.security && this.manageSearch && s.persistentSearch) {
      const progress = s.searchCrawl, page = searchStats();
      content = securitySubpage("security-search", "Done")
        .child(div().font_semibold().child("Manage message search"))
        .child(label(progress.room ? "Indexing: " + progress.room : "Indexing idle"))
        .child(label(`Rooms completed: ${progress.completed} of ${progress.total}`))
        .child(label(`Rooms pending: ${progress.total - progress.completed}`))
        .when(!!page.stats, el => el.child(label(`Indexed messages: ${page.stats.messages}`))
          .child(label(page.stats.bytes == null ? "Disk usage unavailable" : `Disk usage: ${page.stats.bytes} bytes`)))
        .when(!!page.error, el => el.child(label(page.error)))
        .child(button("refresh-index", "Refresh index statistics", cx => { page.revision = null; cx.notify(); }))
        .child(field("Time between history downloads (ms)", this.manageSearch.input, !!this.busy))
        .child(label("Downloads wait at least 100 ms between pages."))
        .child(button("save-delay", "Save download interval", cx => this.run(cx, "crawlerDelay", this.manageSearch.input.value())))
        .when(s.crawlerDelay != null, el => el.child(button("reset-delay", "Use default download interval",
          cx => this.run(cx, "crawlerDelay"))))
        .child(button("remove-index", "Remove encrypted index", confirmIndex));
    } else if (this.security) {
      settingsTab = "Security & Privacy";
      if (s.persistentSearch) searchStats();
      inlineError = !(this.busy || this.error || this.info || s.notice);
      content = securitySettings(s, t, {
        page:this.security, scroll:this.settingsScroll, busy:!!this.busy, locked:this.settingsNavigationLocked(),
        backFocus:this.settingsBack, encryptionFocus:this.securityEncryption,
        back:this.openAccount, close:() => closeSettings(), save:(cx, ...args) => this.run(cx, ...args),
        encryption:cx => {
          if (this.busy) return;
          this.security = null;
          this.openEncryption(cx, "Security & Privacy");
        },
        manage:openSubpage(() => {
          this.security.index.revision = null;
          this.manageSearch = {input:InputState.new()};
          this.manageSearch.input.set_value(String(s.crawlerDelay ?? 3000));
        }),
        storage:confirmIndex,
        resetIndex:openSubpage(() => { this.security.resetIndex = {id:s.searchResetId}; }),
        discovery:openSubpage(() => { this.discoveryPage = {}; }),
        analytics:openSubpage(() => { this.analyticsDetails = true; }),
        safety:openSubpage(() => { this.mediaSafetyPage = true; }),
      });
    } else if (this.clearTimelines) {
      content.child(div().font_semibold().child("Clear timeline cache and reload?"))
        .child(label("Chatrix will fetch room history again. Cached messages will be unavailable until it reconnects."))
        .child(button("clear", "Apply and restart", cx => this.run(cx, "clearTimelineCache")))
        .child(button("cancel", "Cancel", cx => {
          this.clearTimelines = false; this.error = ""; this.settingsBack.focus(); cx.notify();
        }).track_focus(this.settingsBack));
    } else if (this.report) {
      const report = this.report, remote = report.endpoint !== "local";
      content.child(div().font_semibold().child("Debug logs"))
        .child(label("The report includes app and crypto versions, OS, sync status, room count and recent warning and error locations."))
        .when(remote, el => el.child(label("Collector: " + report.endpoint))
          .child(field("Issue URL", report.issue, !!this.busy)).child(field("Additional context", report.context, !!this.busy))
          .child(button("submit", this.busy ? "Working…" : "Send logs", cx => this.submitReport(cx)))
          .when(!!report.policy, box => box.child(button("policy", "Reporting policy", cx => cx.open_url(report.policy)))))
        .child(button("download", "Download logs", cx => {
          if (this.busy) return;
          this.busy = true; this.info = ""; this.error = ""; cx.notify();
          cx.spawn(async cx => {
            try { this.info = await downloadDiagnostics() || "Cancelled"; }
            catch (error) { this.error = String(error); }
            this.busy = false; cx.notify();
          });
        }))
        .child(button("cancel-report", this.commandInfo ? "Back to chat" : this.feedback ? "Back to Feedback" : this.versionPage ? "Back to upgrade" : "Back to Help", cx => {
          if (this.busy) return;
          if (this.commandInfo) closeSettings();
          else {
            this.report = null; this.info = ""; this.error = "";
            this.restoreReportFocus();
            cx.notify();
          }
        }).when(!!this.about, el => el.track_focus(this.settingsBack)));
    } else if (this.feedback) {
      const {links, comment, contact, policy} = this.feedback;
      content.child(div().font_semibold().child("Feedback"))
        .when(!!links, el => el.child(label("Report a bug"))
          .child(h_flex().flex_wrap().gap(6)
            .child(button("issues", "Existing issues", cx => cx.open_url(links.existingIssues)))
            .child(button("new-issue", "New issue", cx => cx.open_url(links.newIssue)))
            .child(button("debug-logs", "Debug logs", cx => this.openReport(links.reportEndpoint, cx)).disabled(this.busy)))
          .child(label("Your comment, Matrix ID (" + s.user + "), platform and app version will go to " + links.reportEndpoint + ". Debug logs are separate."))
          .child(label("Comment"))
          .child(Textarea.new(comment).w_full().h(100).p(7).bg(c.field).text_color(c.text).disabled(this.busy))
          .child(button("contact", "You may contact me: " + (contact ? "on" : "off"), cx => {
            this.feedback.contact = !contact; cx.notify();
          }).disabled(this.busy))
          .child(button("send-feedback", "Send feedback", cx => this.submitReport(cx)).disabled(this.busy || !comment.value().trim()))
          .when(!!policy, box => box.child(button("policy", "Reporting policy", cx => cx.open_url(policy)))))
        .child(button("cancel-feedback", "Cancel", () => closeSettings()).disabled(this.busy));
    } else if (this.about) {
      const a = this.about;
      settingsTab = "Help & About";
      content = displayPage("help-page", t("Back to settings"), this.backFromHelp).track_scroll(a.scroll);
      if (a.data) {
        const {data} = a;
        const app = `Chatrix version: ${data.version}`, crypto = `Matrix crypto version: ${data.crypto}`;
        const review = cx => {
          this.leaveHelp();
          this.about = {data, scroll:ScrollHandle.new()};
          this.settingsBack.focus();
          cx.notify();
        };
        const link = (id, name, url) => button(id, name, cx => {
          try { cx.open_url(url); } catch (e) { this.error = String(e); cx.notify(); }
        });
        content.child(label(app)).child(label(crypto))
          .when(data.canCheckUpdates, box => box
            .child(button("check-updates", a.checking ? "Checking for updates…" : "Check for updates", cx => {
              if (a.checking) return;
              a.checking = true; delete a.update; delete a.updateError; cx.notify();
              cx.spawn(async cx => {
                try { a.update = await checkUpdates(); }
                catch (err) { a.updateError = String(err.message ?? err); }
                finally { a.checking = false; cx.notify(); }
              });
            }))
            .when(a.update === null, el => el.child(label("Chatrix is up to date.")))
            .when(!!a.update, el => el.child(link("release", `View release ${a.update.version}`, a.update.page)))
            .when(!!a.updateError, el => el.child(statusLabel("Update check failed: " + a.updateError))))
          .when(data.reporting, el => el.child(button("debug-logs", "Debug logs", cx => {
            review(cx); this.openReport(data.reportEndpoint, cx);
          })))
          .child(button("copy-versions", "Copy versions", cx => {
            cx.write_to_clipboard(`${app}\n${crypto}`); this.info = "Versions copied"; cx.notify();
          }))
          .child(div().child("Homeserver")).child(label(data.homeserver))
          .when(!!s.identityServer, el => el.child(div().child("Identity server")).child(label(s.identityServer)))
          .child(button("clear-cache", "Clear timeline cache and reload", cx => {
            this.clearTimelines = true; review(cx);
          }))
          .child(button("reveal-token", a.token ? "Hide access token" : "Reveal access token", cx => {
            if (a.token) { delete a.token; this.info = ""; cx.notify(); }
            else this.run(cx, "revealAccessToken");
          }))
          .when(!!a.token, el => el.child(label("This token grants access to your account."))
            .child(div().text_size(13 + p.fontDelta).child(a.token))
            .child(button("copy-token", "Copy token to clipboard", cx => {
              cx.write_to_clipboard(a.token); this.info = "Token copied"; cx.notify();
            })))
          .child(link("help", "Help and documentation", data.help))
          .child(link("emoji-credit", "Twemoji Mozilla font · Apache 2.0", "https://github.com/matrix-org/twemoji-colr"))
          .child(link("emoji-art", "Twemoji artwork · CC BY 4.0", "https://github.com/twitter/twemoji#license"))
          .when(data.reporting, el => el.child(link("security", "Report a Matrix security issue", "https://matrix.org/security-disclosure-policy/")))
          .when(data.legal.length > 0, el => el.child(div().child("Legal"))
            .children(data.legal.map((entry, i) => link("terms-" + i, entry.text, entry.url))));
      }
    } else if (this.sessionPage && this.sessionVerification) {
      const {device, flow, current} = this.sessionVerification;
      const matches = flow && flow === v.id && (!v.device || v.device === device);
      content.child(div().font_semibold().child(current ? t("Verify this session") : t("Verify session {id}", {id:device})));
      if (flow) {
        content.child(matches ? pairing(false) : label(t("Verification request changed.")));
      } else {
        const peers = this.sessions.filter(d => d.canVerifyCurrent);
        content.child(label(t(peers.length ? "Choose a session you recognise and compare both screens."
          : "No other signed session is available. You can use your recovery key in Encryption.")))
          .children(peers.map(d => v_flex().gap(4)
            .child(label(`${d.name || t("Session")} · ${d.id}`))
            .child(button("pair-" + d.id, t("Verify with {id}", {id:d.id}), cx => this.run(cx, "verifyCurrentSession", d.id, false)))
            .when(s.canPairQr, row => row.child(button("qr-" + d.id, t("Pair by QR with {id}", {id:d.id}),
              cx => this.run(cx, "verifyCurrentSession", d.id, true))))))
          .child(button("recovery", t("Open Encryption"), cx => {
            if (this.busy) return;
            this.sessionPage = false; this.sessionVerification = null;
            this.openEncryption(cx, "Sessions");
          }));
      }
      if (!matches || ["done", "cancelled", "unsupported"].includes(v.phase)) {
        content.child(button("back-sessions", t("Back to sessions"), cx => {
          if (this.busy) return;
          this.sessionVerification = null;
          // The old filter can still include the device we just verified.
          // Keep Refresh sessions available if the new list fails to load.
          this.sessions = null;
          this.run(cx, "listSessions");
        }));
      }
    } else if (this.sessionPage && this.endDevices) {
      const ids = this.endDevices;
      inlineError = !this.busy && !!this.error;
      content.child(div().font_semibold().child(t(ids.length === 1 ? "Sign out this session?" : "Sign out these sessions?")))
        .children(ids.map(id => {
          const text = `${this.sessions.find(d => d.id === id)?.name || t("Session")} · ${id}`;
          return label(text).role("status").accessibility_label(t("Sign out: {target}", {target:text}));
        }))
        .child(field(t("Account password if required"), this.password, !!this.busy))
        .when(inlineError, el => el.child(label(this.error).role("status").accessibility_label(this.error).text_color(c.criticalText)))
        .child(button("end-sessions", t("Confirm sign out"), cx => this.run(cx, "endSessions", this.password.value(), ...ids))
          .disabled(!!this.busy))
        .child(button("cancel-end-sessions", t("Cancel sign out"), cx => {
          if (!this.busy) { this.endDevices = null; this.password.set_value(""); this.error = ""; cx.notify(); }
        }).disabled(!!this.busy));
    } else if (this.sessionPage && this.sessionHelp) {
      const explanation = {
        Inactive:"These sessions last connected more than 90 days ago. They can still receive room keys until you sign them out.",
        Unverified:"These sessions signed in to your account, but you have not verified their identity.",
        Verified:"You have confirmed these sessions with your cryptographic identity. Other people can check that you trust these devices.",
        Unverifiable:"This session has no available encryption keys for verification. Check that it has finished syncing. Clients without encryption support cannot participate in encrypted rooms.",
        Renaming:"People in your direct messages and rooms can see your session names when checking your devices. Choose a name you are comfortable sharing.",
      };
      let text = t(explanation[this.sessionHelp]);
      if (this.sessionHelp === "Unverified") {
        const trusted = this.sessions?.some(d => d.current && d.verified);
        text += " " + t(trusted ? sessionFilters.Unverified.advice : sessionFilters.Unverified.prerequisite);
      }
      content.child(div().font_semibold().child(t(this.sessionHelp + " sessions")))
        .child(label(text).role("status").accessibility_label(text))
        .child(button("close-session-help", t("Back to sessions"), cx => {
          this.sessionHelp = null;
          if (this.sessionEdit) this.sessionName.focus();
          cx.notify();
        }));
    } else if (this.sessionPage) {
      const selected = this.selectedDevices;
      const devices = this.sessions ?? [];
      const trusted = devices.some(d => d.current && d.verified);
      if (!this.busy && !this.sessionEdit && this.sessionTrustRevision !== s.sessionTrustRevision) {
        this.scheduleSessionRefresh(cx, 0);
      }
      const filter = this.sessionFilter || "All";
      const otherDevices = devices.filter(d => !d.current);
      const others = otherDevices.filter(d => matchesSessionFilter(d, filter));
      const selectable = others.filter(d => !d.manageSession);
      const filterDisabled = this.settingsNavigationLocked();
      if (!otherDevices.length || selected.size || filterDisabled) this.filterMenu.open = false;
      const clearSelection = () => { selected.clear(); this.password.set_value(""); };
      const confirmSignOut = (ids, cx) => {
        if (!this.busy) { this.password.set_value(""); this.error = ""; this.endDevices = ids; cx.notify(); }
      };
      const currentActions = [[t("Remove this device"), cx => this.run(cx, "reviewLogout")]];
      const otherActions = [];
      if (otherDevices.length && otherDevices.every(d => !d.manageSession)) {
        const count = otherDevices.length;
        const reviewAll = cx => confirmSignOut(otherDevices.map(d => d.id), cx);
        currentActions.push([t("Remove all other sessions ({count})", {count}), reviewAll]);
        otherActions.push([sessionSelection(count, language.effective).remove, reviewAll]);
      }
      if (this.busy || !devices.length) this.currentOptions.open = this.otherOptions.open = false;
      const showFilter = (name, cx) => {
        if (filterDisabled) return;
        this.sessionFilter = name; this.sessionEdit = null; clearSelection(); cx.notify();
      };
      const overview = v_flex().flex_none().gap(8).child(h_flex().flex_wrap().gap(8)
        .child(button("back-settings", t("Back to settings"), this.openAccount).disabled(filterDisabled))
        .child(button("refresh-sessions", t("Refresh sessions"), cx => this.run(cx, "listSessions"))))
        .child(linkNewDevice({
          availability:this.refreshingSessions && !this.sessions ? null : s.loginQrAvailability,
          busy:this.busy, manual:this.manualLink,
          show:cx => this.run(cx, "grantLoginQr"),
        }, p, t));
      const recommendations = ["Unverified", "Inactive"].map(name => ({
        name, count:otherDevices.filter(d => matchesSessionFilter(d, name)).length,
      })).filter(row => row.count);
      const status = text => label(text).role("status").accessibility_label(text);
      const description = text => status(t(text)).text_size(15 + p.fontDelta).line_height(`${22.5 + p.fontDelta}px`).mb(16);
      const explain = name => cx => { this.sessionHelp = name; cx.notify(); };
      if (recommendations.length) {
        const heading = t("Security recommendations");
        overview.child(div().role("heading").aria_level(2).accessibility_label(heading)
          .text_size(20 + p.fontDelta).line_height(`${25 + p.fontDelta}px`).font_semibold().child(heading))
          .child(description("Improve your account security by following these recommendations."));
        const cards = v_flex().gap(48).mb(20);
        for (const {name, count} of recommendations) {
          cards.child(sessionAdvice(name, {
            count, explanation:sessionFilters[name].advice, learn:explain(name), disabled:filterDisabled,
            review:cx => {
              if (filterDisabled) return;
              showFilter(name, cx);
              // The overview includes the expandable current device.
              this.sessionsScroll.scroll_to_item(1);
            },
          }, p, t));
        }
        overview.child(cards);
      }
      const titles = new Map();
      for (const {id, name} of devices) titles.set(name || id, (titles.get(name || id) || 0) + 1);
      const sessionCard = d => {
        const title = d.name || d.id;
        const target = titles.get(title) > 1 || title.includes(" · ") ? `${title} · ${d.id}` : title;
        const actionLabel = text => this.expandedDevices.size > 1 ? `${t(text)}: ${target}` : t(text);
        const detailButton = (id, text, action) => Button.new(id + d.id).accessibility_label(actionLabel(text))
          .justify_start().cursor_pointer().font_semibold().underline().focus(el => el.bg(c.selected))
          .hover(el => el.bg(c.field)).on_click((_, cx) => action(cx)).child(t(text));
        const expanded = this.expandedDevices.has(d.id);
        const editing = this.sessionEdit?.id === d.id;
        const toggle = cx => {
          if (this.busy) return;
          if (expanded) this.expandedDevices.delete(d.id);
          else this.expandedDevices.add(d.id);
          if (editing) this.sessionEdit = null;
          cx.notify();
        };
        const trust = t(d.verified ? "Verified" : "Unverified");
        const verification = d.verified ? "Verified" : d.current || d.canVerify ? "Unverified" : "Unverifiable";
        const explanation = d.verified
          ? d.current ? "Your current session is ready for secure messaging." : "This session is ready for secure messaging."
          : d.current ? "Verify your current session to confirm your identity."
          : d.canVerify && !trusted ? "Verify your current session before verifying this one."
          : d.canVerify ? "Verify this session if you recognise it. Otherwise, sign it out."
          : "This session has no available encryption keys for verification.";
        const activity = d.lastSeen ? sessionActivity(d.lastSeen) : null;
        const inactive = activity && matchesSessionFilter(d, "Inactive");
        const summary = inactive
          ? [t("Inactive for 90+ days ({date})", {date:activity.summary}), d.ip]
          : [!d.current && trust, activity && t("Last activity") + " " + activity.summary, d.ip, d.id];
        const select = (checked, cx) => {
          if (checked) selected.add(d.id); else selected.delete(d.id);
          cx.notify();
        };
        const card = v_flex().id("session-card-" + d.id).gap(4).py(4).when(!d.current, el => el.px(16))
          .when(d.current, el => el.child(this.currentOptions.heading(t("Current session"), currentActions, !!this.busy, p, t).mb(20)))
          .child(sessionTile(d, {target, title, summary:summary.filter(Boolean).join(" · "),
            expanded, selected:selected.has(d.id), toggle, select}, p, t));
        let verify;
        if (d.current && !d.verified && !this.sessionEdit) {
          verify = Button.new("verify-current").accessibility_label(t("Verify session"))
            .min_h(39 + p.fontDelta).px(18).rounded(20).font_semibold().cursor_pointer().disabled(!!this.busy)
            .bg(c.text).text_color(c.background).focus(el => el.border(2).border_color(c.accent))
            .hover(el => el.bg(c.muted)).on_click((_, cx) => {
              if (!this.busy) { this.sessionVerification = {current:true}; cx.notify(); }
            }).child(t("Verify session"));
        } else if (!d.current && trusted && d.canVerify) {
          verify = h_flex().gap(8).flex_wrap()
            .child(button("verify-" + d.id, t("Verify"), cx => this.run(cx, "verifySession", d.id, false))
              .accessibility_label(t("Verify session {id}", {id:d.id})))
            .when(s.canPairQr, row => row.child(button("verify-qr-" + d.id, t("Pair by QR"), cx => this.run(cx, "verifySession", d.id, true))
              .accessibility_label(t("Pair by QR with {id}", {id:d.id}))));
        }
        if (!expanded && !d.current) return verify ? card.child(verify) : card;
        const trustCard = sessionTrust(d, {
          target, explanation:t(explanation), verify,
          learn:detailButton("learn-trust-", "Learn more", cx => { this.sessionHelp = verification; cx.notify(); })
            .accessibility_label(t("Learn more about verification: {target}", {target})),
        }, p, t);
        if (!expanded) return card.child(trustCard.mt(16));
        const heading = editing
          ? v_flex().gap(16).child(t("Rename session"))
            .child(Input.new(this.sessionName).accessibility_label(t("Session name")).w_full().h(36).p(7)
              .rounded(5).bg(c.panel).text_color(c.text).disabled(!!this.busy))
            .child(label(t("People you chat with can see this name.")))
            .child(detailButton("rename-help-", "About session names", cx => { this.sessionHelp = "Renaming"; cx.notify(); })
              .accessibility_label(t("About session names")))
            .when(this.sessionEdit.failed, el => el.child(status(t("Failed to set session name")).text_color(c.criticalText)))
            .child(h_flex().flex_wrap().gap(8)
              .child(button("save-" + d.id, t("Save name"), cx => this.saveSessionName(cx)).disabled(!!this.busy))
              .child(button("cancel-name", t("Cancel rename"), cx => { this.sessionEdit = null; this.error = ""; cx.notify(); }).disabled(!!this.busy)))
          : h_flex().items_center().gap(16)
            .child(div().min_w(0).flex_1().truncate().tooltip(title).font_semibold().text_size(18 + p.fontDelta).child(title))
            .when(!this.sessionEdit, el => el.child(detailButton("rename-", "Rename", cx => {
              if (this.busy) return;
              this.editSessionName(d);
              cx.notify();
            }).flex_none().disabled(!!this.busy)));
        const footer = h_flex().gap(16).flex_wrap()
          .when(!!d.manageSession, el => el.child(detailButton("manage-", "Manage session", cx => cx.open_url(d.manageSession))))
          .when(d.current, el => el.child(detailButton("logout-", "Sign out", cx => this.run(cx, "reviewLogout"))
            .accessibility_label(t("Sign out")).text_color(c.criticalText)))
          .when(!d.current && !d.manageSession, el => el.child(detailButton("sign-out-", "Sign out session",
            cx => confirmSignOut([d.id], cx)).accessibility_label(t("Sign out session {target}", {target})).text_color(c.criticalText)));
        return card.child(sessionDetails(d, {
          activity, heading, trust:trustCard, footer, actionLabel, busy:!!this.busy,
          changeNotifications:(checked, cx) => this.run(cx, "sessionNotifications", d.id, checked, d.notificationTarget),
        }, p, t));
      };
      settingsTab = "Sessions";
      content = v_flex().id("sessions-page").h_full().gap(8).pr(14)
        .overflow_y_scrollbar().track_scroll(this.sessionsScroll);
      overview.children(devices.filter(d => d.current).map(sessionCard));
      const list = v_flex().flex_none().gap(8).mb(16);
      if (otherDevices.length) {
        const select = (checked, cx) => {
          if (this.busy) return;
          if (checked) for (const d of selectable) selected.add(d.id);
          else clearSelection();
          cx.notify();
        };
        overview.child(this.otherOptions.heading(t("Other sessions"), otherActions, !!this.busy, p, t).mt(20))
          .child(description("For best security, verify your sessions and remove any session that you don't recognize or use anymore."));
        list.child(sessionHeader({
          count:selected.size, language:language.effective,
          filters:this.filterMenu.render(filter, showFilter, language.effective, p, t, filterDisabled),
          all:selectable.every(d => selected.has(d.id)), select:selectable.length ? select : null,
          cancel:cx => select(false, cx), remove:cx => confirmSignOut([...selected], cx),
        }, p, t));
        if (filter !== "All") {
          const {advice, empty, prerequisite} = sessionFilters[filter];
          if (others.length) {
            list.child(sessionAdvice(filter, {
              explanation:!trusted && prerequisite ? prerequisite : advice, learn:explain(filter),
            }, p, t).mt(4).mb(20));
          } else {
            list.child(h_flex().justify_center().items_center().flex_wrap().gap(4).mt(4)
              .text_size(15 + p.fontDelta).child(status(t(empty)).text_size(15 + p.fontDelta).text_color(c.text))
              .child(sessionLink("clear-session-filter", t("Show all"), t("Show all"), cx => showFilter("All", cx), c)
                .disabled(filterDisabled)));
          }
        }
        list.children(others.map(sessionCard));
      }
      content.child(overview).when(!!otherDevices.length, el => el.child(list));
    } else if (this.sidebar) {
      settingsTab = "Sidebar";
      content = sidebarSettings(s, t, displayNavigation(), !!this.busy,
        (cx, action, key, value) => this.run(cx, action, key, String(value)));
    } else if (this.preferences && this.zoneSearch) {
      const query = this.zoneSearch.value().trim().toLowerCase();
      const matches = this.zones.filter(zone => zone.toLowerCase().includes(query));
      content = preferenceSubpage("preferences-timezone", "Back to preferences")
        .child(label("Timezone: " + (p.userTimezone || "System default")))
        .when(s.timezonePublishingSupported || s.timezonePublishing === true, el => el.child(
          button("publish-zone", "Publish timezone on public profile: " + (s.timezonePublishing ? "on" : "off"),
            cx => this.run(cx, "appearance", "userTimezonePublish", String(!s.timezonePublishing))).disabled(!!this.busy)))
        .when(s.timezoneRemovalPending, el => el.child(button("remove-zone", "Retry timezone removal",
          cx => this.run(cx, "appearance", "userTimezonePublish", s.timezonePublishing == null ? "" : "false")).disabled(!!this.busy)))
        .when(s.timezonePublishingSupported === false, el => el.child(label("Your homeserver does not allow publishing a timezone.")))
        .child(field("Search timezones", this.zoneSearch, !!this.busy))
        .child(button("system-zone", "Use system timezone", cx => this.run(cx, "appearance", "userTimezone", "")))
        .children(matches.slice(0, this.zoneLimit).map(zone => button("zone-" + zone, zone,
          cx => this.run(cx, "appearance", "userTimezone", zone))))
        .when(!matches.length, el => el.child(label("No matching timezones")))
        .when(matches.length > this.zoneLimit, el => el.child(button("more-zones", "Show more timezones",
          cx => { this.zoneLimit += 30; cx.notify(); })));
    } else if (this.preferences && !this.timelinePage) {
      const toggle = (key, title, checked) => button(key, title + (checked ? ": on" : ": off"),
        cx => this.run(cx, "accountPreference", key, String(!checked)));
      const windowToggle = (key, title) => {
        const enabled = s.scopedSettings[key].effective;
        return button(key, title + (enabled ? ": on" : ": off"), cx => this.run(cx, "windowPreference", key, !enabled));
      };
      const scopedToggle = (el, key, title, name, deviceLabel, override, inherited, invertedKey) => {
        const storedKey = invertedKey || key;
        const next = String(invertedKey ? p[key] : !p[key]);
        if (!override) {
          el.child(button(key, title + (p[key] ? ": on" : ": off"),
            cx => this.run(cx, "accountPreference", storedKey, next)));
          if (!inherited) el.child(button("reset-" + key, "Restore default " + name,
            cx => this.run(cx, "accountPreference", storedKey, "")));
        }
        el.child(button("device-" + key, deviceLabel + " on this device: " + (p[key] ? "on" : "off"),
          cx => this.run(cx, "appearance", storedKey, next)));
        if (override) el.child(button("inherit-" + key, "Use account " + name, cx => this.run(cx, "appearance", storedKey, "")));
        return el;
      };
      settingsTab = "Preferences";
      content = displayPage("preferences-page")
        .child(h_flex().flex_wrap().gap(6)
          .child(button("view-shortcuts", t("View shortcuts"), cx => this.openKeyboard(cx)))
          .child(button("media-safety", t("Moderation and safety"), openSubpage(() => { this.mediaSafetyPage = true; }))))
        .child(div().font_semibold().child(t("General")))
        .map(languageMenu)
        .when(p.spellcheckAvailable.length > 0, el => el
          .child(button("spellcheck", "Enable spell check: " + (p.spellcheck ? "on" : "off"),
            cx => this.run(cx, "appearance", "spellcheck", String(!p.spellcheck))))
          .when(p.spellcheck, box => box.child(button("spelling-languages", "Spell check languages: " + p.spellcheckLanguages.join(", "), cx => {
            this.spellingLanguages = !this.spellingLanguages; cx.notify();
          })))
          .when(p.spellcheck && this.spellingLanguages, box => box.children(p.spellcheckAvailable.map(language => {
            const selected = p.spellcheckLanguages.includes(language);
            return button("spelling-" + language, language + (selected ? ": selected" : ": not selected"), cx => {
              const next = selected ? p.spellcheckLanguages.filter(l => l !== language) : [...p.spellcheckLanguages, language];
              this.run(cx, "appearance", "spellcheckLanguages", JSON.stringify(next));
            }).disabled(this.busy || selected && p.spellcheckLanguages.length === 1);
          })))
          .child(button("personal-dictionary", "Personal dictionary: " + p.spellingDictionary.length + " words", cx => {
            this.spellingDictionary = !this.spellingDictionary; cx.notify();
          }))
          .when(this.spellingDictionary, box => box
            .when(!p.spellingDictionary.length, el => el.child(label("No words added.")))
            .children(p.spellingDictionary.map(word => button("forget-" + word, "Remove " + word + " from dictionary",
              cx => this.run(cx, "appearance", "forgetSpelling", word)))))
          .when(p.spellcheckOverride, box => box.child(button("reset-spelling", "Restore default spell check",
            cx => this.run(cx, "appearance", "resetSpellcheck", "")))))
        .when(p.spellcheckAvailable.length === 0, el => el.child(label("Spell check unavailable: install a supported local dictionary and restart.")))
        .child(button("choose-timezone", "Set timezone", openSubpage(() => {
          this.zones = timezones().sort();
          this.zoneLimit = 30;
          this.zoneSearch = InputState.new({placeholder:"City or timezone"});
          this.zoneSearch.on("change", (_, cx) => { this.zoneLimit = 30; cx.notify(); });
        })))
        .children(this.delays.map(({key, title, input}) => v_flex().gap(4)
          .child(field(title + " (milliseconds)", input, !!this.busy))
          .child(button("apply-" + key, "Save " + title.toLowerCase(), cx =>
            this.run(cx, "appearance", key, input.value().trim())).disabled(this.busy || !input.value().trim()))
          .when(!p[key + "Inherited"], el => el.child(button("reset-" + key, "Use default " + title.toLowerCase(),
            cx => this.run(cx, "appearance", key, ""))))))
        .map(el => accountAndDevice(el, "promptBeforeInviteUnknownUsers", "Prompt before inviting unknown users", "invitation warning"))
        .when(s.urlPreviews.available, el => el.child(div().font_semibold().child("Link previews"))
          .when(s.urlPreviews.supported === false, box => box.child(label("Disabled by the homeserver")))
          .when(s.urlPreviews.supported == null, box => box.child(label("Checking link preview support…")))
          .when(s.urlPreviews.supported === true, box => box
            .when(!s.guest, d => d.child(toggle("urlPreviewsEnabled", "Enable previews for this account", s.urlPreviews.accountEffective))
              .when(s.urlPreviews.account != null, el => el.child(button("reset-account-previews", "Restore default preview setting",
                cx => this.run(cx, "accountPreference", "urlPreviewsEnabled", "")))))
            .child(button("url-previews", "Enable previews on this device: " + (s.urlPreviews.enabled ? "on" : "off"),
              cx => this.run(cx, "appearance", "urlPreviewsEnabled", String(!s.urlPreviews.enabled))))
            .when(s.urlPreviews.device != null, d => d.child(button("reset-url-previews", "Use account preview setting",
              cx => this.run(cx, "appearance", "urlPreviewsEnabled", ""))))
            .child(button("encrypted-url-previews", "Enable previews in encrypted rooms: " + (s.urlPreviews.encrypted ? "on" : "off"),
              cx => this.run(cx, "appearance", "urlPreviewsEnabled_e2ee", String(!s.urlPreviews.encrypted))).disabled(this.busy || !s.urlPreviews.enabled))
            .child(label("Enabling previews in encrypted rooms sends those links to your homeserver."))
            .when(s.urlPreviews.encryptedOverride, d => d.child(button("reset-encrypted-url-previews", "Use default encrypted previews",
              cx => this.run(cx, "appearance", "urlPreviewsEnabled_e2ee", ""))))))
        .child(div().font_semibold().child("Window"))
        .when(!!s.scopedSettings["Electron.showTrayIcon"], el => el.child(windowToggle("Electron.showTrayIcon", "Show tray icon and minimise to it on close")))
        .when(!!s.renderer, el => el.child(windowToggle("Electron.enableHardwareAcceleration", "Enable hardware acceleration"))
          .child(label("Restart Chatrix to apply."))
          .map(box => {
            const renderer = "Current renderer: " + (s.renderer.software ? "Software" : "Hardware") + " · " + s.renderer.name;
            return box.child(label(renderer).role("status").accessibility_label(renderer));
          }))
        .when(!!s.startup, el => el.child(label("Open when you log in"))
          .child(h_flex().gap(4).children([["disabled", "No"], ["enabled", "Yes"], ["minimised", "Minimised"]].map(
            ([value, title]) => button("startup-" + value, title, cx => this.run(cx, "startup", value))
              .accessibility_label("Open when you log in: " + title).disabled(s.startup === value || !!this.busy)))))
        .when(!!s.scopedSettings["Electron.alwaysShowMenuBar"], el => el.child(windowToggle("Electron.alwaysShowMenuBar", "Always show the window menu bar")))
        .child(windowToggle("Electron.warnBeforeExit", "Warn before quitting"))
        .child(div().font_semibold().child("Room list"))
        .map(el => accountAndDevice(el, "RoomList.showSections", "Show sections", "room sections"))
        .child(button("message-previews", `Show message previews: ${p.messagePreviews ? "on" : "off"}`,
          cx => this.run(cx, "appearance", "RoomList.showMessagePreview", String(!p.messagePreviews))))
        .when(!p.messagePreviewsInherited, el => el.child(button("reset-previews", "Use default preview setting",
          cx => this.run(cx, "appearance", "RoomList.showMessagePreview", ""))))
        .map(homeRoomControls)
        .child(div().font_semibold().child("Room directory"))
        .map(el => accountAndDevice(el, "SpotlightSearch.showNsfwPublicRooms", "Show NSFW content", "directory filter"))
        .child(div().font_semibold().child("Images and videos"))
        .map(el => scopedToggle(el, "autoplayGifs", "Autoplay GIFs", "GIF autoplay", "Autoplay GIFs", p.autoplayGifsDeviceOverride, p.autoplayGifsInherited))
        .map(el => scopedToggle(el, "autoplayVideo", "Autoplay videos", "video autoplay", "Autoplay videos", p.autoplayVideoDeviceOverride, p.autoplayVideoInherited))
        .child(div().font_semibold().child("Code blocks"))
        .map(el => scopedToggle(el, "showCodeLineNumbers", "Show line numbers in code blocks", "code line numbers", "Code line numbers", p.codeLineNumbersDeviceOverride, p.codeLineNumbersInherited))
        .map(el => scopedToggle(el, "expandCodeByDefault", "Expand code blocks by default", "code expansion", "Expand code blocks", p.expandCodeDeviceOverride, p.expandCodeInherited))
        .map(el => scopedToggle(el, "enableSyntaxHighlightLanguageDetection", "Enable automatic language detection for syntax highlighting", "language detection", "Detect code languages", p.detectCodeLanguageDeviceOverride, p.detectCodeLanguageInherited))
        .child(div().font_semibold().child("Timeline preferences"))
        .map(el => scopedToggle(el, "showMentionAvatars", "Show avatars in user, room and event mentions", "mention avatars",
          "Show mention avatars", p.mentionAvatarsDeviceOverride, p.mentionAvatarsInherited, "Pill.shouldHidePillAvatar"))
        .map(el => scopedToggle(el, "useOnlyCurrentProfiles", "Show current profile picture and name for users in message history",
          "current profiles", "Show current profiles", p.currentProfilesDeviceOverride, p.currentProfilesInherited))
        .map(developerModeControls)
        .child(label("These preferences apply to your Matrix account."))
        .when(s.reducedMotion, el => el.child(label("Chat effects are off while your system requests reduced motion.")))
        .when(!s.reducedMotion && !s.chatEffectsDeviceOverride, el => el.child(toggle("showChatEffects", "Show chat effects", s.accountChatEffects))
          .when(!s.chatEffectsInherited, d => d.child(button("reset-chat-effects", "Restore default chat effects",
            cx => this.run(cx, "accountPreference", "showChatEffects", "")))))
        .when(!s.reducedMotion && s.chatEffectsDeviceOverride, el => el.child(label("Show chat effects on this device: " + (s.accountChatEffects ? "on" : "off")))
          .child(button("inherit-chat-effects", "Use account chat effects",
            cx => this.run(cx, "roomTimelineSettings", "", "device", "showChatEffects", ""))))
        .child(button("device-timeline", "Device timeline overrides", openSubpage(() => {
          this.timelinePage = {scope:"device", revision:null};
        })))
        .map(el => {
          for (const [key, title, shown, inherited, reset] of [
            ["hideRedactions", "Show a placeholder for removed messages", p.showRedactions, p.redactionsInherited, "Restore default removed message visibility"],
            ["hideJoinLeaves", "Show join/leave messages", p.showJoinLeaves, p.joinLeavesInherited, "Restore default join/leave visibility"],
            ["hideDisplaynameChanges", "Show display name changes", p.showDisplaynameChanges, p.displaynameChangesInherited, "Restore default name change visibility"],
            ["hideAvatarChanges", "Show profile picture changes", p.showAvatarChanges, p.avatarChangesInherited, "Restore default picture change visibility"],
          ]) {
            el.child(button(key, title + (shown ? ": on" : ": off"), cx => this.run(cx, "accountPreference", key, String(shown))));
            if (!inherited) el.child(button("reset-" + key, reset, cx => this.run(cx, "accountPreference", key, "")));
          }
          return el;
        })
        .map(el => {
          for (const [key, title, name, invertedKey] of [
            ["TextualBody.enableBigEmoji", "Enable big emoji in chat", "emoji size", "TextualBody.disableBigEmoji"],
            ["alwaysShowTimestamps", "Always show timestamps", "timestamp visibility"],
            ["showTwelveHourTimestamps", "Use 12 hour timestamps", "clock format"],
            ["sendTypingNotifications", "Send typing notifications", "outgoing typing notifications", "dontSendTypingNotifications"],
            ["showTypingNotifications", "Show typing notifications", "incoming typing notifications"],
            ["ctrlFForSearch", "Use " + s.shortcutModifier + "+F to search the timeline", "search shortcut"],
          ]) {
            accountAndDevice(el, key, title, name, invertedKey);
          }
          return el;
        })
        .when(!p.scrollToBottomDeviceOverride, el => el.child(toggle("scrollToBottomOnMessageSent", "Jump to bottom when sending", p.scrollToBottomOnSend))
          .when(!p.scrollToBottomInherited, el => el.child(button("reset-scroll-to-bottom", "Restore default jump on send",
            cx => this.run(cx, "accountPreference", "scrollToBottomOnMessageSent", "")))))
        .child(button("device-scroll-to-bottom", "Jump to bottom on this device: " + (p.scrollToBottomOnSend ? "on" : "off"),
          cx => this.run(cx, "appearance", "scrollToBottomOnMessageSent", String(!p.scrollToBottomOnSend))))
        .when(p.scrollToBottomDeviceOverride, el => el.child(button("inherit-scroll-to-bottom", "Use account jump on send",
          cx => this.run(cx, "appearance", "scrollToBottomOnMessageSent", ""))))
        .child(button("show-receipts", `Show read receipts: ${p.showReadReceipts ? "on" : "off"}`,
          cx => this.run(cx, "accountPreference", "hideReadReceipts", String(p.showReadReceipts))))
        .when(!p.readReceiptsInherited, el => el.child(button("inherit-receipts", "Restore default receipt visibility",
          cx => this.run(cx, "accountPreference", "hideReadReceipts", ""))))
        .when(s.privateReceiptsSupported === true, el => {
          const setting = s.scopedSettings.sendReadReceipts;
          return el.child(toggle("sendReadReceipts", "Send public receipts", setting.accountEffective))
            .when(setting.account != null, d => d.child(button("inherit-send-receipts", "Use default receipt sharing",
              cx => this.run(cx, "accountPreference", "sendReadReceipts", ""))))
            .child(button("device-send-receipts", "Send public receipts on this device: " + (setting.effective ? "on" : "off"),
              cx => this.run(cx, "appearance", "sendReadReceipts", String(!setting.effective))))
            .when(setting.device != null, d => d.child(button("inherit-device-send-receipts", "Use account receipt sharing",
              cx => this.run(cx, "appearance", "sendReadReceipts", ""))));
        })
        .when(s.privateReceiptsSupported === false, el => el.child(label("This homeserver only supports public read receipts.")))
        .child(div().font_semibold().child("Composer"))
        .child(toggle("MessageComposerInput.showPollsButton", "Show polls button for this account", p.accountPollsButton))
        .when(s.widgetsAvailable, el => el
          .child(toggle("MessageComposerInput.showStickersButton", "Show stickers button for this account", p.accountStickersButton))
          .when(!p.stickersButtonInherited, d => d.child(button("reset-stickers-account", "Restore default stickers button",
            cx => this.run(cx, "accountPreference", "MessageComposerInput.showStickersButton", ""))))
          .child(button("device-stickers", "Show stickers button on this device: " + (p.showStickersButton ? "on" : "off"),
            cx => this.run(cx, "appearance", "MessageComposerInput.showStickersButton", String(!p.showStickersButton))))
          .when(p.stickersButtonDeviceOverride, d => d.child(button("reset-stickers-device", "Use account stickers button setting",
            cx => this.run(cx, "appearance", "MessageComposerInput.showStickersButton", "")))))
        .when(!p.pollsButtonInherited, el => el.child(button("reset-account-poll", "Restore default polls button",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.showPollsButton", ""))))
        .child(button("device-poll", "Show polls button on this device: " + (p.showPollsButton ? "on" : "off"),
          cx => this.run(cx, "appearance", "MessageComposerInput.showPollsButton", String(!p.showPollsButton))))
        .when(p.pollsButtonDeviceOverride, el => el.child(button("reset-device-poll", "Use account polls button",
          cx => this.run(cx, "appearance", "MessageComposerInput.showPollsButton", ""))))
        .child(toggle("MessageComposerInput.useMarkdown", "Enable Markdown", s.scopedSettings["MessageComposerInput.useMarkdown"].accountEffective))
        .child(toggle("MessageComposerInput.surroundWith", "Surround selected text when typing special characters", s.scopedSettings["MessageComposerInput.surroundWith"].accountEffective))
        .when(!p.surroundWithInherited, el => el.child(button("reset-surround-with", "Restore default selection wrapping",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.surroundWith", ""))))
        .child(toggle("MessageComposerInput.autoReplaceEmoji", "Automatically replace plain text Emoji", s.scopedSettings["MessageComposerInput.autoReplaceEmoji"].accountEffective))
        .when(!p.autoReplaceEmojiInherited, el => el.child(button("reset-auto-emoji", "Restore default emoticon replacement",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.autoReplaceEmoji", ""))))
        .child(button("suggest-emoji", `Enable Emoji suggestions while typing: ${s.scopedSettings["MessageComposerInput.suggestEmoji"].accountEffective ? "on" : "off"}`,
          cx => this.run(cx, "accountPreference", "MessageComposerInput.dontSuggestEmoji", String(s.scopedSettings["MessageComposerInput.suggestEmoji"].accountEffective))))
        .when(!p.suggestEmojiInherited, el => el.child(button("reset-emoji", "Use inherited emoji suggestions",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.dontSuggestEmoji", ""))))
        .child(toggle("MessageComposerInput.insertTrailingColon", "Insert a colon after mentions at the start of a message", s.scopedSettings["MessageComposerInput.insertTrailingColon"].accountEffective))
        .when(!p.trailingColonInherited, el => el.child(button("reset-mention-punctuation", "Restore default mention punctuation",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.insertTrailingColon", ""))))
        .child(toggle("MessageComposerInput.ctrlEnterToSend", "Require Ctrl/Cmd + Enter to send", s.scopedSettings["MessageComposerInput.ctrlEnterToSend"].accountEffective))
        .when(!p.ctrlEnterInherited, el => el.child(button("reset-send-key", "Restore default send shortcut",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.ctrlEnterToSend", ""))))
        .when(!p.markdownInherited, el => el.child(button("reset-markdown", "Restore default Markdown setting",
          cx => this.run(cx, "accountPreference", "MessageComposerInput.useMarkdown", ""))))
        .children([
          ["useMarkdown", "useMarkdown", "Markdown"],
          ["suggestEmoji", "dontSuggestEmoji", "emoji suggestions"],
          ["autoReplaceEmoji", "autoReplaceEmoji", "emoticon replacement"],
          ["ctrlEnterToSend", "ctrlEnterToSend", "send shortcut"],
          ["surroundWith", "surroundWith", "selection wrapping"],
          ["insertTrailingColon", "insertTrailingColon", "mention punctuation"],
        ].filter(([key]) => s.scopedSettings["MessageComposerInput." + key].device != null).map(([key, stored, title]) =>
          v_flex().child(label(`This device overrides ${title}: ${s.scopedSettings["MessageComposerInput." + key].effective ? "on" : "off"}`))
            .child(button("inherit-device-" + key, "Use account " + title + " setting",
              cx => this.run(cx, "appearance", "MessageComposerInput." + stored, "")))));
    } else if (this.keyboard) {
      settingsTab = "Keyboard";
      content = this.shortcuts.render(
        button("back-settings", t("Back to settings"), cx => this.openAccount(cx)),
        button("back-chat", t("Back to chat"), () => closeSettings()), p, s.shortcutModifier, t);
    } else if (this.keyFiles) {
      const exporting = this.keyFiles === "export";
      const title = exporting ? "Export room keys" : "Import room keys";
      content.child(button("back-settings", t("Back to Encryption"), cx => this.finishEncryptionStep(cx)))
        .child(div().font_semibold().child(title))
        .child(label(exporting ? "Protect the exported room keys with a passphrase." : "Use the passphrase chosen when the keys were exported."))
        .child(field("File passphrase", this.key, !!this.busy))
        .when(exporting, el => el.child(field("Repeat passphrase", this.repeatPassword, !!this.busy)))
        .child(button("key-file", exporting ? "Choose destination" : "Choose file", cx => this.transfer(cx, exporting)));
    } else if (this.deactivation) {
      const auth = this.deactivation;
      content.child(div().font_semibold().child("Deactivate " + s.user + "?"))
        .child(label("You will leave your rooms and lose access to this account on every device. This is permanent."))
        .when(!auth.session, el => el.child(button("erase", "Request erasure of my messages: " + (this.erase ? "on" : "off"),
          cx => { if (!this.busy) { this.erase = !this.erase; cx.notify(); } }))
          .child(label("Other servers and people may keep copies of your messages."))
          .child(button("confirm-deactivate", "Confirm deactivation", cx => this.run(cx, "deactivate", this.erase))))
        .when(auth.password, el => el.child(field("Account password", this.password))
          .child(button("authenticate-deactivate", "Deactivate permanently", cx =>
            this.run(cx, "deactivate", this.erase, auth.session, this.password.value()))))
        .when(!!auth.url, el => el.child(button("authenticate-browser", "Open authentication page", cx => cx.open_url(auth.url)))
          .child(button("finish-deactivate", "Finish deactivation", cx => this.run(cx, "deactivate", this.erase, auth.session))))
        .child(button("cancel-deactivate", "Cancel", cx => {
          if (!this.busy) { this.deactivation = null; this.password.set_value(""); this.error = ""; cx.notify(); }
        }));
    } else if (this.passwordPage) {
      content.child(button("back-profile", t("Back to profile"), cx => {
        if (this.busy) return;
        this.passwordPage = false; this.error = ""; this.info = "";
        this.password.set_value(""); this.clearNewPassword(); cx.notify();
      }).disabled(!!this.busy)).child(div().font_semibold().child(t("Change password")))
        .child(field(t("Current password"), this.password, !!this.busy))
        .child(passwordFields("New password", "Repeat new password"))
        .child(button("save-password", t("Save password"), cx => this.submitPassword(cx)).disabled(!!this.busy));
    } else if (this.leave) {
      const entry = this.leave, checked = this.leaveChildren;
      inlineError = !!this.error;
      if (inlineError) content.child(statusLabel(this.error).text_color(c.criticalText));
      const pending = entry.pending?.room === entry.id || checked.has(entry.pending?.room) ? entry.pending : null;
      if (pending?.retry) content.child(button("resume-room-queue", `Retry sends in ${pending.name}`,
        cx => this.run(cx, "resumeRoomQueue", pending.room)).disabled(!!this.busy));
      if (pending?.failed) {
        content.child(statusLabel(`Failed send in ${pending.name}: ${pending.description}`))
          .child(button("discard-failed", pending.confirm ? "Confirm delete failed send" : "Delete failed send", cx => {
            if (pending.confirm) this.run(cx, "discardFailed", pending.room, pending.failed);
            else { pending.confirm = true; cx.notify(); }
          }).disabled(!!this.busy));
      }
      const count = "Child rooms and spaces to leave: " + checked.size;
      const search = "Search " + entry.name;
      const choose = cx => {
        if (!this.pickChildren) {
          checked.clear();
          this.pickChildren = true;
          this.leaveQuery.set_placeholder(search);
          this.leaveQuery.set_value("");
        }
        this.leaveQuery.focus();
        cx.notify();
      };
      const toggle = (cx, id) => { if (!this.busy) { if (!checked.delete(id)) checked.add(id); cx.notify(); } };
      const warn = text => content.child(statusLabel(text).text_color(c.criticalText));
      const unavailable = entry.children.find(r => checked.has(r.id) && !r.version);
      content.child(div().font_semibold().child("Leave " + entry.name + "?"));
      if (entry.space) {
        if (!entry.public) warn("You may need to be re-invited to rejoin this space.");
        if (entry.highest) warn("You're the only admin of this space. Leaving will leave it without an admin.");
        else if (entry.children.some(r => checked.has(r.id) && r.highest))
          warn("You're the only admin of some of the selected rooms or spaces. They will lose their last admin.");
        if (unavailable) warn(`Couldn't check membership in ${unavailable.name}. Deselect it or cancel and try again.`);
      } else if (entry.alone) {
        warn("You are the only person here. If you leave, nobody will be able to join again, including you.");
      } else {
        if (!entry.public) warn("This room is not public. You may need an invitation to rejoin.");
        if (entry.highest) warn(`You're the only ${entry.admin ? "administrator" : "moderator"} in this room. Other members may be unable to change room settings.`);
      }
      content.when(entry.children.length > 0, el => el.child(statusLabel(count))
          .child(h_flex().gap(5)
            .child(button("none", "None", cx => { checked.clear(); this.pickChildren = false; cx.notify(); }).disabled(!!this.busy))
            .child(button("all", "All", cx => { this.leaveChildren = new Set(entry.children.map(r => r.id)); this.pickChildren = false; cx.notify(); }).disabled(!!this.busy))
            .child(button("specific", "Choose rooms", choose).disabled(!!this.busy))))
        .child(h_flex().gap(5).child(button("confirm-leave", "Confirm leave", cx => {
          entry.pending = null;
          const selection = { [entry.id]: entry.version };
          for (const child of entry.children) if (checked.has(child.id)) selection[child.id] = child.version;
          this.run(cx, "leaveSelection", entry.id, JSON.stringify(selection));
        }).disabled(!!this.busy || !!unavailable))
          .child(button("cancel", "Cancel", cx => {
            if (this.busy) return;
            if (this.commandInfo?.leave || s.settingsRoom?.tab === "leave") { closeSettings(); return; }
            this.leave = null; this.error = ""; cx.notify();
          })));
      if (this.pickChildren) {
        const matches = searchByNameOrAddress(entry.children, this.leaveQuery.value());
        content.child(h_flex().gap(5)
          .child(Input.new(this.leaveQuery).accessibility_label(search).flex_1().min_w(0).h(36).p(7)
            .rounded(5).bg(c.field).text_color(c.text).disabled(!!this.busy))
          .child(button("clear-leave-search", t("Clear search"), cx => {
            this.leaveQuery.set_value(""); this.leaveQuery.focus(); cx.notify();
          }).disabled(!!this.busy)))
          .when(!matches.length, el => el.child(label("No results").role("status").accessibility_label("No results")))
          .children(matches.map(r => button("leave-" + r.id, (checked.has(r.id) ? "✓ " : "") + r.name, cx => toggle(cx, r.id))));
      }
    } else if (this.membership && this.editor) {
      const page = this.membership, room = this.editor.id;
      if (page.revision !== s.roomStateRevision && !page.loading && !this.busy) {
        page.revision = s.roomStateRevision; page.loading = true;
        cx.spawn(async cx => {
          try {
            const rows = await perform("membershipList", room, page.banned);
            if (this.membership !== page) return;
            page.error = "";
            // A second knock can have the same sender and the same reason.
            if (!page.banned) {
              const previous = new Map(page.rows.map(m => [m.event, m]));
              for (const m of rows) {
                const old = previous.get(m.event);
                m.ui = old && old.reason === m.reason ? old.ui : {};
              }
              rows.sort((a, b) => a.timestamp - b.timestamp || a.id.localeCompare(b.id));
            }
            page.rows = rows;
            // Restoring permission must not revive an earlier confirmation.
            if (page.unban && !page.rows.some(m => m.unban && m.event === page.unban.event && m.reason === page.unban.reason))
              page.unban = null;
          } catch (e) {
            page.unban = null;
            if (this.membership === page) page.error = String(e);
          } finally {
            page.loading = false;
            if (this.membership === page) cx.notify();
          }
        });
      }
      const decide = (cx, m, action) => {
        if (this.membership !== page || !page.rows.includes(m) || !m[action] || m.pending || m.ui.status) return;
        if (!offersPeople(this.fields, roomAccess(room))) return;
        const ui = m.ui;
        ui.status = action === "approve" ? "Approving…" : "Denying…";
        ui.error = "";
        cx.notify();
        cx.spawn(async cx => {
          try {
            await perform("membershipDecision", room, m.id, m.event, action);
            // A refresh may still contain this knock until membership updates.
            ui.status = action === "approve" ? "Invited" : "Denied";
          } catch (e) {
            ui.status = null;
            ui.error = String(e.message ?? e).replace(/^`account\.perform`: /, "");
          }
          if (this.membership === page) cx.notify();
        });
      };
      const chat = accountButton("back-chat", "Back to chat", () => closeSettings());
      const refresh = button("refresh", "Refresh", cx => {
        if (this.membership !== page) return;
        page.revision = null; cx.notify();
      });
      if (page.banned) {
        const back = button("back", "Back to roles", cx => {
          if (!this.busy) { this.membership = null; this.error = this.rolesPage.error || ""; this.returnToRoles(cx); }
        });
        content.child(back).child(chat).child(div().font_semibold().child("Banned users")).child(refresh)
          .when(!!page.error, el => el.child(statusLabel(page.error)));
      } else {
        roomTab = "People";
        const scroll = this.roomTabs.body;
        const back = accountButton("back-general", "Back to General", cx => this.openRoomTab(cx, "General", true));
        const heading = title => div().role("heading").aria_level(2).accessibility_label(title)
          .text_size(24 + p.fontDelta).line_height(`${30 + p.fontDelta}px`).font_semibold().child(title);
        content = this.roomTabs.listPanel(this.busy)
          .child(v_flex().gap(8)
            .on_key_up(({key}, cx) => { if (key === "tab") { scroll.scroll_to_y(0); cx.notify(); } })
            .child(h_flex().flex_wrap().gap(8).child(back).child(chat).child(refresh))
            .child(heading(t("People")).mt(16)).child(heading("Asking to join").mt(8).mb(8))
            .when(!!page.error, el => el.child(statusLabel(page.error).text_color(c.criticalText))));
      }
      if (!page.error && !page.loading && !page.rows.length) content.child(statusLabel(page.banned ? "No banned users" : "No requests"));
      for (const [index, m] of page.rows.entries()) {
        if (!page.banned) {
          content.child(requestRow(m, decide, p, statusLabel, cx => {
            this.roomTabs.body.scroll_to_item(index + 1);
            cx.notify();
          }));
          continue;
        }
        const photo = m.avatar && thumbnail(m.avatar);
        const long = m.reason?.length > 120, expanded = page.expandedReason === m.event;
        content.child(h_flex().gap(5).items_center().when(!!photo, el => el.child(image(photo).w(42).h(42).rounded(21)))
          .child(div().child(`${m.name} · ${m.id}`)))
          .when(!!m.timestamp, el => el.child(label(new Date(m.timestamp).toLocaleString())))
          .child(statusLabel("Banned by " + m.sender))
          .when(!!m.reason, el => el.child(statusLabel(reasonPreview(m.reason, expanded))))
          .when(long, el => el.child(button("reason-" + m.id, expanded ? "See less" : "See more", cx => {
            page.expandedReason = expanded ? null : m.event; cx.notify();
          })))
          .when(!m.unban, el => el.child(statusLabel(m.targetHasLowerPower
            ? "Unban requires both Remove users and Ban users."
            : "Your power level must be higher than this user's to unban them.")))
          .child(h_flex().gap(5)
            .when(m.unban && page.unban?.event !== m.event, el => el.child(button("unban-" + m.id, "Unban", cx => {
              if (!this.busy) { page.unban = m; this.error = ""; cx.notify(); }
            })))
            .when(m.unban && page.unban?.event === m.event, el => el.child(button("confirm-unban", "Confirm unban", cx => {
              page.unban = null;
              this.run(cx, "membershipDecision", room, m.id, m.event, "unban");
            }))
              .child(button("cancel-unban", "Cancel", cx => { page.unban = null; cx.notify(); }))));
      }
    } else if (this.rolesPage && this.editor) {
      const roles = this.permissions || this.roles;
      const action = this.permissions ? "permissions" : "memberRoles";
      const page = this.rolesPage;
      const choose = (cx, member, level) => {
        const n = Number(level);
        if (!String(level).trim() || !Number.isSafeInteger(n) || (roles.maximum !== null && n > roles.maximum)) {
          this.error = "Enter a whole power level within your permissions."; cx.notify(); return;
        }
        const edit = member.ids ? {members:[...this.roleGroup], maximum:roles.maximum} : {id:member.id, previous:member.level};
        this.error = "";
        const review = {member, level:n, edit:{...edit, level:n, defaultLevel:roles.defaultLevel}};
        if (this.permissions) {
          if (n === member.level && !member.threshold.inherited) return this.returnToRoles(cx);
          review.edit.previous = member.threshold;
          review.edit.maximum = roles.maximum;
        } else if (!member.ids) {
          this.pendingRoles.delete(roleSection(member, roles));
          if (n === member.level) return this.returnToRoles(cx);
          review.edit.maximum = roles.maximum;
          review.edit.assigned = member.overrideOrder != null;
          review.edit.noAdmin = noExplicitAdmin(roles, member.id, n);
          review.warning = review.edit.noAdmin;
        }
        this.confirmRole = review; cx.notify();
      };
      // Member edits set an explicit number. Only permission presets follow users_default.
      const base = this.permissions ? roles.defaultLevel : 0;
      const titles = new Map([[0, "Restricted"], [base, "Member"], [50, "Moderator"], [100, "Administrator"]]);
      const title = n => n === null ? "Creator" : titles.get(n) || "Custom";
      const presets = () => [...titles.keys()].filter(n => roles.maximum === null || n <= roles.maximum);
      if (!this.roleUser && !this.roleGroup && !this.confirmRole) {
        roomTab = "Roles & Permissions";
        content = this.roomTabs.listPanel(this.busy);
      }
      let index = 0;
      const row = el => {
        const i = index++;
        return el.flex_none().on_key_up(({key}, cx) => {
          if (key === "tab" && roomTab) { this.roomTabs.body.scroll_to_item(i); cx.notify(); }
        });
      };
      content.child(row(h_flex().flex_wrap().gap(8)
        .child(accountButton("back-general", "Back to General", cx => this.openRoomTab(cx, "General", true)))
        .child(accountButton("back-chat", "Back to chat", () => closeSettings()))))
        .child(row(div().role("heading").aria_level(2).accessibility_label("Roles & Permissions")
          .font_semibold().child("Roles & Permissions")));
      if (roomTab && (this.error || page.loading)) {
        inlineError = true;
        content.child(row(statusLabel(page.loading ? t("Working…") : this.error)
          .when(!page.loading, el => el.text_color(c.criticalText))));
      }
      if (this.confirmRole) {
        const review = this.confirmRole;
        const {member, level, edit} = review;
        const single = !this.permissions && !member.ids;
        const target = member.ids ? edit.members.map(([id, old]) => `${id} from ${old}`).join(", ") :
          `${member.id} from ${member.level}`;
        const question = this.permissions
          ? `Set "${member.name}" to ${title(level)} (${level})? Current level: ${member.level}${member.threshold.inherited ? " (inherited)" : ""}.`
          : `Change ${target} to ${title(level)} (${level})?`;
        content.when(review.warning, el => el.child(div().font_semibold().child("Warning"))
          .child(statusLabel("No one will have an explicit Administrator level of 100. Check who can still manage roles before you apply this change.")))
          .child(statusLabel(question))
          .when(!!member.threshold?.inherited, el => el.child(statusLabel(member.id === "notifications.room"
            ? "This sets an explicit level. Without a room notification rule, Matrix uses 50."
            : "This sets an explicit level. Future changes to the default will no longer apply.")))
          .when(!!member.threshold?.affected.length, el => el.child(statusLabel(
            "Includes: " + member.threshold.affected.map(type => permissionName("event/" + type)).join(", "))))
          .when(member.id === s.user || level === roles.maximum, el => el.child(label("You may not be able to undo this change.")))
          .when(review.warning, el => el.child(accountButton("continue-role", "Continue", cx => {
            if (this.confirmRole === review) { review.warning = false; cx.notify(); }
          })))
          .when(!review.warning, el => el.child(accountButton("confirm-role", single ? "Apply" : "Confirm change", cx => {
            if (this.confirmRole === review)
              this.run(cx, member.ids ? "grantMemberRoles" : action, this.editor.id, JSON.stringify(edit));
          })))
          .child(accountButton("cancel-role", "Cancel", cx => {
            if (this.busy || this.confirmRole !== review) return;
            this.confirmRole = null;
            if (single) return this.returnToRoles(cx);
            if (this.roleGroup) this.grantQuery.focus();
            else this.level.focus();
            cx.notify();
          }))
          .when(single && !review.warning, el => el.child(accountButton("keep-role", "Keep pending", cx => {
            if (this.busy || this.confirmRole !== review) return;
            this.pendingRoles.set(roleSection(member, roles), review);
            this.returnToRoles(cx);
          })));
      } else if (roles && this.roleGroup) {
        const group = this.roleGroup, search = "Search users in this room";
        const matches = this.grantMatches(), hidden = this.suggestion === false;
        const active = this.suggestion == null ? matches[0] : matches.find(m => m.id === this.suggestion);
        const move = (cx, delta) => {
          if (!matches.length) return;
          const i = this.suggestion == null ? 0 : matches.findIndex(m => m.id === this.suggestion);
          const next = i < 0 ? (delta > 0 ? 0 : matches.length - 1) : (i + delta + matches.length) % matches.length;
          this.suggestion = matches[next].id;
          cx.notify();
        };
        const stale = stalePick(roles, s.user, group);
        const disabled = !group.size || !roles.editable || !!stale;
        const remove = (cx, id) => {
          group.delete(id); this.error = "";
          this.grantQuery.focus(); cx.notify();
        };
        content.child(div().role("heading").aria_level(2).accessibility_label("Add privileged users")
          .font_semibold().text_size(20 + p.fontDelta).child("Add privileged users")).child(statusLabel(`${group.size} selected`))
          .when(group.size > 0, el => el.child(h_flex().flex_wrap().gap(5).children([...group.keys()].map(id =>
            button("remove-role-" + id, id + " ×", cx => remove(cx, id)).accessibility_label(`Remove ${id} from selection`)))))
          .child(v_flex().gap(3).key_context("ChatrixGrantSearch")
            .on_action("grant-up", (_, cx) => move(cx, -1)).on_action("grant-down", (_, cx) => move(cx, 1))
            .on_action("grant-escape", (_, cx) => { this.suggestion = false; cx.notify(); })
            .on_key_down(({keystroke}, cx) => {
              if (keystroke !== "backspace" || this.grantQuery.value() || !group.size) return;
              remove(cx, [...group.keys()].at(-1));
              cx.stop_propagation();
            })
            .child(label(search))
            .child(Input.new(this.grantQuery).accessibility_label(search).w_full().h(36).p(7)
              .rounded(5).bg(c.field).text_color(c.text).disabled(!roles.editable)))
          .when(!hidden && roles.editable && !!this.grantQuery.value().trim(), el => el
            .child(statusLabel(matches.length ? "Use Up and Down to choose. Enter toggles a member." : "No matching members")
              .when(!!active, row => row.accessibility_label(`${matches.indexOf(active) + 1} of ${matches.length}: ${active.name} · ${active.id}`)))
            .children(matches.map(m => Toggle.new("select-" + m.id).pressed(group.has(m.id))
              .accessibility_label(`${m.name} · ${m.id}`).w_full().min_h(39).px(8).gap(8).rounded(5)
              .justify_start().items_center().cursor_pointer().bg(active === m ? c.selected : c.field)
              .border(1).border_color(active === m ? c.brand : c.field)
              .hover(row => row.bg(c.selected)).focus(row => row.border_color(c.text))
              .on_change((_, cx) => this.pickSuggestion(cx, m.id))
              .child(div().w(14).child(group.has(m.id) ? "✓" : ""))
              .child(div().min_w(0).font_medium().truncate().child(m.name)).child(label(m.id).flex_none()))))
          .child(h_flex().gap(5).flex_wrap().when(!roles.editable, row => row.opacity(0.5)).children(presets()
            .map(n => button("group-level-" + n, title(n), cx => {
              this.level.set_value(String(n)); this.error = ""; cx.notify();
            }).disabled(!roles.editable))))
          .child(v_flex().gap(3).child(label("Power level"))
            .child(Input.new(this.level).accessibility_label("Power level").w_full().h(36).p(7)
              .rounded(5).bg(c.field).text_color(c.text).disabled(!roles.editable)))
          .when(!roles.editable, el => el.child(statusLabel("You no longer have permission to change roles.")))
          .when(roles.editable && !!stale, el => el.child(statusLabel(`Remove ${stale} and review their current role before applying.`)))
          .child(button("apply-group-role", "Apply role", cx => choose(cx, {ids:[...group.keys()]}, this.level.value()))
            .disabled(disabled).when(disabled, el => el.opacity(0.5)))
          .child(button("cancel-group-role", "Back to members", cx => { this.error = ""; this.returnToRoles(cx); }));
      } else if (roles && this.roleUser) {
        const m = this.roleUser;
        content.child(label(this.permissions ? m.name : m.id)).child(label("Current level: " + title(m.level) + " " + m.level))
          .when(!!m.threshold?.inherited, el => el.child(statusLabel("Inherited. Choosing a level here sets an explicit exception.")))
          .when(m.id === "events_default" || m.id === "state_default", el => el.child(statusLabel(
            `This changes the minimum for ${m.id === "events_default" ? "messages" : "state events"} without an explicit level.`)))
          .when(m.id === "users_default", el => el.child(label("This changes the level for everyone without an explicit assignment.")))
          .child(h_flex().flex_wrap().gap(5).children(presets()
            .map(n => button("level-" + n, title(n), cx => choose(cx, m, n)))))
          .child(field("Custom level", this.level))
          .child(button("apply-level", "Use custom level", cx => choose(cx, m, this.level.value())))
          .child(button("back-roles", this.permissions ? "Back to permissions" : "Back to members", cx => { this.error = ""; this.returnToRoles(cx); }));
      } else if (roles && !page.loading) {
        const roleButton = (id, text, click) => makeButton(id, text, click,
          div().flex_1().min_w(0).line_height(`${21 + p.fontDelta}px`).child(text)).disabled(!!this.busy);
        const q = this.roleQuery.value().trim().toLowerCase();
        const entries = this.permissions ? Object.entries(roles.fields).map(([id, threshold]) => {
          const level = threshold.level;
          return {id, name: permissionName(id), threshold, level, editable:roles.editable && (roles.maximum === null || roles.maximum >= level)};
        }) : roles.users;
        const group = this.permissions ? "all" : this.roleFilter;
        const search = this.permissions ? "Find permission" : "Find member";
        const matches = entries.filter(m => (group === "all" || roleSection(m, roles) === group) &&
          (m.id + " " + m.name).toLowerCase().includes(q));
        if (group !== "all") matches.sort((a, b) => a.overrideOrder - b.overrideOrder);
        content.child(row(h_flex().flex_wrap().gap(5)
          .child(button("toggle-permissions", this.permissions ? "Member roles" : "Permission levels", cx =>
            this.readRoles(cx, this.permissions ? "memberRoles" : "permissions")))
          .when(!this.permissions, el => el.child(button("bans", "Banned users", cx => this.openMembership(cx, true))))
          .when(!this.permissions && roles.editable, el => el.child(button("add-privileged", "Add privileged members", cx => {
            this.error = ""; this.openGrant(roles); cx.notify();
          })))
          .child(accountButton("roles-refresh", "Refresh", cx => this.readRoles(cx, action, "refresh")))))
          .when(!this.permissions, el => el.child(row(h_flex().flex_wrap().gap(4)
            .children(["all", "privileged", "muted"].map(group => button("show-" + group, "Show " + group + " members", cx => {
              this.roleFilter = group; cx.notify();
            }))))))
          .child(row(v_flex().gap(4).child(div().font_medium().child(search))
            .child(Input.new(this.roleQuery).accessibility_label(search).w_full().h(36).p(7)
              .rounded(5).bg(c.field).text_color(c.text))))
          .when(!this.permissions, el => el.children([...this.pendingRoles].filter(([section]) =>
            group === "all" || group === section).map(([section, review]) =>
            row(roleButton("review-" + section, `Review ${review.member.id} → ${review.level}`, cx => {
              if (this.busy || this.pendingRoles.get(section) !== review) return;
              this.pendingRoles.delete(section);
              this.roleUser = review.member; this.confirmRole = review; cx.notify();
            })))))
          .when(!matches.length, el => el.child(statusLabel("No matching " + (this.permissions ? "permissions" : "members"))))
          .children(matches.slice(0, 50).map(m => {
            const inherited = this.permissions ? m.threshold.inherited :
              m.overrideOrder == null && m.level === roles.defaultLevel && m.level !== 0;
            const text = `${m.name}${this.permissions ? "" : " · " + m.id} · ${title(m.level)}${m.level === null ? "" : " " + m.level}${inherited ? " (inherited)" : ""}`;
            const pending = this.permissions ? null : this.pendingRoles.get(roleSection(m, roles));
            const proposed = pending?.member.id === m.id ? pending.level : null;
            return row(m.editable ? roleButton("member-" + m.id, text + (proposed === null ? "" : ` → ${proposed}`), cx => {
              this.roleUser = m; this.level.set_value(String(proposed ?? m.level)); this.level.focus(); cx.notify();
            }) : statusLabel(text));
          })).when(matches.length > 50, el => el.child(label("Type more of a name to narrow the list.")));
      } else if (!page.loading && roomSettings) {
        content.child(accountButton("roles-refresh", "Refresh", cx => this.readRoles(cx, action, "refresh")));
      }
    } else if (this.roomNotifications && this.editor) {
      roomTab = "Notifications";
      const rules = this.roomNotifications, sound = this.soundPage;
      const scroll = this.roomTabs.body, loading = (sound || rules).loading;
      const disabled = !!(this.busy || loading);
      content = this.roomTabs.panel(this.busy);
      const rows = this.roomTabs.rows(content), {add} = rows;
      const back = sound ? accountButton("back-settings", "Back to notifications", cx => {
        this.soundPage = this.chosenSound = null; this.error = "";
        this.soundLink.focus(); scroll.scroll_to_item(rules.soundIndex); cx.notify();
      }) : accountButton("back-general", "Back to General", cx => this.openRoomTab(cx, "General", true));
      inlineError = !!(disabled || this.error);
      add(h_flex().flex_wrap().gap(8).child(back).child(accountButton("back-chat", "Back to chat", () => closeSettings())));
      add(div().font_semibold().child(sound ? "Room notification sound" : "Room notifications"));
      if (disabled) add(statusLabel(t("Working…")));
      if (this.error) add(statusLabel(this.error.replace(/^`account\.\w+`: /, "")).text_color(c.criticalText));
      if (sound) {
        if (sound.value) add(statusLabel("Current sound: " + (sound.value.name || "Default")));
        if (sound.value?.overridden) add(accountButton("reset-sound", "Reset", cx => this.run(cx, "roomSound", id, "reset")));
        add(accountButton("pick-sound", "Browse audio files", cx => {
          if (disabled) return;
          this.busy = true; this.error = ""; cx.notify();
          cx.spawn(async cx => {
            try { this.chosenSound = await chooseRoomSound(id) || this.chosenSound; }
            catch (err) { this.error = String(err.message ?? err); }
            this.busy = false; cx.notify();
          });
        }).disabled(disabled));
        if (this.chosenSound) {
          add(statusLabel("Selected: " + this.chosenSound));
          add(accountButton("save-sound", "Save sound", cx => this.run(cx, "roomSound", id, "save")));
        }
      } else {
        if (!this.busy && rules.revision !== s.pushRulesRevision) {
          rules.revision = s.pushRulesRevision;
          rules.value = s.syncedRoomMode;
        }
        const modes = {default:"Default", all:"All messages", mentions:"Mentions & keywords", mute:"Mute"};
        add(statusLabel("Current setting: " + (modes[rules.value] || (rules.value ? "Custom rule" : loading ? "Loading…" : "Unavailable"))));
        for (const [mode, title] of Object.entries(modes)) {
          const selected = mode === rules.value;
          add(Toggle.new("notifications-" + mode).pressed(selected).accessibility_label(title)
            .disabled(disabled).cursor_pointer().rounded(6).p(7).gap(4).items_center()
            .bg(selected ? c.selected : c.button).text_color(selected ? c.text : c.buttonText).focus(el => el.underline())
            .on_change((_, cx) => {
              if (!disabled && (!selected || (mode === "mute" && this.editor.retryMute)))
                this.run(cx, "roomNotifications", id, mode);
            })
            .when(selected, el => el.child(svg("shipped/icons/check.svg").w(16).h(16))).child(title));
        }
        rules.accountIndex = rows.count;
        add(accountButton("account-notification-settings", "Account notification settings", cx => this.openNotifications(cx))
          .disabled(disabled).track_focus(this.accountNotificationLink));
        rules.soundIndex = rows.count;
        add(accountButton("room-sound", "Notification sound", cx => {
          if (disabled) return;
          this.soundPage = {}; scroll.scroll_to_y(0); this.settingsBack.focus();
          this.readRoomNotifications(cx);
        }).disabled(disabled).track_focus(this.soundLink));
        add(accountButton("refresh-notifications", "Refresh", cx => this.readRoomNotifications(cx)).disabled(disabled));
      }
    } else if (this.timelinePage) {
      const page = this.timelinePage, id = this.editor?.id || "";
      if (page.revision !== s.roomStateRevision && !page.loading && !this.busy) {
        page.revision = s.roomStateRevision; page.loading = true;
        cx.spawn(async cx => {
          try { page.settings = await perform("roomTimelineSettings", id, "read", "", ""); }
          catch (e) { if (page === this.timelinePage) this.error = String(e); }
          finally { page.loading = false; cx.notify(); }
        });
      }
      if (this.preferences) content = preferenceSubpage("preferences-timeline");
      else content.child(button("back-timeline", "Back to General", cx => { this.timelinePage = null; cx.notify(); }))
        .child(button("back-chat", "Back to chat", () => closeSettings()));
      content.child(div().font_semibold().child("Timeline visibility"));
      if (!page.settings && !page.loading) content.child(button("retry", "Retry", cx => { page.revision = null; cx.notify(); }));
      if (page.settings) {
        // Regaining permission must not turn a personal edit into a shared one.
        if (page.scope === "shared" && !page.settings.canPublish) page.scope = "personal";
        const scope = page.scope;
        const descriptions = {
          personal:"These choices follow your account in this room.",
          shared:"Room defaults apply to everyone without an override.",
          roomDevice:"These choices apply in this room on this device. A device-wide override takes priority.",
          device:"These choices apply to every room on this device.",
        };
        content.child(label(descriptions[scope]));
        if (id) {
          for (const [level, title] of [["personal", "Edit my room overrides"], ["roomDevice", "Edit overrides for this room on this device"],
            ["shared", "Edit shared room defaults"]]) {
            if (level !== scope && (level !== "shared" || page.settings.canPublish)) {
              content.child(button(level, title, cx => { page.scope = level; cx.notify(); }));
            }
          }
        }
        for (const [key, name] of [["hideRedactions", "Removed messages"], ["hideJoinLeaves", "Joins and leaves"],
          ["hideDisplaynameChanges", "Display name changes"], ["hideAvatarChanges", "Profile picture changes"],
          ["hideReadReceipts", "Read receipts"], ["showChatEffects", "Chat effects"]]) {
          if (scope === "shared" && key === "hideReadReceipts") continue;
          const current = page.settings[scope][key];
          const effect = key === "showChatEffects";
          const shown = effect ? !s.reducedMotion && page.settings.effective[key] !== false : !page.settings.effective[key];
          content.child(label(`${name} · ${shown ? "visible" : "hidden"} in your timeline`))
            .child(h_flex().gap(5).children([[null, "Inherit"], [effect, "Show"], [!effect, "Hide"]].map(([value, title]) =>
              button(key + title, (current === value ? "✓ " : "") + title,
                cx => this.run(cx, "roomTimelineSettings", id, scope, key, value === null ? "" : String(value)))
                .disabled(!!this.busy || page.loading || current === value || effect && s.reducedMotion).accessibility_label(`${title}: ${name}`))));
        }
      }
    } else if (this.bridgePage) {
      roomTab = "Bridges";
      const page = this.bridgePage, scroll = this.roomTabs.body;
      if (page.revision !== s.roomStateRevision) {
        const revision = s.roomStateRevision;
        cx.spawn(async cx => {
          await page.read(revision, perform);
          if (this.bridgePage !== page || page.revision !== revision) return;
          if (page.updateFocus(cx) || (!page.error && this.bridgeRetry.is_focused())) {
            this.settingsBack.focus();
            scroll.scroll_to_y(0);
          }
          cx.notify();
        });
      }
      content = this.roomTabs.listPanel(this.busy);
      const add = this.roomTabs.bridgeRows(content, page);
      const action = (key, title, run) => makeButton(key, title, run, div().min_w(0).child(title)).disabled(!!this.busy);
      add(h_flex().flex_wrap().gap(8)
        .child(accountButton("back-general", "Back to General", cx => this.openRoomTab(cx, "General", true)))
        .child(accountButton("back-chat", t("Back to chat"), () => closeSettings())));
      add(div().font_semibold().child("Bridges"));
      add(action("learn-bridges", "About Matrix bridges", cx => cx.open_url("https://matrix.org/bridges/")));
      if (page.error) {
        add(statusLabel(page.error).text_color(c.criticalText));
        add(accountButton("retry-bridges", "Retry", cx => {
          if (page.loading) return;
          page.revision = null;
          page.error = null;
          this.settingsBack.focus(); scroll.scroll_to_y(0); cx.notify();
        }).track_focus(this.bridgeRetry));
      } else if (!page.cards) add(statusLabel("Reading bridge information…"));
      else if (!page.cards.length) add(statusLabel("No bridges advertise a connection in this room."));
      for (const card of page.cards || []) {
        const photo = card.avatar && thumbnail(card.avatar);
        add(h_flex().gap(12).items_center().mt(8)
          .when(!!photo, el => el.child(image(photo).w(48).h(48).flex_none()))
          .child(div().min_w(0).font_semibold().child(card.protocol)));
        for (const [role, name] of [["channel", "Channel"], ["network", "Network"], ["manager", "Manager"], ["creator", "Creator"]]) {
          const value = card[role];
          if (!value) continue;
          const title = name + ": " + (value.name ?? value);
          const target = card.focus[role];
          if (!target) { add(label(title)); continue; }
          add(action(role + "-" + card.key, title, cx => value.url ? cx.open_url(value.url) :
            this.run(cx, "showBridgeUser", value)), target);
        }
      }
    } else if (this.callPage && this.editor) {
      const id = this.editor.id, access = roomAccess(id);
      content.child(button("back-general", "Back to General", cx => { this.callPage = false; cx.notify(); }))
        .child(button("back-chat", "Back to chat", () => closeSettings()))
        .child(div().font_semibold().child("Voice & Video"));
      if (access?.elementCall != null) {
        const text = "Element Call: " + (access.elementCall ? "enabled" : "disabled");
        content.child(access.canChangeElementCall ? button("allow-calls", text,
          cx => this.run(cx, "roomAccess", id, "calls", String(!access.elementCall))) : label(text))
          .child(label(access.canChangeElementCall ? "Allow room members to participate in calls." : "Your role cannot change call permissions."));
      }
    } else if (this.pollsPage) {
      roomTab = "Polls";
      const page = this.pollsPage, room = this.editor.id, history = roomPollHistory(room);
      const scroll = this.roomTabs.body;
      content = this.roomTabs.listPanel(this.busy);
      const rows = this.roomTabs.rows(content), {add} = rows;
      const poll = this.pollDetail && history?.items.find(r => r.eventId === this.pollDetail.eventId);
      const back = () => {
        if (this.pollsPage !== page || !this.pollDetail) return;
        this.pollDetail = null;
        page.restore = true;
      };
      if (!poll && this.pollDetail) back();
      add(h_flex().flex_wrap().gap(8)
        .child(poll ? accountButton("back-polls", "Back to polls", cx => { back(); cx.notify(); }).track_focus(this.settingsBack)
          : accountButton("back-general", "Back to General", cx => this.openRoomTab(cx, "General", true)))
        .child(accountButton("back-chat", t("Back to chat"), () => closeSettings())));
      if (!history) {
        if (this.busy) add(statusLabel("Loading polls…"));
        else {
          add(statusLabel("Could not load polls").text_color(c.criticalText));
          add(button("retry-polls", "Retry", cx => this.run(cx, "openPollHistory", room)));
        }
      } else if (poll) {
        const results = poll.poll;
        add(label(poll.name || poll.sender));
        add(statusLabel(results.ended ? "Poll ended" : "Active poll"));
        const key = !results.ended && history.canVote ? poll.voteKey : null;
        if (this.pollDetail.key !== key) this.pollDetail = {eventId:poll.eventId, key};
        if (!key) {
          add(pollCard(poll, false, p, t));
        } else {
          this.pollAnswers(add, room, poll, history.votes[poll.eventId], button, statusLabel, t, c);
        }
        const view = "View poll in timeline";
        add(Button.new("show-poll").accessibility_label(view).justify_start().p(7)
          .text_color(c.link).cursor_pointer().hover(el => el.underline()).focus(el => el.bg(c.selected))
          .on_click(({modifiers}, cx) => this.run(cx,
            modifiers.control || modifiers.platform ? "pollPermalink" : "showPollInRoom", room, poll.eventId)).child(view));
      } else {
        const polls = history.items.filter(r => r.poll.ended === page.past);
        const category = page.past ? "past" : "active";
        const oldest = history.oldestStart;
        const days = oldest && Math.ceil((Date.now() - oldest) / 86400000);
        const period = history.atStart ? "in this room" : days > 0
          ? (days === 1 ? "for the past day" : `for the past ${days} days`) : "in loaded history";
        const open = (cx, row) => {
          page.row = row.eventId;
          page.offset = scroll.offset().y;
          this.pollDetail = {eventId:row.eventId};
          scroll.scroll_to_y(0);
          this.settingsBack.focus();
          cx.notify();
        };
        const filter = rows.count;
        add(h_flex().flex_wrap().gap(6).children(["Active polls", "Past polls"].map((name, index) =>
          button("poll-tab-" + index, (page.past === !!index ? "✓ " : "") + name, cx => {
            page.past = !!index;
            scroll.scroll_to_y(0);
            this.pollFilter.focus();
            cx.notify();
          }).when(page.past === !!index, el => el.track_focus(this.pollFilter)))));
        if (page.restore) {
          page.restore = false;
          // A live end or redaction can remove the opener from this category.
          const index = polls.findIndex(r => r.eventId === page.row);
          const target = index < 0 ? filter : rows.count + index;
          // Wait for the list's scroll range to replace the detail's.
          cx.timer.after(0, cx => {
            if (this.pollsPage !== page || this.pollDetail) return;
            scroll.scroll_to_y(index < 0 ? 0 : page.offset);
            scroll.scroll_to_item(target);
            (index < 0 ? this.pollFilter : this.pollRow).focus();
            cx.notify();
          });
        }
        if (!polls.length && !history.loading && !history.failed)
          add(statusLabel(`There are no ${category} polls ${period}`));
        for (const r of polls) {
          const row = r.poll.ended
            ? Button.new(r.eventId).accessibility_label(r.body).w_full().p(8).rounded(8).cursor_pointer()
              .bg(c.panel).border(2).border_color(c.panel).hover(el => el.bg(c.field)).focus(el => el.border_color(c.accent))
              .on_click((_, cx) => open(cx, r)).child(pollCard(r, false, p, t, {winnersOnly:true}).w_full())
            : button(r.eventId, r.body, cx => open(cx, r));
          add(row.when(page.row === r.eventId, el => el.track_focus(this.pollRow)));
        }
        if (history.loading) add(statusLabel("Loading polls…"));
        if (history.failed) add(statusLabel("Could not load polls").text_color(c.criticalText));
        if ((history.failed || !history.atStart) && !history.loading)
          add(button("earlier-polls", history.failed ? "Retry" : "Load more polls", cx => this.run(cx, "earlierPolls", room)));
      }
    } else if (this.versionPage) {
      const v = this.version;
      const rule = this.accessUpgrade;
      const command = this.upgradeCommand;
      const back = cx => {
        if (this.busy) return;
        this.accessUpgrade = null;
        this.openRoomTab(cx, rule ? "Security & Privacy" : "General", true);
      };
      if (!rule && !command) {
        roomTab = "Advanced";
        content = this.roomTabs.listPanel(this.busy);
      }
      let index = 0;
      const add = el => {
        const i = index++;
        content.child(el.flex_none().on_key_up(({key}, cx) => {
          if (key === "tab" && roomTab) { this.roomTabs.body.scroll_to_item(i); cx.notify(); }
        }));
      };
      const action = (id, title, click) => add(accountButton(id, title, click, div().min_w(0).child(title)));
      const title = command ? "Upgrade " + command.title : rule ? "Upgrade required for " + (rule === "knock" ? "Ask to join" : "Space members") : "Advanced";
      add(h_flex().flex_wrap().gap(8)
        .when(!command, el => el.child(accountButton("back-general", rule ? "Back to Security & Privacy" : "Back to General", back)))
        .child(accountButton("back-chat", "Back to chat", () => closeSettings())));
      add(div().role("heading").aria_level(2).accessibility_label(title).font_semibold().child(title));
      if (roomTab) {
        add(accountButton("version-refresh", "Refresh information", cx => this.readVersion(cx, "refresh"))
          .disabled(!!(this.busy || this.versionPage.loading || !roomSettings)));
        if (this.versionPage.loading) add(statusLabel(t("Working…")));
      }
      if (this.error || this.info) {
        inlineError = true;
        add(statusLabel(this.error || this.info).when(!!this.error, el => el.text_color(c.criticalText)));
      }
      if (v) {
        const paragraph = text => label(text).role("paragraph").accessibility_label(text);
        add(paragraph("Internal ID: " + v.id).truncate().tooltip(v.id));
        action("copy-id", "Copy ID", cx => cx.write_to_clipboard(v.id));
        add(paragraph("Room version: " + v.version));
        if (!v.federated) add(statusLabel("This room cannot federate with other homeservers."));
        if (v.predecessor) action("predecessor", "Open predecessor", cx => this.run(cx, "visitPredecessor", v.predecessor));
        const synced = roomSettings?.tombstone;
        if (v.successor && synced && synced.replacementRoom !== v.successor &&
            synced.replacementRoom !== this.versionPage.previousReplacement) {
          add(statusLabel("Room replacement changed."));
        } else if (v.successor) {
          action("replacement", "Open replacement", cx => this.run(cx, "roomVersion", v.id, "visit", v.successor));
          if (v.inviteError) add(label("Upgraded, but invitations could not be completed: " + v.inviteError));
          if (v.linkError) add(label("Upgraded, but some space links could not be updated: " + v.linkError));
          action("retry-links", "Update space links", cx => this.run(cx, "roomVersion", v.id, "relink", v.successor));
        } else if (v.recommended) {
          add(label((command ? "Requested version: " : "Recommended version: ") + v.target));
          if (this.confirmUpgrade) {
            add(label("This creates a new room. History stays here. Members must join the new room."));
            if (command?.creators.length) add(label("Additional creators: " + command.creators.join(", ")));
            if (this.fields?.reportEndpoint) action("report-upgrade", "Report a problem", cx => this.openReport(this.fields.reportEndpoint, cx));
            if (v.cannotRelink) add(label("You cannot update all parent spaces. Ask their administrators to link the replacement room."));
            if (v.offerInvites) action("invite-members", "Invite members to the replacement: " + (this.inviteAfterUpgrade ? "on" : "off"), cx => {
              this.inviteAfterUpgrade = !this.inviteAfterUpgrade; cx.notify();
            });
            action("confirm-upgrade", "Confirm upgrade to " + v.target, cx =>
              this.run(cx, "roomVersion", v.id, command ? "upgradeCommand" : rule ? "upgradeAccess" : "upgrade",
                rule || v.target, this.inviteAfterUpgrade, ...(command?.creators || [])));
            action("cancel-upgrade", "Cancel", command ? () => closeSettings() : rule ? back : cx => {
              this.confirmUpgrade = false; cx.notify();
            });
          } else if (roomTab && v.canUpgrade && !roomSettings?.tombstone) action("upgrade", "Upgrade", cx => {
            this.inviteAfterUpgrade = v.offerInvites; this.confirmUpgrade = true; cx.notify();
          });
        }
      }
    } else if (this.aliasPage && this.editor) {
      const a = this.aliases, id = this.editor.id, access = this.aliasAccess(id, s.guest);
      const canPublish = access?.canEditCanonicalAlias;
      if (!access || (!canPublish && !this.aliasCheck?.local)) this.aliasCheck = null;
      if (!access || (!canPublish && this.aliasRemoval?.action === "unlist")) this.aliasRemoval = null;
      const button = (key, title, action) => accountButton(key, title, cx => {
        this.aliasCheck = null;
        action(cx);
      });
      const change = (cx, action, address = "") => this.run(cx, "roomAddresses", id, action, address);
      const addressField = local => {
        const title = local ? "Enter local address" : "Alternative address";
        const suffix = s.user.slice(s.user.indexOf(":"));
        return v_flex().gap(3).child(label(title)).child(h_flex().items_center().child(label("#"))
          .child(Input.new(local ? this.address : this.alternativeAddress).accessibility_label(title)
            .flex_1().min_w(0).h(36).p(7).rounded(5).bg(c.field).text_color(c.text).disabled(!!this.busy))
          .when(local, row => row.child(label(suffix).max_w(210).truncate().tooltip(suffix))));
      };
      const remove = (action, alias) => {
        const local = action === "delete";
        const title = local ? "Delete local address" : "Unlist alternative";
        if (this.aliasRemoval?.action === action && this.aliasRemoval.alias === alias) {
          const confirm = local ? "Confirm deletion" : "Confirm unlisting";
          return h_flex().gap(5)
            .child(button("confirm-" + action, confirm, cx => change(cx, action, alias))
              .accessibility_label(confirm + ": " + alias))
            .child(button("cancel-" + action, "Cancel", cx => { this.aliasRemoval = null; cx.notify(); }));
        }
        return button(action + "-" + alias, title, cx => {
          this.aliasRemoval = {action, alias}; cx.notify();
        }).accessibility_label(title + ": " + alias);
      };
      content.child(button("back", this.accessPage ? "Back to Security & Privacy" : "Back to General", cx => {
        if (!this.busy) { this.aliasPage = false; this.error = ""; cx.notify(); }
      })).child(button("back-chat", "Back to chat", () => closeSettings()))
        .child(div().font_semibold().child("Room addresses"))
        .child(button("refresh-addresses", "Refresh addresses", cx => change(cx, "read", this.localAddressesOpen ? "" : "published")));
      inlineError = !!this.error;
      if (inlineError) content.child(statusLabel(this.error.replace(/^`account\.\w+`: /, "")).text_color(c.criticalText));
      if (this.aliasCheck) content.child(statusLabel("Checking room address…"));
      if (!access) content.child(statusLabel("Address editing is unavailable."));
      else if (a) {
        content.child(statusLabel("Main address: " + (a.main || "None")))
          .when(a.main && canPublish, el => el.child(button("clear-main", "Clear main address", cx => change(cx, "clear", a.main))
            .accessibility_label("Clear main address: " + a.main)))
          .when(canPublish, el => el.child(addressField(false))
            .child(accountButton("publish-alias", "Add alternative", cx => this.addAddress(cx, false)).disabled(!!this.busy || !!this.aliasCheck)));
        const known = new Set([...a.alternatives, ...(canPublish && a.local ? a.local : [])]);
        for (const alias of known) {
          const alternative = a.alternatives.includes(alias);
          content.child(alternative ? statusLabel(alias + " · alternative") : label(alias))
            .child(h_flex().gap(5).flex_wrap()
              .when(canPublish && a.main !== alias, el => el.child(button("main-" + alias, "Set as main", cx => change(cx, "main", alias))
                .accessibility_label("Set as main: " + alias)))
              .when(canPublish && alternative, el => el.child(remove("unlist", alias))));
        }
        content.child(button("toggle-local", this.localAddressesOpen ? "Hide local addresses" : "Show local addresses", cx => {
          if (this.busy) return;
          this.localAddressesOpen = !this.localAddressesOpen; this.aliasRemoval = null;
          if (this.localAddressesOpen && !a.local) change(cx, "read");
          else cx.notify();
        }));
        if (this.localAddressesOpen) {
          content.child(addressField(true))
            .child(accountButton("new-local", "Create local address", cx => this.addAddress(cx, true)).disabled(!!this.busy || !!this.aliasCheck))
            .when(a.localError, el => el.child(statusLabel("Could not load local addresses: " + a.localError)));
          for (const alias of a.local || []) content.child(label(alias)).child(remove("delete", alias));
        }
      }
    } else if (this.directoryPage && this.editor) {
      const id = this.editor.id, access = roomAccess(id), entry = this.directoryEntry;
      const available = !this.accessPage || offersDirectory(access, this.fields.space);
      const canEdit = available && !s.guest && access?.canEditCanonicalAlias;
      content.child(accountButton("back", this.accessPage ? "Back to Security & Privacy" : "Back to General", cx => {
        this.directoryPage = false; this.error = ""; cx.notify();
      })).child(button("back-chat", "Back to chat", () => closeSettings()))
        .child(div().font_semibold().child("Room directory"));
      if (entry) {
        content.child(statusLabel(entry.published ? "Listed in the public directory" : "Not listed in the public directory"));
        if (!canEdit) {
          entry.confirm = false;
          content.child(statusLabel(!available ? "This access rule no longer offers directory settings."
            : "You need permission to change the main address to edit this listing."));
        } else if (entry.confirm) {
          content.child(label(`Remove this ${this.fields.space ? "space" : "room"} from the public directory?`))
            .child(accountButton("confirm-unlist", "Confirm unlisting", cx => {
              entry.confirm = false;
              this.run(cx, "directoryVisibility", id, false);
            }))
            .child(accountButton("cancel-unlist", "Cancel", cx => { entry.confirm = false; cx.notify(); }));
        } else if (entry.published) {
          content.child(accountButton("unpublish", "Unpublish", cx => { entry.confirm = true; this.error = ""; cx.notify(); }));
        } else if (access.join === "invite") {
          content.child(statusLabel("Invite-only rooms cannot be published."));
        } else {
          content.child(accountButton("publish", "Publish", cx => this.run(cx, "directoryVisibility", id, true)));
        }
      }
      if (!entry?.confirm) content.child(accountButton("refresh", "Refresh listing", cx => this.run(cx, "directoryVisibility", id)));
    } else if (this.accessPage && this.editor) {
      const id = this.editor.id, space = this.fields.space, access = roomSettings;
      if (space || access?.join !== "public") this.addressCheck = null;
      else if (this.addressCheck?.room !== id) {
        const check = this.addressCheck = {room:id};
        cx.spawn(async cx => {
          try { check.missing = !(await hasLocalAddress(id)); }
          catch { check.error = true; }
          if (this.addressCheck === check) cx.notify();
        });
      }
      const set = (cx, key, value) => this.run(cx, "roomAccess", id, key, String(value));
      const upgrade = (rule, title) => button("upgrade-" + rule, title + " (upgrade required)", cx => {
        if (this.busy) return;
        this.version = null; this.accessUpgrade = rule; this.versionPage = true;
        this.run(cx, "roomVersion", id, "reviewAccess", rule);
      });
      const option = (key, value, title, selected, editable) => {
        const text = (selected ? "✓ " : "") + title;
        if (!editable || selected) return key === "history" ? statusLabel(text) : label(text);
        return button(key + "-" + value, text, cx => {
          if (this.busy) return;
          if (key === "join" && value === "public" && !space && access.encrypted !== false) {
            this.confirmPublic = true; cx.notify(); return;
          }
          set(cx, key, value);
        });
      };
      // A room that became public needs its own warning before final consent.
      const canEncrypt = current => current?.encrypted === false && current.canEnableEncryption;
      const review = this.confirmEncryption;
      const stillValid = current => canEncrypt(current) && current.join === review.join;
      if (review && !stillValid(access)) this.confirmEncryption = null;
      if (!this.newRoom && !this.confirmEncryption && !this.confirmPublic && !this.allowed) {
        roomTab = "Security & Privacy";
        content = this.roomTabs.panel(this.busy);
      }
      content.child(h_flex().flex_wrap().gap(8)
        .child(accountButton("back-general", "Back to General", cx => {
          if (this.busy) return;
          this.newRoom = null; this.confirmPublic = false; this.confirmEncryption = null;
          this.openRoomTab(cx, "General", true);
        }))
        .child(accountButton("back-chat", "Back to chat", () => closeSettings())))
        .child(div().font_semibold().child(t("Security & Privacy")));
      if (!access) content.child(label("You are no longer in this room."));
      else if (this.newRoom) {
        const draft = this.newRoom;
        const isPublic = draft.join === "public";
        const policy = s.roomCreation[isPublic ? "public" : "private"];
        const encrypted = isPublic || policy.locked ? policy.enabled : draft.encrypted;
        const create = cx => this.createRoom(cx, draft, encrypted);
        const cancel = cx => { if (!this.busy) { this.newRoom = null; this.error = ""; cx.notify(); } };
        const suffix = s.user.slice(s.user.indexOf(":"));
        const visibility = (join, title) => {
          const selected = draft.join === join;
          return Toggle.new("new-room-" + join).pressed(selected).accessibility_label(title)
            .disabled(!!this.busy).cursor_pointer().rounded(6).p(7).gap(4).items_center()
            .bg(selected ? c.selected : c.field).text_color(c.text).focus(el => el.underline())
            .on_change((_, cx) => {
              if (this.busy || draft.join === join) return;
              draft.join = join; this.roomEdited(cx);
            })
            .when(selected, el => el.child(svg("shipped/icons/check.svg").w(16).h(16))).child(title);
        };
        const checkbox = (key, title, help = "") => Checkbox.new("new-room-" + key)
          .checked(draft[key]).accessibility_label(title, help)
          .disabled(!!this.busy).cursor_pointer().flex().items_center().gap(8).p(6).rounded(6)
          .hover(row => row.bg(c.field)).focus(row => row.bg(c.selected))
          .on_change((value, cx) => {
            if (!this.busy) { draft[key] = value; this.roomEdited(cx); }
          })
          .child(div().w(18).h(18).flex_none().rounded(4).border(1).border_color(c.muted)
            .when(draft[key], box => box.child(svg("shipped/icons/check.svg").size_full())))
          .child(v_flex().flex_1().min_w(0).gap(2).child(title).when(!!help, el => el.child(label(help))));
        inlineError = !!this.error;
        content.key_context("ChatrixCreateRoom")
          .on_action("create-room", (_, cx) => create(cx))
          .on_action("cancel-create-room", (_, cx) => cancel(cx))
          .child(div().font_semibold().child("Create a new room"))
          .child(field("Name of the new room", draft.name, !!this.busy))
          .child(field("Topic (optional)", draft.topic, !!this.busy))
          .child(statusLabel(draft.canKnock == null ? "Checking room visibility…" : "Room visibility"))
          .child(p.allowPublicRooms || draft.canKnock ? h_flex().flex_wrap().gap(5)
            .child(visibility("invite", "Private"))
            .when(!!draft.canKnock, row => row.child(visibility("knock", "Ask to join")))
            .when(p.allowPublicRooms, row => row.child(visibility("public", "Public and listed"))) : label("Private"))
          .when(draft.join === "knock", el => el
            .child(label("Anyone can request to join. An admin or moderator must approve each request."))
            .child(checkbox("listKnock", "Make this room visible in the public room directory.")))
          .when(isPublic, el => el.child(v_flex().gap(3).child(label("Room address"))
            .child(h_flex().items_center().gap(5).child(label("#"))
              .child(Input.new(draft.address).accessibility_label("Room address on " + suffix.slice(1))
                .flex_1().min_w(0).h(36).p(7).rounded(5).bg(c.field).text_color(c.text).disabled(!!this.busy))
              .child(label(suffix).max_w(210).truncate().tooltip(suffix)))))
          .child(policy.locked ? statusLabel(encrypted ? "Encryption required by server" : "Encryption disabled by server")
            : isPublic ? statusLabel("Encryption: off")
            : button("new-room-encryption", encrypted ? "Encryption: on" : "Encryption: off", cx => {
            if (!this.busy) { draft.encrypted = !encrypted; this.roomEdited(cx); }
          }).disabled(!!this.busy))
          .when(s.advancedSettings, el => el
            .child(button("new-room-advanced", draft.advanced ? "Hide advanced" : "Show advanced", cx => {
              if (!this.busy) { draft.advanced = !draft.advanced; cx.notify(); }
            }).disabled(!!this.busy))
            .when(draft.advanced, row => row.child(checkbox("blockRemote",
              `Block anyone not part of ${suffix.slice(1)} from ever joining this room.`,
              s.defaultFederate
                ? "You might enable this if the room will only be used for collaborating with internal teams on your homeserver. This cannot be changed later."
                : "You might disable this if the room will be used for collaborating with external teams who have their own homeserver. This cannot be changed later."))))
          .when(!!draft.check, el => el.child(statusLabel("Checking room address…")))
          .when(inlineError, el => el.child(statusLabel(this.error.replace(/^`account\.\w+`: /, "")).text_color(c.criticalText)))
          .child(h_flex().gap(8)
            .child(button("create-room", "Create room", create).flex_1().disabled(!!this.busy || !!draft.check))
            .child(button("cancel-create", "Cancel", cancel).flex_1().disabled(!!this.busy)));
      }
      else if (this.confirmEncryption) {
        const publicRoom = review.warnPublic;
        content.child(label(publicRoom ? "Anyone can join this public room and receive keys for new messages."
          : "Encryption is permanent. Earlier messages will stay unencrypted."))
          .when(!publicRoom, el => el.child(button("encryption-help", "Learn about encryption",
            cx => cx.open_url(this.fields.encryptionHelp))))
          .when(publicRoom, el => el.child(button("create-private", "Create a private room instead", cx => this.startRoom(cx, false, true))))
          .child(button("confirm-encryption", publicRoom ? "Continue" : "Confirm encryption", cx => {
            if (this.busy || this.confirmEncryption !== review) return;
            if (!stillValid(roomAccess(id))) { this.confirmEncryption = null; cx.notify(); return; }
            if (publicRoom) { this.confirmEncryption = {...review, warnPublic:false}; cx.notify(); }
            else set(cx, "encryption", review.join === "public" ? "enablePublic" : "enable");
          }))
          .child(button("cancel-encryption", "Cancel", cx => { if (!this.busy) { this.confirmEncryption = null; cx.notify(); } }));
      } else if (this.allowed) {
        const cancel = cx => {
          if (this.busy) return;
          this.allowed = null; this.error = ""; cx.notify();
        };
        const confirm = cx => {
          const current = roomAccess(id);
          if (this.busy || !current?.canJoinRule) return;
          const selected = this.allowed.selected;
          if (!selected.size && current.join === "invite") return cancel(cx);
          if (selected.size && current.join === "restricted" && selected.size === current.allowedSpaces.length &&
              current.allowedSpaces.every(id => selected.has(id))) return cancel(cx);
          set(cx, "restricted", JSON.stringify([...selected]));
        };
        return this.allowed.render(this.fields.name, p, button, statusLabel, {
          busy:!!this.busy, error:this.error, cancel, confirm:access.canJoinRule ? confirm : null,
        });
      } else if (this.confirmPublic) content.child(label("Anyone will be able to join this encrypted room."))
        .child(button("create-public", "Create a public room instead", cx => this.startRoom(cx, p.allowPublicRooms, false)))
        .child(button("confirm-public", "Make public", cx => { this.confirmPublic = false; set(cx, "join", "public"); }))
        .child(button("cancel", "Cancel", cx => { this.confirmPublic = false; cx.notify(); }));
      else {
        const join = access.join === "restricted" && !access.allowedSpaces.length ? "invite" : access.join;
        const accessCheckbox = (key, title, help, checked, editable, change = on => on) => {
          const disabled = !editable || !!this.busy;
          const color = disabled ? c.awayIcon : checked ? c.brand : c.secondaryIcon;
          return Checkbox.new(key).checked(checked).disabled(disabled).accessibility_label(title, help)
            .flex().items_center().gap(10).p(6).rounded(6).text_color(disabled ? c.muted : c.text)
            .when(!disabled, el => el.cursor_pointer().hover(row => row.bg(c.field)).focus(row => row.bg(c.selected)))
            .on_change((value, cx) => { if (!disabled && !this.busy) set(cx, key, change(value)); })
            .child(div().w(20).h(20).flex_none().rounded(4).border(1).border_color(color)
              .when(checked, box => box.bg(color).text_color(c.background).child(svg("shipped/icons/check.svg").w(18).h(18))))
            .child(v_flex().flex_1().min_w(0).gap(2).child(title).child(label(help)));
        };
        content.when(!space, el => el.child(canEncrypt(access)
          ? button("enable-encryption", "Enable encryption", cx => {
            if (this.busy) return;
            this.error = "";
            this.confirmEncryption = {join:access.join, warnPublic:access.join === "public"}; cx.notify();
          }).disabled(!!this.busy) : label(access.encrypted === null ? "Checking encryption status…" : access.encrypted ? "Encryption enabled" :
            access.encryptionForceDisabled ? "Your server requires encryption to stay disabled." : "Encryption disabled")))
          .when(!space && access.encrypted, el => {
            const choice = this.fields.trustedRecipientOverride;
            el.when(access.stateEncrypted, row => row.child(label("✓ State encryption enabled")));
            if (!s.scopedSettings["UIFeature.advancedEncryption"].effective || s.guest) return el;
            return el.child(label("Encrypted message recipients in this room on this device"))
              .child(option("recipients", "inherit", `Use device setting (${s.blacklistUnverifiedDevices ? "verified devices only" : "all devices"})`, choice == null, true))
              .child(option("recipients", "verified", "Verified devices only", choice === true, true))
              .child(option("recipients", "all", "Allow unverified devices", choice === false, true));
          })
          .child(statusLabel("Who can join · " + join))
          .when(!space && access.join === "public", el => el
            .when(access.history === "world_readable", d => d.child(label("Making this room private also restricts who can read new messages.")))
            .when(this.addressCheck?.missing == null && !this.addressCheck?.error, d => d.child(statusLabel("Checking room addresses…")))
            .when(!!this.addressCheck?.missing, d => d.child(label("This public room has no local address."))
              .child(button("add-room-address", "Add a room address", cx => this.openAliases(cx))))
            .when(!!this.addressCheck?.error, d => d.child(button("retry-addresses", "Could not check room addresses. Retry", cx => {
              this.addressCheck = null; cx.notify();
            }))))
          .child(option("join", "invite", "Invitation only", join === "invite", access.canJoinRule))
          .child(option("join", "public", "Anyone can join", access.join === "public", access.canJoinRule))
          .when(access.restrictedUpgrade && access.join !== "restricted", el => el.child(upgrade("restricted", "Space members")))
          .when(access.knockUpgrade, el => el.child(upgrade("knock", "Ask to join")))
          .when(access.restrictedSupported || access.join === "restricted", el => {
            const restricted = join === "restricted";
            if (restricted) el.child(label("✓ Space members"))
              .child(label("Anyone in authorised spaces can join without an invitation."));
            if (access.canJoinRule) el.child(button("allow-spaces", restricted ? "Manage spaces" : "Space members", cx => {
              this.error = "";
              this.allowed = new ManageSpaces(id, s.space, access.allowedSpaces, space);
              cx.notify();
            }).disabled(!!this.busy));
            else if (!restricted) el.child(label("Space members"));
            if (restricted) el.child(authorisedSpaces(id, access.allowedSpaces, c, statusLabel));
            return el;
          })
          .when(access.knockSupported, el => el.child(option("join", "knock", "Ask to join", access.join === "knock", access.canJoinRule)))
          .when(offersDirectory(access, space), el => {
            if (!space || s.spaceListingSupported) return el.child(button("directory", "Room directory", cx => this.openDirectory(cx)));
            return s.spaceListingSupported === false ? el.child(statusLabel("Your server does not support listing spaces.")) : el;
          })
          .when(access.join === "public", el => el.child(button("advanced", this.advancedAccess ? "Hide advanced" : "Show advanced",
            cx => { this.advancedAccess = !this.advancedAccess; cx.notify(); }))
            .when(this.advancedAccess, d => d.child(accessCheckbox("guests", "Enable guest access", access.canGuests
              ? `Guests can join this ${space ? "space" : "room"} without an account.`
              : "You do not have permission to change guest access.", access.guests, access.canGuests))));
        if (space) {
          content.child(accessCheckbox("history", "Preview space", access.canHistory
            ? "Let people preview this space before joining.\nRecommended for public spaces."
            : "You do not have permission to change history visibility.",
            access.history === "world_readable", access.canHistory, on => on ? "world_readable" : "shared"))
            .when(access.join === "public", el => el.child(button("addresses", "Room addresses", cx => this.openAliases(cx))));
        } else if (s.roomHistorySettings) {
          content.child(label("Who can read history · " + access.history));
          const sinceInvited = access.history === "invited" || access.history === "joined";
          if (access.join !== "public" || access.encrypted || sinceInvited) {
            content.child(option("history", "invited", "Members since invited", sinceInvited, access.canHistory));
          }
          content.child(option("history", "shared", "All members", access.history === "shared", access.canHistory))
            .when(access.history === "world_readable" || (access.join === "public" && access.encrypted === false),
              el => el.child(option("history", "world_readable", "Anyone, including guests", access.history === "world_readable", access.canHistory)))
            .child(button("history-help", "Learn about history sharing",
              cx => cx.open_url("https://element.io/en/help#e2ee-history-sharing")));
        }
      }
    } else if (this.editor) {
      const f = this.fields, current = f.avatar && thumbnail(f.avatar);
      const preview = this.draft && thumbnail(this.draft);
      const roomProfile = this.editor.target === "room";
      const canAvatar = roomProfile ? !s.guest && !!roomAccess(this.editor.id)?.canEditAvatar
        : f.canAvatar && (this.editor.target !== "account" || s.canChangeAvatar);
      const blockedPicture = roomProfile && this.draft !== null && !canAvatar;
      const changes = roomProfile ? this.profileChanges() : [];
      const blockedText = changes.some(([key]) => (key === "name" && !f.canName) || (key === "topic" && !f.canTopic));
      const lockedProfile = this.editor.target === "account" && (!f.canName || !canAvatar);
      const restriction = f.capabilitiesUnavailable ? t("Could not check permissions. Reopen My profile to try again.")
        : f.manageAccount ? t("Your account provider manages some profile details.")
        : t("Your homeserver limits which profile details you can change.");
      const canRemovePicture = this.draft === null ? !!f.avatar : roomProfile && !!this.draft;
      const picture = child => f.space && canAvatar
        ? Button.new("space-picture").w(72).h(72).flex_none().cursor_pointer()
          .accessibility_label(t("Change space picture")).disabled(!!this.busy)
          .focus(el => el.border(2).border_color(c.accent))
          .on_click((_, cx) => this.choose(cx)).child(child)
        : child;
      const choosePicture = () => button("choose-avatar", "Choose picture", cx => this.choose(cx)).disabled(!!this.busy);
      const removePicture = () => button("remove-avatar", "Remove picture", cx => {
        if (this.busy) return;
        if (roomProfile) { this.draft = f.avatar ? "" : null; this.error = ""; this.info = ""; cx.notify(); }
        else if (!this.draft) this.update(cx, ["avatar", ""]);
      }).disabled(!!this.busy);
      const roomPicture = el => {
        const source = this.draft === null ? current : preview;
        const fallback = s.roomAvatarFallback;
        const row = h_flex().gap(12).items_center();
        if (source) row.child(picture(image(source).w(72).h(72).flex_none()));
        else if (fallback) {
          const title = f.space ? "Space picture placeholder" : "Room picture placeholder";
          row.child(picture(div().flex().flex_none().w(72).h(72).items_center().justify_center()
            .rounded(f.space ? 18 : 36).bg(fallback.background).text_color(fallback.foreground)
            .font_bold().text_size(41).child(fallback.initial).role("image")
            .accessibility_label(`${title}: ${fallback.initial}`)));
        }
        return el.child(row.child(v_flex().flex_1().min_w(0).gap(5)
          .when(!!preview, d => d.child(label("New picture preview")))
          .when(canAvatar, d => d.child(h_flex().flex_wrap().gap(6).child(choosePicture())
            .when(canRemovePicture, actions => actions.child(removePicture()))))));
      };
      inlineError = !this.busy && !!this.error;
      if (roomProfile) {
        this.refreshProfile(cx, s.roomStateRevision);
        roomTab = "General";
        content = v_flex().flex_none().gap(8);
      }
      const roomField = (title, input, editable) => {
        if (editable && !this.busy) return field(title, input);
        const text = input.value() || t("Not set");
        return v_flex().gap(3).child(label(title)).child(div().min_h(36).p(7).rounded(5).bg(c.field)
          .text_color(c.muted).child(text).role("status").accessibility_label(title + ": " + text));
      };
      const topicAndSave = form => {
        form.child(roomField(f.space ? "Description" : "Room Topic", this.topic, f.canTopic));
        const feedback = !this.busy && (inlineError || blockedPicture || blockedText)
          && `${this.error}:${blockedPicture}:${blockedText}`;
        const actions = (changes.length || inlineError) && v_flex().flex_none().gap(8)
          .when(inlineError, el => el.child(statusLabel(this.error).text_color(c.criticalText)))
          .when(blockedPicture, el => el.child(statusLabel(t("You no longer have permission to change this picture."))))
          .when(blockedText, el => el.child(statusLabel("You no longer have permission to save this text.")))
          .when(changes.length > 0, el => el.child(h_flex().gap(6)
            .child(button("save-profile", "Save changes", cx => this.update(cx, ...changes)).disabled(!!this.busy || blockedPicture || blockedText))
            .child(button("cancel-profile", "Cancel", cx => {
              if (this.busy) return;
              this.roomName.set_value(f.name); this.topic.set_value(f.topic);
              this.draft = null; this.info = ""; this.error = ""; cx.notify();
            }).disabled(!!this.busy))));
        return this.roomTabs.profilePanel(this.editor, this.busy || this.editor.savingMedia, form, actions, feedback);
      };
      const navigation = roomProfile ? h_flex().flex_wrap().gap(8) : content;
      const backButton = roomProfile ? accountButton : button;
      navigation.child(backButton("back-settings", "Back to settings", cx => {
        if (this.busy) return;
        this.editor = null; this.draft = null; this.error = ""; this.info = "";
        if (roomProfile) this.settingsBack.focus();
        cx.notify();
      })).when(roomProfile || s.avatarSettings, el => el.child(backButton("back-chat",
         s.avatarSettings && !s.room ? "Back to Home" : "Back to chat", () => closeSettings())));
      if (roomProfile) content.child(navigation);
      content = content.child(div().font_semibold().child(roomProfile ? t("General") : this.editor.title))
         .when(lockedProfile, el => el.child(label(restriction).role("status").accessibility_label(restriction)))
         .when(this.editor.topicFirst, topicAndSave)
         .when(roomProfile && !f.space, el => el.child(h_flex().flex_wrap().gap(5)
           .child(accountButton("timeline-visibility", "Timeline visibility", cx => {
             this.timelinePage = {scope:"personal", settings:null, revision:null}; cx.notify();
           }))
           .child(accountButton("directory", "Room directory", cx => this.openDirectory(cx)))
           .child(accountButton("addresses", "Room addresses", cx => this.openAliases(cx)))))
         .child(roomProfile ? label(this.editor.id).truncate().tooltip(this.editor.id)
           .role("paragraph").accessibility_label(this.editor.id)
           : h_flex().gap(8).items_center().child(label(this.editor.id || s.user))
           .when(this.editor.target === "account", el => el.child(button("copy-username", "Copy username",
             cx => cx.write_to_clipboard(s.user)).py(0))))
         .when(!!f.manageAccount, el => el.child(button("manage-account", "Manage account", cx => cx.open_url(f.manageAccount))))
         .when(roomProfile && !f.space, el => el.child(roomPreviewControls()))
         .when(this.editor.target === "room" && !f.space && s.urlPreviews.available && s.urlPreviews.supported !== false, el => {
           const id = this.editor.id, value = s.urlPreviews.roomOverride ?? s.urlPreviews.enabled;
           return el.child(button("room-link-previews", "Link previews in this room on this device: " + (value ? "on" : "off"),
             cx => this.run(cx, "roomUrlPreviews", id, !value)))
             .when(s.urlPreviews.roomOverride == null, d => d.child(label("Using your link preview preference")))
             .when(s.urlPreviews.roomOverride != null, d => d.child(button("reset-room-link-previews", "Use my link preview preference",
               cx => this.run(cx, "roomUrlPreviews", id))));
         })
          .when(roomProfile, roomPicture)
          .when(!roomProfile && !!current, el => el.child(image(current).w(72).h(72)))
          .when(!roomProfile && !!preview, el => el.child(label("New picture preview")).child(image(preview).w(72).h(72)))
          .when(!!s.avatarUpload, el => el.child(label(`Uploading ${s.avatarUpload[0]} of ${s.avatarUpload[1]} bytes`)))
         .when(!roomProfile && canAvatar, el => el.child(choosePicture()))
        .when(!roomProfile && !!this.draft, row => row.child(h_flex().flex_wrap().gap(6)
              .when(canAvatar, d => d.child(button("publish-avatar", "Save picture", cx => {
                if (this.draft) this.update(cx, ["avatar", this.draft]);
              }).disabled(!!this.busy)))
              .child(button("cancel-avatar", "Cancel picture change", cx => {
                if (this.busy) return;
                this.draft = null; this.error = ""; this.info = ""; cx.notify();
              }).disabled(!!this.busy))))
         .when(!roomProfile && canAvatar && canRemovePicture, row => row.child(removePicture()))
         .when(!roomProfile && inlineError, el => el.child(statusLabel(this.error)))
         .when(roomProfile, el => el.child(roomField(f.space ? "Name" : "Room Name", this.roomName, f.canName)))
         .when(!roomProfile && f.canName, el => el.child(field("Display name", this.displayName, !!this.busy))
           .when(this.editor.target === "account" && this.displayName.value() !== (f.name || ""), d => d.child(h_flex().gap(6)
             .child(button("save-name", "Save name", cx => this.saveDisplayName(cx))
               .disabled(!!this.busy || this.changedDisplayName() === null))
             .child(button("cancel-name", "Cancel name change", cx => {
               this.displayName.set_value(f.name || ""); this.info = ""; this.error = ""; cx.notify();
             }).disabled(!!this.busy))))
           .when(this.editor.target === "member", d => d.child(button("save-name", "Save name", cx => this.update(cx, ["name", this.displayName.value()])))))
         .when(!f.canName && lockedProfile, el => {
           const name = t("Display name") + ": " + (f.name || t("Not set"));
           return el.child(label(name).role("status").accessibility_label(name));
         })
         .when(roomProfile && !this.editor.topicFirst, topicAndSave)
        .when(this.editor.target === "room", el => el.child(button("leave", f.space ? "Leave space" : "Leave room",
          cx => this.run(cx, "leaveOptions", this.editor.id))))
        .when(f.showIdentifiers && s.thirdPartyId, el => el.child(h_flex().gap(6)
          .children([["emailAddresses", "Email addresses"], ["phoneNumbers", "Phone numbers"]].map(([page, title]) =>
            button(page, title, cx => {
              if (!this.busy) { this.identifierPage = page; this.identifiers = null; this.run(cx, page, "list"); }
            })))))
        .when(f.canChangePassword, el => el.child(button("change-password", t("Change password"), cx => {
          if (this.busy) return;
          this.passwordPage = true; this.error = ""; this.info = "";
          this.password.focus(); cx.notify();
        }).disabled(!!this.busy)))
        .when(this.editor.target === "account" && s.allowDeactivation && !f.manageAccount && !f.capabilitiesUnavailable, el =>
          el.child(button("deactivate-account", "Deactivate account", cx => {
            if (!this.busy) { this.deactivation = {}; this.erase = false; this.error = ""; this.info = ""; cx.notify(); }
          })))
        .when(this.editor.target === "account", el => el.child(signOut()));
    } else if (this.encryption && this.recoveryKey) {
      const back = cx => {
        if (!this.confirmRecoveryKey) return this.finishEncryptionStep(cx);
        this.key.set_value(""); this.password.set_value(""); this.error = "";
        this.confirmRecoveryKey = false;
        cx.notify();
      };
      content.child(button("back-key", "Back", back))
        .child(div().font_semibold().child(this.confirmRecoveryKey ? "Confirm recovery key" : "Save recovery key"));
      if (this.confirmRecoveryKey) {
        content.child(field("Enter the key you saved", this.key, !!this.busy))
          .when(this.rotate && !!this.encryption.status?.offlineDevice, el => el.child(field("Current recovery key", this.password, !!this.busy)))
          .when(!this.rotate, el => el.child(field("Account password", this.password, !!this.busy)))
          .child(button("confirm-key", "Use saved key", cx => this.run(cx, this.rotate ? "changeRecoveryKey" : "enableRecovery", this.key.value(), this.password.value())));
      } else {
        content.child(label(this.rotate ? "Save the new key. Your current key still works until you confirm the replacement." : "Save this recovery key somewhere private."))
          .child(div().child(this.recoveryKey))
          .child(button("copy-key", "Copy recovery key", cx => cx.write_to_clipboard(this.recoveryKey)))
          .child(button("continue-key", "Continue", cx => { this.confirmRecoveryKey = true; this.key.focus(); cx.notify(); }));
      }
      content.child(button("cancel-key", "Cancel", cx => this.finishEncryptionStep(cx)));
    } else if (this.encryption && this.confirmRecipientChange) {
      content.child(div().font_semibold().child("Change encrypted message recipients?"))
        .child(label(s.blacklistUnverifiedDevices
          ? "Unverified devices will be able to read new encrypted messages from this device."
          : "Only verified devices will be able to read new encrypted messages from this device."))
        .child(label("Chatrix will restart in the same room with your saved draft."))
        .child(button("apply-recipients", "Apply and restart", cx => this.run(cx, "trustedRecipientsOnly", !s.blacklistUnverifiedDevices)))
        .child(button("cancel-recipients", "Cancel", cx => this.finishEncryptionStep(cx)));
    } else if (this.encryption && (this.identityWarning || this.resetChallenge)) {
      const challenge = this.resetChallenge;
      const warning = {
        compromised: "If someone has your recovery key, reset your identity and secure your account.",
        forgot: "Try another verified session before resetting a forgotten recovery key.",
        failed: "If you cannot recover your keys, you can start again with a new identity.",
        unverified: "If none of your sessions can verify you, you can start again with a new identity.",
      };
      content.child(div().font_semibold().child(challenge ? "Authenticate your identity reset" : "Reset cryptographic identity?"));
      if (challenge) {
        content.child(label("The old backup has been removed. Finish authentication to publish your new identity."))
          .when(challenge.password, el => el.child(field("Account password", this.password, !!this.busy)))
          .when(!!challenge.url, el => el.child(button("approve-reset", "Open authentication page", cx => cx.open_url(challenge.url))))
          .child(button("finish-identity", "Finish identity reset", cx => this.run(cx, "resetIdentity", this.password.value())));
      } else {
        content.child(label(warning[this.identityWarning]))
          .child(label("Continuing deletes your server key backup and offline device before the homeserver asks for authentication. Keep this window open until the reset finishes."))
          .child(label("Your current session keeps its messages. New devices will lose access to old history unless you export the room keys first. Contacts and other sessions will need to verify you again."))
          .child(button("continue-identity", "Continue with reset", cx => this.run(cx, "resetIdentity")))
          .child(button("cancel-identity", "Cancel", cx => {
            if (!this.verifySession && !this.recovering) return this.finishEncryptionStep(cx);
            this.identityWarning = null; this.error = "";
            if (this.recovering) this.key.focus();
            cx.notify();
          }));
      }
    } else if (this.encryption && this.verifySession) {
      content.child(button("back-encryption", t("Back to Encryption"), cx => this.finishEncryptionStep(cx)))
        .child(pairing()).child(button("unable-to-verify", t("I can't verify this session"), cx => {
          this.identityWarning = "unverified"; cx.notify();
        }));
    } else if (this.encryption && this.deleteStorage) {
      const cancel = cx => this.finishEncryptionStep(cx);
      content.child(button("back-storage", "Back to Encryption", cancel))
        .child(div().font_semibold().child("Delete key storage?"))
        .child(label("This removes the active backup, offline device and recovery secrets from your homeserver. New devices will no longer recover your messages with the old recovery key. Your current device keeps its room keys."))
        .child(button("delete-storage", "Confirm deletion", cx => this.run(cx, "keyStorage", false)))
        .child(button("cancel-storage", "Cancel", cancel));
    } else if (this.encryption && this.recovering) {
      inlineError = !!this.error;
      content.child(button("back-recovery", t("Back to Encryption"), cx => this.finishEncryptionStep(cx)))
        .child(field("Recover from an existing backup", this.key, !!this.busy))
        .when(inlineError, el => el.child(statusLabel(this.error).text_color(c.criticalText)))
        .child(button("recover", "Recover keys", cx => this.run(cx, "recover", this.key.value()))
          .disabled(!!this.busy || !this.key.value().trim()))
        .when(this.recoveryFailed, el => el.child(button("unable-to-recover", "I can't recover my keys", cx => {
          this.identityWarning = "failed"; this.key.set_value(""); this.error = ""; cx.notify();
        })));
    } else if (this.encryption) {
      settingsTab = "Encryption";
      const {from, status} = this.encryption;
      const locked = this.settingsNavigationLocked();
      const back = from === "Sessions" ? "Back to sessions" : from === "Security & Privacy" ? "Back to Security & Privacy" : "Back to settings";
      inlineError = !!(this.busy || this.error || this.info);
      content = v_flex().id("encryption-page").h_full().gap(8).pr(14).overflow_y_scrollbar()
        .child(h_flex().flex_wrap().gap(8)
          .child(makeButton("back-settings", t(back), cx => this.backFromEncryption(cx)).disabled(locked))
          .child(makeButton("back-chat", t("Back to chat"), () => closeSettings()).disabled(locked)))
        .when(inlineError, el => el.child(statusLabel(this.busy ? t("Working…") : this.error?.replace(/^`account\.perform`: /, "") || this.info)
          .when(!!this.error, el => el.text_color(c.criticalText))))
        .child(h_flex().flex_wrap().items_center().gap(8).child(label(`Session ID: ${s.device}`))
          .child(button("copy-session-id", "Copy identifier", cx => cx.write_to_clipboard(s.device)).py(0)))
        .when(!!status?.fingerprint, el => el.child(h_flex().flex_wrap().items_center().gap(8)
          .child(label(`Session key: ${status.fingerprint}`))
          .child(button("copy-session-key", t("Copy fingerprint"), cx => cx.write_to_clipboard(status.fingerprint)).py(0))))
        .when(!!status?.offlineDevice, el => el.child(label("Offline device receiving room keys: " + status.offlineDevice)))
        .when(!!status?.offlineError, el => el.child(label(status.offlineError)))
        .when(!!status, el => el.child(label(status.backedUp
          ? (status.uploading ? "Key backup active on this device" : "Server backup available; this device is not backing up")
          : "No key backup on the homeserver")).child(label("Recovery: " + status.recovery)))
        .child(h_flex().flex_wrap().gap(8).child(button("refresh", "Refresh status", cx => this.run(cx, "encryptionStatus")))
          .when(!!status?.keyStorageHelp, el => el.child(button("key-storage-help", "Key storage help", cx => cx.open_url(status.keyStorageHelp)))))
        .when(!s.verified, el => el.child(button("verify-session", t("Verify this session"), cx => {
          if (this.busy) return;
          this.verifySession = true; this.run(cx, "devices");
        })))
        .when(status?.uploading, el => el.child(button("delete-storage", "Delete key storage", cx => {
          if (!this.busy) { this.deleteStorage = true; this.error = ""; this.info = ""; cx.notify(); }
        })))
        .when(!!status && !status.backedUp, el => el.child(button("allow-storage", "Allow key storage", cx => this.run(cx, "keyStorage", true))));
      const prepareKey = (cx, rotate) => {
        if (this.busy) return;
        this.rotate = rotate; this.confirmRecoveryKey = false; this.recoveryKey = stageRecoveryKey(true);
        this.info = ""; this.error = ""; this.key.set_value(""); cx.notify();
      };
      if (status?.recovery === "Enabled") {
        content.child(button("rotate", "Change recovery key", cx => prepareKey(cx, true)));
      } else if (status && (!status.backedUp || status.uploading) && status.recovery === "Disabled") {
        content.child(button("backup", "Enable recovery", cx => prepareKey(cx, false)));
      }
      content.child(button("enter-recovery", "Enter recovery key", cx => {
          this.recovering = true; this.key.set_value(""); this.key.focus();
          this.error = this.info = ""; cx.notify();
        }))
        .when(status?.recovery === "Incomplete" || status?.recovery === "Enabled", el => el.child(button("forgot-key", "Forgot recovery key?", cx => {
          this.identityWarning = "forgot"; this.key.set_value(""); cx.notify();
        })))
        .children(["export", "import"].map(mode => button(mode, mode === "export" ? "Export room keys" : "Import room keys", cx => {
          if (this.busy) return;
          this.keyFiles = mode; this.key.set_value(""); this.repeatPassword.set_value("");
          this.key.focus(); this.error = ""; this.info = ""; cx.notify();
        })))
        .child(button("reset-identity", "Reset cryptographic identity", cx => {
          if (!this.busy) { this.identityWarning = "compromised"; this.error = ""; this.info = ""; cx.notify(); }
        }))
        .when(s.scopedSettings["UIFeature.advancedEncryption"].effective, el => el.child(button("verified-recipients", `Never send encrypted messages to unverified devices: ${s.blacklistUnverifiedDevices ? "On" : "Off"}`, cx => {
          if (!this.busy) { this.confirmRecipientChange = true; this.error = ""; cx.notify(); }
        })))
        .when(!s.scopedSettings["UIFeature.advancedEncryption"].effective, el =>
          el.child(label("This deployment allows unverified devices to receive encrypted messages.")));
    } else if (this.loadingEditor) {
      content.child(label(this.loadingEditor));
    } else {
      settingsTab = "Account";
      content = v_flex().id("account-home").h_full().gap(8).pr(14).overflow_y_scrollbar()
        .child(label(s.user + " · " + s.device + (s.verified ? " · Verified" : " · Unverified")))
        .child(button("back", t(s.avatarSettings && !s.room ? "Back to Home" : "Back to chat"), () => closeSettings())
          .track_focus(this.settingsBack))
        .child(accountButton("my-profile", t("My profile"), cx => this.edit(cx, "account", "", t("My profile"))))
        .when(!!s.room, el => el.child(accountButton("room-profile", t("My room profile"), cx => this.edit(cx, "member", s.room, t("My room profile"))))
          .child(accountButton("room-settings", t("Room settings"), cx => this.edit(cx, "room", s.room, t("Room settings")))))
        .when(s.space.startsWith("!"), el => el.child(accountButton("space-settings", t("Space settings"), cx => this.edit(cx, "room", s.space, t("Space settings")))))
        .child(pairing());
      content.child(signOut());
    }
    const message = this.busy || this.discoveryPage?.loading ? t("Working…") : (this.error || this.info || s.notice || "");
    if (!inlineError && settingsTab !== "Keyboard") content.child(label(message).when((s.loginQr || this.membership || this.rolesPage || this.sessionPage
      || this.sidebar || this.notificationsPage || this.roomNotifications || this.preferences || this.security || this.about || this.labs || this.policyPage
      || s.avatarSettings || this.directoryPage || this.accessPage || this.editor?.target === "account" || this.passwordForm()) && !!message,
      el => el.role("status").accessibility_label(message)));
    if (settingsTab) return this.settingsTabs.render(settingsTab, content, s, t, this.busy, this.settingsNavigationLocked(), cx);
    if (roomTab) return this.roomTabs.render(cx, roomTab, content, s, t, this, roomSettings);
    return h_flex().id("account-frame").size_full().items_start().justify_center().bg(c.background)
      .overflow_y_scrollbar().child(content);
  }
}
