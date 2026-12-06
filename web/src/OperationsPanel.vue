<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
import {ElMessage,ElMessageBox} from 'element-plus';
import type {Snapshot,Thresholds} from '../../contracts/monitoring';
import {adminUnlocked,ensureManagement,operation} from './operations';
import {userStatistics} from '../../contracts/questions';
import MailTemplates from './MailTemplates.vue';
import ProcessInference from './ProcessInference.vue';
import {copyText} from './clipboard';
const props=defineProps<{mode:'gpu'|'mail';snapshot?:Snapshot;thresholds:Thresholds;initialGpu?:number;mailTab:string}>();
const emit=defineEmits<{refresh:[];ask:[question:string];'update:mailTab':[value:string]}>();
const state=ref<any>({holds:[],audit:[],mail:[],config:{}}),error=ref(''),busy=ref(false),unlocked=adminUnlocked,tab=ref('tasks');
const mailTemplates=ref<InstanceType<typeof MailTemplates>>();
async function canLeaveMail(){return (await mailTemplates.value?.canLeave())??true;}
const capability=ref('');
const gpuContainer=ref<HTMLElement>(),gpuWidth=ref(1000);let gpuObserver:ResizeObserver|undefined;
watch(gpuContainer,el=>{gpuObserver?.disconnect();if(el){gpuObserver=new ResizeObserver(entries=>{gpuWidth.value=entries[0].contentRect.width;});gpuObserver.observe(el);}});
const gpuGroups=computed(()=>{const cards=props.snapshot?.gpus??[];if(!cards.length)return [];const limit=Math.max(1,Math.floor((gpuWidth.value+8)/(gpuWidth.value<500?165:210))),rows=Math.ceil(cards.length/limit),base=Math.floor(cards.length/rows),extra=cards.length%rows;let offset=0;return Array.from({length:rows},(_,i)=>{const size=base+(i<extra?1:0);return cards.slice(offset,offset+=size);});});
const stale=computed(()=>!props.snapshot||now.value*1000-Date.parse(props.snapshot.capturedAt)>120000);
function metricColor(value:number,threshold:number,normal:string){return stale.value?'#909399':value>=threshold?'#f56c6c':value>=threshold*.8?'#e6a23c':normal;}
function percent(value:number){return Math.min(100,Math.max(0,Math.round(value)));}

const gpu=ref<number|undefined>(props.initialGpu),user=ref(''),query=ref(''),confirm=ref<any>(),holdOpen=ref(false),requestId=ref('');
const sudoPassword=ref('');
function closeConfirm(){confirm.value=undefined;sudoPassword.value='';}
const hold=ref({gpuUuid:'',memoryGiB:1,seconds:1800,note:''});
const config=ref<any>({host:'',port:465,tls:'tls',user:'',password:'',clearPassword:false,from:'',recipients:[],enabled:false,durationSeconds:60,cooldownSeconds:1800,recovery:true,holdEvents:true});
const recipients=ref(''),recipient=ref('');
const mailTab=computed({get:()=>props.mailTab,set:(v:string)=>emit('update:mailTab',v)});
const users=computed(()=>props.snapshot?userStatistics(props.snapshot):[]);
const detailGpu=ref<number>(),detailProcess=ref<any>(),detailOpen=ref(false),mailDetail=ref<any>();
const selectedGpu=computed(()=>props.snapshot?.gpus.find(g=>g.id===detailGpu.value));
const selectedProcess=computed(()=>allRows.value.find(p=>p.pid===detailProcess.value?.pid&&p.startedAt===detailProcess.value?.startedAt));
watch(()=>props.initialGpu,v=>{gpu.value=v;tab.value='tasks';});
function showGpu(id:number){detailGpu.value=id;detailProcess.value=undefined;detailOpen.value=true;}
function showProcess(row:any){detailProcess.value=row;detailOpen.value=true;}
function filterUser(value:string){user.value=value;gpu.value=undefined;query.value='';tab.value='tasks';}
async function copy(value:string){try{await copyText(value);ElMessage.success('已复制');}catch{ElMessage.error('复制失败，请手动选择文本');}}
const now=ref(Date.now()/1000);
const allRows=computed(()=>{
 const map=new Map<number,any>();
 for(const p of props.snapshot?.processes??[]){
  const h=state.value.holds.find((h:any)=>h.identity?.pid===p.pid&&h.status==='running');
  const entry=map.get(p.pid);
  if(entry){entry.allocations.push(p);entry.memoryUsed+=p.memoryUsed;}
  else map.set(p.pid,{...p,task:h?'显存预留任务 · '+(h.note||'临时占用'):p.task,allocations:[p]});
 }
 return [...map.values()];
});
const rows=computed(()=>allRows.value.filter(p=>(gpu.value===undefined||p.allocations.some((a:any)=>a.gpuId===gpu.value))&&(!user.value||p.user===user.value)&&`${p.pid} ${p.user} ${p.command} ${p.task}`.toLowerCase().includes(query.value.toLowerCase())));
const gpuDetailRows=computed(()=>allRows.value.filter(p=>p.allocations.some((a:any)=>a.gpuId===detailGpu.value)));

