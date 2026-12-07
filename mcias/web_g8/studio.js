"use strict";
/* MCIAS G8: same-origin, no patient details, no persistent auth tokens. */
(() => {
  const byId = name => document.getElementById(name);
  const app = {token:null, executiveAccess:null, view:"summary", tasks:[], reports:[]};
  const names = {
    executive:["مركز دعم القرار","تحليلات مالية موثقة من تقارير G7؛ النتائج لا تقرر الدفع أو التغطية."],
    summary:["التحليل التاريخي للمطالبات","مؤشرات وصفية قابلة للتتبع إلى نسخ التقارير المالية."],
    signals:["إشارات للمراجعة","نتائج احتمالية تحتاج تدقيقاً بشرياً ولا تعني احتيالاً."],
    scenario:["المحاكاة الافتراضية","افتراضات تحليلية لا تعدّل السقوف أو الخصومات أو المطالبات."],
    studio:["استوديو المهام","إدارة الإصدارات والاختبارات والمراجعة المستقلة للمؤشرات."]
  };
  const taskStates = {draft:"مسودة",tested:"مُختبَرة",activated:"نشطة",deactivated:"موقوفة"};
  const dimensions = {provider:"مقدم الخدمة",service:"الخدمة",month:"الشهر"};
  const indicators = {hold_rate:"نسبة المطالبات المعلقة",provider_claimed_share:"تركيز المطالبات على مقدم خدمة"};

  function el(tag, content, cls) {
    const e=document.createElement(tag);
    if(content!==undefined && content!==null) e.textContent=String(content);
    if(cls)e.className=cls;
    return e;
  }
  function empty(name){const n=byId(name);n.replaceChildren();return n;}
  function warn(content,error=false) {
    const n=byId("g8Notice");n.textContent=String(content||"");
    n.hidden=!content;n.className=error?"notice error":"notice";
  }
  function value(input){return byId(input).value.trim();}
  function fmt(data){
    if(data===null||data===undefined)return "—";
    const s=String(data);
    if(!/^\d+(?:\.\d+)?$/.test(s))return s;
    const [x,y]=s.split(".");
    return x.replace(/\B(?=(\d{3})+(?!\d))/g,",")+(y===undefined?"":"."+y);
  }
  function brief(s,count=20){s=String(s||"—");return s.length>count?s.slice(0,count)+"…":s;}
  async function api(path, data, method="GET") {
    const headers={"Accept":"application/json"}, token=app.token;
    if(token) headers.Authorization="Bearer "+token;
    if(data!==undefined)headers["Content-Type"]="application/json";
    const response=await fetch(path,{method,headers,
      body:data===undefined?undefined:JSON.stringify(data),
      cache:"no-store",credentials:"omit",referrerPolicy:"no-referrer"});
    if(response.status===401 && token && app.token===token) {
      authReset();throw new Error("انتهت الجلسة. يرجى تسجيل الدخول من جديد.");
    }
    if(!response.ok) {
      let detail="";
      try {
        const d=await response.json();
        detail=typeof d.detail==="string"?d.detail:"";
      }catch(_error){}
      const message=response.status===403?"صلاحيات المستخدم لا تسمح بهذا الإجراء."
        :response.status===404?"لم يتم العثور على المرجع المطلوب."
        :response.status===409?"تعذّر تنفيذ هذا الإجراء بسبب حالة المراجعة أو سلامة السجلات."
        :response.status===422?"يرجى التحقق من شروط الإدخال أو حد المجموعة المسموح."
        :"تعذّر الاتصال بالواجهة ("+response.status+").";
      throw new Error(message+(detail && ![401,403].includes(response.status)?" "+detail:""));
    }
    return response.status===204?null:response.json();
  }
  function authReset() {
    app.token=null;app.executiveAccess=null;app.tasks=[];app.reports=[];
    resetExecutive();
    updateExecutiveLanguage();
    byId("workArea").hidden=true;byId("loginSection").hidden=false;
    byId("logout").hidden=true;
    byId("g8Connected").classList.remove("connected");
    byId("connectionText").textContent="غير متصل";
    byId("password").value="";byId("otp").value="";
    empty("summaryOutput");empty("signalsOutput");empty("simulationOutput");empty("taskList");empty("executiveOutput");
    byId("manualSources").value="";
  }
  async function login(event){
    event.preventDefault();
    const button=byId("loginBtn");button.disabled=true;warn("");
    try{
      const credentials={username:value("user"),password:byId("password").value};
      if(value("otp"))credentials.totp_code=value("otp");
      const result=await api("/api/v1/auth/login",credentials,"POST");
      if(!result.access_token)throw new Error("لم يصدر رمز جلسة.");
      app.token=result.access_token;
      byId("loginSection").hidden=true;byId("workArea").hidden=false;
      byId("logout").hidden=false;
      byId("g8Connected").classList.add("connected");
      byId("connectionText").textContent="جلسة نشطة";
      byId("password").value="";byId("otp").value="";
      await Promise.all([loadReports(),loadTasks(),loadExecutiveAccess()]);
    }catch(error){warn(error.message,true);}
    finally{button.disabled=false;}
  }
  function changeView(view) {
    if(!names[view])return;
    app.view=view;
    document.querySelectorAll("[data-view]").forEach(button=>{
      const selected=button.dataset.view===view;
      button.classList.toggle("is-active",selected);
      if(selected)button.setAttribute("aria-current","page");
      else button.removeAttribute("aria-current");
    });
    for(const key of Object.keys(names))byId("view-"+key).hidden=key!==view;
    byId("currentTitle").textContent=names[view][0];
    byId("currentDescription").textContent=names[view][1];
    warn("");
    if(view==="studio")void loadTasks();
    if(view==="executive") updateExecutiveLanguage();
  }
  function selectedReports() {
    const manual=value("manualSources");
    const ids=manual?manual.split(/[,\n،;]/).map(s=>s.trim()).filter(Boolean):
      Array.from(byId("sources").selectedOptions,option=>option.value);
    if(ids.length<1||ids.length>12||new Set(ids).size!==ids.length||
       ids.some(s=>s.length>36||!s))throw new Error("حدد من 1 إلى 12 معرّف تقرير مختلف، دون تكرار.");
    return ids;
  }
  function updateSelection() {
    let count=0;
    try{count=selectedReports().length;}catch(_error){}
    byId("selectionCaption").textContent=count?"مصادر محددة: "+count:
      "يرجى اختيار مصدر أو إدخال معرّف التقرير.";
  }
  async function loadReports(){
    const selector=empty("sources");
    try {
      const response=await api("/api/v1/report-explorer/snapshots?limit=100&offset=0");
      app.reports=response.items;
      if(!app.reports.length){
        selector.append(el("option","لا توجد نسخ G7 محفوظة"));
        selector.firstChild.disabled=true;return;
      }
      for(const report of app.reports){
        const label="v"+report.version+" | "+brief(report.batch_id,12)+
                    " | "+report.summary.total_claims+" مطالبة";
        const option=el("option",label);
        option.value=report.id;
        selector.append(option);
      }
      selector.firstChild.selected=true;
      updateSelection();
    }catch(error) {
      selector.append(el("option","لا يمكن استعراض قائمة التقارير بهذه الصلاحية."));
      selector.firstChild.disabled=true;
      byId("selectionCaption").textContent="يمكن إدخال معرّفات التقارير يدوياً.";
    }
  }
  async function loadTasks(){
    const area=empty("taskList"), selector=empty("approvedTask");
    try{
      const result=await api("/api/v1/intelligence/studio/tasks?limit=100&offset=0");
      app.tasks=result.items;
      if(!result.items.length) area.append(el("div","لا توجد مهام تحليل محفوظة بعد.","empty-state"));
      for(const task of result.items){
        const item=el("div",null,"g8-task"),
              title=el("div",null,"g8-task-title"),
              controls=el("div",null,"g8-task-actions"),
              status=el("span",taskStates[task.status]||task.status,
                        "g8-badge"+(task.status==="activated"?" ready":
                                    task.status==="tested"?" warning":""));
        title.append(el("strong",task.code+" · v"+task.version),
                     el("small","SHA-256 "+brief(task.configuration_fingerprint,30)));
        controls.append(status);
        const transitions = task.status==="draft"?[["test","إجراء الاختبار"]]:
          task.status==="tested"?[["activate","تفعيل بموافقة مستقلة"]]:
          task.status==="activated"?[["deactivate","إيقاف"]]:[];
        for(const [action,label] of transitions) {
          const btn=el("button",label,"btn btn-ghost g8-small-button");
          btn.type="button";
          btn.addEventListener("click",()=>void taskAction(task,action));
          controls.append(btn);
        }
        item.append(title,controls);area.append(item);
        if(task.status==="activated"){
          const option=el("option",task.code+" — v"+task.version);
          option.value=task.id;selector.append(option);
        }
      }
      if(!selector.childElementCount) {
        const option=el("option","لا يوجد مؤشر نشط ومختبَر.");
        option.value="";option.disabled=true;selector.append(option);
      }
    }catch(error){
      area.append(el("div","لا توجد صلاحية للاطلاع على مهام الاستوديو.","empty-state"));
      selector.append(el("option","تحتاج صلاحية عرض مهام الاستوديو."));
      selector.firstChild.disabled=true;
    }
  }
  function resultHeader(run,title){
    const node=el("div",null,"g8-result-head");
    const text=el("div");
    text.append(el("h3",title),
                el("small","نتيجة محفوظة: "+brief(run.id,25),
                  "g8-source-fingerprint"));
    node.append(text,el("span","للمراجعة فقط","g8-badge"));
    return node;
  }
  function sourceFoot(run) {
    const p=el("p",null,"g8-note");
    const sourceList=run.sources.map(s=>"v"+s.version+" / "+brief(s.fingerprint,14)).join("، ");
    p.textContent="تتبع المصدر: "+sourceList+".  بصمة التحليل: "+brief(run.fingerprint,26)+
                  " — لا تُصدر القرارات المالية من هذه المخرجات.";
    return p;
  }
  function table(headings,records){
    const wrapper=el("div",null,"g8-data-grid");
    const t=el("table"),head=el("thead"),tr=el("tr"),body=el("tbody");
    headings.forEach(h=>tr.append(el("th",h)));
    head.append(tr);
    for(const row of records){
      const line=el("tr");
      row.forEach(cell=>line.append(el("td",cell)));
      body.append(line);
    }
    t.append(head,body);wrapper.append(t);return wrapper;
  }
  function renderSummary(run) {
    const area=empty("summaryOutput"),output=run.result.output;
    const panel=el("article",null,"panel");
    panel.append(resultHeader(run,"توزيع المطالبات حسب "+(dimensions[output.dimension]||output.dimension)));
    panel.append(el("p","إجمالي عينة المطالبات: "+output.denominator_count+
                      " | مجموعات محجوبة: "+output.suppressed_groups,"g8-note"));
    const rows=output.groups.map(x=>[
      x.group==="__suppressed__"?"مجموعات صغيرة محجوبة":x.group,
      x.currency,String(x.count),String(x.approved_count),String(x.held_count),
      fmt(x.claimed),fmt(x.payable),fmt(x.deductions),
      x.hold_rate_percent===null?"—":brief(x.hold_rate_percent,9)+"%"
    ]);
    if(rows.length)panel.append(table(
      ["المجموعة","العملة","عدد المطالبات","معتمدة","معلقة",
       "المطالب به","صافي المستحق","الخصومات","نسبة التعليق"],rows));
    else panel.append(el("div","لا توجد بيانات مطابقة في هذا المصدر.","empty-state"));
    panel.append(sourceFoot(run));area.append(panel);
  }
  function renderSignals(run){
    const area=empty("signalsOutput"),out=run.result.output;
    const panel=el("article",null,"panel");
    panel.append(resultHeader(run,"إشارات للمراجعة — "+(indicators[out.indicator]||out.indicator)));
    panel.append(el("p","عدد العناصر المفحوصة: "+out.sources_count+
      ". تنبيه إحصائي وليس تشخيصاً أو اتهاماً. يجب فحص الإيجابيات الكاذبة.","g8-note"));
    area.append(panel);
    if(!out.findings.length)area.append(el("div","لم تظهر إشارات تتجاوز العتبة والعينة المطلوبة. هذا لا يعني غياب المخاطر.","empty-state"));
    for(const [index,signal] of out.findings.entries()){
      const item=el("article",null,"panel g8-signal"),
            head=el("div",null,"g8-result-head");
      head.append(el("h3",(dimensions[signal.dimension]||signal.dimension)+" : "+
                            signal.group+" / "+signal.currency),
                  el("span","إشارة تحتاج مراجعة","g8-badge warning"));
      item.append(head,el("p","نتيجة تجاوز العتبة ضمن عينة محددة؛ لا يترتب عليها إجراء تلقائي."));
      const dl=el("dl",null,"g8-signal-metrics");
      for(const [label,val] of [
        ["المؤشر المرصود",brief(signal.observed_percent,9)+"%"],
        ["عتبة الإشارة",signal.threshold_percent+"%"],
        ["خط الأساس",brief(signal.baseline_percent,9)+"%"],
        ["حجم العينة",signal.sample_count+" / "+signal.cohort_count],
        ["البسط",fmt(signal.numerator)],["المقام",fmt(signal.denominator)]
      ]){
        const block=el("div");
        block.append(el("dt",label),el("dd",val));dl.append(block);
      }
      item.append(dl);
      const form=el("form",null,"g8-inline-form");
      const state=el("select");
      for(const [code,label] of [
        ["needs_followup","تحتاج متابعة"],
        ["false_positive","إشارة غير صحيحة بعد المراجعة"],
        ["insufficient_evidence","أدلة غير كافية"]
      ]) {
        const option=el("option",label);option.value=code;state.append(option);
      }
      const reason=el("select");
      for(const [code,label] of [
        ["NEEDS_SOURCE_REVIEW","مراجعة المصدر"],
        ["DATA_QUALITY","جودة البيانات"],
        ["CONTEXT_EXPLAINS","السياق يفسر الإشارة"],
        ["NOT_REPRODUCIBLE","غير قابلة للتكرار"],
        ["NEEDS_POLICY_REVIEW","مراجعة السياسة"],
        ["OTHER_REVIEW","مراجعة أخرى"]
      ]) {
        const option=el("option",label);option.value=code;reason.append(option);
      }
      const button=el("button","تسجيل مراجعة مستقلة","btn btn-outline g8-small-button");
      button.type="submit";
      form.append(state,reason,button);
      form.addEventListener("submit",async event=>{
        event.preventDefault();button.disabled=true;
        try{
          await api("/api/v1/intelligence/runs/"+encodeURIComponent(run.id)+
            "/signals/"+index+"/reviews",
            {disposition:state.value,reason_code:reason.value},"POST");
          warn("تم تسجيل المراجعة كحدث جديد؛ الإصدار القديم لم يتغير.");
          await loadReviewSummary(run.id,panel);
        }catch(error){warn(error.message,true);}
        finally{button.disabled=false;}
      });
      item.append(form);area.append(item);
    }
    void loadReviewSummary(run.id,panel);
  }
  async function loadReviewSummary(runId,panel){
    try{
      const item=await api("/api/v1/intelligence/runs/"+encodeURIComponent(runId)+"/review-summary");
      const denominator=item.reviewed_signals;
      const ratio=item.false_positive_rate_among_reviewed;
      let title=panel.querySelector(".g8-feedback-summary");
      if(!title){title=el("p",null,"g8-note g8-feedback-summary");panel.append(title);}
      title.textContent="المراجعات المستقلة: "+denominator+" / "+item.signal_count+
        "؛ الإشارات الإيجابية الكاذبة: "+item.by_disposition.false_positive+
        "؛ نسبتها من المراجَعة فقط: "+(ratio===null?"غير محددة":brief(ratio,8)+"%");
    }catch(_error){/* review metrics require separate read permission */}
  }
  function renderScenario(run){
    const area=empty("simulationOutput"),out=run.result.output;
    const panel=el("article",null,"panel");
    panel.append(resultHeader(run,"سيناريو افتراضي بنسبة "+
      out.assumption.approved_payable_reduction_percent+"%"));
    panel.append(el("p","المحاكاة للمقارنة فقط، ولا تغيّر مبالغ G5/G6/G7 أو تنشئ تعليمات صرف.","g8-note"));
    const cards=el("div",null,"g8-scenario-grid");
    for(const item of out.by_currency){
      const card=el("div",null,"g8-scenario-item");
      card.append(el("strong",item.currency+" — "+item.approved_count+" مطالبة معتمدة"),
        el("p","المستحق المسجل (خط الأساس)"),
        el("div",fmt(item.baseline_payable),"g8-figure"),
        el("p","المستحق الافتراضي"),
        el("div",fmt(item.hypothetical_payable),"g8-figure"),
        el("p","الفارق الافتراضي: "+fmt(item.hypothetical_difference)));
      cards.append(card);
    }
    panel.append(cards,sourceFoot(run));area.append(panel);
  }
  async function run(event,kind) {
    event.preventDefault();warn("");
    let reportIds;
    try{reportIds=selectedReports();}catch(error){warn(error.message,true);return;}
    const params=kind==="summary"?
      {dimension:value("summaryDimension"),min_group_size:Number(value("summaryPrivacy"))}:
      kind==="simulation"?{reduction_percent:value("assumedReduction")}:{};
    const taskId=kind==="signals"?value("approvedTask"):null;
    if(kind==="signals"&&!taskId){warn("يجب تحديد مؤشر مختبَر ونشط.",true);return;}
    const btn=event.submitter;if(btn)btn.disabled=true;
    try{
      const result=await api("/api/v1/intelligence/runs",
        {kind,report_ids:reportIds,parameters:params,task_id:taskId},"POST");
      if(kind==="summary")renderSummary(result);
      if(kind==="signals")renderSignals(result);
      if(kind==="simulation")renderScenario(result);
      warn("تم حفظ نتيجة التحليل ببصمة ومستندات مصدرية ثابتة.");
    }catch(error){warn(error.message,true);}
    finally{if(btn)btn.disabled=false;}
  }
  async function createTask(event){
    event.preventDefault();warn("");
    const code=value("taskCode");
    const indicator=value("indicator");
    const dimension=indicator==="provider_claimed_share"?"provider":value("taskDimension");
    const body={code,configuration:{
      source:"g7_frozen_report_snapshots",indicator,dimension,
      threshold_percent:value("taskThreshold"),
      min_group_size:Number(value("taskMin"))
    }};
    const btn=event.submitter;if(btn)btn.disabled=true;
    try{
      const task=await api("/api/v1/intelligence/studio/tasks",body,"POST");
      warn("تم إنشاء مسودة "+task.code+" الإصدار "+task.version+
           ". يجب إجراء اختبار ومراجعة من حساب مستقل قبل التفعيل.");
      await loadTasks();
    }catch(error){warn(error.message,true);}
    finally{if(btn)btn.disabled=false;}
  }
  async function taskAction(task,action){
    const label={test:"الاختبار",activate:"التفعيل",deactivate:"الإيقاف"}[action]||action;
    warn("");
    try{
      const event=await api("/api/v1/intelligence/studio/tasks/"+
        encodeURIComponent(task.id)+"/"+action,{},"POST");
      warn("تم تنفيذ "+label+" وتوثيق الحدث رقم "+event.version+
           ". هذا إجراء هندسي ولا يمثل اعتماداً مؤسسياً نهائياً.");
      await loadTasks();
    }catch(error){warn(error.message,true);}
  }
  let executiveLocale="ar", executiveSequence=0, executiveLast=null;
  const operations={
    spend:["الإنفاق حسب العملة","Spending by currency"],
    drivers:["تفكيك تغير الإنفاق","Spending change drivers"],
    providers:["بطاقة مقدمي الخدمات","Provider scorecards"],
    signals:["إشارات للمراجعة","Review signals"],
    scenario:["اختبار أثر تخفيض المستحق","Payable reduction scenario"],
    forecast:["التنبؤ بالإنفاق","Spending forecast"],
    query:["التحليل المخصص","Custom analysis"],
    ask:["اسأل MCIAS","Ask MCIAS"]
  };
  const execLabels={
    currency:["العملة","Currency"],claimed:["المبالغ المطالب بها","Claimed"],
    approved_payable:["المستحق المعتمد (ليس مدفوعاً)","Approved payable (not paid)"],
    payable:["المستحق المعتمد","Approved payable"],deductions:["الخصومات المعتمدة","Approved deductions"],
    approved_deductions:["الخصومات المعتمدة","Approved deductions"],held_claimed:["المبالغ المعلقة","Held claimed"],
    claimed_total:["إجمالي المطالبات","Total claimed"],paid:["المبالغ المدفوعة","Paid amounts"],
    recovered:["المبالغ المستردة فعلياً","Actual recoveries"],budget:["الميزانية","Budget"],
    potential_recovery:["استرداد محتمل","Potential recovery"],
    count:["العدد","Count"],approved_count:["معتمدة","Approved"],held_count:["معلقة","Held"],
    source:["المصدر","Source"],groups:["المجموعات","Groups"],by_currency:["حسب العملة","By currency"],
    provider:["مقدم الخدمة","Provider"],service:["الخدمة","Service"],month:["الشهر","Month"],
    findings:["إشارات تحتاج مراجعة","Review signals"],explanations:["التفسيرات","Explanations"],
    limits:["حدود التحليل","Analysis limits"],unavailable:["بيانات غير متاحة","Unavailable data"],
    status:["الحالة","Status"],evidence:["الأدلة","Evidence"],reason:["السبب","Reason"],
    forecast:["التوقع","Forecast"],baseline:["خط المقارنة","Baseline"],current:["الفترة الحالية","Current period"],
    amount:["المبلغ","Amount"],savings:["توفير افتراضي","Hypothetical savings"],
    uncertainty:["عدم اليقين","Uncertainty"],assumptions:["الافتراضات","Assumptions"],
    result:["النتيجة","Result"],answer:["الإجابة","Answer"],
    engine:["نسخة المحرك","Engine version"],money_basis:["أساس القيم","Amount basis"],
    financial_writeback:["تعديل السجلات المالية","Financial write-back"],
    institutional_acceptance:["اعتماد مؤسسي","Institutional acceptance"],
    privacy_basis:["ضابط عرض المجموعات","Group disclosure control"],
    privacy_suppressed:["محجوب","Suppressed"],definitions:["تعريف المؤشرات","Metric definitions"],
    actual_disbursements:["مدفوعات فعلية","Actual disbursements"],
    actual_recoveries:["استردادات فعلية","Actual recoveries"],
    potential_recoveries:["استردادات محتملة","Potential recoveries"],
    confirmed_violation_amount:["قيمة المخالفات المؤكدة","Confirmed violation amount"],
    cards:["بطاقات التقييم الوصفية","Descriptive scorecards"],
    suppressed_group_count:["عدد المجموعات المحجوبة","Suppressed group count"],
    mean_approved_payable:["متوسط المستحق المعتمد","Average approved payable"],
    hold_rate_share:["حصة المطالبات المعلقة","Share of held claims"],
    affected_claim_count:["عدد المطالبات المتأثرة","Affected claims"],
    distinct_affected_beneficiaries:["عدد المستفيدين المتأثرين","Affected beneficiaries"],
    care_access:["الوصول للرعاية","Access to care"],risks:["المخاطر","Risks"],
    alternatives:["البدائل","Alternatives"],
    change:["فرق الفترتين","Change between periods"],effects:["عوامل الفرق","Drivers of change"],
    approved_claim_volume:["حجم المطالبات المعتمدة","Approved claim volume"],
    service_mix:["مزيج الخدمات","Service mix"],
    effective_payable_per_claim:["المستحق الفعلي لكل مطالبة","Effective payable per claim"],
    unmatched_service_spend:["خدمات غير قابلة للمقارنة","Non-comparable services"],
    enrollment:["تغير أعداد الملتحقين","Enrolment change"],
    limitations:["حدود النتيجة","Limitations"],
    numeric_answer:["الإجابة الرقمية","Numerical answer"],
    local_model_invoked:["تشغيل نموذج محلي","Local model invoked"],
    claim_id:["معرّف المطالبة","Claim ID"],
    scenario:["السيناريو","Scenario"], mode:["النمط","Mode"],
    model:["النموذج الإحصائي","Statistical model"],next_month:["الشهر القادم","Next month"],
    next_month_estimate:["القيمة المتوقعة للشهر القادم","Next month's estimate"],
    next_month_interval:["نطاق تجريبي للشهر القادم","Empirical range, next month"],
    annual:["توقع 12 شهراً","12-month forecast"],holdout:["الاختبار الزمني المحجوب","Temporal holdout"],
    hypothetical_difference:["فرق افتراضي","Hypothetical difference"],
    baseline_payable:["المستحق الأساسي","Baseline payable"],hypothetical_payable:["المستحق بعد الافتراض","Hypothetical payable"]
  };
  const tr=(ar,en)=>executiveLocale==="ar"?ar:en;
  function execName(key){
    const match=execLabels[key];
    return match?tr(...match):String(key).replaceAll("_"," ");
  }
  const execValues={
    frozen_g7:["تقارير G7 المجمدة","Frozen G7 reports"],
    claim_count_floor_not_person_anonymity:["حد لعدد المطالبات، وليس ضمان إخفاء هوية الأشخاص","Claim-count floor, not person anonymity"],
    all_frozen_claims_including_held:["جميع المطالبات في التقارير بما فيها المعلقة","All frozen claims, including holds"],
    eligible_approved_g7_amount_not_disbursement:["مستحق G7 المعتمد وليس مبلغاً مدفوعاً","G7 approved amount, not disbursement"],
    g7_approved_ledger_not_recovery_or_confirmed_violation:["خصم مثبت في G7، لا يعني استرداداً أو مخالفة مؤكدة","G7 deduction; not a recovery or confirmed violation"],
    insufficient_evidence:["الأدلة غير كافية","Insufficient evidence"],
    not_evaluated:["لم يُقيَّم","Not evaluated"],
    service_payable_reduction_proxy:["تخفيض افتراضي لمستحقات خدمات محددة","Hypothetical reduction for selected services"]
  };
  function execVal(value){
    if(value===null)return tr("غير متاح / محجوب","Unavailable / withheld");
    if(value===true)return tr("نعم","Yes");
    if(value===false)return tr("لا","No");
    if(value==="review_only")return tr("للمراجعة فقط","Review only");
    return typeof value==="string"&&Object.hasOwn(execValues,value)?tr(...execValues[value]):fmt(value);
  }
  async function loadExecutiveAccess(){
    const token=app.token;
    let access=null;
    try{access=await api("/api/v1/intelligence/executive/access");}catch(_error){}
    if(token&&token===app.token){
      app.executiveAccess=access;updateExecutiveLanguage();
    }
  }
  function updateExecutiveLanguage() {
    const last=byId("execOperation").value||"spend";
    const section=byId("view-executive");
    section.lang=executiveLocale;section.dir=tr("rtl","ltr");
    byId("executiveNavigation").textContent=tr("مركز دعم القرار","Decision support");
    byId("executiveTitle").textContent=tr("مركز دعم القرار","Executive decision center");
    byId("executiveDescription").textContent=tr("المصدر هو تقارير G7 المحددة أعلاه. المخرجات للمراجعة ولا تغيّر أي مطالبة أو تغطية.",
      "Uses the selected G7 reports above. Outputs are for review and never change a claim or coverage.");
    byId("execOperationLabel").textContent=tr("التحليل","Analysis");
    byId("execRun").textContent=tr("احسب من المصادر المحددة","Calculate from selected reports");
    const button=byId("executiveLanguage");
    button.textContent=tr("English","العربية");
    button.lang=tr("en","ar");
    const inputs = Object.fromEntries([...byId("execParameters").querySelectorAll("input,select")]
      .map(input=>[input.id,input.value]));
    const mode=empty("execOperation");
    for(const [key,pair] of Object.entries(operations)){
      if(key!=="spend"&&!app.executiveAccess?.can_read_evidence)continue;
      const option=el("option",tr(...pair));option.value=key;mode.append(option);
    }
    mode.value=[...mode.options].some(o=>o.value===last)?last:"spend";
    byId("execRun").disabled=!app.executiveAccess?.can_run;
    drawExecutiveFields();
    for(const [id,input] of Object.entries(inputs))if(byId(id))byId(id).value=input;
    if(executiveLast)renderExecutive(executiveLast);
  }
  function execField(host,id,label,kind,options={}){
    const container=el("div"),tag=el("label",tr(...label));
    tag.htmlFor="exec_"+id;
    const node=el(kind==="select"?"select":"input");
    node.id=tag.htmlFor;node.name=id;node.required=options.required!==false;
    if(kind==="select"){
      for(const [value,labels] of options.choices){
        const o=el("option",tr(...labels));o.value=value;node.append(o);
      }
    }else{
      node.type=kind;
      for(const key of ["min","max","step","maxLength","placeholder","value"])
        if(options[key]!==undefined)node[key]=options[key];
    }
    container.append(tag,node);host.append(container);
  }
  function resetExecutive(){
    executiveLast=null;
    ++executiveSequence;
    byId("execRun").disabled=!app.executiveAccess?.can_run;
    empty("executiveOutput");
  }
  function drawExecutiveFields(){
    const host=empty("execParameters"), hint=byId("execHint");
    hint.textContent="";
    const operation=byId("execOperation").value;
    if(operation==="drivers"){
      for(const [id,label] of [
        ["baseline",["أشهر المقارنة (افصل بفواصل)","Baseline months (comma separated)"]],
        ["current",["الأشهر الحالية (افصل بفواصل)","Current months (comma separated)"]]
      ])execField(host,id,label,"text",{placeholder:"2025-01, 2025-02",maxLength:120});
      hint.textContent=tr("نافذتان متساويتان بالترتيب الزمني. حجم المطالبات لا يساوي عدد المستفيدين.",
        "Use equal chronological windows. Claim volume is not enrolment.");
    }else if(operation==="scenario"){
      execField(host,"services",["رموز الخدمات (افصل بفواصل)","Service codes (comma separated)"],"text",{maxLength:500});
      execField(host,"reduction",["تخفيض افتراضي (%)","Hypothetical reduction (%)"],"number",{min:0,max:100,step:.01,value:10});
      hint.textContent=tr("تقدير على المستحق المعتمد، لا إعادة تسعير تعاقدية أو قرار تغطية.",
        "A hypothetical adjustment of approved payable, not a contract repricing or coverage decision.");
    }else if(operation==="forecast"){
      execField(host,"forecastFrom",["أول شهر تاريخي","First historical month"],"month");
      execField(host,"forecastTo",["آخر شهر تاريخي مغلق","Last closed historical month"],"month");
      execField(host,"budgetCurrency",["عملة الميزانية الافتراضية (اختياري)","Hypothetical budget currency (optional)"],"text",{maxLength:3,required:false});
      execField(host,"budget",["ميزانية شهرية افتراضية (اختياري)","Hypothetical monthly budget (optional)"],"text",{maxLength:22,required:false});
      hint.textContent=tr("يتطلب تاريخاً شهرياً متصلاً. نقص البيانات لا يُملأ بالصفر.",
        "Requires a consecutive monthly history. Missing data are not treated as zero.");
    }else if(operation==="query"){
      execField(host,"dimension",["التجميع حسب","Group by"],"select",{choices:[
        ["provider",["المزود","Provider"]],["service",["الخدمة","Service"]],["month",["الشهر","Month"]]]});
      execField(host,"from",["أول شهر (اختياري)","First month (optional)"],"month",{required:false});
      execField(host,"to",["آخر شهر (اختياري)","Last month (optional)"],"month",{required:false});
      execField(host,"currency",["العملة (اختياري)","Currency (optional)"],"text",{maxLength:3,required:false});
    }else if(operation==="ask"){
      execField(host,"question",["سؤال الإدارة","Executive question"],"text",{maxLength:160});
      const suggestions=el("datalist");
      suggestions.id="execQuestionExamples";
      byId("exec_question").setAttribute("list",suggestions.id);
      for(const question of tr(
        ["أين تذهب الأموال؟","كيف تغير الإنفاق؟","ما المزودون الأعلى إنفاقاً؟"],
        ["Where does spending go?","How has spending changed?","Which providers account for spending?"])){
        const option=el("option");option.value=question;suggestions.append(option);
      }
      host.append(suggestions);
      hint.textContent=tr("مساعد مقيد بنتائج موثقة؛ إذا لا يوجد سند، لا يقدّم جواباً.",
        "The assistant is limited to evidenced results and abstains if unsupported.");
    }
  }
  const executiveList=id=>value(id).split(/[,،\s]+/u).filter(Boolean);
  function executiveParameters(operation){
    const get=id=>value("exec_"+id);
    switch(operation){
      case "drivers":return {baseline_months:executiveList("exec_baseline"),current_months:executiveList("exec_current")};
      case "scenario":return {services:executiveList("exec_services"),reduction_bps:Math.round(Number(get("reduction"))*100)};
      case "forecast":{
        const params={from_month:get("forecastFrom"),to_month:get("forecastTo")};
        const currency=get("budgetCurrency").toUpperCase(), budget=get("budget");
        if(currency||budget){
          if(!/^[A-Z]{3}$/.test(currency)||!/^\d{1,15}(?:\.\d{1,6})?$/.test(budget))
            throw new Error(tr("أدخل رمز عملة صحيح ومبلغ ميزانية عشري.","Use a valid currency code and decimal budget amount."));
          params.budget_by_currency={[currency]:budget};
        }
        return params;
      }
      case "query":{
        const params={dimension:get("dimension"),filters:{}};
        if(get("from"))params.from_month=get("from");
        if(get("to"))params.to_month=get("to");
        if(get("currency"))params.filters.currency=[get("currency").toUpperCase()];
        return params;
      }
      case "ask":return {question:get("question")};
      default:return {};
    }
  }
  function execNode(data,depth=0,translateLabels=false){
    if(data===null||typeof data!=="object")return el("span",translateLabels&&typeof data==="string"?execName(data):execVal(data));
    if(depth>8)return el("span",tr("محتوى أعمق غير معروض","Further nested content not displayed"));
    if(Array.isArray(data)){
      if(!data.length)return el("p",tr("لا نتائج ضمن البيانات المتاحة.","No results in the available data."),"g8-note");
      const simple=data.every(item=>item&&typeof item==="object"&&!Array.isArray(item)&&
        Object.values(item).every(v=>v===null||typeof v!=="object"));
      if(simple){
        const fields=[...new Set(data.flatMap(item=>Object.keys(item)))];
        return table(fields.map(execName),data.map(item=>fields.map(key=>execVal(item[key]??null))));
      }
      const list=el("ol");
      for(const item of data){const child=el("li");child.append(execNode(item,depth+1,translateLabels));list.append(child);}
      return list;
    }
    const dl=el("dl");
    for(const [key,item] of Object.entries(data)){
      const dd=el("dd");dd.append(execNode(item,depth+1,key==="unavailable"));
      dl.append(el("dt",execName(key)),dd);
    }
    return dl;
  }
  function execMetrics(output, onEvidence){
    const rows=Array.isArray(output.by_currency)?output.by_currency:
      Array.isArray(output.currencies)?output.currencies:[];
    const box=el("div",undefined,"g8-exec-metrics");
    for(const item of rows){
      for(const key of ["claimed","approved_payable","payable","approved_deductions","deductions","paid","recovered","budget"]){
        if(!Object.hasOwn(item,key)) continue;
        const card=el("div",execName(key)+" · "+(item.currency||""),"g8-exec-card");
        card.append(el("strong",execVal(item[key])));
        if(onEvidence&&["claimed","approved_payable","payable","approved_deductions","deductions"].includes(key)){
          const inspect=el("button",tr("عرض البنود","Inspect rows"),"btn btn-ghost");
          inspect.type="button";
          inspect.setAttribute("aria-label",tr("عرض بنود ","Inspect rows for ")+execName(key)+" · "+item.currency);
          inspect.addEventListener("click",()=>onEvidence(item.currency,key==="claimed"?"":"approved"));
          card.append(inspect);
        }
        box.append(card);
      }
    }
    return box;
  }
  function renderExecutive(result){
    const box=empty("executiveOutput");
    const card=el("div",null,"panel g8-executive-results");
    card.append(el("h3",tr(...operations[result.operation])));
    card.append(el("p",tr("للمراجعة فقط • المبالغ حسب العملة","Review only • amounts remain currency-separated"),"g8-note"));
    let focusEvidence=null;
    if(result.operation==="spend"){
      card.append(execMetrics(result.output,app.executiveAccess?.can_read_evidence?
        (currency,state)=>focusEvidence(currency,state):null));
      const metricsMeta=el("details");
      metricsMeta.append(el("summary",tr("التعريفات والبيانات غير المتاحة","Definitions and unavailable data")),execNode(result.output));
      card.append(metricsMeta);
    }else{
      card.append(execNode(result.output));
    }
    const proof=el("details"), summary=el("summary",tr("المصادر والأدلة","Sources and evidence"));
    proof.append(summary,el("p","SHA-256 "+result.fingerprint,"g8-source-fingerprint"));
    if(Object.keys(result.applied_parameters).length){
      proof.append(el("h4",tr("معاملات التشغيل","Applied parameters")),execNode(result.applied_parameters));
    }
    if(app.executiveAccess?.can_read_evidence){
      const form=el("form",null,"g8-executive-parameters");
      const sourceSelect=el("select");sourceSelect.id="exec_evidence_source";
      const sourceLabel=el("label",tr("نسخة التقرير","Report snapshot"));sourceLabel.htmlFor=sourceSelect.id;
      for(const source of result.sources){
        const option=el("option",source.report_id+" / v"+source.version+" / "+brief(source.fingerprint,20));
        option.value=source.report_id;sourceSelect.append(option);
      }
      const sourceField=el("div");sourceField.append(sourceLabel,sourceSelect);form.append(sourceField);
      const currencies=result.operation==="spend"?result.output.by_currency.map(row=>row.currency):[];
      execField(form,"evidence_currency",["العملة","Currency"],"select",{
        choices:[["",["كل العملات","All currencies"]],...currencies.map(c=>[c,[c,c]])],required:false});
      execField(form,"evidence_state",["الحالة","State"],"select",{
        choices:[["",["كل الحالات","All states"]],["approved",["معتمدة","Approved"]],
          ["held",["معلّقة للمراجعة","Held for review"]]],required:false});
      const submit=el("button",tr("عرض البنود","View rows"),"btn btn-ghost");submit.type="submit";form.append(submit);
      const target=el("div");
      let sequence=0;
      async function loadEvidence(offset=0){
        const token=app.token, order=++sequence;
        const current=()=>token&&app.token===token&&result===executiveLast&&card.isConnected&&order===sequence;
        const params=new URLSearchParams({limit:"20",offset:String(offset)});
        for(const filter of ["currency","state"]){
          const value=byId("exec_evidence_"+filter).value;
          if(value)params.set(filter,value);
        }
        target.replaceChildren(el("p",tr("جارٍ تحميل البنود…","Loading rows…"),"g8-note"));
        try{
          const data=await api("/api/v1/report-explorer/snapshots/"+encodeURIComponent(sourceSelect.value)+"/entries?"+params);
          if(!current())return;
          target.replaceChildren(el("p",tr("البنود المصرّح بها: ","Authorized rows: ")+
            (data.items.length?String(data.offset+1)+"–"+String(data.offset+data.items.length):"0")+
            " / "+data.total),execNode(data.items));
          for(const [label,next,enabled] of [[tr("السابق","Previous"),Math.max(0,offset-20),offset>0],
            [tr("التالي","Next"),offset+20,offset+data.items.length<data.total]]){
            const button=el("button",label,"btn btn-ghost");button.type="button";button.disabled=!enabled;
            button.addEventListener("click",()=>void loadEvidence(next));target.append(button);
          }
        }catch(error){if(current())target.textContent=error.message;}
      }
      form.addEventListener("submit",event=>{event.preventDefault();void loadEvidence();});
      form.addEventListener("change",()=>{++sequence;target.replaceChildren();});
      focusEvidence=(currency,state)=>{
        proof.open=true;
        byId("exec_evidence_currency").value=currency;
        byId("exec_evidence_state").value=state;
        submit.focus();void loadEvidence();
      };
      proof.append(el("p",tr("هذه بنود نسخة واحدة ونطاق التصفية، وليست كل بنود التحليل عبر النسخ.",
        "Rows are scoped to one snapshot and these filters, not every row of a multi-snapshot analysis."),"g8-note"),form,target);
    }
    for(const source of result.sources){
      const row=el("p");row.append(el("code",source.report_id+" / v"+source.version+" / "+source.fingerprint));
      proof.append(row);
    }
    card.append(proof);box.append(card);
  }
  async function runExecutive(event){
    event.preventDefault();
    if(!app.executiveAccess?.can_run)return;
    const token=app.token, id=++executiveSequence;
    byId("execRun").disabled=true;
    executiveLast=null;empty("executiveOutput");warn("");
    try{
      const operation=byId("execOperation").value;
      const result=await api("/api/v1/intelligence/executive",{
        operation,report_ids:selectedReports(),parameters:executiveParameters(operation)
      },"POST");
      if(!token||token!==app.token||id!==executiveSequence)return;
      executiveLast=result;renderExecutive(result);
    }catch(error){if(token&&token===app.token&&id===executiveSequence)warn(error.message,true);}
    finally{if(id===executiveSequence)byId("execRun").disabled=!app.executiveAccess?.can_run;}
  }

  function wire(){
    byId("loginForm").addEventListener("submit",ev=>void login(ev));
    byId("logout").addEventListener("click",async()=>{
      try{await api("/api/v1/auth/logout",{},"POST");}catch(_error){}
      authReset();
    });
    document.querySelectorAll("[data-view]").forEach(btn=>{
      btn.addEventListener("click",()=>changeView(btn.dataset.view));
    });
    byId("reloadReports").addEventListener("click",()=>void loadReports());
    byId("sources").addEventListener("change",updateSelection);
    byId("manualSources").addEventListener("input",updateSelection);
    byId("summaryForm").addEventListener("submit",event=>void run(event,"summary"));
    byId("signalsForm").addEventListener("submit",event=>void run(event,"signals"));
    byId("simulationForm").addEventListener("submit",event=>void run(event,"simulation"));
    byId("executiveForm").addEventListener("submit", event=>void runExecutive(event));
    byId("execOperation").addEventListener("change",()=>{
      resetExecutive();drawExecutiveFields();
    });
    byId("execParameters").addEventListener("input",resetExecutive);
    byId("sources").addEventListener("change",resetExecutive);
    byId("manualSources").addEventListener("input",resetExecutive);
    byId("reloadReports").addEventListener("click",resetExecutive);
    byId("executiveLanguage").addEventListener("click",()=>{
      executiveLocale = executiveLocale==="ar"?"en":"ar";
      updateExecutiveLanguage();
    });
    updateExecutiveLanguage();
    byId("newTaskForm").addEventListener("submit",event=>void createTask(event));
    byId("refreshTasks").addEventListener("click",()=>void loadTasks());
    byId("indicator").addEventListener("change",()=>{
      const providerShare=value("indicator")==="provider_claimed_share";
      byId("taskDimension").value="provider";
      byId("taskDimension").disabled=providerShare;
    });
  }
  wire();
})();