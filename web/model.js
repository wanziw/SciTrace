"use strict";

const assistant=$("assistant");
const modelFields={task:"任务与约束",wrong:"错误方案",fixed:"修正方案",cause:"错误归因",evidence:"复算线索（可留空）"};
const modelTitles={refine:"语义提纯",rubric:"生成 Rubric"};
let sessionModel=null, providers={}, draftJob=null, modelBusy=false;

function setupModels(setup){
  providers=setup.providers;
  $("modelSetup").hidden=setup.demo;
  showService(setup.model);
}
function showService(service){
  sessionModel=service;
  $("modelStatus").textContent=service?service.title.split(" · ")[0]:"未启用";
}
function assistLabel(assist){
  return assist?"模型辅助 · "+(providers[assist.provider]?.title||assist.provider)+" / "+assist.model+" · 仍需人工核对":"";
}
function modelBtn(op,title,primary=false){
  return '<button data-model="'+op+'" class="'+(primary?"primary":"")+'">'+title+'</button>';
}
function showStep(title,body,actions){
  $("assistantTitle").textContent=title;
  $("assistantBody").innerHTML=body;
  $("assistantActions").innerHTML='<span id="modelMessage" role="status"></span>'+actions;
  if(!assistant.open)assistant.showModal();
  $("assistantBody").scrollTop=0;
}
function cancelPreview(){
  if(!draftJob?.ticket)return;
  const ticket=draftJob.ticket;
  draftJob.ticket=null;
  api("model_cancel",{ticket}).catch(()=>{});
}
function closeAssistant(){
  if(modelBusy)return;
  cancelPreview();
  assistant.close();
  $("assistantBody").replaceChildren();
  $("assistantActions").replaceChildren();
  draftJob=null;
}
function modelSettings(){
  showStep("模型设置 · 仅本次启动",
    '<p class="privacy">'+icon("lock")+'密钥仅保留在本机服务内存，不写入私人库。配置后，仍需逐次预览并确认才会请求模型。关闭启动窗口后清除配置。</p>'+
    (sessionModel?'<p class="modelDest">已配置 · '+esc(sessionModel.model)+'<br>'+esc(sessionModel.endpoint)+'</p>':"")+
    '<label>服务<select id="provider">'+Object.entries(providers).map(([k,v])=>'<option value="'+esc(k)+'">'+esc(v.title)+'</option>').join("")+'</select></label>'+
    '<label>模型名称<input id="modelName" autocomplete="off" maxlength="100" spellcheck="false"></label>'+
    '<label id="apiLabel">API Key<input id="modelKey" type="password" autocomplete="off" maxlength="512" placeholder="输入本次启动使用的密钥"></label>'+
    '<label id="portLabel">本机端口<input id="localPort" type="number" min="1024" max="65535" value="11434"></label>'+
    '<p id="providerHint" class="muted"></p>',
    (sessionModel?modelBtn("clear","停用并清除"):"")+modelBtn("configure",draftJob?"配置并继续":"应用配置",true));
  const provider=$("provider");
  provider.onchange=()=>{
    const local=provider.value==="local";
    $("apiLabel").hidden=local;
    $("portLabel").hidden=!local;
    $("modelKey").value="";
    $("modelName").value=providers[provider.value].default;
    $("providerHint").textContent=local?
      "请先自行启动兼容 Chat Completions 的本机服务。地址为 127.0.0.1，路径为 /v1/chat/completions。请确认服务是否会转发数据。":
      "使用你有权使用的服务和材料。调用可能产生费用，服务商可能留存请求。配置时不会发送测试请求。";
  };
  provider.value=sessionModel?.provider||"qwen";
  provider.onchange();
  if(sessionModel){
    $("modelName").value=sessionModel.model;
    if(sessionModel.provider==="local")$("localPort").value=new URL(sessionModel.endpoint).port;
  }
}
$("modelSetup").onclick=()=>{toggleNav(false);modelSettings();};
$("modelClose").onclick=closeAssistant;
assistant.oncancel=e=>{e.preventDefault();closeAssistant();};
window.addEventListener("beforeunload",e=>{if(modelBusy){e.preventDefault();e.returnValue="";}});