const names:Record<string,string>={starting:'启动中',running:'运行中',releasing:'释放中',released:'已释放',expired:'已到期',failed:'失败',queued:'待发送',sending:'提交中',accepted:'邮件服务器已接受',unknown:'结果未知',partial:'部分收件人被拒绝'};
function date(v:number){return new Date(v*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});}
async function load(loadConfig=false){try{const result=await operation({action:'state'});if(!adminUnlocked.value)return;state.value=result;error.value='';if(loadConfig&&state.value.config.host){config.value={...config.value,...state.value.config,password:'',clearPassword:false};recipients.value=config.value.recipients.join(', ');}}catch(e){error.value=String(e);}}
async function act(body:unknown){if(!await ensureManagement())throw Error('已取消解锁');busy.value=true;error.value='';try{const result=await operation(body);await load();emit('refresh');return result;}catch(e){error.value=String(e);throw e;}finally{busy.value=false;}}
async function prepare(pid:number){sudoPassword.value='';try{confirm.value=await act({action:'prepare',pid});}catch{}}
async function terminate(signal:'TERM'|'KILL'){
 if(busy.value||!confirm.value)return;
 if(confirm.value.requiresSudo&&!sudoPassword.value){error.value='请输入 '+confirm.value.sudoUser+' 的 sudo 密码';return;}
 if(confirm.value.requiresSudo&&!window.isSecureContext){error.value='请通过 HTTPS 或本机 SSH 隧道输入 sudo 密码';sudoPassword.value='';return;}
 try{
  if(signal==='KILL')await ElMessageBox.confirm('强制终止可能导致未保存的任务结果丢失。继续？','强制终止',{type:'warning'});
  const r=await act({action:'terminate',confirmation:confirm.value.confirmation,signal,...(confirm.value.requiresSudo?{sudoPassword:sudoPassword.value}:{})});
  closeConfirm();ElMessage.success(r.status==='exited'?'进程已退出':'已发送信号，进程仍在退出中，请刷新核对');
 }catch(e){if((e as {code?:string})?.code==='SUDO_REQUIRED'&&confirm.value)confirm.value.requiresSudo=true;}
 finally{sudoPassword.value='';}
}
async function openHold(){if(!await ensureManagement())return;hold.value.gpuUuid=props.snapshot?.gpus.find(g=>g.id===gpu.value)?.uuid??hold.value.gpuUuid;requestId.value=crypto.randomUUID?.()??'10000000-1000-4000-8000-100000000000'.replace(/[018]/g,c=>(Number(c)^crypto.getRandomValues(new Uint8Array(1))[0]&15>>Number(c)/4).toString(16));holdOpen.value=true;}
async function createHold(){try{await act({action:'hold',requestId:requestId.value,...hold.value});holdOpen.value=false;tab.value='holds';}catch{}}
async function release(id:string){try{await ElMessageBox.confirm('释放此显存预留任务的显存？','释放显存预留');await act({action:'release',id});}catch{}}
async function saveMail(kind:'smtp'|'rules'){
 const keys=kind==='rules'?['enabled','durationSeconds','cooldownSeconds','recovery','holdEvents']:['host','port','tls','user','password','clearPassword','from'];
 const saved={...config.value,...state.value.config,password:'',clearPassword:false};
 for(const key of keys)saved[key]=config.value[key];
 saved.recipients=kind==='smtp'?recipients.value.split(/[,，\s]+/).filter(Boolean):(state.value.config.recipients??[]);
 try{await act({action:'mailConfig',config:{...saved,hasPassword:undefined}});if(kind==='smtp'){config.value.password='';config.value.clearPassword=false;}ElMessage.success(kind==='smtp'?'邮件配置已保存':'通知规则已保存');}catch{}
}
async function testMail(){try{await act({action:'mailTest',recipient:recipient.value});ElMessage.success('测试邮件已加入发送队列');mailTab.value='records';}catch{}}
async function retry(id:string){try{await act({action:'mailRetry',id});}catch{}}
watch(adminUnlocked,value=>{if(value)void load(true);else{state.value={holds:[],audit:[],mail:[],config:{}};config.value.password='';mailDetail.value=undefined;closeConfirm();holdOpen.value=false;}});
defineExpose({canLeave:canLeaveMail,refresh:()=>adminUnlocked.value?load():Promise.resolve()});
let timer:ReturnType<typeof setInterval>;
onMounted(()=>{void fetch('/api/operations/capabilities').then(r=>r.json()).then(r=>{if(!r.enabled)capability.value=r.reason;}).catch(()=>{capability.value='此部署暂不支持管理操作';});timer=setInterval(()=>{now.value=Date.now()/1000;if(unlocked.value&&!busy.value&&!confirm.value)void load();},5000);if(adminUnlocked.value)void load(true);});
onUnmounted(()=>{gpuObserver?.disconnect();clearInterval(timer);sudoPassword.value='';});
</script>
<template>
 <section class="operations-panel">
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
  <p v-if="capability" class="context-note">{{capability}}</p>
  <el-tabs v-if="mode==='gpu'" v-model="tab">
   <el-tab-pane label="任务进程" name="tasks">
    <div ref="gpuContainer" class="gpu-selector"><div v-for="(group,index) in gpuGroups" :key="index" class="gpu-row" :style="{gridTemplateColumns:'repeat('+group.length+', minmax(0, 1fr))'}"><div v-for="g in group" :key="g.id" class="gpu-choice" :class="{selected:gpu===g.id}">
     <el-button text :aria-pressed="gpu===g.id" :aria-label="'筛选 GPU '+g.id" @click="gpu= gpu===g.id?undefined:g.id"><strong>GPU {{g.id}}</strong><span>{{stale?'数据过期':g.temperature+'°C'}}</span></el-button>
     <div class="gpu-metric"><span>GPU 利用率</span><strong :style="{color:metricColor(g.utilization,thresholds.gpu,'#409eff')}">{{g.utilization}}%</strong><el-progress :percentage="percent(g.utilization)" :color="metricColor(g.utilization,thresholds.gpu,'#409eff')" :show-text="false" :stroke-width="5"/></div>
     <div class="gpu-metric"><span>显存使用率</span><strong :style="{color:metricColor(g.memoryUsed/g.memoryTotal*100,thresholds.memory,'#67c23a')}">{{percent(g.memoryUsed/g.memoryTotal*100)}}%</strong><el-progress :percentage="percent(g.memoryUsed/g.memoryTotal*100)" :color="metricColor(g.memoryUsed/g.memoryTotal*100,thresholds.memory,'#67c23a')" :show-text="false" :stroke-width="5"/></div>
     <div class="gpu-choice-foot"><span>{{g.memoryUsed.toFixed(1)}} / {{g.memoryTotal.toFixed(0)}} GiB</span><el-button link @click="showGpu(g.id)">详情</el-button></div>
    </div></div></div>
    <div class="task-toolbar"><el-select v-model="gpu" clearable placeholder="全部 GPU" aria-label="GPU 筛选"><el-option v-for="g in snapshot?.gpus" :key="g.id" :value="g.id" :label="'GPU '+g.id"/></el-select><el-select v-model="user" clearable placeholder="全部用户" aria-label="用户筛选"><el-option v-for="u in users" :key="u.user" :value="u.user" :label="u.user"/></el-select><el-input v-model="query" clearable placeholder="搜索 PID、命令或任务" aria-label="搜索进程"/><el-button @click="gpu=undefined;user='';query=''">重置</el-button><el-button type="primary" :disabled="!!capability||snapshot?.source!=='script'" @click="openHold">预留显存</el-button></div>
    <p class="context-note">{{rows.length}} 个进程 · 跨卡 PID 合并展示，显存为全部关联 GPU 的合计。终止将影响该进程使用的全部 GPU。</p>
    <el-table height="100%" :data="rows" :row-key="(row:any)=>row.pid+':'+row.startedAt" empty-text="暂无匹配的 GPU 进程">
     <el-table-column type="expand"><template #default="{row}"><div class="allocation-detail"><span v-for="a in row.allocations" :key="a.gpuId">GPU {{a.gpuId}}：{{a.memoryUsed.toFixed(2)}} GiB</span></div></template></el-table-column>
     <el-table-column prop="pid" label="PID" width="100"/><el-table-column prop="user" label="用户" min-width="120"/><el-table-column label="GPU" min-width="105"><template #default="{row}">{{row.allocations.map((a:any)=>a.gpuId).join(', ')}}</template></el-table-column><el-table-column label="总显存 GiB" prop="memoryUsed" sortable width="145"><template #default="{row}">{{row.memoryUsed.toFixed(2)}}</template></el-table-column><el-table-column prop="task" label="任务" min-width="140" show-overflow-tooltip/><el-table-column prop="command" label="脱敏命令" min-width="220" show-overflow-tooltip/><el-table-column label="操作" width="130" fixed="right"><template #default="{row}"><el-button link type="primary" @click="showProcess(row)">详情</el-button><el-button link type="danger" :disabled="busy||!!capability||!row.startedAt||snapshot?.source!=='script'" @click="prepare(row.pid)">终止</el-button></template></el-table-column>
    </el-table>
   </el-tab-pane>
   <el-tab-pane label="用户占用" name="users"><el-table height="100%" :data="users"><el-table-column prop="user" label="用户" min-width="140"/><el-table-column label="GPU" min-width="150"><template #default="{row}">{{row.gpuIds.join(', ')}}</template></el-table-column><el-table-column prop="processCount" label="进程数" sortable width="120"/><el-table-column prop="memoryUsed" label="总显存 GiB" sortable width="150"><template #default="{row}">{{row.memoryUsed.toFixed(2)}}</template></el-table-column><el-table-column label="任务" min-width="180" show-overflow-tooltip><template #default="{row}">{{row.tasks.join('、')}}</template></el-table-column><el-table-column label="操作" width="110"><template #default="{row}"><el-button link type="primary" @click="filterUser(row.user)">查看进程</el-button></template></el-table-column></el-table></el-tab-pane>
    <el-tab-pane label="显存预留" name="holds"><div v-if="!unlocked" class="locked-state"><p>解锁后查看显存预留任务与释放记录。</p><el-button @click="ensureManagement">解锁管理</el-button></div><template v-else><el-button type="primary" @click="openHold">预留显存</el-button><el-table height="100%" :data="state.holds"><el-table-column prop="gpuId" label="GPU" width="75"/><el-table-column prop="memoryGiB" label="申请 GiB" width="100"/><el-table-column label="状态" width="110"><template #default="{row}"><el-tag>{{names[row.status]??row.status}}</el-tag></template></el-table-column><el-table-column label="剩余时间" width="130"><template #default="{row}">{{['starting','running'].includes(row.status)?Math.max(0,Math.ceil(row.expiresAt-now))+' 秒':'—'}}</template></el-table-column><el-table-column prop="note" label="备注"/><el-table-column prop="error" label="失败原因"/><el-table-column label="操作" width="100"><template #default="{row}"><el-button link :disabled="busy||row.status!=='running'" @click="release(row.id)">释放</el-button></template></el-table-column></el-table></template></el-tab-pane>
    <el-tab-pane label="操作记录" name="audit"><div v-if="!unlocked" class="locked-state"><p>操作记录需要管理员访问权限。</p><el-button @click="ensureManagement">解锁管理</el-button></div><template v-else><el-table height="100%" :data="state.audit"><el-table-column label="北京时间" width="190"><template #default="{row}">{{date(row.at)}}</template></el-table-column><el-table-column prop="actor" label="操作者"/><el-table-column prop="action" label="操作"/><el-table-column label="目标"><template #default="{row}">{{typeof row.target==='object'?'PID '+row.target.identity?.pid:row.target}}</template></el-table-column><el-table-column prop="result" label="结果"/></el-table></template></el-tab-pane>

  </el-tabs>
  <el-tabs v-else v-model="mailTab" :before-leave="canLeaveMail">
   <el-tab-pane label="当前告警" name="current"><slot name="current"/></el-tab-pane>
   <el-tab-pane label="告警规则" name="rules"><div class="rules-layout"><slot name="rules"/><section class="notification-rules"><h2>邮件通知规则</h2>
    <div v-if="!unlocked" class="locked-state"><p>解锁后配置通知持续时间、冷却及恢复通知。</p><el-button @click="ensureManagement">解锁管理</el-button></div>
    <template v-else><p v-if="!state.config.host" class="context-note">请先<el-button link type="primary" @click="mailTab='config'">配置 SMTP</el-button>，再保存通知规则。</p><p class="context-note">通知使用已保存的阈值和 SMTP 配置；关闭自动通知不取消已排队邮件，也不影响手动测试。</p><el-form label-width="150px" class="mail-form">    <el-form-item label="启用自动通知"><el-switch v-model="config.enabled"/></el-form-item><el-form-item label="持续时间（秒）"><el-input-number v-model="config.durationSeconds" :min="15" :max="86400"/></el-form-item><el-form-item label="冷却时间（秒）"><el-input-number v-model="config.cooldownSeconds" :min="60" :max="604800"/></el-form-item><el-form-item label="恢复通知"><el-switch v-model="config.recovery"/></el-form-item><el-form-item label="显存预留结束 / 失败"><el-switch v-model="config.holdEvents"/></el-form-item><el-form-item><el-button type="primary" :loading="busy" :disabled="!state.config.host" @click="saveMail('rules')">保存通知规则</el-button></el-form-item>
