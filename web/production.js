"use strict";

const stageNames={new:"待制题",draft:"草稿",review:"待内审",returned:"已退回",stale:"需重审",passed:"内审通过"};
const studio=$("studio");
const productionStage=c=>c.stage||c.sample?.stage||"new";
const availableSample=c=>!c.trashed&&(c.status==="confirmed"||!!c.stage||!!c.sample);
const stageTag=stage=>'<span class="tag '+(stage==="passed"?"confirmed":stage==="new"?"":"pending")+'">'+stageNames[stage]+'</span>';
function sampleBadge(c){
  return stageTag(productionStage(c))+(c.stage?'<span>'+c.score+'/100</span>':"");
}
function productionNav(){
  const active=state.view==="production", rows=state.cards.filter(availableSample);
  $("productionNav").classList.toggle("active",active);
  $("productionCount").textContent=rows.length;
  $("productionFilter").hidden=!active;
  if(!active)return;
  $("sampleSummary").textContent="已制题 "+rows.filter(c=>c.stage).length+" · 待内审 "+
    rows.filter(c=>c.stage==="review").length+" · 已通过 "+rows.filter(c=>c.stage==="passed").length;
  const selected=$("stageFilter").value;
  $("stageFilter").innerHTML='<option value="">全部进度 · '+rows.length+'</option>'+
    Object.entries(stageNames).map(([key,title])=>'<option value="'+key+'">'+title+' · '+
      rows.filter(c=>productionStage(c)===key).length+'</option>').join("");
  $("stageFilter").value=selected;
}
$("productionNav").onclick=()=>setView("production");
$("rubricFilter").onchange=$("stageFilter").onchange=$("originFilter").onchange=()=>renderList(null);
function matchingSample(c){
  const stage=$("stageFilter").value, origin=$("originFilter").value;
  return availableSample(c)&&matchesRubric(c)&&(!stage||productionStage(c)===stage)&&
    (!origin||c.sample_origin===origin)&&(!$("category").value||c.sample_type===$("category").value);
}

function productionEmpty(){
  const filtered=$("rubricFilter").value||$("stageFilter").value||$("originFilter").value||$("category").value||$("query").value;
  $("list").innerHTML='<div class="empty">'+(filtered?'没有符合筛选条件的错题':'先确认一条私人错题<br>再从这里开始制题')+
    '<br><button id="sampleReset">'+(filtered?"清除筛选":"查看全部错题")+'</button></div>';
  $("sampleReset").onclick=()=>setView(filtered?"production":"all");
  $("detail").innerHTML='<div class="empty">'+icon("pair")+'<h2>从已确认错题制作样本</h2><p>重构题面与纠错对，补充复算证据，再逐项内审。<br>样本仅在私人空间使用。</p></div>';
}

function samplePanel(n){
  if(!availableSample(n))return "";
  const stage=productionStage(n),s=n.sample;
  const label={new:"开始制题",draft:"继续制题",returned:"修改样本",stale:"重新核对",review:"开始内审",passed:"查看样本"}[stage];
  const description=n.status!=="confirmed"?"请先在下方重新确认源错题。":
    stage==="new"?"独立编写题面与纠错对，保留复算依据。":
    stage==="returned"?"退回原因 · "+s.events[0].reason:
    stage==="stale"?"原记录已变化，请检查样本并重新送审。":
    stage==="review"?"检查题意、证据和隐私后再通过。":
    stage==="passed"?"仅供内部使用，未授权对外交付。":
    s.quality.issues[0]||"结构检查已通过，可继续制题并提交内审。";
  return '<div class="review samplePanel"><div><b>纠错样本</b> '+stageTag(stage)+
    (s?' <small>完整度 '+s.quality.score+'/100 · '+esc(s.content.origin||"来源待填")+'</small>':"")+
    '<p>'+esc(description)+'</p></div>'+(n.status==="confirmed"?action("produce",stage==="review"?"confirmed":"edit",label,"primary",true):"")+'</div>';
}

