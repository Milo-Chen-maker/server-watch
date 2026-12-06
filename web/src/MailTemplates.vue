<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
import {ElMessage,ElMessageBox} from 'element-plus';
import {mailCatalog,templatePrompt,validateTemplate,type MailKind,type MailTemplate,type TemplateDraft} from '../../contracts/mail-templates';
import {providerDefaultModel,type Provider} from '../../contracts/assistant';
import {adminUnlocked,ensureManagement,operation,operationRequestId} from './operations';
const templates=ref<MailTemplate[]>([]),events=ref<any[]>([]),bindings=ref<Record<string,string>>({}),policy=ref({enabled:false,templateIds:[] as string[],maxPerHour:5});
const defaultRecipients=ref<string[]>([]);
const savedPolicy=ref<any>(),error=ref(''),busy=ref(false),selected=ref<MailTemplate>(),draft=ref<TemplateDraft>(fresh('alert')),baseline=ref(''),eventId=ref(''),preview=ref<{subject:string;body:string;sample:boolean}>(),previewKey=ref('');
const settingsOpen=ref(false),recipient=ref(''),aiOpen=ref(false),prompt=ref(''),providers=ref<Provider[]>([]),model=ref(''),generating=ref(false),generated=ref<TemplateDraft>(),aiBaseline=ref('');
let abort:AbortController|undefined;let epoch=0;let testRequest:{key:string;id:string}|undefined;
const kinds=Object.keys(mailCatalog) as MailKind[];
const dirty=computed(()=>JSON.stringify(draft.value)!==baseline.value);
const variables=computed(()=>mailCatalog[draft.value.kind].variables);
const matchingEvents=computed(()=>events.value.filter(e=>e.kind===draft.value.kind));
const models=computed(()=>providers.value.filter(p=>p.enabled).flatMap(p=>p.models.map(m=>({value:p.id+'|'+m,label:p.name+' / '+m}))));
const signature=computed(()=>JSON.stringify({template:draft.value,eventId:eventId.value||undefined}));
const previewCurrent=computed(()=>preview.value&&previewKey.value===signature.value);
const staleGrants=computed(()=>Object.entries(savedPolicy.value?.templates??{}).some(([id,version])=>templates.value.find(t=>t.id===id)?.version!==version));
function fresh(kind:MailKind):TemplateDraft {return {kind,name:mailCatalog[kind].name,subject:mailCatalog[kind].subject,body:mailCatalog[kind].body};}
function message(e:unknown){error.value=e instanceof Error?e.message:String(e);}
async function guard(){if(!dirty.value)return true;try{await ElMessageBox.confirm('当前模板有未保存修改，继续后将放弃这些修改。','切换模板');return true;}catch{return false;}}
function assign(t?:MailTemplate){selected.value=t;draft.value=t?{name:t.name,kind:t.kind,subject:t.subject,body:t.body}:fresh('alert');baseline.value=JSON.stringify(draft.value);preview.value=undefined;eventId.value='';generated.value=undefined;}
async function select(t:MailTemplate){if(await guard())assign(t);}
async function create(){if(await guard()){assign();draft.value.name='新模板';}}
async function duplicate(){selected.value=undefined;draft.value={...draft.value,name:draft.value.name.slice(0,72)+' 副本'};preview.value=undefined;}
function changeKind(){const name=draft.value.name;draft.value={...fresh(draft.value.kind),name};eventId.value='';preview.value=undefined;}
async function load(){
 if(!adminUnlocked.value)return;busy.value=true;
 try{const data=await operation({action:'mailTemplates'});if(!adminUnlocked.value)return;templates.value=data.templates;events.value=data.events;bindings.value=data.bindings;savedPolicy.value=data.policy;defaultRecipients.value=data.defaultRecipients;policy.value={enabled:data.policy.enabled,templateIds:Object.keys(data.policy.templates),maxPerHour:data.policy.maxPerHour};if(!selected.value&&!dirty.value)assign(templates.value[0]);error.value='';}
 catch(e){message(e);}finally{busy.value=false;}
}
async function save(){busy.value=true;try{const template=validateTemplate(draft.value);const saved=await operation({action:'mailTemplateSave',template,...(selected.value?{id:selected.value.id,version:selected.value.version}:{})});assign(saved);await load();ElMessage.success('模板已保存');}catch(e){message(e);}finally{busy.value=false;}}
async function remove(){if(!selected.value)return;try{await ElMessageBox.confirm('删除模板“'+selected.value.name+'”？','删除模板',{type:'warning'});}catch{return;}busy.value=true;try{await operation({action:'mailTemplateDelete',id:selected.value.id,version:selected.value.version});assign();await load();ElMessage.success('模板已删除');}catch(e){message(e);}finally{busy.value=false;}}
async function reset(){try{await ElMessageBox.confirm('用内置内容替换当前草稿？保存后才会生效。','恢复默认');draft.value={...fresh(draft.value.kind),name:draft.value.name};}catch{}}
async function render(){busy.value=true;try{const key=signature.value;const output=await operation({action:'mailTemplatePreview',template:validateTemplate(draft.value),eventId:eventId.value||undefined});if(key===signature.value){preview.value=output;previewKey.value=key;}error.value='';}catch(e){message(e);}finally{busy.value=false;}}
async function test(){
 if(!previewCurrent.value)return;const payload={template:{...draft.value},eventId:eventId.value||undefined,recipient:recipient.value};
 try{await ElMessageBox.confirm('收件人：'+recipient.value+'\n主题：'+preview.value!.subject+'\n正文为右侧预览内容。','发送模板测试邮件',{confirmButtonText:'发送测试邮件'});}catch{return;}
 busy.value=true;try{const key=JSON.stringify(payload);if(testRequest?.key!==key)testRequest={key,id:operationRequestId()};await operation({action:'mailTemplateTest',...payload,requestId:testRequest.id});testRequest=undefined;ElMessage.success('测试邮件已加入发送队列，请到发送记录核对');}catch(e){message(e);}finally{busy.value=false;}
}
async function saveSettings(){busy.value=true;try{await operation({action:'mailTemplateSettings',bindings:bindings.value,policy:policy.value});await load();settingsOpen.value=false;ElMessage.success('通知模板与 Agent 授权已保存');}catch(e){message(e);}finally{busy.value=false;}}
async function openAi(){
 prompt.value=templatePrompt(draft.value);generated.value=undefined;aiOpen.value=true;
 try{const response=await fetch('/api/assistant');if(!response.ok)throw Error('模型配置读取失败');providers.value=(await response.json()).providers;const p=providers.value.find(p=>p.enabled&&p.isDefault)??providers.value.find(p=>p.enabled);if(!models.value.some(m=>m.value===model.value))model.value=p?p.id+'|'+providerDefaultModel(p):'';}catch(e){message(e);}
}
function cancelAi(){epoch++;abort?.abort();generating.value=false;}
async function generate(){
 cancelAi();const current=epoch;abort=new AbortController();generating.value=true;generated.value=undefined;aiBaseline.value=JSON.stringify(draft.value);
 try{const [providerId,...modelParts]=model.value.split('|');const result=await operation({action:'mailTemplateGenerate',template:validateTemplate(draft.value),prompt:prompt.value,providerId,model:modelParts.join('|')},abort.signal);if(current===epoch&&aiOpen.value&&adminUnlocked.value)generated.value=result;}catch(e){if(current===epoch)message(e);}finally{if(current===epoch)generating.value=false;}
}
function applyAi(){if(aiBaseline.value!==JSON.stringify(draft.value)){error.value='草稿已经修改，请重新生成后再应用';return;}if(generated.value){draft.value={...generated.value};aiOpen.value=false;ElMessage.success('已应用到草稿，保存后生效');}}
function insert(key:string){draft.value.body+='{{'+key+'}}';}
watch(adminUnlocked,value=>{if(value)void load();else{cancelAi();aiOpen.value=false;settingsOpen.value=false;templates.value=[];events.value=[];preview.value=undefined;generated.value=undefined;}});
watch(aiOpen,value=>{if(!value)cancelAi();});
function beforeUnload(event:BeforeUnloadEvent){if(dirty.value){event.preventDefault();event.returnValue='';}}
defineExpose({canLeave:guard});
onMounted(()=>{baseline.value=JSON.stringify(draft.value);void load();window.addEventListener('beforeunload',beforeUnload);});
onUnmounted(()=>{cancelAi();window.removeEventListener('beforeunload',beforeUnload);});
</script>