</el-form></template></section></div>
   </el-tab-pane>
   <el-tab-pane label="邮件配置" name="config"><div v-if="!unlocked" class="locked-state"><p>解锁后管理 SMTP 与测试发送。</p><el-button @click="ensureManagement">解锁管理</el-button></div><template v-else><div class="config-layout"><section class="smtp-settings"><h2>SMTP 配置</h2>
    <p class="context-note">{{state.config.host?'已配置 '+state.config.host+' · '+state.config.tls+' · 凭据'+(state.config.hasPassword?'已保存':'未保存'):'尚未配置 SMTP'}}。连接及投递结果请通过测试发送核对。</p>
    <el-form label-width="150px" class="mail-form">    <el-form-item label="SMTP 主机"><el-input v-model="config.host"/></el-form-item><el-form-item label="端口"><el-input-number v-model="config.port" :min="1" :max="65535"/></el-form-item><el-form-item label="加密方式"><el-select v-model="config.tls"><el-option label="TLS" value="tls"/><el-option label="STARTTLS" value="starttls"/></el-select></el-form-item>
    <el-form-item label="账号"><el-input v-model="config.user"/></el-form-item><el-form-item label="密码 / 授权码"><el-input v-model="config.password" type="password" show-password :placeholder="state.config.hasPassword?'已配置，留空保留':'未配置'"/><el-checkbox v-model="config.clearPassword">清除已保存密码</el-checkbox></el-form-item><el-form-item label="发件人"><el-input v-model="config.from"/></el-form-item><el-form-item label="通知收件人"><el-input v-model="recipients" placeholder="多个邮箱用逗号分隔"/></el-form-item>
