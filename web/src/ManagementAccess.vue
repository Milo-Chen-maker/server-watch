<script setup lang="ts">
import {ref} from 'vue';
import {adminToken,unlockOpen,finishUnlock,operation} from './operations';
const busy=ref(false),error=ref('');
async function unlock(){if(busy.value)return;busy.value=true;error.value='';try{await operation({action:'state'});finishUnlock(true);}catch(e){error.value=(e as Error).message;}finally{busy.value=false;}}
function cancel(){error.value='';finishUnlock(false);}
</script>
<template><el-dialog :model-value="unlockOpen" title="解锁管理" width="min(440px, 94vw)" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="unlockOpen && cancel()">
 <p class="access-hint">输入面板管理员访问令牌，解锁任务操作与通知配置。令牌仅保留在当前页面内存，刷新页面后需重新解锁。</p>
 <el-form label-position="top" @submit.prevent="unlock"><el-form-item label="管理员访问令牌"><el-input v-model="adminToken" type="password" autocomplete="off" placeholder="管理员访问令牌" :disabled="busy"/></el-form-item><el-alert v-if="error" :title="error" type="error" :closable="false"/></el-form>
 <template #footer><el-button :disabled="busy" @click="cancel">取消</el-button><el-button type="primary" :loading="busy" @click="unlock">解锁</el-button></template>
</el-dialog></template>
<style scoped>.access-hint{color:var(--el-text-color-secondary);line-height:1.7;margin:0 0 20px}</style>