const sampleLabels={domain:"科研领域",error_type:"错误类型",origin:"素材来源",task:"独立题面",wrong:"错误方案",fixed:"修正方案",cause:"错误归因",
  method:"验证方法",test:"复算步骤",observed:"错误结果",expected:"正确结果",left:"原训练集",right:"原测试集",new_left:"修正训练集",new_right:"修正测试集"};
const studioState={note:null,baseline:"",busy:false,sequence:0,timer:null};
function choice(key){
  return '<label>'+sampleLabels[key]+'<select name="'+key+'"><option value="">请选择</option>'+options(state.sampleOptions[key])+'</select></label>';
}
function area(key,placeholder,rows=2){
  return '<label><span id="label-'+key+'">'+sampleLabels[key]+'</span><textarea name="'+key+'" maxlength="4000" rows="'+rows+
    '" placeholder="'+placeholder+'"></textarea></label>';
}
function sampleForm(){
  return '<form id="sampleForm" autocomplete="off" spellcheck="false">'+
    '<div class="trio">'+choice("domain")+choice("error_type")+choice("origin")+'</div>'+
    area("task","给出目标、必要输入和约束，让读者不看原对话也能作答。",3)+
    '<div class="duo">'+area("wrong","独立重构错误方法，不直接粘贴模型输出。",4)+area("fixed","给出修正后的方法或最小代码。",4)+'</div>'+
    area("cause","哪条科研假设被违反？这会怎样影响结论？")+
    '<div class="method">'+choice("method")+'<p class="muted" id="methodHint"></p></div>'+
    '<div id="manual">'+area("test","写明合成反例、检查方法与判断条件。")+'<div class="duo">'+
      area("observed","原方案得到什么？")+area("expected","修正后应得到什么？")+'</div></div>'+
    '<div id="automatic"><div class="duo">'+area("left","")+area("right","")+'</div>'+
    '<div id="revised" class="duo">'+area("new_left","A B B B")+area("new_right","C")+'</div></div></form>'+
    '<div id="quality" role="status"></div>';
}
function methodView(){
  const f=$("sampleForm").elements, method=f.method.value;
  const pair=method==="配对检查",split=method==="分组泄漏检查";
  $("manual").hidden=method!=="人工复算";
  $("automatic").hidden=!(pair||split);
  $("revised").hidden=!split;
  $("label-left").textContent=pair?"前测":"原训练集";
  $("label-right").textContent=pair?"后测":"原测试集";
  f.left.placeholder=pair?"A=2 B=6 C=10":"A B B";
  f.right.placeholder=pair?"C=13 A=3 B=5":"B C";
  $("methodHint").textContent=pair?"用合成 ID 和数值，比较按行与按 ID 相减的上升数。":
    split?"空格分隔合成 ID。修正后各对象的观测数须保持一致。":"提供可独立核对的依据，系统不会执行代码。";
}
function formData(){
  const data=Object.fromEntries(new FormData($("sampleForm")));
  for(const key of ["test","observed","expected","left","right","new_left","new_right"]){
    if($("sampleForm").elements[key].closest("[hidden]"))delete data[key];
  }
  return data;
}
function qualityView(q){
  return '<div class="qualityBox"><b>结构完整度 '+q.score+'/100</b> · 由五项规则计算，科学正确性需人工复核'+
    (q.evidence?'<p>'+esc(q.evidence)+'</p>':"")+
    (q.issues.length?'<p class="warning">'+q.issues.map(esc).join(" · ")+'</p>':"")+'</div>';
}
function checkSample(){
  const seq=++studioState.sequence;
  clearTimeout(studioState.timer);
  $("studioMsg").textContent="本机检查中…";
  $("quality").replaceChildren();
  studioState.timer=setTimeout(async()=>{
    try{
      const q=await api("sample_check",{sample:formData()});
      if(seq!==studioState.sequence)return;
      $("quality").innerHTML=qualityView(q);
      $("studioMsg").textContent="完整度 "+q.score+"/100 · "+(q.issues[0]||"可提交内审");
    }catch(e){if(seq===studioState.sequence)$("studioMsg").textContent=e.message;}
  },220);
}
function sampleTimeline(s){
  if(!s)return "";
  return '<details><summary>制题记录 · 最近 20 次</summary>'+s.events.map(e=>'<p>'+esc(fullDate(e.stamp))+'　'+stageNames[e.stage]+
    (e.reason?' · '+esc(e.reason):"")+'</p>').join("")+'</details>';
}
function reviewView(s){
  const d=s.content,pair=d.method==="配对检查";
  return '<div class="meta">'+[d.domain,d.error_type,d.origin,d.method].map(esc).join(" · ")+'</div>'+
    '<div class="promptBox"><h3>题面预览</h3><p class="text">'+esc(d.task)+'</p></div>'+
    '<h3 class="answerLabel">内部参考 · 以下内容不进入题面</h3>'+
    '<div class="duo">'+block("错误方案",d.wrong)+block("修正方案",d.fixed)+'</div>'+block("错误归因",d.cause)+
    (d.method==="人工复算"?block("复算步骤",d.test)+'<div class="duo">'+block("错误结果",d.observed)+block("正确结果",d.expected)+'</div>':
    '<div class="duo">'+block(pair?"前测":"原训练集",d.left)+block(pair?"后测":"原测试集",d.right)+
    block("修正训练集",d.new_left)+block("修正测试集",d.new_right)+'</div>')+qualityView(s.quality)+
    (s.stage!=="review"?"":'<fieldset id="attest"><legend>逐项内审</legend>'+
      '<label><input type="checkbox" name="independent"> 题意独立，已核对错误归因与修正方法</label>'+
      '<label><input type="checkbox" name="evidence"> 已复算并确认反例对应本题，结果支持修正</label>'+
      '<label><input type="checkbox" name="privacy"> 已检查来源和隐私，有权在私人空间使用</label></fieldset>'+
      '<label>退回原因（退回时必填）<textarea id="returnReason" maxlength="500" rows="2" placeholder="具体指出需要补充的条件或证据"></textarea></label>');
}
function openStudio(n){
  const s=n.sample, stage=productionStage(n);
  const editing=!["review","passed"].includes(stage);
  studioState.note=n;
  studioState.assist=s?.assist;
  $("studioTitle").textContent=(editing?"制作纠错样本":stage==="review"?"复核纠错样本":"内审通过")+" · "+stageNames[stage];
  $("studioBody").innerHTML='<p class="privacy">'+icon("lock")+(editing?
    "请独立编写，仅使用有权处理的内容和合成代号。私人原文不会自动填入。":
    "单人内审仅代表本人核对。不会导出、授权或加入训练。")+'</p>'+
    (stage==="returned"?'<p class="warning">退回原因 · '+esc(s.events[0].reason)+'</p>':"")+
    '<details><summary>对照私人错题 · '+esc(n.title)+'</summary>'+
    block("任务与约束",n.task)+block("AI 原方案",n.before)+block("我的修正",n.after)+
    block("错误原因",n.reason)+block("验证证据",n.evidence)+'</details>'+
    (editing&&!state.demo?'<button id="refine" class="assistButton">'+icon("study")+'大模型语义提纯</button>':"")+
    '<p class="assistLabel" id="sampleAssist"></p>'+(editing?sampleForm():reviewView(s))+sampleTimeline(s);
  $("sampleAssist").textContent=assistLabel(studioState.assist);
  if($("refine"))$("refine").onclick=()=>startAssistant("refine",n,"note");
  const btn=(op,text,primary=false)=>'<button data-sample="'+op+'" class="'+(primary?"primary":"")+'">'+text+'</button>';
  $("studioActions").innerHTML='<span id="studioMsg" role="status"></span>'+
    (editing?btn("save","保存草稿")+btn("submit","提交内审",true):
      stage==="review"?btn("return","退回修改")+btn("pass","内审通过",true):btn("reopen","重新制题"));
  if(editing){
    const f=$("sampleForm");
    const data=s?.content||{method:"人工复算"};
    for(const [key,value] of Object.entries(data))f.elements[key].value=value;
    if(state.demo&&!s&&["配对分析","单细胞分组"].includes(n.project)){
      const pair=n.project==="配对分析";
      const example=examples[pair?"pair":"split"];
      const values={domain:"生物信息学",origin:"合成案例",task:example.task,wrong:example.before,fixed:example.after,cause:example.reason,
        ...(pair?{error_type:"样本错配",method:"配对检查",left:"A=2 B=6 C=10",right:"C=13 A=3 B=5"}:
          {error_type:"分组泄漏",method:"分组泄漏检查",left:"A B B",right:"B C",new_left:"A B B B",new_right:"C"})};
      for(const [key,value] of Object.entries(values))f.elements[key].value=value;
      $("studioBody").querySelector(".privacy").textContent="合成演示 · 已填入独立示例。修改输入可查看检查结果。";
    }
    f.oninput=()=>{methodView();checkSample();};
    f.onsubmit=e=>e.preventDefault();
    methodView();checkSample();
  }
  studioState.baseline=studioSnapshot();
  studio.showModal();
  $("studioBody").scrollTop=0;
}
function studioSnapshot(){
  return $("sampleForm")?JSON.stringify([studioState.assist,Object.fromEntries(new FormData($("sampleForm")))]):$("returnReason")?.value||"";
}
function studioDirty(){return studio.open&&studioSnapshot()!==studioState.baseline;}
function closeStudio(){
  if(studioState.busy||studioDirty()&&!confirm("放弃尚未保存的输入？"))return;
  resetStudio();
}
function resetStudio(){
  clearTimeout(studioState.timer);
  studioState.sequence++;
  studio.close();
  $("studioBody").replaceChildren();
  studioState.note=null;
}
$("closeStudio").onclick=closeStudio;
studio.oncancel=e=>{e.preventDefault();closeStudio();};
window.addEventListener("beforeunload",e=>{if(studioDirty()||studioState.busy){e.preventDefault();e.returnValue="";}});
$("studioActions").onclick=async e=>{
  const op=e.target.closest("[data-sample]")?.dataset.sample;
  if(!op||studioState.busy)return;
  const n=studioState.note,payload={id:n.id,rev:n.rev};
  if($("sampleForm")){payload.sample=formData();payload.assist=studioState.assist;}
  if(op==="return")payload.reason=$("returnReason").value;
  if(op==="pass"){
    payload.checks=Object.fromEntries([...$("attest").querySelectorAll("input")].map(c=>[c.name,c.checked]));
    if(!Object.values(payload.checks).every(Boolean)){$("studioMsg").textContent="请逐项完成内审";return;}
    if($("returnReason").value.trim()){$("studioMsg").textContent="请先处理退回意见";return;}
  }
  const messages={save:"保存这份私人草稿",submit:"保存并锁定本版，提交个人内审",return:"附上原因并退回修改",pass:"确认本版通过内审",reopen:"撤销内审通过状态，重新制题。关联的样本评分细则将需要重审"};
  if(!confirm(messages[op]+"？\n"+(state.remote?"保存到远端私人库。":"仅存入内存。")+"不会对外分享。"))return;
  studioState.busy=true;
  clearTimeout(studioState.timer);studioState.sequence++;
  $("studioMsg").textContent="正在保存…";
  $("studioBody").inert=true;$("studioActions").inert=true;
  try{
    const result=await api("sample_"+op,payload);
    resetStudio();
    state.current=result;
    if(state.view==="production"){
      $("rubricFilter").value=$("stageFilter").value=$("category").value=$("originFilter").value=$("query").value="";
    }
    toast("纠错样本 · "+stageNames[result.sample.stage]);
    await loadList(result.id);
  }catch(err){$("studioMsg").textContent=err.message;}
  finally{studioState.busy=false;$("studioBody").inert=false;$("studioActions").inert=false;}
};