<el-form-item><el-button type="primary" :loading="busy" @click="saveMail('smtp')">保存邮件配置</el-button></el-form-item></el-form>
    </section><section class="smtp-test"><h2>测试发送</h2><p class="context-note">测试使用已保存配置，后台每 15 秒处理发送队列。</p><el-form inline @submit.prevent="testMail"><el-form-item label="测试收件人"><el-input v-model="recipient" placeholder="name@example.com"/></el-form-item><el-button :loading="busy" @click="testMail">发送测试邮件</el-button></el-form></section></div>
   </template></el-tab-pane>
   <el-tab-pane label="邮件模板" name="templates"><MailTemplates ref="mailTemplates" v-if="mailTab==='templates'"/></el-tab-pane>
   <el-tab-pane label="发送记录" name="records"><div v-if="!unlocked" class="locked-state"><p>解锁后查看邮件发送结果。</p><el-button @click="ensureManagement">解锁管理</el-button></div><template v-else><el-table height="100%" :data="state.mail"><el-table-column label="北京时间" width="190"><template #default="{row}">{{date(row.at)}}</template></el-table-column><el-table-column prop="subject" label="主题" min-width="200"/><el-table-column label="收件人" min-width="200"><template #default="{row}">{{row.recipients.join(', ')}}</template></el-table-column><el-table-column label="状态" min-width="170"><template #default="{row}">{{names[row.status]??row.status}}</template></el-table-column><el-table-column prop="error" label="失败原因"/><el-table-column label="操作" width="120"><template #default="{row}"><el-button link @click="mailDetail=row">详情</el-button><el-button v-if="row.status==='failed'" link :disabled="busy" @click="retry(row.id)">重试</el-button></template></el-table-column></el-table></template></el-tab-pane>
  </el-tabs>
 </section>
 <el-drawer v-model="detailOpen" :title="detailProcess?'进程 '+detailProcess.pid:'GPU '+detailGpu+' · 详情'" size="min(640px, 96vw)">
  <template v-if="detailProcess"><el-alert v-if="!selectedProcess" title="该进程已不在当前采样中，以下为打开时的信息。" type="info" :closable="false"/>
   <el-descriptions :column="1" border><el-descriptions-item label="用户">{{(selectedProcess??detailProcess).user}}</el-descriptions-item><el-descriptions-item label="PID">{{detailProcess.pid}} <el-button link @click="copy(String(detailProcess.pid))">复制</el-button></el-descriptions-item><el-descriptions-item label="启动时间">{{detailProcess.startedAt||'未知'}}</el-descriptions-item><el-descriptions-item label="GPU 分配"><div v-for="a in (selectedProcess??detailProcess).allocations" :key="a.gpuId">GPU {{a.gpuId}} · {{a.memoryUsed.toFixed(2)}} GiB</div></el-descriptions-item></el-descriptions>
   <div class="command-heading"><span>脱敏命令</span><el-button link @click="copy(detailProcess.command)">复制命令</el-button></div><pre class="process-command">{{detailProcess.command}}</pre>
   <ProcessInference v-if="selectedProcess&&(selectedProcess.taskSource==='unknown'||selectedProcess.task==='未知用途')" :key="selectedProcess.pid+':'+selectedProcess.startedAt" :pid="selectedProcess.pid"/>
   <div class="detail-actions"><el-button @click="detailOpen=false;emit('ask','分析 PID '+detailProcess.pid+' 的 GPU 占用与用途')">AI 分析</el-button><el-button type="danger" :disabled="!selectedProcess||!selectedProcess.startedAt||busy||!!capability||snapshot?.source!=='script'" @click="prepare(detailProcess.pid)">终止进程</el-button></div>
  </template>
  <template v-else-if="selectedGpu"><p class="context-note">{{selectedGpu.name}}</p><div class="detail-metrics"><div><span>利用率</span><strong>{{selectedGpu.utilization}}%</strong></div><div><span>显存 GiB</span><strong>{{selectedGpu.memoryUsed.toFixed(2)}} / {{selectedGpu.memoryTotal}}</strong></div><div><span>温度</span><strong>{{selectedGpu.temperature}}°C</strong></div></div><p v-if="selectedGpu.unattributedMemory!==undefined" class="context-note">未归属显存 {{selectedGpu.unattributedMemory.toFixed(2)}} GiB · 驱动开销或采样差异</p><el-table :data="gpuDetailRows"><el-table-column prop="pid" label="PID"/><el-table-column prop="user" label="用户"/><el-table-column label="操作"><template #default="{row}"><el-button link @click="showProcess(row)">进程详情</el-button></template></el-table-column></el-table><div class="detail-actions"><el-button @click="gpu=detailGpu;tab='tasks';detailOpen=false">筛选该 GPU</el-button><el-button type="primary" :disabled="!!capability||snapshot?.source!=='script'" @click="gpu=detailGpu;openHold()">预留显存</el-button><el-button @click="detailOpen=false;emit('ask','分析 GPU '+detailGpu+' 的资源占用')">AI 分析</el-button></div></template>
 </el-drawer>
 <el-drawer :model-value="!!mailDetail" title="邮件发送详情" size="min(620px, 96vw)" @close="mailDetail=undefined"><template v-if="mailDetail"><el-descriptions :column="1" border><el-descriptions-item label="主题">{{mailDetail.subject}}</el-descriptions-item><el-descriptions-item label="收件人">{{mailDetail.recipients.join(', ')}}</el-descriptions-item><el-descriptions-item label="状态">{{names[mailDetail.status]??mailDetail.status}}</el-descriptions-item><el-descriptions-item v-if="mailDetail.source" label="发送来源">{{({manual:'手动发送',notification:'自动通知','notification-fallback':'内置模板回退','agent-auto':'Agent 授权发送','agent-confirmed':'Agent 确认发送','template-test':'模板测试'} as Record<string,string>)[mailDetail.source]??mailDetail.source}}</el-descriptions-item><el-descriptions-item v-if="mailDetail.templateId" label="模板版本">{{mailDetail.templateId}} · v{{mailDetail.templateVersion}}</el-descriptions-item><el-descriptions-item v-if="mailDetail.error" label="失败原因">{{mailDetail.error}}</el-descriptions-item></el-descriptions><pre class="process-command">{{mailDetail.body}}</pre></template></el-drawer>
 <el-dialog :model-value="!!confirm" title="确认终止进程" width="min(580px, 95vw)" @close="closeConfirm" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy"><template v-if="confirm"><el-alert v-if="error" :title="error" type="error" :closable="false"/><el-alert :title="'该操作影响 GPU '+confirm.gpus.join(', ')+' 上的整个进程'" type="warning" :closable="false"/><el-descriptions :column="1" border><el-descriptions-item label="PID">{{confirm.identity.pid}}</el-descriptions-item><el-descriptions-item label="用户">{{confirm.user}}</el-descriptions-item><el-descriptions-item label="脱敏命令">{{confirm.command}}</el-descriptions-item></el-descriptions><el-form v-if="confirm.requiresSudo" label-position="top"><el-alert :title="'权限不足：请输入服务器服务账号 '+confirm.sudoUser+' 的 sudo 密码。该账号必须具有 sudo 权限。'" type="warning" :closable="false"/><el-form-item label="sudo 密码"><el-input v-model="sudoPassword" type="password" autocomplete="off" placeholder="仅用于本次终止，不保存" :disabled="busy"/></el-form-item></el-form><p>确认有效期 60 秒。优先正常终止；强制终止不会保存任务状态。</p></template><template #footer><el-button :disabled="busy" @click="closeConfirm">取消</el-button><el-button :disabled="busy" @click="prepare(confirm.identity.pid)">重新核对进程</el-button><el-button type="danger" :loading="busy" @click="terminate('TERM')">正常终止</el-button><el-button :disabled="busy" @click="terminate('KILL')">强制终止</el-button></template></el-dialog>
 <el-dialog v-model="holdOpen" title="创建显存预留任务" width="min(580px, 95vw)"><el-alert v-if="error" :title="error" type="error" :closable="false"/><el-alert title="占用显存不代表独占 GPU；至少保留 512 MiB，关闭网页后仍会到期释放。" type="info" :closable="false"/><el-form label-width="130px"><el-form-item label="GPU"><el-select v-model="hold.gpuUuid"><el-option v-for="g in snapshot?.gpus.filter(g=>g.uuid)" :key="g.id" :value="g.uuid!" :label="'GPU '+g.id+' · 余量 '+(g.memoryTotal-g.memoryUsed).toFixed(2)+' GiB'"/></el-select></el-form-item><el-form-item label="容量 GiB"><el-input-number v-model="hold.memoryGiB" :min="0.0625" :max="1024" :step="1"/></el-form-item><el-form-item label="持续时间（秒）"><el-input-number v-model="hold.seconds" :min="10" :max="86400"/></el-form-item><el-form-item label="用途备注"><el-input v-model="hold.note" maxlength="200"/></el-form-item></el-form><template #footer><el-button @click="holdOpen=false">取消</el-button><el-button type="primary" :loading="busy" @click="createHold">开始预留</el-button></template></el-dialog>
