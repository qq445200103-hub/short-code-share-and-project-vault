'use strict';
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
let currentUser = null, csrf = '', runtime = {}, toastTimer;
let routeEpoch = 0;
const labels = {active:'有效',grace:'30 天宽限期',frozen:'已冻结',pending:'待审核 / 待处理',approved:'已公开',rejected:'未通过',deleted:'已删除',success:'已续期',failed:'未完成，可重试',resolved:'已处理',monthly:'免费月租',permanent:'永久车位',official:'官方公共',file:'文件',text:'文字教程',link:'网址',sale:'出售',wanted:'求购',transfer:'转让'};
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
};
const append = (node, ...children) => { children.filter(Boolean).forEach(child => node.append(child)); return node; };
const btn = (text, handler, cls = '') => {
  const node = el('button', text, cls); node.type = 'button';
  node.addEventListener('click', async () => { try { await handler(); } catch (err) { toast(err.message); } });
  return node;
};
const link = (text, url, cls = '') => {
  const node = el('a', text, cls); node.href = url;
  if (/^https?:/.test(url)) { node.target = '_blank'; node.rel = 'noopener noreferrer'; }
  else if (!url.includes('/download') && !url.endsWith('/export')) node.addEventListener('click', event => { event.preventDefault(); go(url); });
  return node;
};
const badge = (state) => el('span', labels[state] || state, 'badge ' + (['pending','grace'].includes(state) ? 'warning' : ['frozen','rejected','failed'].includes(state) ? 'error' : ''));
function spaceStatusBadge(space) {
  const node=badge(space.status);
  if(space.kind==='permanent' && space.status==='pending')node.textContent='待管理员开通';
  return node;
}
const timeText = value => value ? new Date(value * 1000).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai',hour12:false}) : '永久';
const bytes = value => value >= 1024*1024 ? (value/1024/1024).toFixed(2)+' MB' : value >= 1024 ? (value/1024).toFixed(1)+' KB' : value+' 字节';
function toast(text) { const node = $('#toast'); node.textContent = text; node.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { node.hidden = true; }, 5000); }
async function api(path, method = 'GET', data) {
  const options = {method, headers:{}, credentials:'same-origin'};
  if (csrf) options.headers['X-CSRF-Token'] = csrf;
  if (data instanceof FormData) options.body = data;
  else if (data !== undefined) { options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(data); }
  const res = await fetch('/api'+path, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) { const error = new Error(typeof body.detail === 'string' ? body.detail : '暂时无法完成操作，请稍后重试'); error.status = res.status; throw error; }
  return body;
}
function theme() {
  const wood = document.body.classList.contains('wood');
  $$('.theme-trigger').forEach(node => node.textContent = wood ? '切换白色主题' : '切换木盒主题');
  $('meta[name="theme-color"]').content = wood ? '#21170e' : '#eef1f0';
}
try { document.body.classList.toggle('wood', localStorage.getItem('xct-theme') === 'wood'); } catch {}
theme();
$$('.theme-trigger').forEach(node => node.addEventListener('click', () => { document.body.classList.toggle('wood'); try { localStorage.setItem('xct-theme', document.body.classList.contains('wood') ? 'wood' : 'white'); } catch {} theme(); }));
function modal(title, content) {
  $('#dialog-title').textContent = title; $('#dialog-body').replaceChildren(content);
  if (!$('#dialog').open) $('#dialog').showModal();
}
function closeModal() { $('#dialog').close(); }
$('#dialog-close').addEventListener('click', closeModal);
$('#dialog').addEventListener('click', event => { if (event.target === $('#dialog')) { const r = $('#dialog').getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) closeModal(); } });
function help() {
  const container = el('div');
  append(container, el('p','五位暗号是车位地址。公开资源无需注册；上传、编辑和认领车位需要登录。','muted'));
  for (const [code, title] of [['11111','车位最新公告'],['66666','广告主信息'],['88888','车位交易市场'],['10000','公共工具箱']]) {
    append(container, btn(code+' — '+title, () => { closeModal(); go('/p/'+code); }, 'form-submit'));
  }
  append(container, el('p','以上号码永久预留，不能出售或分配给普通用户。','form-help'), el('p',runtime.disclosure || '平台管理员可审核原始上传资源，并记录审核访问。','form-help'));
  modal('官方暗号与帮助', container);
}
$$('.help-trigger').forEach(node => node.addEventListener('click', help));
function field(def) {
  const wrapper = el('label', null, 'form-field'); wrapper.dataset.field = def.name;
  append(wrapper, el('span', def.label));
  const input = el(def.type === 'textarea' ? 'textarea' : def.type === 'select' ? 'select' : 'input');
  input.name = def.name;
  if (def.type === 'select') for (const [value, text] of def.options) { const option = el('option', text); option.value = value; input.append(option); }
  else if (def.type !== 'textarea') input.type = def.type || 'text';
  if (def.value !== undefined) { if (def.type === 'checkbox') input.checked = !!def.value; else input.value = def.value; }
  input.required = !!def.required;
  if (def.min !== undefined) input.min = def.min;
  if (def.max !== undefined) input.max = def.max;
  if (def.maxlength !== undefined) input.maxLength = def.maxlength;
  if (def.minlength !== undefined) input.minLength = def.minlength;
  if (def.placeholder) input.placeholder = def.placeholder;
  if (def.type === 'password') input.autocomplete = 'current-password';
  if (def.type === 'number') input.inputMode = 'numeric';
  append(wrapper, input, def.help ? el('div',def.help,'form-help') : null);
  return wrapper;
}
function formDialog(title, definitions, callback, note = '', submitText = '保存') {
  const form = el('form');
  if (note) append(form, el('p', note, 'form-help'));
  definitions.forEach(def => form.append(field(def)));
  const error = el('p', '', 'form-error'); error.setAttribute('role','alert');
  const submit = el('button', submitText, 'primary form-submit'); submit.type = 'submit';
  append(form, error, submit);
  const values = () => Object.fromEntries(definitions.map(def => { const input = form.elements.namedItem(def.name); return [def.name, def.type === 'checkbox' ? input.checked : def.type === 'number' ? Number(input.value) : input.value]; }));
  const visibility = () => { const vals = values(); definitions.forEach(def => { const hidden = def.show && !def.show(vals); $('[data-field="'+def.name+'"]', form).hidden = !!hidden; form.elements.namedItem(def.name).required = !hidden && (typeof def.required==='function'?def.required(vals):!!def.required); }); };
  form.addEventListener('input', visibility); visibility();
  form.addEventListener('submit', async event => {
    event.preventDefault(); error.textContent = ''; submit.disabled = true;
    try { await callback(values(), form); } catch (err) { error.textContent = err.message; }
    finally { submit.disabled = false; }
  });
  modal(title, form);
  return form;
}
async function auth(next = '/account', view) {
  runtime = await api('/status');
  view = !runtime.initialized ? 'setup' : view || 'login';
  const container = el('div');
  if (view !== 'setup') append(container, append(el('div',null,'form-tabs'), btn('登录',()=>auth(next,'login'),view==='login'?'active':''),btn('注册',()=>auth(next,'register'),view==='register'?'active':'')));
  const form = el('form');
  const definitions = [{name:'username',label:view==='setup'?'管理员账号':'账号',required:true,minlength:3,maxlength:32,help:'3 至 32 位中文、字母、数字或下划线'},{name:'password',label:'登录密码',type:'password',required:true,minlength:10,maxlength:128,help:'至少 10 位，请保存好你的密码'}];
  definitions.forEach(def => form.append(field(def)));
  const challengeNode = field({name:'answer',label:'验证码',required:true,maxlength:12});
  const question = el('p','正在加载验证码…','muted'), refresh = btn('换一道题', loadChallenge, 'small');
  append(form, question, challengeNode, refresh);
  let challengeId;
  async function loadChallenge() { const data = await api('/challenge'); challengeId = data.id; question.textContent = '请计算：'+data.question; form.elements.answer.value = ''; }
  if (view !== 'login') {
    const check = el('label',null,'check-line'), input = el('input'); input.type='checkbox'; input.required=true;
    append(check,input,el('span',runtime.disclosure)); form.append(check);
  }
  const error = el('p','','form-error'); error.setAttribute('role','alert');
  const submit = el('button',view==='setup'?'建立管理员账号':view==='register'?'注册并登录':'登录','primary form-submit'); submit.type='submit';
  append(form,error,submit);
  form.addEventListener('submit', async event => {
    event.preventDefault(); submit.disabled=true; error.textContent='';
    try {
      const response = await api(view==='setup'?'/setup':'/auth/'+view,'POST',{username:form.elements.username.value.trim(),password:form.elements.password.value,challenge_id:challengeId,answer:form.elements.answer.value});
      currentUser=response.user; csrf=response.csrf; runtime.initialized=true;
      $('#admin-entry').hidden=!currentUser.admin; closeModal(); toast(view==='setup'?'管理员设置完成':'已登录'); go(next);
    } catch(err) { error.textContent=err.message; await loadChallenge().catch(()=>{}); }
    finally { submit.disabled=false; }
  });
  if (view==='setup') append(container,el('p','这是首次启动。请先为这个独立测试版本建立管理员账号。','muted'));
  append(container,form); modal(view==='setup'?'初始化管理员':view==='register'?'注册账号':'欢迎回来',container);
  await loadChallenge();
}
async function requireLogin(next='/account') { if (!currentUser) { await auth(next); return false; } return true; }
$$('.account-trigger').forEach(node => node.addEventListener('click',()=>{ if(currentUser) go('/account'); else auth('/account').catch(err=>toast(err.message)); }));
$('#upload-entry').addEventListener('click',()=>{ if(currentUser) go('/account'); else auth('/account').catch(err=>toast(err.message)); });
$('#admin-entry').addEventListener('click',()=>go('/admin'));
const digits = $$('.digit');
function distribute(text, start=0) {
  const values=text.replace(/[^0-9]/g,'').slice(0,5);
  if (values.length===5) start=0;
  [...values].forEach((v,i)=>{if(digits[start+i]) digits[start+i].value=v;});
  digits[Math.min(4,start+values.length)]?.focus();
}
digits.forEach((node,index)=>{
  node.addEventListener('focus',()=>node.select());
  node.addEventListener('input',()=>{const text=node.value.replace(/[^0-9]/g,''); node.value=text.slice(-1); if(text.length>1) distribute(text,index); else if(text && index<4) digits[index+1].focus();});
  node.addEventListener('paste',event=>{event.preventDefault();distribute(event.clipboardData.getData('text'),index);});
  node.addEventListener('keydown',event=>{
    if(event.key==='Backspace' && !node.value && index>0){event.preventDefault();digits[index-1].value='';digits[index-1].focus();}
    if(event.key==='ArrowLeft' && index>0){event.preventDefault();digits[index-1].focus();}
    if(event.key==='ArrowRight' && index<4){event.preventDefault();digits[index+1].focus();}
  });
});
$('#extract-form').addEventListener('submit',event=>{event.preventDefault();const code=digits.map(node=>node.value).join('');if(!/^[1-9][0-9]{4}$/.test(code)){ $('#home-error').textContent='请输入 10000 至 99999 的五位数字暗号';digits.find(node=>!node.value)?.focus();return;}$('#home-error').textContent='';go('/p/'+code);});
function go(path) { if(location.pathname!==path) history.pushState({},'',path); route(); window.scrollTo({top:0}); }
window.addEventListener('popstate',route);
function content(title, subtitle) { const node=$('#content');node.replaceChildren(el('h2',title),subtitle?el('p',subtitle,'muted'):el('span'));return node; }
function resetPageAppearance(){
  $('#workspace').className='workspace';
  $('#page-background').replaceChildren();$('#page-background').hidden=true;
  let saved='white';try{saved=localStorage.getItem('xct-theme')||'white';}catch{}
  document.body.classList.toggle('wood',saved==='wood');theme();
}
function applyPageAppearance(space){
  document.body.classList.toggle('wood',space.page_theme==='wood');theme();
  const skin=['plain','mist','tea','sand'].includes(space.background_style)?space.background_style:'plain';
  $('#workspace').className='workspace profile-skin skin-'+skin;
  const background=$('#page-background');background.replaceChildren();background.hidden=skin==='plain'&&!space.background_url;
  if(space.background_url){
    const image=el('img');image.src=space.background_url;image.alt='';image.addEventListener('error',()=>image.remove(),{once:true});
    append(background,image,el('div',null,'picture-shade'));
  }
}
async function route() {
  const epoch=++routeEpoch;
  resetPageAppearance();
  const home=location.pathname==='/';$('#home').hidden=!home;$('#workspace').hidden=home;
  if(home)return;
  const root=content('正在加载…');
  try{
    if(location.pathname==='/account') await account(root,epoch);
    else if(location.pathname==='/admin') await administrator(root,epoch);
    else if(/^\/(p|s)\/[1-9][0-9]{4}$/.test(location.pathname)) await spacePage(Number(location.pathname.split('/').pop()),root,epoch);
    else { content('没有找到这个页面');append(root,link('返回首页','/')); }
  }catch(err){
    if(epoch!==routeEpoch)return;
    if(err.status===401){currentUser=null;csrf='';$('#admin-entry').hidden=true;content('请重新登录','登录已过期，重新登录后可继续查看自己的资料。');append(root,btn('登录 / 注册',()=>auth(location.pathname),'primary'));}
    else{content('暂时无法打开',err.message);}
    append(root,btn('返回首页',()=>go('/')));
  }
}
function editSpace(space) {
  const images=space.resources.filter(row=>row.kind==='file'&&/\.(png|jpe?g|gif|webp)$/i.test(row.filename));
  const options=[['','不使用图片'],...images.map(row=>[row.id,row.title+'（'+labels[row.status]+'）'])];
  formDialog('编辑车位主页',[
    {name:'title',label:'主页名称',value:space.title,required:true,maxlength:100},
    {name:'description',label:'资源介绍',type:'textarea',value:space.description,maxlength:20000},
    {name:'avatar_resource_id',label:'头像图片',type:'select',options,value:space.avatar_resource_id||''},
    {name:'background_resource_id',label:'背景图片',type:'select',options,value:space.background_resource_id||''},
    {name:'page_theme',label:'主页主题（访客打开时显示）',type:'select',options:[['white','白色极简'],['wood','复古木盒']],value:space.page_theme||'white'},
    {name:'background_style',label:'背景色调',type:'select',options:[['plain','默认'],['mist','浅雾'],['tea','茶绿'],['sand','暖沙']],value:space.background_style||'plain'},
    {name:'password',label:'额外访问密码',type:'password',help:space.private?'留空保留现有密码；取消下方勾选可改为公开':'可选，至少 6 位；五位暗号不能代替密码'},
    ...(space.private?[{name:'keep_private',label:'保留密码保护',type:'checkbox',value:true}]:[])
  ],async vals=>{let password=vals.password || (space.private && vals.keep_private ? null : '');await api('/spaces/'+space.code,'PUT',{
    title:vals.title,description:vals.description,password,avatar_resource_id:vals.avatar_resource_id||null,
    background_resource_id:vals.background_resource_id||null,page_theme:vals.page_theme,background_style:vals.background_style
  });closeModal();toast('主页已保存，号码保持不变');route();},
  '头像和背景请先通过「上传文件」上传到本车位，占用现有空间。待审核图片仅你和管理员可见，通过审核后访客才能看到。'+runtime.disclosure);
}
function resourceForm(space,kind,resource) {
  const defs=[{name:'title',label:'资源标题',value:resource?.title||'',required:true,maxlength:150}];
  if(kind==='file')defs.push({name:'body',label:'文件说明',type:'textarea',value:resource?.body||'',maxlength:100000});
  else defs.push(kind==='text'?{name:'body',label:'教程正文',type:'textarea',required:true,value:resource?.body||'',maxlength:100000,help:'按纯文字安全显示；图文教程可同时上传图片附件'}:{name:'url',label:'网站 / GitHub / 下载网址',type:'url',value:resource?.url||'',required:true,maxlength:2000,placeholder:'https://'});
  if([10000,66666].includes(space.code))defs.push({name:'category',label:'分类',type:'select',options:(space.code===10000?['工具','教程','项目','网站','其他']:['品牌','合作','广告']).map(value=>[value,value]),value:resource?.category||(kind==='text'&&space.code===10000?'教程':space.code===10000?'工具':'合作')});
  formDialog(resource?'编辑资源':kind==='text'?'添加文字教程':'添加网址',defs,async vals=>{
    await api(resource?'/resources/'+resource.id:'/spaces/'+space.code+'/resources',resource?'PUT':'POST',{kind,title:vals.title,body:vals.body||'',url:vals.url||'',category:vals.category||''});
    closeModal();toast(currentUser.admin?'资源已保存':'已提交审核，审核前仅你和管理员可查看');route();
  });
}
function uploadForm(space) {
  formDialog('上传文件',[
    {name:'title',label:'资源标题（可选）',maxlength:150},
    {name:'file',label:'选择文件',type:'file',required:true,help:'单文件不超过 10 MB；支持文字、图片、PDF、办公文档和经检查的 ZIP。禁止视频、脚本和可执行文件。'}
  ],async (vals,form)=>{
    const file=form.elements.file.files[0]; if(file.size>10*1024*1024)throw new Error('单文件最大 10 MB');
    const data=new FormData();data.append('file',file);data.append('title',vals.title);
    await api('/spaces/'+space.code+'/files','POST',data);closeModal();toast('文件已保存到待审核区');route();
  },runtime.disclosure,'上传并提交审核');
}
async function deleteResource(resource) {
  const box=el('div');append(box,el('p','确认删除「'+resource.title+'」？删除后会释放容量，无法恢复。'),append(el('div',null,'actions'),btn('取消',closeModal),btn('删除资源',async()=>{await api('/resources/'+resource.id,'DELETE');closeModal();toast('资源已删除');route();},'danger')));
  modal('删除资源',box);
}
async function spacePage(code,root,epoch) {
  let space;
  try{space=await api('/spaces/'+code);}
  catch(err){
    if(epoch!==routeEpoch)return;
    if(err.status===404 && err.message==='该车位正在等待管理员开通'){
      content('车位 '+code+' 正在等待开通','号码已经认领，但尚未向访客开放。开通后才能上传资源。');
      append(root,btn(currentUser?'切换车位主 / 管理员账号':'车位主 / 管理员登录',()=>auth('/p/'+code,'login'),'primary'),link('返回首页','/'));
      return;
    }
    if(err.status===401){
      content('车位 '+code+' 需要访问密码','公开资源不需要注册。这个车位设置了额外访问密码。');
      append(root,btn('输入访问密码',()=>unlockForm(code),'primary'),btn('车位主登录',()=>auth('/p/'+code)),link('返回首页','/'));
      unlockForm(code);return;
    }
    throw err;
  }
  if(epoch!==routeEpoch)return;
  applyPageAppearance(space);
  const avatar=el('div',null,'profile-avatar');
  if(space.avatar_url){const image=el('img');image.src=space.avatar_url;image.alt=space.title+'的头像';avatar.append(image);}
  else avatar.textContent=Array.from(space.title)[0]||'茶';
  root.replaceChildren(append(el('div',null,'profile-hero'),avatar,append(el('div'),el('h2',space.title),el('p',space.kind==='official'?'官方公共主页':'五位数字个人主页','muted'))));
  const meta=el('div');append(meta,el('strong',String(code),'space-code'),badge(space.kind),spaceStatusBadge(space),space.private?badge('密码保护'):null);
  append(root,meta,el('p',space.description||'车位主还没有填写介绍。','pre'));
  const actions=el('div',null,'actions');
  append(actions,btn('复制分享链接',async()=>{const url=location.origin+space.share_path;try{await navigator.clipboard.writeText(url);toast('已复制：'+url);}catch{formDialog('分享这个主页',[{name:'url',label:'复制以下地址',value:url}],()=>closeModal(),'也可以分享五位暗号：'+code,'关闭');}}),btn('举报资源',()=>reportForm(code)));
  if(space.can_edit){
    append(actions,btn('编辑主页',()=>editSpace(space)),link('导出全部资料','/api/spaces/'+code+'/export'));
    append(root,el('p','已用 '+bytes(space.used)+' / '+bytes(space.quota)+' · 有效期至 '+timeText(space.expires),'muted'));
    if(space.status==='active')append(actions,btn('上传文件',()=>uploadForm(space),'primary'),btn('添加教程',()=>resourceForm(space,'text')),btn('添加网址',()=>resourceForm(space,'link')));
    if(space.kind==='permanent' && space.status==='pending'){
      const notice=append(el('div',null,'notice'),el('strong','号码 '+code+' 已为你保留，当前尚未开通。'),el('p','认领号码与开通是两个步骤；开通后，这里会显示「上传文件」「添加教程」「添加网址」。'));
      if(currentUser?.admin)append(notice,el('p','你已登录管理员账号，可以直接在这里完成开通。本机测试版不收费。'),btn('开通永久车位',()=>activatePermanentSpace(space),'primary'));
      else append(notice,el('p','请联系管理员完成开通；你的号码和已保存的资料会保留。'));
      root.append(notice);
    }
    if(space.kind==='monthly' && space.owner_id===currentUser?.id)append(actions,btn('测试续期',()=>renewal(space)));
    if(space.status==='grace')append(root,el('div','车位已到期，处于 30 天宽限期。已有资源仍可访问；续期后恢复新增上传。','notice'));
    if(space.status==='frozen')append(root,el('div','车位已冻结，访客下载已暂停。你仍可查看、导出自己的资料；续期可恢复自然到期的车位，管理员冻结需管理员解除。','notice'));
  }
  append(root,actions);
  if([66666,10000].includes(code)){
    append(root,el('div',code===66666?'品牌、广告与合作信息通过管理员审核后公开。':'公共工具与资源导航：按分类查看，欢迎提交候选工具、教程和项目。','notice'),
      btn(code===66666?'提交品牌 / 广告合作信息':'提交工具 / 导航资源',async()=>{if(await requireLogin('/p/'+code))officialSubmissionForm(code);},'primary submission-entry'));
  }
  if(code===10000){
    const categories=append(el('div',null,'tabs navigation-tabs'),btn('全部',()=>filterResources(''),'active'));
    for(const category of space.navigation_categories)append(categories,btn(category,()=>filterResources(category)));
    root.append(categories);
  }
  function filterResources(category){
    $$('.resource-card',root).forEach(card=>{card.hidden=!!category&&card.dataset.category!==category;});
    $$('.navigation-tabs button',root).forEach(button=>button.classList.toggle('active',button.textContent===(category||'全部')));
  }
  if(!space.resources.length)append(root,el('div','这里还没有可访问的资源。','empty'));
  space.resources.forEach((resource,index)=>{
    const card=el('article',null,'card resource-card'),head=el('div',null,'resource-head');card.dataset.category=resource.category;
    const kindLabel=resource.kind==='text'&&code===66666?'品牌说明':resource.kind==='text'&&code===11111?'公告':resource.kind;
    append(head,el('h3',resource.title),append(el('div'),badge(kindLabel),resource.category?badge(resource.category):null,space.can_edit?badge(resource.status):null));card.append(head);
    if(resource.kind==='text')append(card,el('div',resource.body,'pre'));
    if(resource.kind==='link'){append(card,link(resource.url,resource.url,'resource-link'));if(resource.body)append(card,el('p',resource.body,'pre'));}
    if(resource.kind==='file'){
      if(/\.(png|jpe?g|gif|webp)$/i.test(resource.filename)){const image=el('img',null,'resource-image');image.src='/api/resources/'+resource.id+'/preview';image.alt=resource.title;image.loading='lazy';card.append(image);}
      append(card,el('p',resource.filename+' · '+bytes(resource.size),'muted'),link(currentUser?.admin?'下载原文件 / 审核':'下载文件',resource.download_url));
      if(resource.body)append(card,el('p',resource.body,'pre'));
    }
    if(resource.review_note && space.can_edit)append(card,el('p','审核说明：'+resource.review_note,'muted'));
    if(space.can_edit)append(card,append(el('div',null,'actions'),btn('编辑',()=>resourceForm(space,resource.kind,resource),'small'),btn('删除',()=>deleteResource(resource),'small danger'),
      index>0?btn('上移',()=>moveResource(space,index,-1),'small'):null,index<space.resources.length-1?btn('下移',()=>moveResource(space,index,1),'small'):null));
    root.append(card);
  });
  if(code===88888){
    append(root,el('h3','车位市场'),el('p','V1 仅发布和审核信息，暂未开通付款、担保或拍卖。','muted'),btn('发布出售 / 求购 / 转让信息',async()=>{if(await requireLogin('/p/88888'))marketForm();},'primary'));
    for(const post of space.market||[])append(root,append(el('article',null,'card'),badge(post.kind),el('h3',(post.code||'任意号码')+' · '+post.username),el('p',post.body,'pre')));
  }
}
async function moveResource(space,index,direction){
  const ids=space.resources.map(resource=>resource.id);[ids[index],ids[index+direction]]=[ids[index+direction],ids[index]];
  await api('/spaces/'+space.code+'/resource-order','PUT',{ids});toast('内容顺序已保存');route();
}
function activatePermanentSpace(space){
  formDialog('开通永久车位 '+space.code,[
    {name:'reason',label:'开通说明',value:'手动开通永久车位 '+space.code,required:true,minlength:2,maxlength:1000}
  ],async vals=>{await api('/admin/spaces/'+space.code,'POST',{action:'activate',...vals});closeModal();toast('车位已开通，可以上传资源了');route();},
  '开通后可上传资源，主页按你设置的公开或密码权限向访客开放。本机测试版不收费。','确认开通');
}
function officialSubmissionForm(code){
    const categories=code===10000?['工具','教程','项目','网站','其他']:['品牌','合作','广告'];
    formDialog(code===10000?'提交公共工具 / 资源':'提交广告 / 品牌合作',[
      {name:'kind',label:'内容类型',type:'select',options:[['link','网址 / 项目 / 下载地址'],['text','文字说明']]},
      {name:'title',label:code===10000?'资源名称':'品牌 / 合作标题',required:true,maxlength:150},
      {name:'category',label:'分类',type:'select',options:categories.map(value=>[value,value])},
      {name:'url',label:'完整网址',type:'url',required:true,show:v=>v.kind==='link',maxlength:2000},
      {name:'body',label:'说明和联系方式',type:'textarea',required:v=>v.kind==='text',maxlength:100000}
    ],async vals=>{await api('/official/'+code+'/submissions','POST',vals);closeModal();toast('已提交审核，可在「我的车位」查看处理结果');},
    '投稿需登录。管理员审核通过后才会发布到官方主页；V1 不收款。','提交审核');
}
function unlockForm(code){formDialog('输入额外访问密码',[{name:'password',label:'访问密码',type:'password',required:true}],async vals=>{await api('/spaces/'+code+'/unlock','POST',vals);closeModal();route();},'五位暗号是地址，这里填写车位主另外设置的访问密码。','访问车位');}
async function account(root,epoch){
  if(!currentUser){content('我的车位','登录后上传资源、领取车位并管理自己的资料。');append(root,btn('登录 / 注册',()=>auth('/account'),'primary'));return;}
  const [spaces,uploads,rewards]=await Promise.all([api('/my/spaces'),api('/my/uploads'),api('/my/rewards')]);
  if(epoch!==routeEpoch)return;
  content('你好，'+currentUser.username,'在这里管理号码、资源和续期。');
  const actions=append(el('div',null,'actions'),btn('领取免费车位',async()=>{const space=await api('/spaces/claim/free','POST',{});toast('你的免费车位：'+space.code);go('/p/'+space.code);},'primary'),btn('申请永久车位',claimPermanent),btn('查看上传记录',()=>recordsModal('上传记录',uploads,row=>row.title+' · '+row.code+' · '+labels[row.status])),btn('查看续期记录',()=>recordsModal('续期记录',rewards,row=>row.code+' · '+labels[row.state]+' · '+timeText(row.created))),btn('查看官方投稿',async()=>recordsModal('官方投稿',await api('/my/submissions'),row=>row.code+' · '+row.title+' · '+labels[row.state]+' · '+(row.review_note||'等待审核'))),btn('退出登录',async()=>{await api('/auth/logout','POST',{});currentUser=null;csrf='';$('#admin-entry').hidden=true;go('/');toast('已退出登录');}));
  if(currentUser.admin)append(actions,btn('管理后台',()=>go('/admin')));
  append(actions,btn('查看市场提交',async()=>recordsModal('市场信息提交',await api('/my/market'),row=>(row.code||'任意号码')+' · '+labels[row.kind]+' · '+labels[row.state]+' · '+(row.review_note||'等待审核'))));
  append(root,actions,el('div','首次领取免费车位赠送 30 天和 50 MB 空间。永久号码使用权与文件容量分开，申请由管理员手动开通；本版本不收款。','notice'));
  const grid=el('div',null,'grid');
  for(const space of spaces){
    const card=el('article',null,'card');
    append(card,el('div',space.code,'space-code'),el('h3',space.title),badge(space.kind),spaceStatusBadge(space),el('p','已用 '+bytes(space.used)+' / '+bytes(space.quota),'muted'),el('p','有效期至 '+timeText(space.expires),'muted'));
    const row=append(el('div',null,'actions'),btn(space.status==='pending'?'查看开通状态':'进入主页 / 上传',()=>go('/p/'+space.code),'primary'),link('导出资料','/api/spaces/'+space.code+'/export'));
    if(space.kind==='monthly')append(row,btn('测试续期',()=>renewal(space),'small'));
    append(card,row);grid.append(card);
  }
  append(root,grid);if(!spaces.length)append(root,el('div','还没有车位，点击「领取免费车位」开始。','empty'));
}
function recordsModal(title,rows,format){const box=el('div');if(!rows.length)append(box,el('p','暂无记录','muted'));for(const row of rows)append(box,el('p',format(row)));modal(title,box);}
function claimPermanent(){
  formDialog('申请喜欢的永久号码',[
    {name:'code',label:'五位号码',type:'number',min:10000,max:99999,required:true},
    {name:'password',label:'登录密码（验证账号归属）',type:'password',required:true}
  ],async vals=>{await api('/spaces/claim/permanent','POST',vals);closeModal();toast('号码已保留，等待管理员开通');route();},'11111、66666、88888、10000 永久预留。本版本不收取费用，容量默认 50 MB。','提交申请');
}
async function renewal(space){
  if(runtime.mode!=='local-test'){toast('正式广告尚未接入，请联系管理员补偿续期');return;}
  let reward;
  try{reward=await api('/spaces/'+space.code+'/renewal','POST',{});}catch(err){toast(err.message);return;}
  const box=el('div');append(box,el('p','本机测试续期','notice'),el('p','这是模拟广告验证，没有播放真实广告，也不会收费。成功一次增加 30 天；同一事件重复完成只生效一次。','muted'));
  const result=el('p','事件编号：'+reward.id,'form-help');box.append(result);
  for(const [outcome,title] of [['success','模拟验证成功，续期 30 天'],['waiting','模拟验证延迟'],['nofill','模拟广告无填充'],['failed','模拟加载失败']]){
    append(box,btn(title,async()=>{
      const response=await api('/rewards/'+reward.id+'/simulate','POST',{outcome});
      result.textContent=response.message || (response.idempotent?'这个事件已经发放过，不会重复续期':'续期成功，有效期至 '+timeText(response.expires));
      if(response.state==='success'){toast(response.idempotent?'已防止重复发放':'已增加 30 天');route();}
      if(response.state==='failed'){closeModal();toast(response.message);route();}
    },outcome==='success'?'primary form-submit':'form-submit'));
  }
  modal('测试续期 · '+space.code,box);
}
async function reportForm(code){
  const challenge=await api('/challenge');
  formDialog('举报车位 '+code,[
    {name:'reason',label:'举报原因',type:'textarea',minlength:5,maxlength:2000,required:true},
    {name:'answer',label:'请计算：'+challenge.question,required:true,maxlength:12}
  ],async vals=>{await api('/spaces/'+code+'/reports','POST',{reason:vals.reason,challenge_id:challenge.id,answer:vals.answer});closeModal();toast('举报已提交管理员处理');},'请说明具体违规内容，管理员可以审核平台保存的原始资源。','提交举报');
}
function marketForm(){
  formDialog('发布车位市场信息',[
    {name:'kind',label:'信息类型',type:'select',options:[['wanted','求购'],['sale','出售'],['transfer','转让']]},
    {name:'code',label:'五位号码（求购可不填写）',type:'number',min:10000,max:99999},
    {name:'body',label:'说明与联系方式',type:'textarea',required:true,minlength:5,maxlength:3000},
    {name:'password',label:'登录密码（出售 / 转让需验证）',type:'password',show:v=>v.kind!=='wanted',required:true}
  ],async vals=>{await api('/market','POST',{...vals,code:vals.code||null});closeModal();toast('信息已提交审核');route();},'仅能出售 / 转让自己的已开通永久车位。请自行核验交易对方；平台暂不提供付款和担保。','提交审核');
}
let adminTab='resources', adminPage=1;
async function administrator(root,epoch){
  if(!currentUser){content('管理员后台','请使用管理员账号登录。');append(root,btn('管理员登录',()=>auth('/admin'),'primary'));return;}
  if(!currentUser.admin){content('需要管理员权限');return;}
  const stats=await api('/admin/dashboard');
  if(epoch!==routeEpoch)return;
  content('管理员后台','审核资源、维护官方车位、管理容量与续期。敏感操作保留审计记录。');
  const grid=el('div',null,'stats');
  for(const [title,value] of [['注册用户',stats.users],['永久车位',stats.permanent],['免费月租车位',stats.monthly],['已用 / 剩余号码',stats.used_codes+' / '+stats.remaining_codes],['冻结车位',stats.frozen],['今日上传文件',stats.daily_uploads],['文件总占用',bytes(stats.storage_bytes)],['待审核资源',stats.pending_resources]])append(grid,append(el('div',null,'stat'),el('span',title),el('strong',value)));
  append(root,grid);
  if(stats.storage_warning)append(root,el('p','容量预警：已接近全站预算，新增文件受到限制。','notice'));
  if(stats.code_warning)append(root,el('p','号码预警：剩余号码不足 10%。不能回收他人的永久或冻结号码。','notice'));
  append(root,append(el('div',null,'actions'),btn('存储预算与上传开关',()=>configForm(stats.config)),...['11111','66666','88888','10000'].map(code=>btn('编辑官方 '+code,()=>go('/p/'+code),'small'))));
  const tabs=el('div',null,'tabs');
  for(const [key,title] of [['resources','全部资源'],['spaces','全部车位'],['users','账号管理'],['official_submissions','官方投稿审核'],['reports','举报记录'],['rewards','续期记录'],['market','市场审核'],['audit','管理员日志'],['security_events','异常行为']])append(tabs,btn(title,()=>{adminTab=key;adminPage=1;route();},adminTab===key?'active':''));
  append(root,tabs);
  const data=await api('/admin/records/'+adminTab+'?page='+adminPage);
  if(epoch!==routeEpoch)return;
  if(!data.items.length)append(root,el('div','暂无记录','empty'));
  if(adminTab==='resources')for(const row of data.items){
    const card=append(el('article',null,'card'),el('h3',row.title+' · '+row.code),badge(row.kind),badge(row.status));
    append(card,el('p','原车位主：'+(row.original_owner||(row.space_kind==='official'?'官方平台':'待核实')),'muted'));
    if(row.body)append(card,el('div',row.body,'pre'));
    if(row.url)append(card,link(row.url,row.url,'resource-link'));
    if(row.kind==='file' && row.status!=='deleted')append(card,el('p',row.filename+' · '+bytes(row.size),'muted'),link('下载原文件进行审核',row.download_url));
    if(row.review_note)append(card,el('p','审核备注：'+row.review_note,'muted'));
    if(row.status!=='deleted')append(card,append(el('div',null,'actions'),btn('通过',()=>reviewResource(row,'approve'),'small primary'),btn('拒绝',()=>reviewResource(row,'reject'),'small'),btn('删除违规资源',()=>reviewResource(row,'delete'),'small danger')));
    root.append(card);
  }
  else if(adminTab==='spaces')for(const row of data.items){
    append(root,append(el('div',null,'card'),el('h3',row.code+' · '+row.title),badge(row.kind),spaceStatusBadge(row),el('p','归属：'+(row.username||'官方')+' · 容量 '+bytes(row.quota)+' · 有效期 '+timeText(row.expires),'muted'),append(el('div',null,'actions'),btn('查看原始主页',()=>go('/p/'+row.code),'small'),row.kind!=='official'?btn('管理车位',()=>adminSpaceForm(row),'small primary'):null)));
  }
  else if(adminTab==='users')for(const row of data.items){
    append(root,append(el('div',null,'card'),el('h3',row.username),badge(row.admin?'管理员':row.disabled?'已停用':'正常'),el('p','注册时间：'+timeText(row.created),'muted'),!row.admin?btn(row.disabled?'恢复账号':'停用违规账号',()=>formDialog(row.disabled?'恢复账号':'停用账号',[{name:'reason',label:'操作原因',required:true,minlength:2,maxlength:1000}],async vals=>{await api('/admin/users/'+row.id,'POST',{disabled:!row.disabled,...vals});closeModal();toast('账号状态已更新');route();}),'small'):null));
  }
  else for(const row of data.items){
    const card=el('div',null,'card');
    if(adminTab==='official_submissions'){
      append(card,el('h3',row.code+' · '+row.title),badge(row.category),badge(row.state),el('p','投稿账号：'+row.username,'muted'),el('p',row.body,'pre'));
      if(row.url)append(card,link(row.url,row.url,'resource-link'));
      if(row.review_note)append(card,el('p','审核说明：'+row.review_note,'muted'));
      append(card,append(el('div',null,'actions'),btn('通过并发布',()=>reviewSubmission(row,'approved'),'small primary'),btn('拒绝 / 撤下',()=>reviewSubmission(row,'rejected'),'small')));
    }
    if(adminTab==='reports')append(card,el('h3','举报：'+row.reason),badge(row.state),el('p','提交于 '+timeText(row.created),'muted'),row.state==='pending'?btn('标记已处理',()=>reviewOther('reports',row.id,'resolved'),'small'):null);
    if(adminTab==='market')append(card,el('h3',(row.code||'任意号码')+' · '+labels[row.kind]),badge(row.state),el('p',row.body,'pre'),append(el('div',null,'actions'),btn('通过',()=>reviewOther('market',row.id,'approved'),'small primary'),btn('拒绝',()=>reviewOther('market',row.id,'rejected'),'small')));
    if(adminTab==='rewards')append(card,el('h3','奖励事件：'+row.id),badge(row.state),el('p','周期截至 '+timeText(row.cycle)+' · 创建于 '+timeText(row.created),'muted'),el('p',row.reason||'等待处理','muted'));
    if(adminTab==='audit')append(card,el('h3',row.action),el('p','操作对象：'+row.target,'muted'),el('p',row.detail,'pre'),el('p','时间：'+timeText(row.created)+' · 操作者编号：'+row.actor+' · 来源：'+row.ip,'form-help'));
    if(adminTab==='security_events')append(card,el('h3','频繁操作触发限制'),el('p','来源：'+row.ip+' · 时间：'+timeText(row.created),'muted'));
    root.append(card);
  }
  append(root,append(el('div',null,'pagination'),btn('上一页',()=>{if(adminPage>1){adminPage--;route();}},'small'),el('span','第 '+adminPage+' 页 · 共 '+data.total+' 条'),btn('下一页',()=>{if(adminPage*100<data.total){adminPage++;route();}},'small')));
}
function reviewResource(row,action){formDialog(action==='approve'?'通过资源审核':action==='reject'?'拒绝资源':'删除违规资源',[{name:'reason',label:'审核说明',required:true,minlength:2,maxlength:1000}],async vals=>{await api('/admin/resources/'+row.id,'POST',{action,...vals});closeModal();toast('审核结果已保存');route();},action==='approve'?'请先下载并检查原始文件。通过后，允许访客按车位权限访问。':'操作记录会保存到管理员日志。');}
function reviewOther(table,id,state){formDialog('处理审核记录',[{name:'reason',label:'处理说明',required:true,minlength:2,maxlength:1000}],async vals=>{await api('/admin/review/'+table+'/'+id,'POST',{state,...vals});closeModal();toast('已处理');route();});}
function reviewSubmission(row,state){formDialog(state==='approved'?'审核通过并发布':'拒绝 / 撤下投稿',[{name:'reason',label:'审核说明',required:true,minlength:2,maxlength:1000}],async vals=>{
  await api('/admin/submissions/'+row.id,'POST',{state,...vals});closeModal();toast('审核已保存');route();
},'通过后发布到 '+row.code+' 官方主页。重复通过不会重复创建资源。');}
function configForm(config){formDialog('存储预算与上传设置',[
  {name:'budget_mb',label:'全站文件存储预算（MB）',type:'number',value:config.budget/1024/1024,required:true,min:10,max:1048576},
  {name:'warning_percent',label:'容量预警并暂停新增文件的百分比',type:'number',value:config.warning_percent,required:true,min:50,max:99},
  {name:'uploads_paused',label:'暂停全站新增资源',type:'checkbox',value:config.uploads_paused}
],async vals=>{await api('/admin/config','POST',vals);closeModal();toast('设置已保存');route();},'达到预警比例后限制新增文件，已有资料不会自动删除。');}
function adminSpaceForm(space){
  const options=[['freeze','冻结车位'],['restore','解除管理员冻结'],['quota','调整容量'],...(space.kind==='monthly'?[['renew','补偿续期 / 增加有效期'],['shorten','减少有效期']]:[['activate','手动开通永久车位'],['revoke','撤销永久车位使用权限'],['owner','变更永久车位归属']])];
  formDialog('管理车位 '+space.code,[
    {name:'action',label:'操作',type:'select',options},
    {name:'days',label:'调整天数',type:'number',value:30,required:true,min:1,max:3650,show:v=>['renew','shorten'].includes(v.action)},
    {name:'quota_mb',label:'容量（MB）',type:'number',value:space.quota/1024/1024,required:true,min:1,max:10240,show:v=>v.action==='quota'},
    {name:'username',label:'接收方账号',show:v=>v.action==='owner',required:true},
    {name:'password',label:'再次验证管理员密码',type:'password',show:v=>v.action==='owner',required:true},
    {name:'reason',label:'操作原因',required:true,minlength:2,maxlength:1000}
  ],async vals=>{await api('/admin/spaces/'+space.code,'POST',vals);closeModal();toast('车位已更新');route();},'变更归属前，原车位主须导出并清空资源。撤销权限仍保留号码与原归属，不进入随机号码池。');
}
async function boot(){
  try { const [me,state]=await Promise.all([api('/auth/me'),api('/status')]);currentUser=me.user;csrf=me.csrf;runtime=state;$('#admin-entry').hidden=!currentUser?.admin;await route(); }
  catch(err){toast('服务暂时不可用：'+err.message);}
}
boot();
