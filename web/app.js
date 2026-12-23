"use strict";
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
const paths = {
  inbox:"M3 14 6 4h12l3 10v6H3zM3 14h5l2 3h4l2-3h5",
  book:"M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5q-5-2-10 1v15",
  pending:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  confirmed:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
  star:"M12 3l3 6 6.6.9-4.8 4.6 1.2 6.6-6-3.2-6 3.2 1.2-6.6-4.8-4.6L9 9Z",
  trash:"M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
  folder:"M2 6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2zM3 10h18",
  pair:"M3 5h2c8 0 6 14 14 14h2M3 19h2c8 0 6-14 14-14h2m-3-3 3 3-3 3m0 8 3 3-3 3",
  split:"M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  plus:"M12 4v16M4 12h16",x:"M5 5l14 14M5 19 19 5",menu:"M3 5h18M3 12h18M3 19h18",
  search:"M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0m-2 5.5 5 5",
  next:"m9 5 7 7-7 7",back:"M20 12H4m7-7-7 7 7 7",refresh:"M21 10A9 9 0 1 0 20 16M21 4v6h-6",
  diff:"M4 7h8M8 3v8M12 17h8M4 20 20 4",lock:"M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  edit:"M13 6H5v15h15v-8M9 15l1-4 9-9 3 3-9 9-4 1zM16 5l3 3",
  copy:"M8 8h12v13H8zM4 16V3h12",memo:"M5 3h14v18l-7-5-7 5z",
  study:"M2 9l10-5 10 5-10 5zM6 11v6q6 5 12 0v-6M22 9v7"
};
const icon = name => '<svg aria-hidden="true" class="ic" viewBox="0 0 24 24"><path d="'+paths[name]+'"/></svg>';
document.querySelectorAll("[data-icon]").forEach(el=>el.insertAdjacentHTML("afterbegin",icon(el.dataset.icon)));
const viewNames = {all:"全部错题",pending:"待复核",confirmed:"已确认",star:"我的收藏",memo:"仅备忘",trash:"回收站"};
const form = $("noteForm");
const field = name => form.elements.namedItem(name);
const options = values => values.map(v=>'<option value="'+esc(v)+'">'+esc(v)+'</option>').join("");
const state = {cards:[], current:null, view:"all", project:null, ready:false, editing:null};
let listVersion=0, readVersion=0, saving=false, editorSnapshot="", toastTimer, searchTimer;
function toast(msg){
  clearTimeout(toastTimer);
  $("toast").textContent=msg;
  $("toast").hidden=false;
  toastTimer=setTimeout(()=>$("toast").hidden=true,2900);
}
function notice(msg){
  $("banner").hidden=!msg;
  $("banner").querySelector("span").textContent=msg;
}
function offline(){
  $("storage").textContent="连接中断";
  $("storageHint").textContent="未切换到本地存储";
  $("dot").className="";
}
async function api(op, payload={}){
  let res;
  try {
    res=await fetch("/api",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({op,...payload}),cache:"no-store",signal:AbortSignal.timeout(op==="model_run"?95000:21000)});
  } catch {
    if(op==="model_run")throw Error("模型调用超时或连接中断，可能已计费。原稿保留，未重试。");
    offline();
    throw Error("无法连接本机服务，请检查启动窗口。输入仍保留在页面中。");
  }
  if(res.status===401) throw Error("当前页面尚未解锁，请打开启动窗口中的完整链接。");
  if(res.status===503) offline();
  const result=await res.json();
  if(!res.ok) throw Error(result.error || "操作失败，请重试。");
  return result.data;
}
function toggleNav(open){
  document.body.classList.toggle("navOpen",open);
  $("shade").hidden=!open;
}
function nav(){
  productionNav();
  $("inboxNav").classList.toggle("active",state.view==="inbox");
  const live=state.cards.filter(c=>!c.trashed);
  const counts={all:live.length,star:live.filter(c=>c.starred).length,trash:state.cards.length-live.length};
  for(const key of ["pending","confirmed","memo"]) counts[key]=live.filter(c=>c.status===key).length;
  $("filters").innerHTML=Object.keys(viewNames).map(key=>
    '<button data-view="'+key+'" class="'+(key===state.view && state.project===null?"active":"")+'">'+
    icon(key==="all"?"book":key)+'<span>'+viewNames[key]+'</span><small>'+counts[key]+'</small></button>').join("");
  const projects=new Map();
  for(const c of live) projects.set(c.project,(projects.get(c.project)||0)+1);
  const names=[...projects.keys()].sort((a,b)=>a.localeCompare(b,"zh-CN"));
  $("projects").innerHTML=names.map(p=>'<button data-project="'+esc(p)+'" class="'+(state.project===p?"active":"")+'">'+
    icon("folder")+'<span>'+esc(p||"未分组")+'</span><small>'+projects.get(p)+'</small></button>').join("") || "<p>记录时填写项目名</p>";
  $("projectOptions").innerHTML=options(names.filter(Boolean));
}
function setView(view,project=null){
  clearTimeout(searchTimer);listVersion++;readVersion++;
  state.view=view; state.project=project;
  $("stageFilter").value=$("originFilter").value=$("rubricFilter").value="";
  $("category").innerHTML=view==="production"?
    '<option value="">样本类型</option>'+options(state.sampleOptions.error_type):
    '<option value="">全部类型</option>'+options(state.categories);

  $("category").value=""; $("query").value="";
  $("query").placeholder=view==="inbox"?"在本机搜索候选…":"搜索标题、代码、原因…";
  $("inbox").hidden=view!=="inbox";
  $("inbox").classList.remove("reading");
  toggleNav(false);
  $("notebook").classList.remove("reading");
  if(view==="inbox"){
    $("welcome").hidden=$("notebook").hidden=$("loading").hidden=true;
    renderInbox();
    scanInbox();
    return;
  }
  $("welcome").hidden=$("notebook").hidden=true;
  $("loading").hidden=false;
  nav();
  loadList(null);
}
function shortDate(value){
  const dt=new Date(value);
  return dt.toLocaleDateString("zh-CN",{month:"short",day:"numeric",...(dt.getFullYear()===new Date().getFullYear()?{}:{year:"numeric"})});
}
function fullDate(value){return new Date(value).toLocaleString("zh-CN",{hour12:false});}
function badge(s){return '<span class="tag '+s+'">'+viewNames[s]+'</span>';}
function subset(){
  const cat=$("category").value, sort=$("sort").value, view=state.view;
  return state.cards.filter(c=>{
    if(c.hit===false)return false;
    if(view==="production")return matchingSample(c);
    if(cat && c.category!==cat)return false;
    if(view==="trash") return !!c.trashed;
    if(c.trashed || state.project!==null && c.project!==state.project) return false;
    return view==="all" || (view==="star" ? !!c.starred : c.status===view);
  }).sort((a,b)=>sort==="oldest"?a.updated.localeCompare(b.updated):b[sort].localeCompare(a[sort]));
}
function renderList(keep=state.current?.id){
  nav();
  if(state.view==="inbox"){renderInbox();return;}
  const rows=subset();
  $("heading").textContent=state.view==="production"?"纠错样本":state.project===null?viewNames[state.view]:(state.project||"未分组");
  $("total").textContent=rows.length;
  const welcome=!state.cards.some(c=>!c.trashed) && state.view==="all" && state.project===null && !$("query").value && !$("category").value;
  $("welcome").hidden=!welcome;
  $("notebook").hidden=welcome;
  $("loading").hidden=true;
  if(welcome){readVersion++;state.current=null;$("detail").replaceChildren();$("list").replaceChildren();return;}
  $("list").innerHTML=rows.map(c=>'<button class="card" data-id="'+c.id+'"><span class="meta">'+(state.view==='production'?sampleBadge(c):badge(c.status))+
    '<span>'+esc(state.view==="production"&&c.sample_type||c.category)+'</span>'+(c.starred?'<span class="starred">'+icon("star")+'</span>':'')+'</span>'+
    rubricBadge(c)+'<strong>'+esc(c.title)+'</strong><span class="meta"><span class="ellipsis">'+esc(c.project||"未分组")+'</span><time>'+
    shortDate(c.updated)+'</time></span></button>').join("");
  if(!rows.length){
    state.current=null;readVersion++;
    $("notebook").classList.remove("reading");
    $("list").innerHTML='<div class="empty">没有符合条件的记录<br><button id="resetFilters">查看全部错题</button></div>';
    $("detail").innerHTML='<div class="empty">'+icon("book")+'<p>选择记录查看详情</p></div>';
    $("resetFilters").onclick=()=>setView("all");
    if(state.view==="production")productionEmpty();
    return;
  }
  const chosen=rows.find(c=>c.id===keep)||rows[0];
  if(chosen.id===state.current?.id && chosen.rev===state.current?.rev){
    highlight(chosen.id);
    renderDetail(state.current);
  }else readCard(chosen.id);
}
async function loadList(keep=state.current?.id){
  const version=++listVersion;
  try{
    const result=await api("list",{q:state.view==="inbox"?"":$("query").value});
    if(version!==listVersion)return;
    state.cards=result.cards;
    updateInboxCount();
    state.ready=true;
    const remote=result.storage==="ssh";
    $("storage").textContent=remote?"远端已连接":state.demo?"合成演示 · 内存模式":"临时内存模式";
    $("storageHint").textContent=remote?"私人空间 · SSH":"退出服务后清空";
    $("dot").className=remote?"ready":"";
    notice("");renderList(keep);
  }catch(e){
    if(version!==listVersion)return;
    notice(e.message);
    $("loading").hidden=true;
    if(!state.ready)offline();
  }
}
function highlight(id){
  for(const b of $("list").querySelectorAll("[data-id]")) b.classList.toggle("active", b.dataset.id===id);
}
async function readCard(id){
  const version=++readVersion;
  highlight(id);
  state.current=null;
  $("detail").innerHTML='<p class="empty">正在读取…</p>';
  try{
    const note=await api("get",{id});
    if(version!==readVersion) return;
    state.current=note;renderDetail(note);$("detail").scrollTop=0;
  }catch(e){if(version===readVersion){$("detail").textContent=e.message;notice(e.message);}}
}
function action(op,ic,title,cls="icon",show=false){
  return '<button data-action="'+op+'" class="'+cls+'" aria-label="'+title+'" title="'+title+'">'+icon(ic)+(show?title:"")+'</button>';
}
function block(title,value,key){
  if(!value)return "";
  const code=key==="before"||key==="after";
  return '<section class="block"><h3>'+title+(key?action("copy-"+key,"copy","复制"+title):"")+'</h3>'+
    (code?'<pre>'+esc(value)+'</pre>':'<p>'+esc(value)+'</p>')+'</section>';
}
function parts(n){
  return block("任务与约束",n.task)+block("AI 原方案",n.before,"before")+block("我的修正",n.after,"after")+
    block("错误原因",n.reason)+block("验证证据",n.evidence)+block("下次如何避免",n.prevention);
}
function renderDetail(n){
  const confirmed=n.status==="confirmed";
  const tools=n.trashed ?
    action("restore","refresh","还原","ghost",true)+action("purge","trash","彻底删除","ghost danger",true) :
    action("star","star",n.starred?"取消收藏":"收藏",n.starred?"icon starred":"icon")+
    action("history","pending","编辑历史")+action("trash","trash","移入回收站")+
    action("study","study","自测","ghost",true)+action("edit","edit","编辑","",true);
  const message=confirmed?"由你于 "+fullDate(n.reviewed)+" 确认。":n.block||"请核对修正方案和验证证据，确认后仍仅供个人使用。";
  const review=n.trashed?"":'<div class="review"><div><b>'+viewNames[n.status]+'</b><p>'+esc(message)+'</p></div>'+
    (confirmed?action("reopen","refresh","退回复核","",true):n.block?action("edit","edit","补充记录","",true):action("confirm","confirmed","确认纠错","primary",true))+'</div>';
  $("detail").innerHTML='<div class="tools">'+action("back","back","返回列表","icon mobile")+
    badge(n.status)+'<span class="spacer"></span>'+tools+'</div><h2>'+esc(n.title)+'</h2>'+
    '<div class="meta"><span>'+icon("folder")+esc(n.project||"未分组")+'</span><span>'+esc(n.category)+'</span><span>'+esc(n.source)+'</span><span>更新于 '+fullDate(n.updated)+'</span></div>'+
    samplePanel(n)+rubricPanel(n)+block("任务与约束",n.task)+block("AI 原方案",n.before,"before")+block("我的修正",n.after,"after")+
    (n.after?'<details id="diff"><summary>查看代码或文本差异</summary><div></div></details>':"")+
    block("错误原因",n.reason)+block("验证证据",n.evidence)+block("下次如何避免",n.prevention)+review;
  if($("diff")) $("diff").ontoggle=event=>{
    if(event.target.open) diff(n.before,n.after,event.target.querySelector("div"));
  };
}
async function diff(before,after,box){
  box.hidden=false; box.textContent="正在比对…";
  if(!before||!after){box.textContent="需要原方案和修正方案才能比对。";return;}
  try{
    const result=await api("diff",{before,after});
    box.innerHTML=result.lines.length?'<p class="muted">新增 '+result.added+' 行，移除 '+result.removed+' 行</p>'+
      '<pre class="diff">'+result.lines.map(s=>'<span class="'+(s.startsWith("+")?"add":s.startsWith("-")?"del":s.startsWith("@@")?"range":"")+'">'+esc(s)+'</span>').join("")+'</pre>':"两段内容相同。";
  }catch(e){box.textContent=e.message;}
}
function showViewer(title,html){
  $("viewTitle").textContent=title;
  $("viewBody").innerHTML=html;
  if(!$("viewer").open)$("viewer").showModal();
  $("viewBody").scrollTop=0;
}
function study(n){
  showViewer("自测 · "+n.category,'<h2>'+esc(n.title)+'</h2>'+block("任务与约束",n.task)+block("AI 原方案",n.before)+
    '<p class="privacy">先想想哪个假设可能有问题，你会怎么验证？</p>'+
    '<details><summary>查看我的修正与复盘</summary>'+(block("我的修正",n.after)+block("错误原因",n.reason)+
      block("验证证据",n.evidence)+block("下次如何避免",n.prevention)||'<p>还没有补充修正。</p>')+'</details>');
}
async function act(op,button){
  if(op==="back"){$("notebook").classList.remove("reading");return;}
  const n=state.current;
  if(!n)return;
  if(op==="rubric-note"||op==="rubric-sample")return openRubric(n,op.slice(7));
  if(op==="produce")return openStudio(n);
  if(op==="edit")return edit(n);
  if(op==="study")return study(n);
  if(op==="trash"&&!confirm("移入回收站？之后可以还原。"))return;
  if(op==="purge"&&!confirm("彻底删除这条错题、关联样本、评分细则及全部历史？此操作无法撤销。"))return;
  if(op==="confirm"&&!confirm("你已核对原方案、修正和证据，并确认这是一处有效纠错吗？"))return;
  button.disabled=true;
  try{
    if(op.startsWith("copy-")){
      await navigator.clipboard.writeText(n[op.slice(5)]);
      toast("已复制");return;
    }
    const result=await api(op,{id:n.id,rev:n.rev});
    if(op==="history"){
      showViewer("编辑历史 · 最近 15 版",result.versions.map(v=>'<details><summary>'+fullDate(v.updated)+'　'+esc(v.note.title)+'</summary>'+
        '<p>'+esc([v.note.category,v.note.project,v.note.source,v.reviewed?"已确认":"未确认"].filter(Boolean).join(" · "))+'</p>'+parts(v.note)+'</details>').join("")||'<p class="muted">尚无更早的版本。</p>');
      return;
    }
    const leaving=["trash","restore","purge"].includes(op);
    if(leaving)$("notebook").classList.remove("reading");
    if(state.current?.id===n.id)state.current=leaving?null:result;
    toast(({confirm:"已确认",reopen:"已退回复核",trash:"已移入回收站",restore:"已还原",purge:"已彻底删除",star:n.starred?"已取消收藏":"已收藏"})[op]);
    await loadList();
  }catch(e){notice(e.message);}
  finally{button.disabled=false;}
}

