<script setup lang="ts">
import {computed,onMounted,onUnmounted,nextTick,ref,watch} from 'vue';
import HelpHint from './HelpHint.vue';
import {ElInput,ElMessage,ElMessageBox} from 'element-plus';
import type {Snapshot,Thresholds} from '../../contracts/monitoring';
import type {Session,Message,ToolRecord} from '../../contracts/assistant';
import {assistant as a,activeSession,modelOptions,loadAssistant,newSession,sendQuestion,stopQuestion,assistantAction} from './assistant';
import AgentOperationApproval from './AgentOperationApproval.vue';
import AssistantMarkdown from './AssistantMarkdown.vue';
import AssistantSessions from './AssistantSessions.vue';
import AssistantToolDetail from './AssistantToolDetail.vue';
import {copyText as copyChatText} from './clipboard';
const props=defineProps<{snapshot?:Snapshot;thresholds:Thresholds;compact?:boolean}>();
const emit=defineEmits<{continue:[]}>();
const workspace=ref<HTMLElement>(),narrow=ref(false);
const messages=ref<HTMLElement>(),messageContent=ref<HTMLElement>(),sender=ref<InstanceType<typeof ElInput>>();
const sidebar=ref(true),sessionDrawer=ref(false),mobile=ref(false),following=ref(true),unread=ref(false),detailsOpen=ref(false);
const selected=ref<{messageId:string;toolId?:string;index?:number}>();
const detailMessage=computed(()=>activeSession.value?.messages.find(m=>m.id===selected.value?.messageId)??(selected.value?.index!==undefined?activeSession.value?.messages[selected.value.index]:undefined));
const detailTool=computed(()=>detailMessage.value?.tools?.find(t=>t.id===selected.value?.toolId));
const time=(s:string)=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'});
const toolNames:Record<string,string>={hold_gpu:'创建显存预留',release_gpu:'释放显存预留',terminate_gpu_process:'终止进程',send_email:'发送邮件',send_template_email:'发送模板邮件',list_email_templates:'邮件模板与事件',get_gpu:'查询 GPU',get_processes:'查询进程',get_users:'查询用户占用',get_storage:'查询存储',get_alerts:'查询告警'};
const statusNames={running:'调用中',complete:'已完成',error:'失败',stopped:'已停止'};
const generating=(m:Message)=>a.busy&&m.id===activeSession.value?.messages.at(-1)?.id&&m.role==='assistant';
function toolTitle(t:ToolRecord){const args=t.args as {gpuId?:number;user?:string;pid?:number;mount?:string}|undefined;return (toolNames[t.name]??t.name)+(args?.gpuId!==undefined?' · GPU '+args.gpuId:args?.pid?' · PID '+args.pid:args?.user?' · '+args.user:args?.mount?' · '+args.mount:'');}
function toolStatus(t:ToolRecord,m:Message){return t.status==='running'&&!generating(m)?'stopped':t.status;}
function selectSession(){sessionDrawer.value=false;detailsOpen.value=false;}
async function create(){try{await newSession();selectSession();await nextTick();sender.value?.focus();}catch(e){ElMessage.error((e as Error).message);}}
async function rename(session:Session){try{const {value}=await ElMessageBox.prompt('会话名称','重命名',{inputValue:session.title,inputValidator:v=>!!v.trim()&&v.length<=80,confirmButtonText:'保存',cancelButtonText:'取消'});await assistantAction('renameSession',{id:session.id,title:value});await loadAssistant();}catch(e){if(e instanceof Error)ElMessage.error(e.message);}}
async function remove(session:Session){try{await ElMessageBox.confirm('删除后无法恢复该会话。','删除会话',{confirmButtonText:'删除',cancelButtonText:'取消',type:'warning'});await assistantAction('deleteSession',{id:session.id});await loadAssistant();}catch(e){if(e instanceof Error)ElMessage.error(e.message);}}
async function send(){if(!props.snapshot||!a.loaded||a.busy||!a.input.trim())return;following.value=true;unread.value=false;await sendQuestion(props.snapshot,props.thresholds);await nextTick();sender.value?.focus();}
function inputKeydown(event:Event|KeyboardEvent){if(event instanceof KeyboardEvent&&event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();void send();}}
let lastScrollTop=0;
function scrollBottom(){if(messages.value){messages.value.scrollTop=activeSession.value?.messages.length?messages.value.scrollHeight:0;lastScrollTop=messages.value.scrollTop;}unread.value=false;}
function latest(){following.value=true;scrollBottom();}
function onScroll(){if(!messages.value)return;const top=messages.value.scrollTop;const near=messages.value.scrollHeight-top-messages.value.clientHeight<72;if(near)following.value=true;else if(top<lastScrollTop)following.value=false;lastScrollTop=top;if(following.value)unread.value=false;}
let observer:ResizeObserver|undefined,layoutObserver:ResizeObserver|undefined,frame=0;
function resized(){cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{if(following.value)scrollBottom();else unread.value=true;});}

