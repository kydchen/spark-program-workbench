// Read-only projection shared with the side panel. No vote or draft write on navigation.
(() => {
  'use strict';
  const box = document.getElementById('committeeTasks');
  if (!box) return;
  const member = () => (state?.session?.forum_username || '').trim().replace(/^@/,'').toLowerCase();
  const active = () => !isGuest() && state?.session?.committee_member &&
    $('#view-overview').classList.contains('active');
  const groups = {vote:'待我表决',review:'待我核稿',waiting:'等待他人',followup:'联络员跟进',reviewed:'本周已阅'};
  // An unpatched 2.45 server ignores the opt-in. Never reinterpret another version as legacy.
  function versioned(data) {
    if (data.contract === undefined) return false;
    if (data.contract !== 'v1') throw Error('待办接口版本不兼容，请更新工作台。');
    return true;
  }
  let generation = 0, navigation = 0, selected = '', owner = '';
  function node(parent, tag, value, cls='') {
    const n=document.createElement(tag);
    if (cls) n.className=cls;
    n.textContent=value; parent.append(n); return n;
  }
  function button(parent, value, handler, cls='') {
    const b=node(parent,'button',value,cls); b.type='button'; b.onclick=handler; return b;
  }
  function safe() {
    return !window.SparkMeeting?.joinedHere?.() && !window.SparkMeeting?.locked?.() &&
      !window.SparkMinutes?.editing?.() && !window.SparkEdits?.hasUnsaved() && !document.querySelector('dialog[open]') &&
      !reviewBusy && !reviewDirty() && document.documentElement.dataset.sparkUnsaved!=='1';
  }
  const detailPath=topic=>'/api/committee-tasks/detail?contract=v1&topic_id='+topic;
  const moved='目标已变化，请更新待办。';
  const validId=n=>Number.isSafeInteger(n)&&n>0;
  function targetFor(row,v1){
    if (!/^[1-9]\d{0,14}$/.test(row.topic_id)) throw Error(moved);
    if (!v1) return {type:row.kind==='review'?'draft':'project'};
    const target=row.target;
    if (!target || target.topic_id!==row.topic_id) throw Error(moved);
    if (row.kind==='review') {
      if (target.type!=='draft'||target.draft_id!==row.draft_id) throw Error(moved);
    } else if (row.kind!=='vote'||!['project','minutes'].includes(target.type)||
        target.week!==row.week||target.round_number!==row.round_number||!validId(target.round_number)) {
      throw Error(moved);
    }
    return target;
  }
  function openMinutes(data,target){
    const week=data.weeks?.find(w=>w.week===target.week);
    const rows=week?.rows?.filter(r=>r.key===target.key)||[];
    const row=rows[0];
    if (!window.SparkMinutes?.render||!window.MinutesTable||!target.key||rows.length!==1||
        row.past_round||String(row.topic_id)!==target.topic_id||String(row.round)!==String(target.round_number))
      throw Error('纪要条目已变化，请更新待办。');
    // Use the exact response we validated. A second refresh can replace the selection.
    recordRequest++;
    for (const name of ['records','meetings','meeting_revisions','meetings_revision','weeks','can_confirm_week'])
      state[name]=data[name];
    if (!switchView('meetings',{snapshot:true})) return;
    SparkMinutes.render(true,week.week);
    const article=$$('#weeklyTable .wm-row').find(el=>el.dataset.key===target.key);
    const toggle=article?.querySelector('.wm-toggle');
    if (!toggle||SparkMinutes.currentWeek()?.week!==week.week) return toast(moved,true);
    const archive=article.closest('details');
    if (archive) archive.open=true;
    if (!article.classList.contains('is-open')) toggle.click();
    toggle.focus({preventScroll:true});
    article.scrollIntoView({block:'center'});
  }
  const clearPayment=()=>box.querySelector('.ct-payment')?.remove();
  function showPayment(row,detail){
    // The selected request can be a different matter. Recheck the whole set,
    // including payments on older floors, before displaying any of them.
    const matters=row.focus?.matters, items=detail.execution?.review_items;
    if (!Array.isArray(matters)||!Array.isArray(items)) throw Error(moved);
    const expected=matters.filter(m=>m.kind==='payment'&&m.status==='open');
    const payments=items.filter(i=>i.matters?.payment==='open');
    const floors=new Map(expected.map(m=>[m.floor,m.review_reply_floor]));
    if (!payments.length||floors.size!==expected.length||payments.length!==floors.size) throw Error(moved);
    for (const item of payments) {
      if (!validId(item.floor)||!floors.has(item.floor)||floors.get(item.floor)!==item.review_reply_floor)
        throw Error(moved);
      floors.delete(item.floor);
    }
    // A closed ballot has no editable agenda card. Stay on the overview.
    const slot=node(box,'section','','ct-focus ct-payment');
    node(slot,'h3','#'+detail.topic_id+' '+row.title+' · 本轮已结束，待核对请款（只读）');
    if (detail.focus?.stale||row.focus.stale) node(slot,'p','材料可能已过期，请核对原帖。','ct-warning');
    const dl=node(slot,'dl','');
    for (const item of payments) {
      node(dl,'dt','请款 ').append(miFloorLink(detail.topic_id,item.floor,'#'+item.floor));
      const dd=node(dl,'dd',item.summary||'请核对原帖');
      const reply=item.review_reply_floor;
      if (validId(reply)) dd.append(' · 验收回复 ',miFloorLink(detail.topic_id,reply,'#'+reply));
    }
    button(slot,'收起',clearPayment);
    slot.tabIndex=-1;
    slot.focus();
  }
  async function open(row,key,v1,currentSession,host){
    clearPayment();
    if (!currentSession()) return toast('身份已变化，请刷新工作台。',true);
    if (!safe()) return toast('请先保留未保存的内容、完成弹窗操作或退出会议跟随。',true);
    const turn=++navigation;
    const current=()=>turn===navigation && currentSession() && active() && safe();
    const topic=String(row.topic_id||'');
    try {
      const target=targetFor(row,v1);
      const payment=v1&&row.followup_kind==='payment';
      if (payment&&(!host||key!=='followup'||target.type!=='project'||!Array.isArray(row.missing)||row.missing.length))
        throw Error(moved);
      if (target.type==='draft') {
        if (!validId(row.draft_id)) throw Error('草稿标识无效，请更新待办。');
        if (!await refreshReviewQueues({opening:true}) || !current()) return;
        const mode=['pending','reviewed'].find(k=>reviewQueues[k].some(
          d=>d.id===row.draft_id && String(d.topic_id||'')===topic &&
             (!v1||d.reply_week===row.week&&d.reply_number===row.reply_number)));
        if (!mode || (key==='review' && mode!=='pending') || (v1 && key!=='review' && mode!=='reviewed'))
          throw Error('该稿已移出原队列，请更新待办。');
        reviewWeek='*'; reviewCategory='';
        if (!switchView('review')) return;
        setReviewMode('draft');
        await selectReviewQueue(mode,0,row.draft_id,v1?row.review_round_number:null);
        return;
      }
      const [records,cardDetail]=await Promise.all([
        payment?undefined:api('/api/business-records'),
        v1&&target.type==='project'?api(detailPath(topic)):undefined
      ]);
      if (!current()) return;
      if (target.type==='minutes') return openMinutes(records,target);
      if (v1 && (!versioned(cardDetail)||cardDetail.member!==member()||cardDetail.topic_id!==topic||
          cardDetail.week!==row.week||cardDetail.round_number!==target.round_number||cardDetail.archived))
        throw Error(moved);
      if (payment) {
        if (cardDetail.is_liaison!==true||cardDetail.closed!==true||cardDetail.archived!==false) throw Error(moved);
        return showPayment(row,cardDetail);
      }
      if (cardDetail?.closed) throw Error(moved);
      const card=Object.values(records.agenda?.items||{}).flat().find(
        c=>String(c.post_id)===topic && (c.review_week||records.agenda.week)===row.week);
      if (!card) throw Error('项目已移出本轮，请更新待办。');
      recordRequest++;meetingItemsRequest++;forumWeeklyRequest++;
      state.records=records.records; state.agenda=records.agenda;
      if (!switchView('meeting-items',{snapshot:true})) return;
      const detail=miDetailsByTopic.get(topic);
      if (!detail) return toast('当前项目不可用，请核对上会项目。',true);
      if (!miDetailWindow) setMiFocus('detail');
      showMiDetail(detail.item,detail.label,detail.weekly,cardDetail);
      if (!miDetailWindow) miDetailSlot.scrollIntoView({block:'nearest'});
    } catch(e) { if (current()) toast(e.status===404?moved:e.message,true); }
  }
  function display(data, host, v1, currentSession) {
    const tasks=data.tasks;
    const keys=Object.keys(groups).filter(k=>(k!=='followup'||host)&&(k!=='reviewed'||tasks[k]?.length));
    const count=k=>tasks[k]?.length||0;
    if (!keys.includes(selected)) selected=keys.find(count)||keys[0];
    const tabs=node(box,'div','','ct-tabs'), list=node(box,'div','','ct-list');
    tabs.setAttribute('role','group'); tabs.setAttribute('aria-label','按操作查看');
    const rows=node(list,'div','');
    function draw(key) {
      navigation++; selected=key;
      clearPayment();
      [...tabs.children].forEach((b,i)=>b.setAttribute('aria-pressed',String(keys[i]===key)));
      rows.replaceChildren(); list.scrollTop=0;
      if (!count(key)) node(rows,'p','暂无「'+groups[key]+'」事项。','muted');
      for (const r of tasks[key]||[]) {
        const row=button(rows,'',()=>open(r,key,v1,currentSession,host),'ct-line');
        const info=node(row,'span','','ct-info');
        const id=r.topic_id?'#'+r.topic_id:'';
        const reply=v1?r.reply_number:r.number;
        node(info,'strong',[id,r.title===id?'':r.title,r.kind==='review'&&reply?'· 回复 '+reply:''].filter(Boolean).join(' '));
        const hint=[r.next];
        if (host && r.missing?.length) hint.push((r.kind==='review'?'未审 ':'缺票 ')+r.missing.join('、'));
        if (host && r.automatic?.length) hint.push('超期自动已阅 '+r.automatic.join('、'));
        node(info,'span',hint.filter(Boolean).join(' · '),'muted');
        node(row,'span',r.status||'待核对','ct-state');
        node(row,'span',r.kind==='review'?'看稿 ›':'详情 ›','ct-action');
      }
    }
    for(const key of keys) {
      const tab=button(tabs,groups[key],()=>draw(key));
      node(tab,'span',String(count(key)));
    }
    draw(selected);
  }
  async function refresh() {
    const ticket=++generation, identity=member(), currentSession=captureReadSession();
    navigation++;
    if (identity!==owner) selected='';
    owner=identity;
    box.replaceChildren(); box.hidden=!active();
    if (box.hidden) return;
    const head=node(box,'div','','panel-head');
    const title=node(head,'h2','我的评审');
    const update=button(head,'更新待办',()=>{selected='';refresh()});
    update.disabled=true;
    const hint=node(box,'p','正在读取待办…','muted'); hint.setAttribute('role','status');
    try {
      const data=await api('/api/committee-tasks?contract=v1');
      if (ticket!==generation || !active() || !currentSession()) return;
      if (data.member!==identity || !data.tasks) throw Error('身份已变化，请刷新工作台后重试。');
      const v1=versioned(data), host=v1?data.is_liaison===true:identity==='xingtianchunyan';
      title.textContent=host?'联络员总览':'我的评审';
      hint.remove();
      display(data,host,v1,currentSession);
    } catch(e) {
      if (ticket===generation&&currentSession()) hint.textContent='待办暂不可用 · '+e.message;
    } finally { update.disabled=false; }
  }
  async function focus(pane,topic,week,taskDetail) {
    if (!state?.session?.committee_member || isGuest() || !/^[1-9]\d{0,14}$/.test(topic)) return;
    const slot=node(pane,'section','正在核对本轮材料…','ct-focus');
    const currentSession=captureReadSession(), identity=member();
    const current=()=>slot.parentNode===pane && pane.dataset.topic===topic && currentSession();
    try {
      const data=taskDetail||await api(detailPath(topic));
      if (!current()) return;
      const v1=versioned(data), f=data.focus;
      if (data.member!==identity || String(data.topic_id)!==topic || data.week!==week || !f || data.archived)
        throw Error('当前材料与所选轮次不一致，请更新上会项目。');
      slot.replaceChildren();
      node(slot,'h3',f.scene+' · 本轮依据');
      if (f.warning) node(slot,'p',f.warning,'ct-warning');
      function facts(parent, entries) {
        const dl=node(parent,'dl','');
        for (const row of entries||[]) {
          node(dl,'dt',row.label);
          const dd=node(dl,'dd',row.value||'待核对');
          if (Number.isSafeInteger(row.floor) && row.floor>0)
            dd.append(' ',miFloorLink(topic,row.floor,'#'+row.floor));
        }
      }
      facts(slot,f.items);
      if (f.funds?.length) {
        const ledger=node(slot,'details','');
        node(ledger,'summary','资金与付款凭证');
        ledger.open=v1?f.code==='acceptance':f.scene==='验收';
        facts(ledger,f.funds);
      }
    } catch(e) { if (current()) slot.textContent='材料暂不可用 · '+e.message; }
  }
  window.CommitteeTasks={refresh,focus,leave(){navigation++;generation++;clearPayment()}};
})();