<template>
 <div v-if="!adminUnlocked" class="templates-locked"><p>解锁后管理邮件模板、AI 生成与 Agent 发信授权。</p><el-button @click="ensureManagement">解锁管理</el-button></div>
 <section v-else class="mail-templates">
  <el-alert v-if="error" :title="error" type="error" show-icon @close="error=''"/>
  <div class="template-toolbar"><el-button type="primary" @click="create" :disabled="busy">新建模板</el-button><el-button @click="settingsOpen=true" :disabled="busy">通知模板与 Agent 授权</el-button><el-tag v-if="dirty" type="warning" effect="plain">未保存</el-tag><el-tag v-if="savedPolicy?.enabled" type="info" effect="plain">Agent 限定范围自动发送</el-tag></div>
  <el-alert v-if="staleGrants&&savedPolicy?.enabled" title="部分模板已修改，原版本的自动发送授权已失效；需要在授权设置中重新确认。" type="warning" :closable="false"/>
  <div class="template-layout">
   <nav class="template-list" aria-label="邮件模板列表"><el-button v-for="t in templates" :key="t.id" :class="{active:selected?.id===t.id}" text @click="select(t)" :disabled="busy"><span>{{t.name}}<small>{{mailCatalog[t.kind].name}} · v{{t.version}}{{t.builtin?' · 内置':''}}</small></span></el-button></nav>
   <div class="template-editor">
    <el-form label-position="top" :disabled="busy">
     <div class="template-fields"><el-form-item label="模板名称"><el-input v-model="draft.name" maxlength="80"/></el-form-item><el-form-item label="事件类型"><el-select v-model="draft.kind" :disabled="!!selected" @change="changeKind"><el-option v-for="kind in kinds" :key="kind" :value="kind" :label="mailCatalog[kind].name"/></el-select></el-form-item></div>
     <el-form-item label="邮件主题"><el-input v-model="draft.subject" maxlength="200"/></el-form-item>
     <el-form-item label="邮件正文"><el-input v-model="draft.body" type="textarea" :rows="13" maxlength="20000" show-word-limit/></el-form-item>
     <div class="template-variables"><span>插入正文变量</span><el-tooltip v-for="v in variables" :key="v.key" :content="v.label+'；示例：'+v.example"><el-button size="small" @click="insert(v.key)">{{v.label}}</el-button></el-tooltip></div>
     <div class="template-actions"><el-button type="primary" @click="save" :disabled="!dirty">保存模板</el-button><el-button @click="openAi">AI 生成</el-button><el-button @click="duplicate">复制为新模板</el-button><el-button @click="reset">恢复默认内容</el-button><el-button v-if="selected&&!selected.builtin" type="danger" plain @click="remove">删除</el-button></div>
    </el-form>
   </div>
   <aside class="template-preview"><h3>邮件预览</h3><el-select v-model="eventId" aria-label="预览数据" placeholder="示例数据"><el-option value="" label="示例数据"/><el-option v-for="e in matchingEvents" :key="e.id" :value="e.id" :label="e.context['resource.name']+' · '+e.context['event.time']"/></el-select><el-button @click="render" :loading="busy">生成预览</el-button><el-tag v-if="preview&&!previewCurrent" type="warning">草稿已修改，请重新预览</el-tag><template v-if="preview"><p class="preview-source">{{preview.sample?'示例数据':'服务器事件数据'}}</p><h4>{{preview.subject}}</h4><pre>{{preview.body}}</pre></template><el-empty v-else description="选择数据后生成预览" :image-size="60"/><el-divider/><el-form label-position="top"><el-form-item label="测试收件人"><el-input v-model="recipient" placeholder="name@example.com"/></el-form-item><el-button :disabled="!previewCurrent||!recipient" :loading="busy" @click="test">发送测试邮件</el-button></el-form></aside>
  </div>
 </section>
 <el-drawer v-model="aiOpen" title="AI 生成邮件模板" size="min(680px, 100%)">
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <el-form label-position="top"><el-form-item label="模型"><el-select v-model="model" :disabled="generating" filterable placeholder="选择已配置的模型"><el-option v-for="m in models" :key="m.value" :value="m.value" :label="m.label"/></el-select><p v-if="!models.length">请先在系统设置的“模型与 API”配置并启用模型。</p></el-form-item><el-form-item label="生成要求"><el-input v-model="prompt" type="textarea" :rows="14" :disabled="generating" maxlength="30000"/></el-form-item></el-form>
  <p class="preview-source">发送给模型：变量定义、示例值、当前主题与正文、上方生成要求。不会自动附加服务器采样或凭据。</p>
  <el-button type="primary" :disabled="!model||!prompt" :loading="generating" @click="generate">生成草稿</el-button><el-button v-if="generating" @click="cancelAi">停止生成</el-button>
  <div v-if="generated" class="ai-result"><h3>{{generated.subject}}</h3><pre>{{generated.body}}</pre><el-button type="primary" @click="applyAi">应用到编辑器</el-button><p>应用后仍需保存模板，才会用于邮件通知。</p></div>
 </el-drawer>
 <el-drawer v-model="settingsOpen" title="通知模板与 Agent 授权" size="min(620px, 100%)">
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <el-form label-position="top" :disabled="busy"><h3>自动通知使用的模板</h3><el-form-item v-for="kind in kinds.filter(k=>k!=='custom')" :key="kind" :label="mailCatalog[kind].name"><el-select v-model="bindings[kind]"><el-option v-for="t in templates.filter(t=>t.kind===kind)" :key="t.id" :value="t.id" :label="t.name+' · v'+t.version"/></el-select></el-form-item><el-divider/><h3>对话中 Agent 发信</h3><p>Agent 可以主动提出发送邮件。自定义内容和未授权模板需逐次确认；下方授权仅用于当前对话中的真实事件，不启动后台 Agent。</p><el-form-item label="允许限定范围自动发送"><el-switch v-model="policy.enabled"/></el-form-item><el-form-item label="允许的模板"><el-select v-model="policy.templateIds" multiple placeholder="选择允许自动发送的模板"><el-option v-for="t in templates.filter(t=>t.kind!=='custom')" :key="t.id" :value="t.id" :label="t.name+' · v'+t.version"/></el-select></el-form-item><el-form-item label="每小时自动发送上限"><el-input-number v-model="policy.maxPerHour" :min="1" :max="30"/></el-form-item><p>仅发送给已保存的默认收件人：{{defaultRecipients.join(', ')||'尚未配置，请先保存 SMTP 默认收件人'}}。</p><p>授权绑定模板版本和收件人；模板或收件人修改后需重新授权。同一事件与原有通知共用去重规则。</p><el-button type="primary" @click="saveSettings" :loading="busy">保存通知模板与发送授权</el-button></el-form>
 </el-drawer>
