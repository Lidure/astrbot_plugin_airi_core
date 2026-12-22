
(() => {
  const copy = v => structuredClone(v);
  const defaultRule = {
    id: "r1", name: "百戳达人", target: 30, tolerance: 2,
    scope: "daily", mute_seconds: 60, enabled: false, llm_enabled: false, prompt: "", message_enabled: false, message: ""
  };
  const milestones = {enabled: true, rules: [
 {...defaultRule,id:"r1",name:"百戳达人",scope:"total",target:100,tolerance:0,mute_seconds:0,llm_enabled:true,enabled:true,prompt:"结合当前人设，俏皮地纪念累计100次戳一戳。"},
 {...defaultRule,id:"r2",name:"今日过载",scope:"daily",target:50,tolerance:5,mute_seconds:30,llm_enabled:true,enabled:true},
 {...defaultRule,id:"r3",name:"特别羁绊",scope:"total",target:520,tolerance:0,mute_seconds:0,message_enabled:true,message:"恭喜达成 {count} 次！",enabled:false}
 ], history: [
    {id:"history-r1",created_at:"2026-11-27T18:30:01+08:00", group_id:"1122334455",
     user_id:"9876543210", rule_name:"第一条规则", count:30,
     status:"success", detail:"测试记录"}
  ]};
  const ranks = {
    daily_users:[{id:"9876543210",name:"粉色心愿",
      count:30}],
    weekly_users:[],
    history_users:[{id:"12345678901",name:"甜心星光",count:100}],
    daily_groups:[{id:"1122334455",name:"花语小屋",count:20}],
    weekly_groups:[],
    history_groups:[{id:"1122334455",name:"Airi 互动交流",count:76}]
  };
  const state = {
    settings:{
      sticker_trigger_enabled:false, sticker_trigger_count:5, sticker_trigger_command:"/抽表情", sticker_trigger_interval_sec:60, sticker_trigger_cooldown_sec:30, sticker_trigger_probability:100, sticker_trigger_groups:[], sticker_trigger_cross_users:true,
      image_summary_enabled:false, image_summary_probability:100, image_summary_rules:["[Airi 的图片]|1","[Airi 的表情包]|1"],
      self_mention_wakeup_enabled:true, self_mention_group_whitelist:[], self_mention_private_whitelist:[], at_command_suppress_llm_enabled:true,
      at_command_external_rules:[], ignore_official_qq_bots_enabled:true,
      keyword_wakeup_enabled:false, keyword_wakeup_private_enabled:false,
      keyword_wakeup_words:[], keyword_wakeup_mode:"contains",
      keyword_wakeup_group_whitelist:[], keyword_wakeup_user_whitelist:[],
      mention_tool_enabled:true, mute_tool_enabled:false,
      mute_duration_min:1, mute_duration_max:10, welcome_enabled:false,
      welcome_message:"你好！", welcome_images:[], auto_accept_friend_request:false, friend_welcome_enabled:false,
      request_approval_enabled:false, request_approval_qq:"", auto_accept_group_invite:false,
      group_guard_auto_blacklist:true,group_guard_reject_reentry:true,group_guard_notify_admin:true,
      poke_stats_enabled:true, poke_rank_max_limit:100,poke_background_source:"gallery",poke_background_light_opacity:59,poke_background_dark_opacity:59,poke_background_light_category:"AI绘图亮",poke_background_dark_category:"AI绘图暗",poke_background_day_start:"06:00",poke_background_night_start:"18:00",poke_background_fallback:true,poke_background_avoid_repeat:true,
      qzone_auto_like_enabled:true, qzone_poll_interval_sec:300,
      qzone_max_likes_per_cycle:3, qzone_dry_run:false, qzone_owner_qq:"",
      qzone_friend_batch_size:8, qzone_feed_count:30,
      qzone_delay_min_sec:15, qzone_delay_max_sec:30
    },
    runtime:{
      plugin_loaded:true, onebot_client_available:true, poke_stats_enabled:true,
      poke_milestones_available:true, mention_tool_enabled:true, mute_tool_enabled:false
    },
    stats:{total_pokes:14862, daily_pokes:248, group_count:30, user_count:186,
      stats_day:"2026-12-07"},
    qzone:{enabled:true,dry_run:false,running:true,friend_count:127,
      seen_count:1286,pending_count:8,initialized_count:2,liked:1,failed:0,
      dry_count:0,last_scan:"2026-11-27 18:00:00",last_error:"",suspended_seconds:0},
    poke_ranks:ranks,
    group_blacklist:{available:true,groups:[{group_id:"1122334455",profile_count:1}]},
    pending_requests:[{request_id:"A001",kind:"friend",user_id:"12345678901",
      nickname:"樱花同学",comment:"<img src=x onerror=alert(1)>",
      created_at:"2026-11-27 18:00:00"}]
  };
  const calls = [], reads = [];
  let fail, blocked, release, listener, nextRule = 4;
  const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
  function rejectUnconfirmed(ok) {
    if (!ok) throw Error("模拟后端：缺少明确确认");
  }
  window.qa = {
    milestones:() => copy(milestones), state:() => copy(state),
    calls:() => copy(calls), reads:() => copy(reads),
    failNext:(route,mode="throw") => { fail={route,mode}; },
    blockNext:route => { blocked=route; },
    release:() => { if(release) release(); },
    runtime:(key,value) => {state.runtime[key]=value;},
    qzoneEnabled:value => {state.qzone.enabled=value; state.settings.qzone_auto_like_enabled=value;},
    dark:value => listener({isDark:value})
  };
  const failure = route => {
    if (fail?.route !== route) return null;
    const mode = fail.mode; fail = null;
    if (mode==="throw") throw Error("模拟请求失败");
    if (mode==="status") return {status:"error",message:"模拟请求失败"};
    if (mode==="malformed") return {data:{rules:[]}};
    if (mode==="partialRule") return {...copy(milestones),rules:[{id:"r1",enabled:false}]};
    if (mode==="duplicateRule") return {...copy(milestones),rules:[copy(defaultRule),copy(defaultRule)]};
    if (mode==="badRuleValues") return {...copy(milestones),rules:[{...copy(defaultRule),target:0}]};
    if (mode==="unchanged") return copy(milestones);
    if (mode==="malformedRuntime") return {...copy(state),
      runtime:{...state.runtime,onebot_client_available:"false"},
      settings:{...state.settings,keyword_wakeup_words:["不能覆盖可信状态"]}};
    throw Error("未知失败模式");
  };
  window.AstrBotPluginView = {
    ready: async () => delay(20),
    onContext: cb => {listener=cb; cb({isDark:false});},
    apiGet: async route => {
      reads.push(route); await delay(40);
      const error = failure(route); if(error) return error;
      switch(route){
        case "console/state": return copy(state);
        case "console/poke-ranks": return copy(ranks);
        case "poke-milestones/state": return copy(milestones);
        default: throw Error("Unexpected GET " + route);
      }
    },
    apiPost: async (route,body) => {
      calls.push({route,body:copy(body)});
      if(blocked===route) {
        blocked=null;
        await new Promise(resolve => {release=resolve;});
        release=null;
      }
      await delay(60);
      const commitThenThrow = fail?.route===route && fail.mode==="committedThenThrow";
      if (commitThenThrow) fail=null;
      else { const error = failure(route); if(error) return error; }
      switch(route) {
        case "poke-milestones/settings":
          rejectUnconfirmed(!body.enabled||body.confirm_side_effects===true);
          milestones.enabled=body.enabled; break;
        case "poke-milestones/rules/save": {
          rejectUnconfirmed(!milestones.enabled||!body.enabled||body.confirm_side_effects===true);
          const {confirm_side_effects, ...values}=body;
          const rule={...values,id:body.id||"r"+nextRule++};
          const i=milestones.rules.findIndex(row=>row.id===rule.id);
          if(i<0) milestones.rules.push(rule); else milestones.rules[i]=rule;
          break;
        }
        case "poke-milestones/rules/toggle":
          rejectUnconfirmed(!milestones.enabled||!body.enabled||body.confirm_side_effects===true);
          milestones.rules.find(row=>row.id===body.id).enabled=body.enabled; break;
        case "poke-milestones/rules/delete":
          milestones.rules=milestones.rules.filter(row=>row.id!==body.id); break;
        case "console/settings":
          for(const key of ["mute_tool_enabled","welcome_enabled","auto_accept_friend_request",
              "friend_welcome_enabled","request_approval_enabled","qzone_auto_like_enabled","auto_accept_group_invite","group_guard_auto_blacklist","group_guard_reject_reentry","group_guard_notify_admin"])
            rejectUnconfirmed(!(body.settings[key]===true&&state.settings[key]!==true)
              ||body.confirm_side_effects===true);
          Object.assign(state.settings,body.settings);
          state.runtime.mute_tool_enabled=state.settings.mute_tool_enabled;
          state.runtime.poke_stats_enabled=state.settings.poke_stats_enabled;
          state.qzone.enabled=state.settings.qzone_auto_like_enabled;
          state.qzone.dry_run=state.settings.qzone_dry_run;
          return copy(state);
        case "console/groups/unblock":
          rejectUnconfirmed(body.confirm===true);
          state.group_blacklist.groups=state.group_blacklist.groups.filter(r=>r.group_id!==body.group_id);
          return {status:"ok",removed:1,state:copy(state)};
        case "console/requests/profile":
          if (!state.pending_requests.some(r=>r.request_id===body.request_id&&r.kind==="group_invite")) throw Error("未找到群邀请");
          return {status:"ok",state:copy(state)};
        case "console/requests/review":
          rejectUnconfirmed(body.confirm===true);
          state.pending_requests=state.pending_requests.filter(r=>r.request_id!==body.request_id);
          return {status:"ok",message:"审批已完成",state:copy(state)};
        case "console/qzone/scan":
          rejectUnconfirmed(state.qzone.dry_run||body.confirm_side_effects===true);
          return {status:"ok",summary:{new:1,queued:1,attempted:1,liked:1,failed:0},state:copy(state)};
        default: throw Error("Unexpected POST " + route);
      }
      if (commitThenThrow) throw Error("模拟提交成功但响应连接中断");
      return copy(milestones);
    }
  };
})();

document.addEventListener("DOMContentLoaded", () => {
 const toolbar=document.querySelector(".top-actions");
 const theme=document.createElement("button");
 theme.className="btn refresh-btn";theme.type="button";theme.textContent="切换主题";
 theme.addEventListener("click",()=>qa.dark(document.documentElement.dataset.theme!=="dark"));
 toolbar.prepend(theme);
 const mark=document.createElement("span");mark.className="pill";mark.textContent="演示数据";toolbar.prepend(mark);
});
