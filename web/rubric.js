"use strict";

const rubricDialog=$("rubric");
const rubricStages={new:"待生成",draft:"草稿",review:"待审核",returned:"已退回",stale:"需重审",passed:"已通过"};
const ruleFields={criterion:"通过条件",check:"判定依据",counter:"失败反例",alternative:"可接受的等价解"};
const levels=["否决项","核心项","规范项"], bases=["领域建议","方案差异","题面约束","复算证据","新增要求"];
const scopeName={note:"私人错题",sample:"纠错样本"};
let activeRubric=null;

function matchesRubric(c){
  const filter=$("rubricFilter").value;
  if(filter==="note")return c.note_rubric==="review";
  if(filter==="new")return c.stage==="passed"&&!c.sample_rubric;
  return !filter||c.sample_rubric===filter;
}
function rubricBadge(c){
  const s=state.view==="production"&&c.sample_rubric;
  if(s)return '<small class="ruleBadge">样本 Rubric · '+rubricStages[s]+'</small>';
  return c.note_rubric?'<small class="ruleBadge">私人 Rubric · '+rubricStages[c.note_rubric]+'</small>':"";
}
function rubricPanel(n){
  if(n.trashed||n.status!=="confirmed")return "";
  const scopes=n.sample?.stage==="passed"?["sample","note"]:["note"];
  return '<section class="rulePanel">'+scopes.map(scope=>{
    const r=n.rubrics?.[scope],stage=r?.stage||"new";
    const label={new:"生成 Rubric",draft:"继续编辑",review:"审核细则",returned:"修改细则",passed:"查看细则",stale:"重新核对"}[stage];
    return '<div class="line"><b>'+scopeName[scope]+' · Rubric</b>'+
      '<span class="tag '+(stage==="passed"?"confirmed":r?"pending":"")+'">'+rubricStages[stage]+'</span>'+
      action("rubric-"+scope,stage==="review"?"confirmed":"diff",label,"",true)+'</div>';
  }).join("")+'</section>';
}
function rubricContext(n,scope){
  if(scope==="sample")return n.sample.content;
  return {before:n.before,after:n.after,reason:n.reason,evidence:n.evidence};
}
function rubricReference(n,scope){
  const sample=scope==="sample", d=sample?n.sample.content:n;
  const evidence=sample?n.sample.quality.evidence:n.evidence;
  return '<details class="reference"><summary>对照两版方案与证据</summary>'+
    block("任务",d.task)+'<div class="duo">'+block("错误方案",sample?d.wrong:d.before)+
    block("修正方案",sample?d.fixed:d.after)+'</div>'+block("错误归因",sample?d.cause:d.reason)+
    block("验证证据",evidence)+(sample&&d.method==="人工复算"?block("复算步骤",d.test)+
      block("错误结果",d.observed)+block("正确结果",d.expected):"")+
    (sample&&d.method!=="人工复算"?block("原始输入",d.left+" / "+d.right)+
      (d.new_left?block("重新分组",d.new_left+" / "+d.new_right):""):"")+'</details>';
}
function rubricTimeline(r){
  if(!r)return "";
  return '<details class="reference"><summary>审核记录 · 最近 20 次</summary>'+
    r.events.map(e=>'<p>'+esc(fullDate(e.stamp))+' · '+rubricStages[e.stage]+
      (e.reason?' · '+esc(e.reason):"")+'</p>').join("")+'</details>';
}
function ruleCard(item,i,editing,review){
  const label='<strong class="ruleId">R'+(i+1)+'</strong>';
  if(!editing)return '<section class="ruleCard"><div class="ruleHead">'+label+
    '<b>'+esc(item.level)+(item.points?' · '+item.points+' 分':'')+'</b><span class="tag">'+esc(item.basis)+'</span></div>'+
    '<h3 class="ruleCriterion">'+esc(item.criterion)+'</h3>'+
    Object.entries(ruleFields).slice(1).map(([k,t])=>block(t,item[k])).join("")+
    (review?'<label class="ruleTick"><input type="checkbox" class="verified"> 已核对 R'+(i+1)+' 的来源、判据、反例及等价解</label>':"")+'</section>';
  const select=(name,title,values)=>'<select name="'+name+'" aria-label="'+title+'">'+values.map(v=>
    '<option'+(v===item[name]?' selected':'')+'>'+v+'</option>').join("")+'</select>';
  const veto=item.level==="否决项";
  return '<section class="ruleCard"><div class="ruleHead">'+label+select("level","等级",levels)+
    '<label class="points"><input type="number" name="points" min="0" max="100" step="1" value="'+item.points+'"'+(veto?" disabled":"")+'> 分</label>'+
    select("basis","来源",bases)+'<button class="ghost danger" data-rule="remove">删除</button></div>'+
    '<div class="ruleGrid">'+Object.entries(ruleFields).map(([key,title])=>'<label>'+title+
      '<textarea name="'+key+'" rows="'+(key==="check"?3:2)+'" maxlength="1000">'+esc(item[key])+'</textarea></label>').join("")+'</div></section>';
}
function readRules(){
  return [...$("ruleCards").children].map(row=>Object.fromEntries([...row.querySelectorAll("[name]")].map(el=>
    [el.name,el.name==="points"?el.valueAsNumber:el.value])));
}
function ruleSnapshot(){
  return $("ruleCards")&&activeRubric?.editing?JSON.stringify([activeRubric.assist,readRules()]):$("ruleReason")?.value||"";
}
function rulesDirty(){
  return activeRubric&&activeRubric.baseline!==undefined&&activeRubric.baseline!==ruleSnapshot();
}
function ruleSummary(){
  const a=activeRubric, msg=$("ruleMsg");
  if(!a||!msg)return;
  if(a.editing){
    const items=readRules(),total=items.reduce((s,r)=>s+r.points,0);
    msg.textContent=items.length+" 项 · "+(Number.isInteger(total)?total:"分值无效")+" / 100 分";
    msg.classList.toggle("err",total!==100);
  }else if(a.stage==="review"){
    const boxes=[...$("ruleCards").querySelectorAll(".verified")];
    msg.textContent="已核对 "+boxes.filter(c=>c.checked).length+" / "+boxes.length+" 项";
  }else msg.textContent="已通过个人审核 · "+a.saved.items.length+" 项";
}
function renderRules(items){
  const a=activeRubric;
  $("ruleCards").innerHTML=items.map((r,i)=>ruleCard(r,i,a.editing,a.stage==="review")).join("");
  ruleSummary();
}
function ruleMessage(text){
  $("ruleMsg").classList.add("err");$("ruleMsg").textContent=text;
}
function ruleBusy(value){
  activeRubric.busy=value;
  $("rubricBody").inert=$("rubricActions").inert=value;
}
async function proposeRules(){
  const a=activeRubric;
  if(a.busy)return;
  if($("ruleCards").children.length&&!confirm("用新草稿替换当前编辑内容？保存前不会改动已存版本。"))return;
  ruleBusy(true);
  $("ruleMsg").textContent="本机比对中…";
  try{
    const proposal=await api("rubric_generate",{scope:a.scope,source:rubricContext(a.n,a.scope)});
    $("ruleFocus").textContent=proposal.kind+" · "+proposal.focus;
    $("ruleFocus").hidden=false;
    if(a.assist)a.assist=null;
    $("ruleAssist").textContent="";
    renderRules(proposal.items);
    $("rubricBody").scrollTop=0;
  }catch(e){
    ruleMessage(e.message);
    $("ruleFocus").hidden=false;
    $("ruleFocus").textContent="无法生成 · "+e.message+"。可手动添加评分项。";
  }finally{ruleBusy(false);}
}
function openRubric(n,scope){
  const saved=n.rubrics?.[scope],stage=saved?.stage||"new";
  const editing=stage!=="review"&&stage!=="passed",review=stage==="review";
  activeRubric={n,scope,saved,stage,editing,busy:false,assist:saved?.assist};
  $("rubricTitle").textContent=scopeName[scope]+" · Rubric · "+(stage==="new"?"生成草稿":rubricStages[stage]);
  const btn=(op,title,primary=false)=>'<button data-rule="'+op+'" class="'+(primary?"primary":"")+'">'+title+'</button>';
  $("rubricBody").innerHTML='<div class="ruleIntro"><b>'+esc(scope==="sample"?n.sample.content.task:n.title)+'</b>'+
    '<p>'+(scope==="sample"?"仅依据已通过内审的样本。":"仅供私人复盘，与样本细则分开保存。")+
    (editing?"默认本机规则起草，请核对适用条件和新增要求。":"请按任务要求判断，证据不足时退回补充。")+'</p></div>'+
    (stage==="stale"?'<p class="ruleWarning">来源已变化。下方保留旧稿，请重新生成或逐条修订后再送审。</p>':"")+
    (stage==="returned"?'<p class="ruleWarning">退回原因 · '+esc(saved.events[0].reason)+'</p>':"")+
    '<p id="ruleFocus" hidden></p>'+rubricReference(n,scope)+
    '<div class="ruleBar"><span>否决项未通过即不合格。核心项与规范项合计 100 分。</span>'+
    (editing?'<div class="modelButtons">'+btn("generate","本机规则重生成")+(state.demo?"":btn("model","大模型生成"))+'</div>':"")+
    '<p class="assistLabel" id="ruleAssist"></p>'+'</div><div id="ruleCards" spellcheck="false"></div>'+
    (editing?btn("add","＋ 添加评分项"):"")+
    (review?'<label class="ruleTick"><input type="checkbox" id="ruleApproval"> 已确认适用范围、权重和隐私，可在私人库中使用</label>'+
      '<label>退回原因<textarea id="ruleReason" spellcheck="false" rows="2" maxlength="500" placeholder="退回修改时必填"></textarea></label>':"")+
    rubricTimeline(saved);
  $("rubricActions").innerHTML='<span id="ruleMsg" role="status"></span>'+
    (editing?btn("save","保存草稿")+btn("submit","提交审核",true):
    review?btn("return","退回修改")+btn("pass","审核通过",true):btn("reopen","重新编辑"));
  $("ruleAssist").textContent=assistLabel(saved?.assist);
  renderRules(saved?.items||[]);
  activeRubric.baseline=ruleSnapshot();
  rubricDialog.showModal();
  $("rubricBody").scrollTop=0;
  if(!saved)proposeRules();
}
function closeRubric(force=false){
  if(!force&&(activeRubric.busy||rulesDirty()&&!confirm("放弃尚未保存的评分细则或退回意见？")))return;
  ruleBusy(false);
  rubricDialog.close();
  $("rubricBody").replaceChildren();
  $("rubricActions").replaceChildren();
  activeRubric=null;
}
$("closeRubric").onclick=()=>closeRubric();
rubricDialog.oncancel=e=>{e.preventDefault();closeRubric();};
window.addEventListener("beforeunload",e=>{if(rulesDirty()||activeRubric?.busy){e.preventDefault();e.returnValue="";}});
$("rubricBody").oninput=e=>{
  if(e.target.name==="level"){
    const input=e.target.closest(".ruleCard").querySelector("[name=points]");
    input.disabled=e.target.value==="否决项";
    if(input.disabled)input.value=0;
  }
  ruleSummary();
};
$("rubricBody").onclick=e=>{
  const op=e.target.closest("[data-rule]")?.dataset.rule;
  if(!op||activeRubric.busy)return;
  if(op==="model")return startAssistant("rubric",activeRubric.n,activeRubric.scope);
  if(op==="generate")return proposeRules();
  if(op==="add"){
    if($("ruleCards").children.length>=12)return ruleMessage("最多保留 12 项");
    const item={level:"核心项",basis:"新增要求",points:0,criterion:"",check:"",counter:"",alternative:""};
    $("ruleCards").insertAdjacentHTML("beforeend",ruleCard(item,$("ruleCards").children.length,true));
    $("ruleCards").lastElementChild.querySelector("textarea").focus();
  }else if(op==="remove"){
    if(!confirm("删除这条评分项？"))return;
    e.target.closest(".ruleCard").remove();
    [...$("ruleCards").children].forEach((r,i)=>r.querySelector(".ruleId").textContent="R"+(i+1));
  }
  ruleSummary();
};
$("rubricActions").onclick=async e=>{
  const op=e.target.closest("[data-rule]")?.dataset.rule;
  if(!op||activeRubric.busy)return;
  const {n,scope,editing}=activeRubric,payload={id:n.id,rev:n.rev,scope};
  if(editing){payload.items=readRules();payload.assist=activeRubric.assist;}
  if(op==="return")payload.reason=$("ruleReason").value;
  if(op==="pass"){
    payload.checks=[...$("ruleCards").querySelectorAll(".verified")].map(c=>c.checked);
    payload.approved=$("ruleApproval").checked;
    if(!payload.approved||!payload.checks.every(Boolean))return ruleMessage("请逐条审核并确认来源与隐私");
    if($("ruleReason").value.trim())return ruleMessage("请先处理退回意见");
  }
  const verbs={save:"保存草稿",submit:"锁定本版并提交个人审核",pass:"确认审核通过",return:"退回修改",reopen:"撤销通过状态并重新编辑"};
  if(!confirm(scopeName[scope]+" · "+verbs[op]+"？\n"+(state.remote?"保存到远端私人库。":"仅存入内存。")+"不会对外分享。"))return;
  ruleBusy(true);
  $("ruleMsg").textContent="正在保存…";
  try{
    const result=await api("rubric_"+op,payload);
    closeRubric(true);
    state.current=result;
    if(state.view==="production")$("rubricFilter").value="";
    if(["submit","return","reopen"].includes(op))openRubric(result,scope);
    else toast("Rubric · "+rubricStages[result.rubrics[scope].stage]);
    await loadList(result.id);
  }catch(err){ruleBusy(false);ruleMessage(err.message);}
};