</template>

<style scoped>
.templates-locked{padding:28px;text-align:center;color:var(--el-text-color-secondary)}.mail-templates{display:flex;flex-direction:column;min-height:0;flex:1}.template-toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:12px 16px;border-bottom:1px solid var(--el-border-color-lighter)}.template-toolbar .el-button+.el-button{margin-left:0}.template-layout{display:grid;grid-template-columns:200px minmax(300px,1fr) minmax(260px,.75fr);min-height:0;flex:1;overflow:auto}.template-list{padding:8px;border-right:1px solid var(--el-border-color-lighter);overflow:auto}.template-list>.el-button{display:flex;width:100%;height:auto;margin:0;padding:12px 8px;justify-content:flex-start;text-align:left}.template-list>.el-button.active{background:var(--el-color-primary-light-9);color:var(--el-color-primary)}.template-list span{white-space:normal;overflow-wrap:anywhere}.template-list small{display:block;margin-top:6px;color:var(--el-text-color-secondary);font-size:11px}.template-editor,.template-preview{padding:16px;min-width:0;overflow:auto}.template-preview{border-left:1px solid var(--el-border-color-lighter)}.template-fields{display:grid;grid-template-columns:1fr 1fr;gap:12px}.template-variables,.template-actions{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.template-variables>.el-button,.template-actions>.el-button{margin:0}.template-variables>span{width:100%;font-size:12px;color:var(--el-text-color-secondary)}.template-preview>h3{margin:0 0 12px}.template-preview>.el-select{margin-bottom:10px}.template-preview>h4,.ai-result h3{overflow-wrap:anywhere}.template-preview pre,.ai-result pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.7}.preview-source{font-size:12px;color:var(--el-text-color-secondary);line-height:1.7}.ai-result{margin-top:20px}.template-preview>.el-tag{margin-top:12px}
@media(max-width:1200px){.template-layout{grid-template-columns:180px minmax(0,1fr)}.template-preview{grid-column:2;border-left:0;border-top:1px solid var(--el-border-color-lighter)}.template-editor{overflow:visible}.template-list{grid-row:span 2}.template-fields{grid-template-columns:1fr}}
@media(max-width:640px){.template-layout{display:block;overflow:visible}.template-list{display:flex;overflow:auto;border-right:0;border-bottom:1px solid var(--el-border-color-lighter)}.template-list>.el-button{min-width:150px;max-width:200px;flex:none}.template-editor,.template-preview{padding:12px}.mail-templates{flex:none}.template-toolbar{padding:12px}.template-fields{grid-template-columns:1fr}}
</style>