function selectedFields(n,scope){
  if(scope==="note")return {task:n.task,wrong:n.before,fixed:n.after,cause:n.reason,
    evidence:n.evidence.includes("AI 回复摘录")?"":n.evidence};
  const {task,wrong,fixed,cause}=n.sample.content;
  const s=n.sample.content;
  return {task,wrong,fixed,cause,evidence:s.method==="人工复算"?
    ["复算步骤 · "+s.test,"错误结果 · "+s.observed,"正确结果 · "+s.expected].join("\n"):n.sample.quality.evidence};
}
function startAssistant(job,n,scope){
  if(state.demo||modelBusy)return;
  draftJob={job,scope,raw:selectedFields(n,scope)};
  if(sessionModel){
    showStep(modelTitles[job],"<p>正在本机检查材料…</p>","");
    handleModel("edit");
  }else modelSettings();
}
function editSource(){
  const d=draftJob;
  showStep(modelTitles[d.job]+" · 核对材料",
    '<p class="privacy">'+icon("lock")+'来自'+scopeName[d.scope]+'，仅在本机预处理。每栏最多发送 6000 字。请替换私有样本名和未发表代号，移除路径、密钥和无关信息。此处修改不会改变原记录。</p>'+
    Object.entries(modelFields).map(([k,label])=>'<label>'+label+'<textarea class="outgoing" id="out-'+k+'" rows="'+(k==="wrong"||k==="fixed"?4:2)+'" spellcheck="false" autocomplete="off"></textarea></label>').join(""),
    modelBtn("preview","预览发送内容",true));
  for(const [k,v] of Object.entries(d.fields))$("out-"+k).value=v;
}
function previewSend(preview){
  const {service,payload,ticket}=preview;
  draftJob.ticket=ticket;
  showService(service);
  showStep(modelTitles[draftJob.job]+" · 发送前确认",
    '<p class="modelDest"><b>'+esc(service.title)+' · '+esc(service.model)+'</b><br>'+esc(service.endpoint)+'</p>'+
    '<p>下方为本次发送的全部研究材料。预览 5 分钟内有效，只能发送一次。</p>'+
    '<pre class="modelPreview">'+esc(payload.messages[1].content)+'</pre>'+
    '<details><summary>系统指令与请求参数</summary><pre class="modelPreview">'+esc(payload.messages[0].content)+'\n'+
      esc(JSON.stringify({...payload,messages:undefined}))+'</pre></details>'+
    '<label class="modelTick"><input type="checkbox" id="consent">我已核对脱敏结果，有权将这些内容发送至上述服务，并了解可能的留存和费用。</label>',
    modelBtn("edit","返回修改")+modelBtn("run","确认发送一次",true));
}
function previewResult(result){
  draftJob.result=result;
  const refine=draftJob.job==="refine";
  const cards=refine?Object.entries(result.draft).map(([k,v])=>block(modelFields[k],v)).join(""):
    result.items.map((r,i)=>ruleCard(r,i,false,false)).join("");
  showStep(modelTitles[draftJob.job]+" · 核对模型草稿",
    '<p class="modelDest">'+esc(assistLabel(result.assist))+'</p>'+
    (result.gaps.length?'<div class="ruleWarning"><b>待核实</b>'+result.gaps.map(g=>'<p>'+esc(g)+'</p>').join("")+'</div>':"")+
    '<details><summary>对照已发送的材料</summary>'+Object.entries(draftJob.fields).map(([k,v])=>block(modelFields[k],v)).join("")+'</details>'+
    cards+'<p class="privacy">'+(refine?"采纳将替换题面、错解、修正、归因四个编辑字段。分类、来源、证据仍由你填写并核实。":
    "采纳将替换当前编辑中的评分项。请逐条检查等价解、反例及权重。")+'待核实提示不会写入。保存和审核仍需单独操作。</p>',
    modelBtn("discard","丢弃")+modelBtn("adopt","采纳到编辑器",true));
}
function adoptDraft(){
  const {result,job}=draftJob;
  if(job==="refine"){
    const f=$("sampleForm").elements;
    for(const [key,value] of Object.entries(result.draft))f[key].value=value;
    studioState.assist=result.assist;
    $("sampleAssist").textContent=assistLabel(result.assist);
    checkSample();
    $("studioBody").scrollTop=0;
  }else{
    activeRubric.assist=result.assist;
    $("ruleAssist").textContent=assistLabel(result.assist);
    $("ruleFocus").hidden=true;
    renderRules(result.items);
    $("rubricBody").scrollTop=0;
  }
  closeAssistant();
}
async function handleModel(op){
  if(!op||modelBusy)return;
  if(op==="discard")return closeAssistant();
  if(op==="adopt")return adoptDraft();
  modelBusy=true;
  $("assistantBody").inert=$("assistantActions").inert=true;
  $("modelMessage").textContent=op==="run"?"正在生成，原稿会保留…":"本机处理中…";
  try{
    if(op==="clear"){
      await api("model_clear");
      showService(null);modelSettings();return;
    }
    if(op==="configure"){
      const config={provider:$("provider").value,model:$("modelName").value.trim(),key:$("modelKey").value.trim(),port:$("localPort").valueAsNumber};
      $("modelKey").value="";
      showService(await api("model_configure",config));
      if(!draftJob){modelBusy=false;closeAssistant();toast("配置已应用，尚未调用模型");return;}
      op="edit";
    }
    if(op==="edit"){
      cancelPreview();
      if(!draftJob.fields){draftJob.fields=await api("model_mask",{fields:draftJob.raw});delete draftJob.raw;}
      editSource();
    }else if(op==="preview"){
      const fields=Object.fromEntries(Object.keys(modelFields).map(k=>[k,$("out-"+k).value.trim()]));
      draftJob.fields=fields;
      previewSend(await api("model_preview",{job:draftJob.job,fields}));
    }else if(op==="run"){
      if(!$("consent").checked)throw Error("请核对发送内容并勾选确认");
      const ticket=draftJob.ticket;
      draftJob.ticket=null;
      previewResult(await api("model_run",{ticket,approved:true}));
    }
  }catch(e){
    if(op==="run"&&!draftJob.ticket)editSource();
    $("modelMessage").textContent=e.message;
    $("modelMessage").className="err";
  }finally{
    modelBusy=false;
    $("assistantBody").inert=$("assistantActions").inert=false;
  }
}
$("assistantActions").onclick=e=>handleModel(e.target.closest("[data-model]")?.dataset.model);