watch(()=>a.activeId,async()=>{following.value=true;unread.value=false;detailsOpen.value=false;await nextTick();scrollBottom();});
watch(()=>[activeSession.value?.messages.at(-1)?.text,activeSession.value?.messages.at(-1)?.tools?.map(t=>t.status).join(','),a.busy],async()=>{await nextTick();resized();},{flush:'post'});
async function copy(text:string){try{await copyChatText(text);ElMessage.success('已复制');}catch{ElMessage.info('无法自动复制，请选中文字复制');}}
function inspect(m:Message,tool?:ToolRecord){selected.value={messageId:m.id,toolId:tool?.id,index:activeSession.value?.messages.findIndex(row=>row.id===m.id)};detailsOpen.value=true;}
onMounted(async()=>{layoutObserver=new ResizeObserver(entries=>{const width=entries[0].contentRect.width;mobile.value=width<900;narrow.value=width<560;});if(workspace.value)layoutObserver.observe(workspace.value);observer=new ResizeObserver(resized);if(messageContent.value)observer.observe(messageContent.value);if(messages.value)observer.observe(messages.value);await loadAssistant();await nextTick();scrollBottom();});
onUnmounted(()=>{observer?.disconnect();layoutObserver?.disconnect();cancelAnimationFrame(frame);});
const operationNames=['hold_gpu','release_gpu','terminate_gpu_process','send_email','send_template_email'];
const isOperation=(t:ToolRecord)=>operationNames.includes(t.name);
function outcome(t:ToolRecord,m:Message){
 const status=toolStatus(t,m);if(status!=='complete')return statusNames[status];
 try{const r=JSON.parse(t.result??'{}');const labels:Record<string,string>={starting:'正在启动',running:'运行中',releasing:'正在释放',released:'已释放',failed:'执行失败',cancelled:'已取消',exited:'进程已退出',signal_sent:'已发送信号',queued:'邮件已排队',accepted:'邮件服务器已接受',rejected:'已取消',expired:'确认已过期'};return labels[r.status]??'已完成';}catch{return '已完成';}
}
function activity(m:Message){const t=m.tools?.find(t=>t.status==='running');return t?(t.approval?'等待操作确认':'正在'+toolTitle(t).replace(' · ',' ')):'正在回答';}
function suggest(question:string){a.input=question;void nextTick(()=>sender.value?.focus());}
</script>
<template>
<div ref="workspace" class="chat-workspace" :class="{'chat-compact':compact,'chat-narrow':narrow}">
 <aside v-if="!compact&&!mobile&&sidebar" class="chat-sidebar"><AssistantSessions @select="selectSession" @rename="rename" @remove="remove"/></aside>
 <div class="chat-main">
  <header class="chat-top">
   <el-button v-if="!compact" text :aria-label="mobile?'打开会话列表':sidebar?'收起会话列表':'展开会话列表'" @click="mobile?sessionDrawer=true:sidebar=!sidebar">☰</el-button>
   <strong class="chat-title" :title="activeSession?.title??'新对话'">{{activeSession?.title??'新对话'}}</strong>
   <el-select v-model="a.selection" class="model-select" aria-label="选择模型" filterable :disabled="a.busy||a.loading"><el-option v-for="m in modelOptions" :key="m.value" :label="m.value==='mock'?'规则模式':m.label" :value="m.value"/><template #footer><el-button link @click="a.providerOpen=true">配置模型</el-button></template></el-select>
   <el-tooltip content="新建对话" placement="bottom"><el-button text aria-label="新建对话" :disabled="a.busy||a.loading" @click="create">＋</el-button></el-tooltip>
   <HelpHint title="助手使用说明" label="助手使用说明"><p>可以查询 GPU、用户进程、存储和告警，也可以提出显存预留、终止进程或发送邮件的请求。</p><p>GPU 操作与自定义邮件需确认后执行；模板邮件可按管理员授权自动发送。规则模式只支持查询；操作工具需要配置支持工具调用的模型。</p><p>{{snapshot?.source==='script'?'当前使用服务器真实采样。':'当前为模拟数据。'}}每次回答使用的数据时间可在详情中查看。</p></HelpHint>
   <el-button v-if="compact" text @click="emit('continue')">继续对话</el-button>
  </header>
  <el-alert v-if="a.error" :title="a.error" type="error" :closable="true" @close="a.error=''"/>
  <div class="chat-body"><div ref="messages" class="chat-scroll" @scroll.passive="onScroll"><div ref="messageContent" class="chat-content">
   <div v-if="!activeSession?.messages.length" class="chat-welcome"><h2>新对话</h2><p>查询服务器状态，或描述你要执行的操作。</p><div class="chat-prompts"><el-button @click="suggest('查看当前 GPU 的显存占用和进程。')">查看 GPU 占用</el-button><el-button @click="suggest('哪些磁盘快满了？')">哪些磁盘快满了？</el-button></div><details class="welcome-more"><summary>更多示例</summary><div class="chat-prompts"><el-button text @click="suggest('哪个用户占用显存最多？')">查看用户占用</el-button><el-button text @click="suggest('分析当前资源状态，区分阈值风险与任务异常。')">分析当前告警</el-button></div></details><el-button v-if="a.loaded&&!a.providers.some(p=>p.enabled)" link type="primary" @click="a.providerOpen=true">配置模型</el-button><el-button v-if="!a.loaded&&!a.loading" text @click="loadAssistant">重新加载</el-button></div>
   <article v-for="m in activeSession?.messages" :key="m.id" class="chat-turn" :class="m.role" :aria-label="m.role==='user'?'用户消息':'助手回答'">
    <div v-if="m.role==='user'" class="chat-user-text">{{m.text}}</div>
    <template v-else><div class="chat-answer">
     <el-collapse v-if="m.tools?.some(t=>!isOperation(t))" class="query-history"><el-collapse-item name="queries"><template #title>查询记录（{{m.tools.filter(t=>!isOperation(t)).length}}）<span v-if="m.tools.some(t=>!isOperation(t)&&t.status==='error')" class="query-error">有查询失败</span></template><button v-for="t in m.tools.filter(t=>!isOperation(t))" :key="t.id" class="chat-tool-card" :class="toolStatus(t,m)" @click="inspect(m,t)"><span>{{toolTitle(t)}}</span><small>{{outcome(t,m)}}</small></button></el-collapse-item></el-collapse>
     <template v-for="t in m.tools?.filter(isOperation)" :key="t.id"><AgentOperationApproval v-if="t.approval&&t.status==='running'&&generating(m)" :approval="t.approval" :tool-name="t.name"/><button v-else class="chat-tool-card operation-result" :class="toolStatus(t,m)" @click="inspect(m,t)"><span>{{toolTitle(t)}}</span><small>{{outcome(t,m)}}</small></button></template>
     <AssistantMarkdown v-if="m.text" :content="m.text" :final="!generating(m)"/>
     <div v-if="generating(m)&&!m.tools?.some(t=>t.approval)" class="chat-waiting" role="status"><span class="chat-pulse"/>{{activity(m)}}</div><p v-else-if="!m.text&&!m.tools?.length" class="chat-detail-note">未返回内容</p>
    </div><div class="chat-answer-footer"><el-button text size="small" :disabled="!m.text" @click="copy(m.text)">复制</el-button><el-button text size="small" @click="inspect(m)">详情</el-button><el-tag v-if="m.status==='stopped'||m.status==='error'" size="small" :type="m.status==='error'?'danger':'info'">{{m.status==='error'?'生成失败':'已停止'}}</el-tag></div></template>
   </article>
   <div v-if="a.busy&&activeSession?.messages.at(-1)?.role!=='assistant'" class="chat-waiting">正在连接模型…</div>
  </div></div><el-button v-if="!following" class="chat-latest" round size="small" @click="latest">{{unread?'查看新内容':'回到最新'}} ↓</el-button></div>
  <footer class="chat-compose"><div class="chat-compose-inner"><div class="chat-input-shell"><el-input ref="sender" v-model="a.input" type="textarea" aria-label="监控问题" placeholder="输入消息…" :maxlength="1000" :autosize="{minRows:2,maxRows:5}" :disabled="a.busy||!a.loaded||!snapshot" resize="none" @keydown="inputKeydown"/><div class="chat-input-actions"><span v-if="a.input.length>=900" class="input-count">{{a.input.length}} / 1000</span><el-button v-if="a.busy" @click="stopQuestion">停止</el-button><el-tooltip v-else content="Enter 发送，Shift+Enter 换行" placement="top"><span><el-button type="primary" :disabled="!a.input.trim()||!snapshot||!a.loaded" @click="send">发送</el-button></span></el-tooltip></div></div></div></footer>
 </div>
 <el-drawer v-model="sessionDrawer" title="会话列表" direction="ltr" size="280px" append-to-body><AssistantSessions @select="selectSession" @rename="rename" @remove="remove"/></el-drawer>
 <el-drawer v-model="detailsOpen" :title="detailTool?'工具详情':'回答依据'" :size="mobile?'100%':'min(620px, 90vw)'" append-to-body><AssistantToolDetail v-if="detailTool" :tool="detailTool"/><div v-else-if="detailMessage" class="chat-evidence"><el-descriptions :column="1" border><el-descriptions-item label="模型">{{detailMessage.model}}</el-descriptions-item><el-descriptions-item label="采样时间">{{time(detailMessage.capturedAt)}}</el-descriptions-item><el-descriptions-item label="采样 ID">{{detailMessage.snapshotId}}</el-descriptions-item></el-descriptions><h3>工具记录</h3><button v-for="t in detailMessage.tools" :key="t.id" class="chat-tool-card" @click="selected={messageId:detailMessage.id,toolId:t.id}"><span>{{toolTitle(t)}}</span><small>{{statusNames[toolStatus(t,detailMessage)]}}</small><span>›</span></button><p v-if="!detailMessage.tools?.length" class="chat-detail-note">本次回答没有工具调用记录。</p><ul v-if="detailMessage.evidence?.length"><li v-for="e in detailMessage.evidence" :key="e">{{e}}</li></ul><HelpHint title="关于回答依据" label="回答依据说明">回答依据为本次采样与工具查询结果；用途推测仍需结合实际任务确认。</HelpHint></div></el-drawer>