function snapshot(){return Object.fromEntries(new FormData(form));}
function dirty(){return $("editor").open&&JSON.stringify(snapshot())!==editorSnapshot;}
function closeEditor(){
  if(saving || dirty()&&!confirm("放弃尚未保存的修改？"))return;
  $("editor").close();
}
function edit(note=null,candidate=null){
  if(!state.ready&&!candidate){notice("请先连接错题本。");return;}
  if($("viewer").open)$("viewer").close();
  form.reset();
  state.candidate=candidate;
  for(const k of ["after","reason","evidence"])field(k).required=!!candidate;
  $("reviewNotice").hidden=!candidate;
  state.editing=note?.id?note:null;
  state.requestID=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
  if(state.project!==null)field("project").value=state.project;
  if(note)for(const name of Object.keys(snapshot()))field(name).value=note[name]??"";
  $("editTitle").textContent=state.editing?"编辑错题":"记一条错题";
  $("editorHint").className="";
  $("editorHint").textContent=state.editing?.reviewed?"修改分析内容后将重新复核。":"只需标题和 AI 原方案即可保存。";
  $("save").textContent=state.editing?"保存修改":"保存错题";
  if(candidate){
    $("editTitle").textContent="审核候选 · "+candidate.kind;
    $("reviewNotice").textContent="请逐项核对下方将保存的内容，删去无关对话、身份信息和原始数据。自动遮盖可能有遗漏。请用实际结果补充证据。";
    $("save").textContent=state.remote?"确认并存到远端":"确认并存入内存";
    $("editorHint").textContent="必填修正、原因和验证证据。取消不会保存。";
  }
  $("editDiff").hidden=true;
  $("suggestion").textContent="";
  editorSnapshot=JSON.stringify(snapshot());
  $("editor").showModal();
  form.querySelector(".dialogBody").scrollTop=0;
  field("title").focus();
}
form.addEventListener("input",e=>{
  if(["before","after"].includes(e.target.name)){
    $("editDiff").hidden=true;
    const a=field("before").value,b=field("after").value;
    $("suggestion").textContent=(!b.trim()||!a.trim())?"":a.trim()===b.trim()?"两段内容相同。":
      /train_test_split/.test(a)&&/group/i.test(b)?"建议检查同一对象是否跨集合。":
      /merge|join|reindex/.test(b)?"建议检查键是否唯一，是否有遗漏。":"";
  }
});
$("showDiff").onclick=()=>diff(field("before").value,field("after").value,$("editDiff"));
form.onsubmit=async event=>{
  event.preventDefault();
  if(saving)return;
  const n=state.editing, candidate=state.candidate, payload={note:snapshot()};
  if(candidate){
    if(!confirm("已核对原方案、修正、错误原因和验证证据，并移除敏感信息？\n仅将表单中的内容"+(state.remote?"保存到远端私人错题本。":"存入临时内存。")))return;
    Object.assign(payload,{request_id:candidate.id,approved:true});
  }else if(n)Object.assign(payload,{id:n.id,rev:n.rev});
  else payload.request_id=state.requestID;
  saving=true;
  for(const c of form.elements)c.disabled=true;
  $("editorHint").textContent="正在保存…";
  $("editorHint").className="";
  try{
    const saved=await api(candidate?"accept":n?"update":"create",payload);
    $("editor").close();form.reset();
    if(candidate){
      state.cards=[saved,...state.cards.filter(c=>c.id!==saved.id)];
      $("inbox").classList.remove("reading");
      toast(state.remote?"已确认并存到远端":"已确认并存入临时内存");
      renderInbox();
      await loadList();
      return;
    }
    $("inbox").hidden=true;
    $("query").placeholder="搜索标题、代码、原因…";
    state.current=saved;state.view="all";state.project=null;
    $("category").innerHTML='<option value="">全部类型</option>'+options(state.categories);
    $("category").value="";$("query").value="";$("sort").value="updated";
    $("notebook").classList.add("reading");
    $("list").scrollTop=0;$("detail").scrollTop=0;
    toast(n?.reviewed&&!saved.reviewed?"已保存修改，需重新复核":"已保存");
    await loadList(saved.id);
  }catch(e){
    $("editorHint").className="err";
    $("editorHint").textContent=e.message;
  }finally{
    saving=false;
    for(const c of form.elements)c.disabled=false;
  }
};
const examples={
  pair:{
    title:"均值正确，样本却配错了",category:"统计方法",source:"合成示例",
    task:"前测 A=2、B=6、C=10，后测 C=13、A=3、B=5。统计同一对象前后变化严格为正的数量。",
    before:"delta = after.values - before.values\ncount = (delta > 0).sum()",
    after:"assert before.index.is_unique and after.index.is_unique\nassert set(before.index) == set(after.index)\ndelta = after.reindex(before.index) - before\ncount = (delta > 0).sum()",
    reason:"直接按行相减会将 A 的前测和 C 的后测相减。整体均值无法发现这种错配。",
    evidence:"按行号只得到 1 个上升对象。按唯一 ID 对齐后，差值为 +1、−1、+3，上升对象是 A 和 C。两种方法的均值都是 +1。",
    prevention:"先验证 ID 唯一且两侧相同，再对齐。打乱行序复算逐个对象的结果。"
  },
  split:{
    title:"同一对象出现在训练集和测试集",category:"数据泄漏",source:"合成示例",
    task:"5 条观测的供体依次为 A B B B C。原训练集为 A B B，测试集为 B C。要评估对新供体的泛化，如何保留全部观测并重新划分？",
    before:"train, test = rows.iloc[:3], rows.iloc[3:]",
    after:"is_test = rows['donor'] == 'C'\ntrain, test = rows[~is_test], rows[is_test]\nassert set(train.donor).isdisjoint(test.donor)",
    reason:"随机按行划分可能让同一对象跨集合。应按稳定的对象标识分组。",
    evidence:"虚构反例中训练集含 A、B，测试集含 B、C，交集为 B。改为训练 A、B、B、B，测试 C 后交集为空，5 条观测全部保留。",
    prevention:"固定分组规则和随机种子，训练前检查所有集合的对象交集。"
  }
};
function example(kind){
  const n=examples[kind];
  showViewer("合成示例 · "+n.category,'<h2>'+esc(n.title)+'</h2>'+parts(n)+
    '<div class="line"><button id="practice" class="primary">打开验证工具</button><button id="useSample">用作录入模板</button></div>');
  $("practice").onclick=()=>tool(kind,true);
  $("useSample").onclick=()=>edit(n);
}
function tokens(s){return s.trim().split(/[\s,，、]+/).filter(Boolean);}
function parsePairs(s){
  const m=new Map();
  for(const item of tokens(s)){
    const match=/^([^=]+)=([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)$/.exec(item);
    if(!match || !Number.isFinite(Number(match[2])))throw Error("请按 ID=数值 填写，用空格或逗号分开。");
    if(m.has(match[1]))throw Error("发现重复 ID，无法一对一配对。");
    m.set(match[1],Number(match[2]));
  }
  return m;
}
function check(kind,a,b){
  if(!tokens(a).length||!tokens(b).length)throw Error("请填写两侧内容。");
  if(kind==="split"){
    const first=new Set(tokens(a)),second=new Set(tokens(b));
    const hits=[...first].filter(x=>second.has(x));
    return "训练集 "+first.size+" 个对象，测试集 "+second.size+" 个对象。\n"+
      (hits.length?"发现 "+hits.length+" 个重叠 ID　"+hits.join("、"):"没有发现重复出现在两组的对象。其他泄漏来源仍需单独排查。");
  }
  const first=parsePairs(a),second=parsePairs(b);
  if(first.size!==second.size||[...first.keys()].some(k=>!second.has(k)))throw Error("两侧 ID 集合不一致，请检查缺失或新增对象。");
  const values=[...second.values()],delta=[],wrong=[];
  let i=0;
  for(const [id,x] of first){delta.push(second.get(id)-x);wrong.push(values[i++]-x);}
  if(![...delta,...wrong].every(Number.isFinite))throw Error("数值超出计算范围。");
  const up=v=>v.filter(x=>x>0).length;
  return "按 ID 配对，"+up(delta)+" 个上升。按行相减，"+up(wrong)+" 个上升。\n"+
    [...first.keys()].map((id,i)=>id+"　"+(delta[i]>0?"+":"")+Number(delta[i].toPrecision(10))).join("\n");
}
function tool(kind,fill=false){
  toggleNav(false);
  const pair=kind==="pair", title=pair?"配对检查":"分组泄漏检查";
  const hints=pair?["A=2 B=6 C=10","C=13 A=3 B=5"]:["A B B","B C"];
  showViewer(title,'<p class="muted">'+(pair?"使用 ID=数值 的形式输入。逐个计算后测减前测，严格大于零记为上升。":"用空格或逗号分隔对象 ID，检查训练和测试两组是否存在交集。")+
    '</p><div class="duo"><label>'+(pair?"前测":"训练集")+'<textarea spellcheck="false" rows="4" maxlength="4000" id="left" placeholder="'+hints[0]+'"></textarea></label>'+
    '<label>'+(pair?"后测":"测试集")+'<textarea spellcheck="false" rows="4" maxlength="4000" id="right" placeholder="'+hints[1]+'"></textarea></label></div>'+
    '<div class="line"><button class="primary" id="run">开始检查</button><button id="demo">填入示例</button></div>'+
    '<pre id="result" class="result" role="status" hidden></pre><p class="privacy">仅在当前页面计算，关闭后清空。请使用代号和最小示例。</p>');
  $("run").onclick=()=>{
    $("result").hidden=false;
    try{$("result").textContent=check(kind,$("left").value,$("right").value);}
    catch(e){$("result").textContent=e.message;}
  };
  for(const id of ["left","right"])$(id).oninput=()=>$("result").hidden=true;
  $("demo").onclick=()=>{$("left").value=hints[0];$("right").value=hints[1];$("run").click();};
  if(fill)$("demo").click();
}
$("filters").onclick=e=>{const b=e.target.closest("[data-view]");if(b)setView(b.dataset.view);};
$("projects").onclick=e=>{const b=e.target.closest("[data-project]");if(b)setView("all",b.dataset.project);};
$("list").onclick=e=>{
  const b=e.target.closest("[data-id]");
  if(b){$("notebook").classList.add("reading");readCard(b.dataset.id);window.scrollTo(0,0);}
};
$("detail").onclick=e=>{const b=e.target.closest("[data-action]");if(b)act(b.dataset.action,b);};
$("openNav").onclick=()=>toggleNav(true);
$("closeNav").onclick=$("shade").onclick=()=>toggleNav(false);
$("new").onclick=$("first").onclick=()=>edit();
$("retry").onclick=()=>loadList();
$("query").oninput=()=>{
  if(state.view==="inbox"){filterInbox();return;}
  clearTimeout(searchTimer);listVersion++;
  $("notebook").classList.remove("reading");
  searchTimer=setTimeout(()=>loadList(null),260);
};
$("category").onchange=$("sort").onchange=()=>renderList(null);
document.querySelectorAll("[data-tool]").forEach(b=>b.onclick=()=>tool(b.dataset.tool));
document.querySelectorAll("[data-example]").forEach(b=>b.onclick=()=>example(b.dataset.example));
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog")===$("editor")?closeEditor():$("viewer").close());
$("viewer").onclose=()=>$("viewBody").replaceChildren();
$("editor").oncancel=e=>{e.preventDefault();closeEditor();};
$("editor").onclose=()=>{form.reset();$("editDiff").replaceChildren();state.editing=state.candidate=null;editorSnapshot="";};
window.addEventListener("beforeunload",e=>{if(dirty()||saving){e.preventDefault();e.returnValue="";}});
window.addEventListener("keydown",e=>{
  if(e.isComposing||$("assistant").open||$("studio").open||$("rubric").open)return;
  if($("editor").open){
    if((e.metaKey||e.ctrlKey)&&e.key==="Enter"&&!saving){e.preventDefault();form.requestSubmit();}
    return;
  }
  if($("viewer").open||e.ctrlKey||e.metaKey||e.altKey||e.target.matches("input,textarea,select"))return;
  if(e.key==="/"){e.preventDefault();$("query").focus();}
  if(e.key==="n")edit();
  if(e.key==="Escape")toggleNav(false);
});
async function start(){
  try{
    if(location.hash.length>1){
      const token=location.hash.slice(1);
      history.replaceState(null,"","/");
      await api("login",{token});
    }
    const setup=await api("setup");
    state.remote=setup.storage==="ssh";
    field("category").innerHTML=options(setup.categories);
    $("category").innerHTML='<option value="">全部类型</option>'+options(setup.categories);
    state.demo=setup.demo;
    setupModels(setup);
    state.categories=setup.categories;
    state.sampleOptions=setup.sample_options;
    $("originFilter").innerHTML='<option value="">全部样本来源</option>'+options(state.sampleOptions.origin);
    if(setup.traces||state.demo)startInbox();
    await loadList();
  }catch(e){notice(e.message);$("loading").hidden=true;offline();}
}
document.addEventListener("DOMContentLoaded",start);
