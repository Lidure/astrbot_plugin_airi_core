(() => {
  "use strict";
  const bridge = window.AstrBotPluginView;
  const $ = id => document.getElementById(id);
  const ROUTES = {
    state: "console/state", pokeRanks: "console/poke-ranks", settings: "console/settings",
    requestReview: "console/requests/review", scan: "console/qzone/scan",
    milestones: "poke-milestones/state", milestoneSettings: "poke-milestones/settings",
    saveRule: "poke-milestones/rules/save", toggleRule: "poke-milestones/rules/toggle",
    deleteRule: "poke-milestones/rules/delete"
  };
  const titles = {
    overview: ["Airi 控制中心", "集中查看 Airi Core 各模块的实际运行状态。"],
    chat: ["对话与唤醒", "管理 @Bot 唤醒、命令免 LLM、关键词和主动 @ 工具。"],
    moderation: ["群管理与欢迎", "配置群管理能力、入群欢迎和消息内容。"],
    requests: ["好友与群邀请", "管理自动同意、人工审批和待处理请求。"],
    poke: ["戳一戳与排行榜", "管理里程碑互动规则、统计设置、执行记录与排行。"],
    qzone: ["QQ 空间点赞", "管理好友新说说扫描、队列和点赞频率。"]
  };
  const forms = [...document.querySelectorAll(".settings-form")];
  const editable = [...document.querySelectorAll("[data-key]")];
  const editorDialog = $("milestone-dialog");
  const milestoneForm = $("milestone-editor");
  const confirmDialog = $("confirm-dialog");
  const baselines = new Map();
  const rankKeys = ["daily_users", "weekly_users", "history_users", "daily_groups", "weekly_groups", "history_groups"];
  let state = null, milestoneState = null, ready = false, busy = false;
  let stateFresh = false, milestonesFresh = false, activeView = "overview";
  let stateReadError = "", milestoneReadError = "", rankLoad = null;
  let pendingConfirmation = null, pendingNewRule = null;

  function el(tag, text, klass) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = String(text ?? "");
    if (klass) n.className = klass;
    return n;
  }
  function notify(text, error = false) {
    const box = $("message");
    box.textContent = text;
    box.hidden = !text;
    box.classList.toggle("error", error);
  }
  function errorText(e) { return e instanceof Error ? e.message : String(e); }
  function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }
  class ApiFailure extends Error {}
  function unwrap(response) {
    if (response?.status === "error") throw new ApiFailure(response.message || "请求失败");
    const result = response?.data ?? response;
    if (result?.status === "error") throw new ApiFailure(result.message || "请求失败");
    return result;
  }
  function integer(value, low = 0, high = Number.MAX_SAFE_INTEGER) {
    return Number.isInteger(value) && value >= low && value <= high;
  }
  function validRanks(ranks) {
    return object(ranks) && rankKeys.every(key =>
      Array.isArray(ranks[key]) && ranks[key].every(row =>
        object(row) && typeof row.id === "string" && row.id.length > 0 &&
        typeof row.name === "string" && integer(row.count)));
  }
  function validSetting(control, value) {
    if (control.type === "checkbox") return typeof value === "boolean";
    // Legacy AstrBot keyword/allowlist configuration may contain comma/newline
    // text or numeric QQ IDs, and old numeric settings may be numeric strings.
    if (control.dataset.list !== undefined) return typeof value === "string" ||
      (Array.isArray(value) && value.every(item => typeof item === "string" || Number.isSafeInteger(item)));
    if (control.type === "number") return Number.isSafeInteger(value) ||
      (typeof value === "string" && /^-?\d+$/.test(value.trim()) && Number.isSafeInteger(Number(value)));
    if (["request_approval_qq", "qzone_owner_qq"].includes(control.dataset.key)) {
      return typeof value === "string" || (Number.isSafeInteger(value) && value >= 0);
    }
    return typeof value === "string";
  }
  function validateState(response) {
    const next = unwrap(response);
    if (next?.runtime?.plugin_loaded === false) throw Error("插件尚未加载，请先加载插件再刷新");
    if (!object(next) || !object(next.settings) || !object(next.runtime) ||
        next.runtime.plugin_loaded !== true ||
        !["onebot_client_available", "poke_stats_enabled", "poke_milestones_available",
          "mention_tool_enabled", "mute_tool_enabled"].every(key => typeof next.runtime[key] === "boolean") ||
        !editable.every(control => Object.hasOwn(next.settings, control.dataset.key) &&
          validSetting(control, next.settings[control.dataset.key])) ||
        !object(next.stats) || !["total_pokes", "daily_pokes", "group_count", "user_count"]
          .every(key => integer(next.stats[key])) ||
        !Array.isArray(next.pending_requests) || !next.pending_requests.every(row =>
          object(row) && typeof row.request_id === "string" && row.request_id.length > 0) ||
        !validRanks(next.poke_ranks) ||
        !object(next.qzone) || !["enabled", "dry_run", "running"].every(key => typeof next.qzone[key] === "boolean") ||
        !["friend_count", "seen_count", "pending_count", "initialized_count", "liked",
          "failed", "dry_count", "suspended_seconds"].every(key => integer(next.qzone[key]))) {
      throw Error("控制中心返回数据格式不正确，请刷新后重试");
    }
    return next;
  }
  function validRule(rule) {
    return object(rule) && typeof rule.id === "string" && !!rule.id.trim() &&
      typeof rule.name === "string" && integer(Array.from(rule.name.trim()).length, 1, 40) &&
      integer(rule.target, 1, 1000000) && integer(rule.tolerance, 0, 10000) &&
      ["daily", "total"].includes(rule.scope) && integer(rule.mute_seconds, 0, 2592000) &&
      typeof rule.message_enabled === "boolean" && typeof rule.message === "string" &&
      Array.from(rule.message.trim()).length <= 500 && (!rule.message_enabled || !!rule.message.trim()) &&
      (rule.mute_seconds > 0 || rule.message_enabled || rule.llm_enabled) && typeof rule.enabled === "boolean" &&
      typeof rule.llm_enabled === "boolean" && typeof rule.prompt === "string" &&
      Array.from(rule.prompt.trim()).length <= 1000;
  }
  function validateMilestones(response) {
    const next = unwrap(response);
    if (!object(next) || typeof next.enabled !== "boolean" ||
        !Array.isArray(next.rules) || !next.rules.every(validRule) ||
        new Set(next.rules.map(rule => rule.id)).size !== next.rules.length ||
        !Array.isArray(next.history) || !next.history.every(row =>
          object(row) && typeof row.id === "string" && !!row.id.trim() &&
          ["pending", "success", "failed", "unknown"].includes(row.status))) {
      throw Error("里程碑数据格式不正确，请刷新后重试");
    }
    return next;
  }
  function matchingRule(rule, payload) {
    return ["name", "target", "tolerance", "scope", "mute_seconds", "message_enabled", "message", "enabled", "llm_enabled", "prompt"]
      .every(key => rule[key] === payload[key]);
  }
  function newRuleMatches(snapshot, draft) {
    return snapshot.rules.filter(rule => !draft.beforeIds.has(rule.id) && matchingRule(rule, draft.payload));
  }
  function ensureMilestoneResult(route, payload, result) {
    let correct = false;
    if (route === ROUTES.milestoneSettings) correct = result.enabled === payload.enabled;
    else if (route === ROUTES.toggleRule) correct = result.rules.some(r => r.id === payload.id && r.enabled === payload.enabled);
    else if (route === ROUTES.deleteRule) correct = !result.rules.some(r => r.id === payload.id);
    else if (route === ROUTES.saveRule) {
      correct = payload.id ? result.rules.some(r => r.id === payload.id && matchingRule(r, payload)) :
        newRuleMatches(result, {beforeIds: new Set(milestoneState.rules.map(r => r.id)), payload}).length === 1;
    }
    if (!correct) throw Error("服务返回的结果与本次操作不一致，实际状态尚未确认");
  }
  function ensureSettingsResult(updates, result) {
    for (const [key, expected] of Object.entries(updates)) {
      const actual = result.settings[key];
      let correct;
      if (key === "image_summary_rules") {
        correct = Array.isArray(actual) && JSON.stringify(actual) === JSON.stringify(expected);
      } else if (Array.isArray(expected)) {
        // Server deduplicates case-insensitively; validate exact canonical
        // ASCII lists. For Unicode casefold differences, ensure a non-empty
        // list retains its first item and never introduces unsolicited items.
        const seen = new Set();
        const deduped = expected.filter(item => { const key = item.toLowerCase(); if (seen.has(key)) return false; seen.add(key); return true; });
        correct = Array.isArray(actual) && (expected.every(item => /^[\x00-\x7f]*$/.test(item)) ?
          JSON.stringify(actual) === JSON.stringify(deduped) :
          (!expected.length ? !actual.length : actual[0] === expected[0] &&
            actual.every(item => expected.includes(item))));
      } else {
        const canonical = ["request_approval_qq", "qzone_owner_qq", "sticker_trigger_command"].includes(key) ? expected.trim() : expected;
        correct = actual === canonical;
      }
      if (!correct) throw Error("服务返回的配置与本次保存不一致，实际状态尚未确认");
    }
  }
  function setPluginStatus(label, kind) {
    $("plugin-status").textContent = label;
    $("plugin-status-chip").dataset.status = kind;
  }

  // Every write and full refresh shares a single lock, including the await
  // for a user confirmation. Disabled state is always derived from both
  // that lock and validated service snapshots, rather than toggled ad hoc.
  function milestoneAvailable() {
    return !!(consoleAvailable() && milestonesFresh && milestoneState &&
      state.runtime.poke_milestones_available === true);
  }
  function consoleAvailable() {
    return !!(ready && stateFresh && state && state.runtime.plugin_loaded === true);
  }
  function scanAvailable() {
    return !!(consoleAvailable() && state.qzone?.enabled === true && state.runtime.onebot_client_available === true);
  }
  function syncControls() {
    $("refresh").disabled = busy || !bridge;
    $("refresh").textContent = busy ? "处理中…" : "刷新状态";
    for (const form of forms) {
      for (const control of form.querySelectorAll("[data-key]")) {
        control.disabled = busy || !consoleAvailable();
      }
      const changes = Object.keys(formChanges(form));
      form.querySelector('button[type="submit"]').disabled =
        busy || !consoleAvailable() || !changes.length;
      const status = form.querySelector(".draft-status");
      status.classList.toggle("dirty", changes.length > 0);
      status.textContent = !state ? "等待配置读取" :
        changes.length ? "有未保存的修改" : !stateFresh ? "显示上次配置，请刷新" : "与当前配置一致";
    }
    const milestoneLocked = busy || !milestoneAvailable();
    $("milestone-global").disabled = milestoneLocked;
    $("milestone-add").disabled = pendingNewRule ? busy || !consoleAvailable() : milestoneLocked;
    $("milestone-add").textContent = pendingNewRule ? "继续核对新增结果" : "＋ 新增规则";
    $("milestone-save").disabled = milestoneLocked || !!pendingNewRule;
    $("milestone-reconcile").hidden = !pendingNewRule;
    $("milestone-reconcile").disabled = busy || !consoleAvailable();
    for (const button of $("milestone-rules").querySelectorAll("button")) {
      button.disabled = milestoneLocked;
    }
    for (const control of milestoneForm.querySelectorAll("input, textarea, select")) {
      control.disabled = milestoneLocked || !!pendingNewRule;
    }
    syncMilestoneEditor();
    $("milestone-cancel").disabled = $("milestone-close").disabled = busy;
    for (const button of $("requests-table").querySelectorAll("button")) {
      button.disabled = busy || !consoleAvailable() || state.runtime.onebot_client_available !== true;
    }
    $("qzone-scan").disabled = busy || !scanAvailable();
    $("qzone-scan-hint").textContent = !stateFresh ? "运行状态不可用，请刷新。" :
      !state?.qzone?.enabled ? "启用自动扫描功能后可手动扫描。" :
      state.runtime.onebot_client_available !== true ? "尚未捕获 OneBot 账号，等待 Bot 收到 QQ 消息。" :
      state.qzone.dry_run ? "当前为只读测试，不会发送点赞请求。" : "当前为真实点赞模式，操作前需要确认。若账号尚未绑定，请等待 Bot 收到 QQ 消息。";

    const hint = $("milestone-hint");
    const status = $("milestone-status");
    if (milestoneState) $("milestone-global").checked = milestoneState.enabled;
    if (!milestoneAvailable()) {
      status.textContent = "不可用";
      status.className = "pill warn";
      hint.textContent = milestoneReadError ? "里程碑 API 不可用：" + milestoneReadError :
        stateReadError ? "控制中心状态不可用，请刷新后重试。" :
        stateFresh && !state?.runtime?.poke_milestones_available ? "里程碑服务未加载，请检查插件日志。" :
        "等待插件和规则数据读取…";
    } else {
      status.textContent = milestoneState.enabled ? "已开启" : "已关闭";
      status.className = "pill" + (milestoneState.enabled ? " on" : "");
      let detail = milestoneState.enabled ? "启用的规则命中后将执行所选动作；禁言规则仍需管理权限。" : "关闭时不执行任何里程碑动作。";
      if (state.runtime.poke_stats_enabled === false || state.settings.poke_stats_enabled === false) {
        detail += " Poke 统计已关闭，规则暂不会触发。";
      }
      hint.textContent = detail;
    }
  }
  async function runAction(task) {
    if (busy) return false;
    const focus = document.activeElement;
    busy = true;
    syncControls();
    try {
      await task();
      return true;
    } finally {
      busy = false;
      syncControls();
      if (focus instanceof HTMLElement && focus.isConnected &&
          !focus.disabled && document.activeElement === document.body) focus.focus();
    }
  }

  // AstrBot's iframe lacks allow-modals. A document-owned dialog works
  // inside that sandbox, and only an explicit affirmative action resolves true.
  function finishConfirmation(accepted) {
    if (!pendingConfirmation) return;
    const resolve = pendingConfirmation;
    pendingConfirmation = null;
    if (confirmDialog.open) confirmDialog.close();
    resolve(accepted);
  }
  function askConfirmation(title, message) {
    if (pendingConfirmation || confirmDialog.open) return Promise.resolve(false);
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = message;
    return new Promise(resolve => {
      pendingConfirmation = resolve;
      try {
        confirmDialog.showModal();
        $("confirm-cancel").focus();
      } catch (error) {
        finishConfirmation(false);
        notify("无法显示操作确认：" + errorText(error), true);
      }
    });
  }
  $("confirm-cancel").addEventListener("click", () => finishConfirmation(false));
  $("confirm-accept").addEventListener("click", () => finishConfirmation(true));
  confirmDialog.addEventListener("cancel", event => {
    event.preventDefault();
    finishConfirmation(false);
  });
  confirmDialog.addEventListener("close", () => {
    if (pendingConfirmation && !confirmDialog.open) finishConfirmation(false);
  });

  function navigate(name) {
    if (!titles[name]) return;
    activeView = name;
    for (const button of document.querySelectorAll("[data-view]")) {
      const current = button.dataset.view === name;
      button.classList.toggle("active", current);
      if (current) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    for (const section of document.querySelectorAll(".view")) {
      section.classList.toggle("active", section.id === "view-" + name);
    }
    document.querySelector(".page-intro").dataset.introView = name;
    $("page-title").textContent = titles[name][0];
    $("page-subtitle").textContent = titles[name][1];
    window.scrollTo(0, 0);
    if (name === "poke" && ready && stateFresh) void loadPokeRanks();
  }
  document.querySelectorAll("[data-view]").forEach(button => {
    button.addEventListener("click", () => navigate(button.dataset.view));
  });
  document.querySelectorAll("[data-view-jump]").forEach(button => {
    button.addEventListener("click", () => navigate(button.dataset.viewJump));
  });

  function parseList(value, linesOnly = false) {
    return value.split(linesOnly ? /[\r\n]+/ : /[\n,，;；]+/).map(x => x.trim()).filter(Boolean);
  }
  function controlValue(control) {
    if (control.type === "checkbox") return control.checked;
    if (control.dataset.list !== undefined) return parseList(control.value, control.dataset.list === "lines");
    if (control.type === "number") return control.value === "" ? "" : Number(control.value);
    return control.value;
  }
  function settingsValue(control, raw) {
    if (control.type === "checkbox") return raw === true;
    if (control.dataset.list !== undefined) return parseList(Array.isArray(raw) ? raw.join("\n") : typeof raw === "string" ? raw : "", control.dataset.list === "lines");
    if (control.type === "number") return raw === "" || raw == null ? "" : Number(raw);
    return String(raw ?? "");
  }
  function assignControl(control, raw) {
    if (control.type === "checkbox") control.checked = raw === true;
    else if (control.dataset.list !== undefined) control.value = Array.isArray(raw) ? raw.join("\n") : typeof raw === "string" ? raw : "";
    else control.value = raw ?? "";
  }
  function formChanges(form) {
    const base = baselines.get(form);
    if (!base) return {};
    const updates = {};
    for (const control of form.querySelectorAll("[data-key]")) {
      const value = controlValue(control), key = control.dataset.key;
      if (JSON.stringify(value) !== JSON.stringify(base[key])) updates[key] = value;
    }
    return updates;
  }
  // Preserve unsaved fields across refreshes and across writes in other
  // modules. Reconcile the saved form to the server's canonical values.
  function fillSettings(savedForm) {
    for (const form of forms) {
      const draft = form === savedForm ? {} : formChanges(form);
      const base = {};
      for (const control of form.querySelectorAll("[data-key]")) {
        const key = control.dataset.key, value = state.settings[key];
        if (!Object.hasOwn(draft, key)) assignControl(control, value);
        base[key] = settingsValue(control, value);
      }
      baselines.set(form, base);
    }
    const images = state.settings.welcome_images;
    $("welcome-images").textContent = Array.isArray(images) && images.length ?
      images.join("\n") : "尚未配置欢迎图片。图片上传请使用 AstrBot 插件配置页。";
    $("chat-saved").textContent = "保存后即时应用。";
  }
  function needsConfirmation(updates) {
    const current = state.settings;
    for (const key of ["auto_accept_friend_request", "friend_welcome_enabled", "request_approval_enabled", "welcome_enabled", "mute_tool_enabled", "qzone_auto_like_enabled"]) {
      if (updates[key] === true && current[key] !== true) return true;
    }
    const enabled = updates.qzone_auto_like_enabled ?? current.qzone_auto_like_enabled;
    const dry = updates.qzone_dry_run ?? current.qzone_dry_run;
    return !!enabled && dry === false && current.qzone_dry_run !== false;
  }
  async function saveForm(form) {
    if (busy || !consoleAvailable() || !form.reportValidity()) return;
    const updates = formChanges(form);
    if (!Object.keys(updates).length) return;
    await runAction(async () => {
      try {
        const sideEffects = needsConfirmation(updates);
        if (sideEffects && !await askConfirmation("确认应用配置",
          "此设置会触发真实的群管理、消息通知、好友处理或 QQ 空间操作。确认继续吗？")) return;
        const result = validateState(await bridge.apiPost(ROUTES.settings, {
          settings: updates, confirm_side_effects: sideEffects
        }));
        ensureSettingsResult(updates, result);
        applyState(result, form);
        notify("设置已保存，并已应用到当前运行实例。");
      } catch (e) {
        notify("保存失败：" + errorText(e) + "。修改内容已保留。", true);
      }
    });
  }
  for (const form of forms) {
    const save = form.querySelector('button[type="submit"]');
    save.before(el("span", "等待配置读取", "draft-status"));
    form.addEventListener("input", syncControls);
    form.addEventListener("change", syncControls);
    form.addEventListener("submit", event => {
      event.preventDefault();
      void saveForm(form);
    });
  }

  function table(panel, headers, rows, empty) {
    if (!rows.length) {
      panel.replaceChildren(el("div", empty, "empty"));
      return;
    }
    const t = el("table"), h = el("thead"), r = el("tr");
    for (const title of headers) {
      const th = el("th", title);
      th.scope = "col";
      r.append(th);
    }
    h.append(r);
    const body = el("tbody");
    for (const cells of rows) {
      const tr = el("tr");
      for (const cell of cells) {
        const td = el("td");
        if (cell instanceof Node) td.append(cell);
        else td.textContent = String(cell ?? "—");
        tr.append(td);
      }
      body.append(tr);
    }
    t.append(h, body);
    panel.replaceChildren(t);
  }
  function count(value) { return Number(value || 0).toLocaleString(); }
  function renderOverview() {
    if (!state) return;
    const s = state.stats || {}, q = state.qzone || {}, pending = state.pending_requests || [];
    $("metric-total").textContent = count(s.total_pokes);
    $("metric-daily").textContent = count(s.daily_pokes);
    $("metric-day").textContent = "统计日：" + (s.stats_day || "暂无数据");
    $("metric-groups").textContent = count(s.group_count);
    $("metric-users").textContent = "参与用户 " + count(s.user_count);
    $("metric-pending").textContent = count(q.pending_count);
    $("metric-qzone").textContent = q.enabled ? (q.dry_run ? "只读测试队列" : "真实点赞队列") : "空间扫描未启用";
    const rows = [
      ["@Bot 唤醒 LLM", state.settings.self_mention_wakeup_enabled],
      ["@Bot 命令免 LLM", state.settings.at_command_suppress_llm_enabled],
      ["群聊关键词唤醒", state.settings.keyword_wakeup_enabled],
      ["LLM 主动 @ 工具", state.settings.mention_tool_enabled],
      ["LLM 禁言工具", state.settings.mute_tool_enabled],
      ["入群欢迎", state.settings.welcome_enabled],
      ["好友申请自动同意", state.settings.auto_accept_friend_request],
      ["新好友自动帮助", state.settings.friend_welcome_enabled],
      ["Poke 统计", state.settings.poke_stats_enabled],
      ["QQ 空间自动扫描", q.enabled]
    ];
    const list = $("feature-list");
    list.replaceChildren();
    for (const [name, on] of rows) {
      const row = el("div", undefined, "feature");
      row.append(el("strong", name), el("span", on ? "已启用" : "已关闭", "pill" + (on ? " on" : "")));
      list.append(row);
    }
    $("request-summary").textContent = pending.length ? "当前有 " + pending.length + " 条请求等待审批。" : "暂无待处理请求。";
  }
  function renderRequests() {
    const rows = state?.pending_requests || [];
    $("request-count").textContent = rows.length + " 条";
    table($("requests-table"), ["编号", "类型", "申请人", "群聊", "验证信息", "时间", "操作"], rows.map(r => {
      const actions = el("div", undefined, "actions");
      const yes = el("button", "同意", "btn small"), no = el("button", "拒绝", "btn small danger");
      yes.type = no.type = "button";
      yes.dataset.requestApprove = r.request_id;
      no.dataset.requestReject = r.request_id;
      actions.append(yes, no);
      return [r.request_id, r.kind === "friend" ? "好友申请" : "群邀请",
        (r.nickname || "未知") + "（" + (r.user_id || "—") + "）",
        r.group_id ? (r.group_name || "群") + "（" + r.group_id + "）" : "—",
        r.comment || "无", r.created_at || "—", actions];
    }), "暂无待处理请求。");
  }
  $("requests-table").addEventListener("click", async event => {
    const button = event.target.closest("button");
    if (!button || busy || !consoleAvailable() || state.runtime.onebot_client_available !== true) return;
    const approveId = button.dataset.requestApprove, rejectId = button.dataset.requestReject;
    const id = approveId || rejectId, approve = !!approveId;
    if (!id) return;
    await runAction(async () => {
      try {
        if (!await askConfirmation((approve ? "同意" : "拒绝") + "申请 " + id,
          "此操作会直接调用 OneBot 处理该申请。确定继续吗？")) return;
        const result = unwrap(await bridge.apiPost(ROUTES.requestReview, {
          request_id: id, approve, confirm: true
        }));
        if (result?.status !== "ok") throw Error("审批响应格式不正确");
        const next = validateState(result.state);
        if (next.pending_requests.some(row => row.request_id === id)) throw Error("审批结果尚未确认，请刷新后重试");
        applyState(next);
        notify(result.message || "审批已完成。");
      } catch (e) { notify("审批失败：" + errorText(e), true); }
    });
  });

  function renderPokeRanks() {
    if (!state) return;
    const ranks = state.poke_ranks || {};
    for (const [key, id] of [["daily_users", "poke-daily-users"], ["weekly_users", "poke-weekly-users"], ["history_users", "poke-history-users"],
      ["daily_groups", "poke-daily-groups"], ["weekly_groups", "poke-weekly-groups"], ["history_groups", "poke-history-groups"]]) {
      const user = key.endsWith("_users");
      const rows = (ranks[key] || []).map((r, i) =>
        [i + 1, r.name || "—", r.id || r.label || "—", r.count + " 次"]);
      table($(id), ["排名", user ? "QQ 昵称" : "群名称", user ? "QQ 号" : "群号", "次数"], rows, "暂无统计数据。");
    }
  }
  async function loadPokeRanks() {
    if (!ready || !stateFresh || !state) return false;
    const snapshot = state;
    if (rankLoad?.snapshot === snapshot) return rankLoad.promise;
    const hint = $("poke-name-hint");
    hint.textContent = "正在查询排行榜昵称和群名…";
    const task = {snapshot, promise: null};
    rankLoad = task;
    task.promise = (async () => {
      try {
        const ranks = unwrap(await bridge.apiGet(ROUTES.pokeRanks));
        if (!validRanks(ranks)) throw Error("排行数据格式不正确");
        if (state === snapshot && stateFresh) {
          state.poke_ranks = ranks;
          renderPokeRanks();
          hint.textContent = "显示 QQ 昵称与完整 QQ 号；昵称不可用时保留号码。";
        }
        return true;
      } catch (e) {
        if (state === snapshot && stateFresh) hint.textContent = "昵称查询暂不可用，已保留完整号码。";
        return false;
      } finally {
        if (rankLoad === task) rankLoad = null;
      }
    })();
    return task.promise;
  }

  function renderQzone() {
    if (!state) return;
    const q = state.qzone || {};
    $("qzone-seen").textContent = count(q.seen_count);
    $("qzone-queue").textContent = count(q.pending_count);
    $("qzone-liked").textContent = count(q.liked);
    $("qzone-failed").textContent = "失败 " + count(q.failed);
    $("qzone-friends").textContent = count(q.friend_count);
    $("qzone-last-scan").textContent = "上次扫描：" + (q.last_scan || "尚未扫描");
    $("qzone-mode").textContent = !q.enabled ? "未启用" : q.dry_run ? "只读测试" : "真实点赞";
    $("qzone-mode").className = "pill" + (q.enabled ? (q.dry_run ? " warn" : " on") : "");
    const details = $("qzone-details");
    details.replaceChildren();
    for (const [label, value] of [["后台任务", q.running ? "运行中" : "未运行"],
      ["已初始化来源", q.initialized_count || 0], ["只读测试计数", q.dry_count || 0],
      ["暂停剩余", (q.suspended_seconds || 0) + " 秒"], ["最近错误", q.last_error || "无"]]) {
      const row = el("div", undefined, "stat-line");
      row.append(el("span", label), el("strong", value));
      details.append(row);
    }
  }
  $("qzone-scan").addEventListener("click", async () => {
    if (busy || !scanAvailable()) return;
    const real = state.qzone.dry_run === false;
    await runAction(async () => {
      try {
        if (real && !await askConfirmation("确认真实点赞扫描",
          "当前为真实点赞模式。手动扫描可能会代表 Bot 给好友新说说点赞，确认继续吗？")) return;
        const r = unwrap(await bridge.apiPost(ROUTES.scan, {confirm_side_effects: real}));
        if (r?.status !== "ok" || !object(r.summary) || !["new", "queued", "attempted", "liked", "failed"].every(key => integer(r.summary[key]))) throw Error("扫描响应格式不正确");
        applyState(validateState(r.state));
        const s = r.summary;
        notify("扫描完成：新发现 " + count(s.new) + " 条，入队 " + count(s.queued) +
          " 条，尝试 " + count(s.attempted) + " 条，成功 " + count(s.liked) + " 条，失败 " + count(s.failed) + " 条。");
      } catch (e) { notify("扫描失败：" + errorText(e), true); }
    });
  });

  function action(label, key, id, danger = false) {
    const button = el("button", label, "text-btn" + (danger ? " danger" : ""));
    button.type = "button";
    button.dataset[key] = id;
    return button;
  }
  function renderMilestones() {
    if (!milestoneState) return;
    const labels = {success: "成功", failed: "失败", unknown: "未知", pending: "执行中"};
    $("milestone-rule-summary").textContent = "共 " + milestoneState.rules.length + " 条，" +
      milestoneState.rules.filter(rule => rule.enabled).length + " 条已启用。";
    table($("milestone-rules"), ["规则名称", "统计周期", "目标次数", "触发动作", "状态", "操作"], milestoneState.rules.map(r => {
      const actions = el("div", undefined, "actions");
      actions.append(action("编辑", "edit", r.id), action(r.enabled ? "停用" : "启用", "toggle", r.id), action("删除", "delete", r.id, true));
      const status = el("span", r.enabled ? "启用" : "停用", "pill" + (r.enabled ? " on" : ""));
      const tags = el("div", undefined, "rule-actions-display");
      for (const label of [r.mute_seconds ? "禁言 " + r.mute_seconds + " 秒" : "不禁言",
          r.llm_enabled ? "LLM 回复" : "", r.message_enabled ? "固定回复" : ""].filter(Boolean)) {
        tags.append(el("span", label, "rule-action-tag"));
      }
      return [r.name, r.scope === "total" ? "历史累计" : "每日",
        r.target + " 次（±" + r.tolerance + "）", tags, status, actions];
    }), "暂无规则。点击“新增规则”创建第一条规则。");
    table($("milestone-history"), ["时间", "群 / 用户", "规则 / 周期", "触发次数", "结果", "动作详情"], milestoneState.history.slice(0, 100).map(h => {
      const status = el("span", labels[h.status] || "未知", "pill" + (h.status === "success" ? " on" : h.status === "pending" || h.status === "failed" ? " warn" : ""));
      const outcomes = {success:"成功", failed:"失败", unknown:"未确认", sent:"已发送请求", prepared:"已准备（交接未确认）", submitted:"已提交（未确认送达）", coalesced:"同次合并", skipped:"未执行"};
      const parts = [];
      if (h.mute_seconds) parts.push("禁言 " + h.mute_seconds + " 秒 · " + (outcomes[h.mute_status || h.status] || "—"));
      if (h.fixed_status && h.fixed_status !== "skipped") parts.push("固定回复 · " + (outcomes[h.fixed_status] || "—"));
      if (h.llm_status && h.llm_status !== "skipped") parts.push("LLM · " + (outcomes[h.llm_status] || "—"));
      if (h.detail) parts.push(h.detail);
      return [String(h.created_at || "—").replace("T", " ").slice(0, 19),
        (h.group_id || "—") + " / " + (h.user_id || "—"), (h.rule_name || h.rule_id || "—") + " · " + (h.scope === "total" ? "累计" : "每日"),
        h.count == null ? "—" : h.count + " 次", status, parts.join("；") || "—"];
    }), "暂无执行记录。");
  }
  function applyMilestones(next) {
    milestoneState = next;
    milestonesFresh = true;
    milestoneReadError = "";
    renderMilestones();
    syncControls();
  }
  async function postMilestones(route, payload) {
    const result = validateMilestones(await bridge.apiPost(route, payload));
    ensureMilestoneResult(route, payload, result);
    applyMilestones(result);
  }
  $("milestone-global").addEventListener("change", async event => {
    const enabled = event.target.checked;
    // The UI shows only the last verified persisted value; cancellation,
    // rejected requests and malformed responses cannot leave it optimistic.
    event.target.checked = !!milestoneState?.enabled;
    if (busy || !milestoneAvailable()) return;
    await runAction(async () => {
      try {
        if (enabled && !await askConfirmation("开启里程碑互动",
          "开启后可能在 QQ 群内自动禁言或发送回复。请确认已检查规则配置和 Bot 群管理权限。")) return;
        await postMilestones(ROUTES.milestoneSettings, {enabled, confirm_side_effects: enabled});
        notify(enabled ? "里程碑互动已开启。" : "里程碑互动已关闭。");
      } catch (e) { notify("里程碑操作失败：" + errorText(e), true); }
    });
  });
  function syncMilestoneEditor() {
    const f = milestoneForm.elements;
    const locked = busy || !milestoneAvailable() || !!pendingNewRule;
    for (const [enabled, field, control] of [
      [f.mute_enabled.checked, "rule-mute-field", f.mute_seconds],
      [f.llm_enabled.checked, "rule-prompt-field", f.prompt],
      [f.message_enabled.checked, "rule-message-field", f.message]]) {
      $(field).hidden = !enabled;
      control.disabled = locked || !enabled;
    }
    f.message.required = f.message_enabled.checked;
    const acts = [f.mute_enabled.checked ? "禁言 " + (f.mute_seconds.value || "—") + " 秒" : "",
      f.llm_enabled.checked ? "LLM 场景回复" : "", f.message_enabled.checked ? "固定消息" : ""].filter(Boolean);
    $("rule-preview").textContent = (f.scope.value === "total" ? "历史累计" : "每日") +
      "第 " + (f.target.value || "—") + " 次（±" + (f.tolerance.value || "0") + "） → " +
      (acts.join(" + ") || "请至少选择一种动作");
  }
  milestoneForm.addEventListener("input", syncMilestoneEditor);
  const pokePresets = {
    "1": ["初次见面", "total", 0, 0, true, "这是群友第一次戳你，俏皮地打招呼。"],
    "10": ["戳上瘾了", "daily", 0, 5, false, ""],
    "50": ["今日过载", "daily", 5, 30, true, "这位群友今天戳了太多次，俏皮地吐槽一下。"],
    "100": ["百戳达人", "total", 0, 0, true, "纪念累计戳一戳100次，结合当前人设进行有趣的回复。"],
    "233": ["欢乐时刻", "total", 0, 0, true, "纪念累计233次，用幽默的方式回应。"],
    "520": ["特别羁绊", "total", 0, 0, true, "纪念累计520次，给出温暖又自然的回复。"],
    "1314": ["长久陪伴", "total", 0, 0, true, "纪念累计1314次，感谢这位群友的长久陪伴。"]
  };
  $("rule-preset").addEventListener("change", () => {
    const f = milestoneForm.elements, preset = pokePresets[f.preset.value];
    if (!preset || f.id.value || busy || pendingNewRule) return;
    const [name, scope, tolerance, seconds, llm, prompt] = preset;
    f.name.value = name; f.scope.value = scope; f.target.value = f.preset.value;
    f.tolerance.value = tolerance; f.mute_enabled.checked = seconds > 0;
    f.mute_seconds.value = seconds || 60; f.llm_enabled.checked = llm; f.prompt.value = prompt;
    f.message_enabled.checked = false; f.message.value = ""; f.enabled.checked = false;
    $("milestone-form-error").hidden = true;
    syncMilestoneEditor();
  });
  function openMilestone(rule) {
    if (busy || !consoleAvailable()) return;
    if (pendingNewRule) {
      if (rule) { notify("请先通过“新增规则”核对上次新增结果，再编辑其他规则。", true); return; }
      editorDialog.showModal();
      return;
    }
    if (!milestoneAvailable()) return;
    milestoneForm.reset();
    const f = milestoneForm.elements;
    for (const [key, value] of Object.entries({id: rule?.id || "", name: rule?.name || "",
      target: rule?.target ?? 30, tolerance: rule?.tolerance ?? 2,
      scope: rule?.scope ?? "daily", mute_seconds: rule?.mute_seconds || 60, prompt: rule?.prompt || "",
      message: rule?.message || ""})) {
      f[key].value = value;
    }
    f.enabled.checked = rule?.enabled === true;
    f.mute_enabled.checked = !rule || rule.mute_seconds > 0;
    f.llm_enabled.checked = rule?.llm_enabled === true;
    f.message_enabled.checked = rule?.message_enabled === true;
    f.preset.value = "";
    $("rule-preset-field").hidden = !!rule;
    syncMilestoneEditor();
    $("milestone-dialog-title").textContent = rule ? "编辑里程碑规则" : "新增里程碑规则";
    $("milestone-form-error").hidden = true;
    editorDialog.showModal();
  }
  $("milestone-add").addEventListener("click", () => openMilestone(null));
  for (const id of ["milestone-close", "milestone-cancel"]) {
    $(id).addEventListener("click", () => { if (!busy) editorDialog.close(); });
  }
  editorDialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  function editorError(text) {
    $("milestone-form-error").textContent = text;
    $("milestone-form-error").hidden = false;
  }
  milestoneForm.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || !milestoneAvailable() || pendingNewRule || !milestoneForm.reportValidity()) return;
    const f = milestoneForm.elements;
    const payload = {
      name: f.name.value.trim(), target: Number(f.target.value),
      tolerance: Number(f.tolerance.value), scope: f.scope.value,
      mute_seconds: f.mute_enabled.checked ? Number(f.mute_seconds.value) : 0,
      enabled: f.enabled.checked, llm_enabled: f.llm_enabled.checked, prompt: f.prompt.value.trim(),
      message_enabled: f.message_enabled.checked, message: f.message.value.trim()
    };
    if (!payload.name) { editorError("请输入规则名称。"); return; }
    if (!payload.mute_seconds && !payload.llm_enabled && !payload.message_enabled) {
      editorError("至少选择一种触发动作。"); return;
    }
    if (payload.message_enabled && !payload.message) { editorError("请输入固定回复。"); return; }
    if (f.id.value) payload.id = f.id.value;
    await runAction(async () => {
      try {
        const sideEffects = milestoneState.enabled && payload.enabled;
        if (sideEffects && !await askConfirmation("保存启用状态的规则",
          "当前总开关已开启，保存后可能触发群禁言或消息回复。请确认继续。")) return;
        payload.confirm_side_effects = sideEffects;
        $("milestone-form-error").hidden = true;
        const draft = !payload.id ? {beforeIds: new Set(milestoneState.rules.map(r => r.id)), payload: {...payload}} : null;
        try {
          await postMilestones(ROUTES.saveRule, payload);
        } catch (e) {
          // The POST may have been committed although the bridge lost or
          // returned a malformed response. Never blindly retry creation.
          if (draft && !(e instanceof ApiFailure)) pendingNewRule = draft;
          throw e;
        }
        editorDialog.close();
        notify("里程碑规则已保存。");
      } catch (e) {
        editorError(pendingNewRule ?
          "新增结果尚未确认：" + errorText(e) + "。草稿已保留。请先点击“刷新核对结果”，避免创建重复规则。" :
          "保存失败：" + errorText(e) + "。编辑内容已保留。");
      }
    });
  });
  $("milestone-reconcile").addEventListener("click", async () => {
    if (busy || !pendingNewRule || !consoleAvailable()) return;
    await runAction(async () => {
      if (!await loadMilestones()) {
        editorError("核对失败：" + milestoneReadError + "。草稿已保留，请重试核对。");
        return;
      }
      const matches = newRuleMatches(milestoneState, pendingNewRule);
      if (matches.length === 1) {
        pendingNewRule = null;
        editorDialog.close();
        notify("刷新已核对到本次新建规则，不需要再次创建。");
      } else if (matches.length === 0) {
        pendingNewRule = null;
        editorError("刷新未发现与草稿一致的新规则；已保留草稿，可以再保存一次。");
      } else {
        editorError("刷新发现多条与草稿一致的新规则，无法自动确定结果。请关闭编辑器检查规则列表，避免重复创建。");
      }
    });
  });
  $("milestone-rules").addEventListener("click", async event => {
    const button = event.target.closest("button");
    if (!button || busy || !milestoneAvailable()) return;
    const id = button.dataset.edit || button.dataset.toggle || button.dataset.delete;
    const rule = milestoneState?.rules.find(r => r.id === id);
    if (!rule) return;
    if (button.dataset.edit) { openMilestone(rule); return; }
    await runAction(async () => {
      try {
        if (button.dataset.toggle) {
          const enabled = !rule.enabled, sideEffects = enabled && milestoneState.enabled;
          if (sideEffects && !await askConfirmation("启用规则",
            "当前总开关已开启；启用规则“" + rule.name + "”后可能触发群禁言或消息回复。确认继续吗？")) return;
          await postMilestones(ROUTES.toggleRule, {id, enabled, confirm_side_effects: sideEffects});
          notify("规则状态已更新。");
        } else if (button.dataset.delete) {
          if (!await askConfirmation("删除规则", "确定删除规则“" + rule.name + "”吗？")) return;
          await postMilestones(ROUTES.deleteRule, {id});
          notify("规则已删除。");
        }
      } catch (e) { notify("里程碑操作失败：" + errorText(e), true); }
    });
  });

  function applyState(next, savedForm) {
    state = next;
    stateFresh = true;
    stateReadError = "";
    fillSettings(savedForm);
    renderOverview();
    renderRequests();
    renderQzone();
    renderPokeRanks();
    setPluginStatus("插件已加载 · 控制中心在线", "ready");
    syncControls();
    if (activeView === "poke") void loadPokeRanks();
  }
  async function loadState() {
    try {
      applyState(validateState(await bridge.apiGet(ROUTES.state)));
      return true;
    } catch (e) {
      stateFresh = false;
      stateReadError = errorText(e);
      setPluginStatus(state ? "读取失败 · 显示上次数据" : "连接失败", "error");
      syncControls();
      return false;
    }
  }
  async function loadMilestones() {
    try {
      applyMilestones(validateMilestones(await bridge.apiGet(ROUTES.milestones)));
      return true;
    } catch (e) {
      milestonesFresh = false;
      milestoneReadError = errorText(e);
      if (!milestoneState) {
        $("milestone-rules").replaceChildren(el("div", "里程碑数据不可用，请刷新或检查插件日志。", "empty"));
        $("milestone-history").replaceChildren(el("div", "执行记录不可用。", "empty"));
      } else {
        $("milestone-rule-summary").textContent = "读取失败 · 显示上次数据，请刷新。";
      }
      syncControls();
      return false;
    }
  }
  async function refresh(initial = false) {
    if (busy || !bridge) return;
    await runAction(async () => {
      try {
        if (!ready) { await bridge.ready(); ready = true; }
        setPluginStatus("正在读取插件状态…", "loading");
        // Both APIs are independent. Always attempt both, even if one fails.
        const [stateOk, milestoneOk] = await Promise.all([loadState(), loadMilestones()]);
        const errors = [];
        if (!stateOk) errors.push("读取控制中心失败：" + stateReadError);
        if (!milestoneOk) errors.push("读取里程碑失败：" + milestoneReadError);
        if (errors.length) notify(errors.join("；"), true);
        else if (!initial) notify("状态已刷新。未保存的修改已保留。");
      } catch (e) {
        stateFresh = milestonesFresh = false;
        setPluginStatus("连接失败", "error");
        notify("页面初始化失败：" + errorText(e), true);
      }
    });
  }
  $("refresh").addEventListener("click", () => { void refresh(); });
  syncControls();
  if (!bridge) {
    setPluginStatus("页面未连接", "error");
    notify("AstrBot 页面桥接未加载，请从 AstrBot 原生插件 View 打开。", true);
  } else {
    if (typeof bridge.onContext === "function") {
      bridge.onContext(c => { document.documentElement.dataset.theme = c?.isDark ? "dark" : "light"; });
    }
    void refresh(true);
  }
})();