</div>
</template>
<style scoped>
.chat-workspace{display:flex;flex:1;min-width:0;min-height:0;height:100%;background:var(--el-bg-color);overflow:hidden}.chat-sidebar{width:240px;flex:none;background:#fafbfc;border-right:1px solid var(--el-border-color-lighter);padding:18px 12px;min-height:0}.chat-main{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column}.chat-top{display:flex;align-items:center;gap:8px;padding:8px 18px;border-bottom:1px solid var(--el-border-color-lighter);flex:none;min-height:52px}.chat-title{font-size:14px;font-weight:500;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.model-select{width:180px;flex-shrink:0}.chat-main>.el-alert{margin:8px 16px;width:auto;flex:none}.chat-body{position:relative;flex:1;min-height:0}.chat-scroll{height:100%;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;padding:26px 28px;scrollbar-gutter:stable}.chat-content,.chat-compose-inner{max-width:860px;margin:auto;min-width:0}.chat-welcome{padding:clamp(16px,7vh,70px) 0 24px;max-width:640px;margin:auto}.chat-welcome h2{font-size:22px;font-weight:500;margin:0 0 12px}.chat-welcome p{font-size:14px;color:var(--el-text-color-secondary);line-height:1.7;margin:0 0 22px}.chat-prompts{display:flex;flex-wrap:wrap;gap:10px}.chat-prompts .el-button{margin:0}.welcome-more{margin:16px 0;color:var(--el-text-color-secondary);font-size:13px}.welcome-more summary{cursor:pointer;width:fit-content;padding:4px 0}.welcome-more .chat-prompts{margin-top:8px}.chat-turn{margin-bottom:28px;min-width:0}.chat-turn.user{display:flex;justify-content:flex-end}.chat-user-text{max-width:82%;padding:10px 16px;background:#f0f3f7;border-radius:10px;font-size:14px;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere}.chat-answer{min-width:0;overflow:hidden}.chat-answer-footer{display:flex;gap:4px;align-items:center;margin-top:10px}.chat-answer-footer .el-button{color:var(--el-text-color-secondary);padding:4px 6px}.query-history{border:0;margin-bottom:12px}.query-history :deep(.el-collapse-item__header){height:32px;line-height:32px;border:0;font-size:12px;color:var(--el-text-color-secondary);justify-content:flex-start;gap:12px}.query-history :deep(.el-collapse-item__arrow){margin-left:4px;margin-right:auto}.query-history :deep(.el-collapse-item__wrap){border:0}.query-history :deep(.el-collapse-item__content){padding-bottom:6px}.query-error{color:var(--el-color-danger)}.chat-tool-card{display:flex;align-items:center;gap:12px;border:1px solid var(--el-border-color-lighter);border-radius:5px;background:#fafbfc;padding:9px 12px;margin:6px 0;font:inherit;font-size:13px;color:var(--el-text-color-regular);cursor:pointer;width:100%;text-align:left}.chat-tool-card span{flex:1;min-width:0;overflow-wrap:anywhere}.chat-tool-card small{font-size:12px;color:var(--el-text-color-secondary)}.chat-tool-card.error small{color:var(--el-color-danger)}.operation-result{margin-bottom:14px}.chat-waiting{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--el-text-color-secondary);padding:10px 0}.chat-pulse{width:6px;height:6px;background:#409eff;border-radius:50%;animation:pulse 1.4s infinite}.chat-latest{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);background:white;box-shadow:0 2px 10px #00000012}.chat-compose{flex:none;padding:12px 28px 20px;background:var(--el-bg-color)}.chat-input-shell{border:1px solid var(--el-border-color);border-radius:8px;overflow:hidden}.chat-input-shell:focus-within{border-color:var(--el-color-primary)}.chat-input-shell :deep(.el-textarea__inner){box-shadow:none!important;padding:12px 14px;font-size:14px;line-height:1.7;background:transparent}.chat-input-actions{display:flex;justify-content:flex-end;align-items:center;gap:12px;padding:0 10px 10px}.input-count{color:var(--el-text-color-secondary);font-size:12px}.chat-evidence{display:flex;flex-direction:column;gap:12px}.chat-evidence h3{font-size:14px;margin:8px 0}.chat-evidence li{font-size:13px;line-height:1.8;overflow-wrap:anywhere}.chat-detail-note{color:var(--el-text-color-secondary);font-size:12px;line-height:1.8}.chat-narrow .chat-top{padding:8px;gap:4px}.chat-narrow .chat-title{display:none}.chat-narrow .model-select{flex:1;width:auto;min-width:0}.chat-narrow .chat-scroll{padding:20px 14px}.chat-narrow .chat-compose{padding:10px 14px 14px}.chat-compact{min-height:360px;height:calc(100dvh - 120px)}
@keyframes pulse{50%{opacity:.35}}@media(prefers-reduced-motion:reduce){.chat-pulse{animation:none}}
</style>