</template>
<style scoped>
.operations-panel{padding:0 16px 16px}.operations-panel .el-alert{margin:12px 0}.mail-form{max-width:700px;padding-top:12px}.operations-panel .el-table{margin-top:12px}.gpu-selector{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:4px 0 16px}.gpu-choice{padding:10px 12px;border:1px solid var(--el-border-color);border-radius:5px;min-width:0}.gpu-choice.selected{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}.gpu-choice>.el-button{width:100%;height:auto;padding:0 0 10px}.gpu-choice :deep(.el-button>span){width:100%;display:flex;justify-content:space-between;gap:8px}.gpu-choice :deep(.el-button>span>span){font-size:12px;color:var(--el-text-color-secondary)}.gpu-choice-foot{display:flex;justify-content:space-between;align-items:center;margin-top:8px;font-size:12px;color:var(--el-text-color-secondary)}.task-toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.task-toolbar .el-select{width:145px}.task-toolbar .el-input{flex:1;min-width:180px}.locked-state{padding:28px 16px;text-align:center;color:var(--el-text-color-secondary)}.allocation-detail{display:flex;flex-wrap:wrap;gap:20px;padding:16px 50px}.process-command{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--el-fill-color-light);padding:14px;line-height:1.7}.command-heading{margin-top:20px}.detail-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:20px}.detail-metrics{flex-wrap:wrap}.context-note{line-height:1.7}
@media(max-width:1200px){.gpu-selector{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:640px){.operations-panel{padding:0 10px 12px}.gpu-choice{padding:8px}.gpu-choice>.el-button :deep(span){flex-wrap:wrap}.gpu-choice-foot{flex-wrap:wrap}.task-toolbar .el-select{width:calc(50% - 5px)}.mail-form :deep(.el-form-item){display:block}.mail-form :deep(.el-form-item__label){display:block;text-align:left}}

.operations-panel{padding:0;margin:0;display:flex;flex-direction:column;flex:1;min-height:0;min-width:0;background:var(--el-bg-color)}
.operations-panel>.el-tabs{display:flex;flex-direction:column;flex:1;min-height:0}
.operations-panel :deep(.el-tabs__header){flex:none;margin:0;padding:0 16px;border-bottom:1px solid var(--el-border-color-lighter)}
.operations-panel :deep(.el-tabs__nav-wrap:after){display:none}
.operations-panel :deep(.el-tabs__item){height:44px}
.operations-panel :deep(.el-tabs__content){flex:1;min-height:0;overflow:hidden}
.operations-panel :deep(.el-tab-pane){height:100%;display:flex;flex-direction:column;min-height:0;overflow:auto}
.operations-panel .el-table{flex:1;min-height:160px;margin:0}
.operations-panel>.el-alert{flex:none;margin:0;border-radius:0}
.operations-panel>.context-note,.operations-panel :deep(.el-tab-pane)>.context-note{margin:8px 16px;flex:none}
.gpu-selector{flex:none;gap:8px;margin:0;padding:12px 16px 8px;grid-template-columns:repeat(4,minmax(0,1fr))}
.gpu-choice{padding:8px 10px;border-radius:3px}.gpu-choice>.el-button{padding-bottom:6px}.gpu-choice-foot{margin-top:6px}
.task-toolbar{flex:none;padding:8px 16px;border-bottom:1px solid var(--el-border-color-lighter)}
.operations-panel :deep(.el-tab-pane)>.el-button{align-self:flex-start;margin:12px 16px}
.rules-layout,.config-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:28px;padding:16px;overflow:auto;min-height:0}
.rules-layout>*,.config-layout>*{min-width:0}.notification-rules,.smtp-test{border-left:1px solid var(--el-border-color-lighter);padding-left:24px}
.rules-layout h2,.config-layout h2{font-size:14px;margin:0 0 16px;font-weight:600}
.mail-form{max-width:none;padding-top:0}.smtp-test .el-form-item{display:flex;margin-right:0}.smtp-test .el-input{width:100%}
@media(min-width:1800px){.gpu-selector{grid-template-columns:repeat(8,minmax(0,1fr))}}
@media(max-width:1000px){.gpu-selector{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:1100px){.rules-layout,.config-layout{grid-template-columns:1fr;gap:24px}.notification-rules,.smtp-test{border-left:0;border-top:1px solid var(--el-border-color-lighter);padding:20px 0 0}}
@media(max-width:640px){.operations-panel{padding:0}.gpu-selector{grid-template-columns:repeat(2,minmax(0,1fr));padding:12px}.task-toolbar{padding:8px 12px}.operations-panel :deep(.el-tabs__header){padding:0 12px}.rules-layout,.config-layout{padding:12px}.operations-panel .el-table{flex:none;height:auto!important;min-height:0}.operations-panel :deep(.el-tabs__content){overflow:visible}.operations-panel :deep(.el-tab-pane){height:auto;overflow:visible}.rules-layout,.config-layout{overflow:visible}}
.gpu-selector{display:flex;flex-direction:column}.gpu-row{display:grid;gap:8px;min-width:0}.gpu-metric{display:grid;grid-template-columns:1fr auto;gap:5px;margin:8px 0;font-size:12px}.gpu-metric>span{color:var(--el-text-color-secondary)}.gpu-metric>.el-progress{grid-column:1 / -1}.gpu-choice>.el-button{padding-bottom:0}.gpu-choice-foot{gap:6px}
</style>
