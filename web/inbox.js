"use strict";
// This queue and all of its filters live in memory. Never use notebook search
// for trace text, even when a background notebook refresh finishes mid-review.
const inbox={rows:[], hidden:new Set(), ignored:false, selected:null, scanning:false, scanned:false};
const traceKeys=["traceSource","traceProject","traceKind","traceAge"];
function remaining(){
  const saved=new Set(state.cards.map(c=>c.id));
  return inbox.rows.filter(c=>!saved.has(c.id));
}
function updateInboxCount(){
  if(!inbox.scanned)return;
  const all=remaining(), hidden=all.filter(c=>inbox.hidden.has(c.id)).length;
  $("inboxCount").textContent=all.length-hidden;
  $("waiting").textContent="待审核  "+(all.length-hidden);
  $("ignored").textContent="本次跳过  "+hidden;
}
function traceOptions(id,label,values){
  const old=$(id).value;
  $(id).innerHTML='<option value="">'+label+'</option>'+options(values);
  if(values.includes(old))$(id).value=old;
}
function startInbox(){
  if(state.demo){
    document.title="SciTrace · 合成演示";
    $("traceNav").querySelector("h3").textContent="合成演示";
    $("inbox").setAttribute("aria-label","合成纠错候选");
    $("scanLabel").textContent="合成演示";
    $("scanStats").textContent="正在加载示例…";
    $("scanStatus").textContent="不读取本机对话，不连接远端。";
    $("rescan").hidden=true;
  }
  $("traceNav").hidden=false;
  $("inboxNav").onclick=()=>{
    setView("inbox");
    if(!state.ready)loadList();
  };
  $("rescan").onclick=()=>scanInbox(true);
  $("waiting").onclick=()=>{inbox.ignored=false;filterInbox();};
  $("ignored").onclick=()=>{inbox.ignored=true;filterInbox();};
  traceKeys.forEach(id=>$(id).onchange=filterInbox);
  $("traceList").onclick=e=>{
    const row=e.target.closest("[data-trace]");
    if(!row)return;
    inbox.selected=row.dataset.trace;
    $("inbox").classList.add("reading");
    renderInbox();
    $("preview").scrollTop=0;
    window.scrollTo(0,0);
  };
  setView("inbox");
  if(state.demo)return;
  setInterval(()=>{
    if(!document.hidden&&!$("editor").open&&!$("viewer").open&&!$("studio").open&&!$("rubric").open&&!$("assistant").open)scanInbox();
  },90000);
}
async function scanInbox(manual=false){
  if(inbox.scanning)return;
  inbox.scanning=true;
  $("rescan").disabled=true;
  $("rescan").textContent="扫描中…";
  try{
    const result=await api("scan");
    inbox.scanned=true;
    inbox.rows=result.cards;
    inbox.hidden=new Set(result.dismissed);
    const s=result.stats;
    const total=Object.values(result.sources).reduce((a,b)=>a+b,0);
    $("scanStats").textContent=Object.entries(result.sources).map(([name,n])=>name+" "+n).join("   ·   ");
    const time=new Date().toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false});
    const stats=[time+" 扫描 "+total+" 份日志", (s.turns||0)+" 轮对话"];
    if(s.unknown)stats.push(s.unknown+" 份无用户输入");
    if(s.skipped)stats.push("跳过 "+s.skipped+" 行异常或过长记录");
    if(s.unreadable)stats.push(s.unreadable+" 份不可读");
    $("scanStatus").textContent=state.demo?
      "两段虚构对话 · 不读取本机日志，不连接远端。可复算示例后再审核。":stats.join(" · ");
    traceOptions("traceSource","所有来源",Object.keys(result.sources));
    traceOptions("traceProject","所有项目",[...new Set(inbox.rows.map(c=>c.note.project||"未分组"))].sort((a,b)=>a.localeCompare(b,"zh-CN")));
    updateInboxCount();
    if(state.view==="inbox")renderInbox();
    if(manual)toast("本机扫描完成");
  }catch(e){
    $("scanStatus").textContent="扫描未完成。"+e.message;
  }finally{
    inbox.scanning=false;
    $("rescan").disabled=false;
    $("rescan").innerHTML=icon("refresh")+"重新扫描";
  }
}
function filterInbox(){
  inbox.selected=null;
  $("traceList").scrollTop=0;
  $("inbox").classList.remove("reading");
  renderInbox();
}
function queueRows(){
  const [source,project,kind,age]=traceKeys.map(id=>$(id).value);
  const start=new Date();
  start.setHours(0,0,0,0);start.setDate(start.getDate()+1-Number(age));
  const words=tokens($("query").value.toLocaleLowerCase());
  return remaining().filter(c=>{
    const n=c.note;
    if(inbox.hidden.has(c.id)!==inbox.ignored || source&&n.source!==source ||
       project&&(n.project||"未分组")!==project || kind&&c.kind!==kind ||
       age&&(!c.when||new Date(c.when)<start))return false;
    if(!words.length)return true;
    const text=[c.kind,...Object.values(n)].join("\n").toLocaleLowerCase();
    return words.every(word=>text.includes(word));
  });
}
function signal(c){
  const style=c.kind==="人工纠正"?"human":c.kind==="AI 自纠"?"ai":"execution";
  return '<span class="tag '+style+'">'+esc(c.kind)+'</span>';
}
function renderInbox(){
  nav();updateInboxCount();
  $("heading").textContent=state.demo?"演示收件箱":"候选收件箱";
  const rows=queueRows();
  $("total").textContent=inbox.scanned?rows.length:"…";
  $("waiting").setAttribute("aria-pressed",String(!inbox.ignored));
  $("ignored").setAttribute("aria-pressed",String(inbox.ignored));
  const c=rows.find(r=>r.id===inbox.selected)||rows[0];
  const changed=inbox.selected!==c?.id;
  inbox.selected=c?.id||null;
  if(!c){
    $("inbox").classList.remove("reading");
    const filtered=traceKeys.some(k=>$(k).value)||$("query").value;
    const label=!inbox.scanned?"正在分析对话…":filtered?"没有符合筛选条件的候选":
      inbox.ignored?"还没有跳过的候选":"暂时没有待审核候选";
    $("traceList").innerHTML='<div class="empty">'+label+
      (filtered?'<br><button id="clearTraces">清除筛选</button>':"")+'</div>';
    if($("clearTraces"))$("clearTraces").onclick=()=>{
      traceKeys.forEach(k=>$(k).value="");$("query").value="";filterInbox();
    };
    $("preview").innerHTML='<div class="empty">'+icon("inbox")+'<h2>'+label+
      '</h2><p>'+(state.demo?"演示仅使用合成对话。重启演示可恢复初始状态。":
      "页面打开并可见时，每 90 秒检查一次本机日志。<br>候选仅供你审核，确认之前不会写入错题本。")+'</p></div>';
    return;
  }
  $("traceList").innerHTML=rows.map(r=>
    '<button class="card traceCard '+(r.id===c.id?"active":"")+'" data-trace="'+r.id+'">'+
    '<span class="meta">'+signal(r)+'<span>'+esc(r.note.source)+'</span><time>'+(r.when?shortDate(r.when):"")+'</time></span>'+
    '<strong>'+esc(r.note.title)+'</strong><span class="meta">'+icon("folder")+
    '<span class="ellipsis">'+esc(r.note.project||"未分组")+'</span><span class="kindName">'+esc(r.note.category)+'</span></span></button>').join("");
  if(changed)$("preview").scrollTop=0;
  preview(c);
}
function passage(title,text,cls=""){
  if(!text)return "";
  return '<section class="passage '+cls+'"><h3>'+title+'</h3><p>'+esc(text)+'</p></section>';
}
function preview(c){
  const n=c.note, ignored=inbox.ignored;
  const explanation={
    "人工纠正":"检测到你指出问题，已配对相邻两轮回答。",
    "AI 自纠":"AI 提到先前的疏漏，请检查两段回答是否相关。",
    "执行修复":"检测到同一命令先失败再成功，请核实原因及修正。"
  }[c.kind];
  const missing="暂未找到后续回答，可在审核时手动补充。";
  const html='<div class="previewActions">'+
    '<button class="icon mobile" id="queueBack" aria-label="返回候选">'+icon("back")+'</button>'+
    '<span class="muted">'+(state.demo?"合成示例":c.when?fullDate(c.when):"时间未知")+'</span>'+
    (state.demo?'<button id="verifyExample">'+icon("study")+'复算示例</button>':"")+
    '<button class="ghost" id="skip">'+(ignored?"移回待审核":"本次跳过")+'</button>'+
    (ignored?"":'<button class="primary" id="audit">'+icon("edit")+'编辑审核</button>')+'</div>'+
    '<div class="previewBody"><div class="meta">'+signal(c)+'<b>'+esc(n.source)+'</b><span>'+esc(n.project||"未分组")+'</span><span>'+esc(n.category)+'</span></div>'+
    '<h2>'+esc(n.title)+'</h2><p class="muted">'+explanation+'</p>'+
    (n.task?'<details><summary>任务与约束</summary><p class="text">'+esc(n.task)+'</p></details>':"")+
    passage(c.kind==="人工纠正"?"你的反馈":"AI 纠正说明",n.reason,"feedback")+
    passage(c.kind==="执行修复"?"运行异常":"AI 原方案",n.before)+
    passage("后续回答 · 待核对",n.after||missing,"followup")+
    passage("验证线索",n.evidence||"没有提取到验证结果，请在审核时补充。")+
    '<p class="privacy">'+icon("lock")+'仅在本机预览。逐条确认后才会保存表单内容，跳过状态在退出服务后重置。</p></div>';
  // Keep text selections, scroll positions and expanded context on an idle scan.
  const box=$("preview");
  if(box.rendered===html&&box.renderedId===c.id&&box.querySelector("#skip"))return;
  box.innerHTML=box.rendered=html;box.renderedId=c.id;
  $("queueBack").onclick=()=>{$("inbox").classList.remove("reading");window.scrollTo(0,0);};
  if(state.demo)$("verifyExample").onclick=()=>tool(c.example,true);
  if(!ignored)$("audit").onclick=()=>edit(n,c);
  $("skip").onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try{
      await api("dismiss",{id:c.id,hide:!ignored});
      if(ignored)inbox.hidden.delete(c.id);else inbox.hidden.add(c.id);
      $("inbox").classList.remove("reading");
      updateInboxCount();
      if(state.view==="inbox")renderInbox();
      toast(ignored?"已移回待审核":"已跳过，可在「本次跳过」中恢复");
    }catch(err){button.disabled=false;notice(err.message);}
  };
}
