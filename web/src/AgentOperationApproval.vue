<script setup lang="ts">
import {computed,onUnmounted,ref} from 'vue';
import HelpHint from './HelpHint.vue';
import type {OperationApproval} from '../../contracts/assistant';
import {ensureManagement,operation} from './operations';
const props=defineProps<{approval:OperationApproval;toolName:string}>();
const password=ref(''),busy=ref(false),error=ref(''),done=ref(false),now=ref(Date.now());
const actionLabel=computed(()=>({hold_gpu:'开始预留',release_gpu:'释放显存',terminate_gpu_process:props.approval.parameters['信号']==='KILL'?'强制终止':'终止进程',send_email:'发送邮件',send_template_email:'发送模板邮件'}[props.toolName]??'执行操作'));
const timer=setInterval(()=>now.value=Date.now(),1000);
onUnmounted(()=>{clearInterval(timer);password.value='';});
async function decide(decision:'approve'|'reject'){
 if(busy.value||done.value)return;
 busy.value=true;error.value='';
 try{
  if(!await ensureManagement())return;
  if(decision==='approve'&&props.approval.requiresSudo&&!password.value){error.value='请输入 '+props.approval.sudoUser+' 的 sudo 密码';return;}
  if(password.value&&!window.isSecureContext){error.value='请通过 HTTPS 或本机 SSH 隧道输入密码';return;}
  const sudoPassword=password.value;password.value='';
  await operation({action:'agentDecision',id:props.approval.id,decision,...(decision==='approve'&&sudoPassword?{sudoPassword}:{})});done.value=true;
 }catch(e){error.value=(e as Error).message;}
 finally{busy.value=false;password.value='';}
}
</script>
<template><el-card class="agent-approval" shadow="never"><template #header><strong>{{approval.title}}</strong><el-tag type="warning" size="small">等待确认</el-tag></template>
 <el-descriptions :column="1" border><el-descriptions-item v-for="(value,key) in approval.parameters" :key="key" :label="String(key)"><span class="approval-value">{{value}}</span></el-descriptions-item></el-descriptions>
 <p v-if="approval.parameters['信号']==='KILL'" class="approval-warning">强制终止不会保存任务状态，并影响该进程使用的全部 GPU。</p>
 <el-form v-if="approval.requiresSudo" label-position="top"><el-form-item :label="approval.sudoUser+' 的 sudo 密码'"><el-input v-model="password" type="password" autocomplete="off" placeholder="仅用于本次操作，不传给模型" :disabled="busy"/></el-form-item></el-form>
 <el-alert v-if="error" :title="error" type="error" :closable="false"/>
 <div class="approval-actions"><span>{{Math.max(0,Math.ceil((approval.expiresAt-now)/1000))}} 秒内确认 <HelpHint title="操作确认" label="操作确认说明">停止生成或确认过期后，尚未执行的请求会取消。已经提交的操作请在管理页面查看结果。</HelpHint></span><el-button :disabled="busy||done||now>=approval.expiresAt" @click="decide('reject')">取消</el-button><el-button type="primary" :loading="busy" :disabled="done||now>=approval.expiresAt" @click="decide('approve')">{{actionLabel}}</el-button></div>
</el-card></template>
<style scoped>.agent-approval{margin:12px 0;--el-card-padding:14px}.agent-approval :deep(.el-card__header){display:flex;justify-content:space-between;align-items:center;gap:12px}.approval-value{white-space:pre-wrap;overflow-wrap:anywhere}.approval-actions{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-top:14px}.approval-actions>span{flex:1;min-width:180px;color:var(--el-text-color-secondary);font-size:12px}.approval-warning{color:var(--el-color-danger);font-size:13px}.agent-approval .el-form{margin-top:16px}</style>
