<script setup lang="ts">
import {computed,ref} from 'vue';
import HelpHint from './HelpHint.vue';
import {assistant as a} from './assistant';
import type {Session} from '../../contracts/assistant';
const emit=defineEmits<{select:[];rename:[session:Session];remove:[session:Session]}>();
const openMenu=ref('');
const day=(value:Date)=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(value);
const groups=computed(()=>{
 const today=day(new Date()),yesterday=day(new Date(Date.now()-86400000));
 const sessions=a.sessions.filter(s=>s.title.toLowerCase().includes(a.query.trim().toLowerCase())).sort((x,y)=>y.updatedAt.localeCompare(x.updatedAt));
 return ['今天','昨天','更早'].map(label=>({label,sessions:sessions.filter(s=>{const date=day(new Date(s.updatedAt));return (date===today?'今天':date===yesterday?'昨天':'更早')===label;})})).filter(group=>group.sessions.length);
});
function select(session:Session){if(a.busy)return;a.activeId=session.id;emit('select');}
function command(action:string|number|object,session:Session){if(a.busy)return;if(action==='rename')emit('rename',session);if(action==='remove')emit('remove',session);}
</script>
<template>
 <nav class="chat-sessions" aria-label="会话列表">
  <div class="chat-session-heading"><span>会话</span><HelpHint title="会话记录" label="会话保存说明">会话保存在服务器，可以搜索、重命名或删除。</HelpHint></div>
  <el-input v-model="a.query" placeholder="搜索会话" aria-label="搜索会话" clearable/>
  <el-scrollbar v-if="groups.length" class="session-scroll">
   <section v-for="group in groups" :key="group.label" class="session-group" :aria-label="group.label">
    <h3>{{group.label}}</h3>
    <ul><li v-for="session in group.sessions" :key="session.id" class="session-row" :class="{active:a.activeId===session.id,'menu-open':openMenu===session.id}">
     <el-tooltip :content="session.title" placement="right" :show-after="500"><button class="session-title" :disabled="a.busy" :aria-current="a.activeId===session.id?'true':undefined" @click="select(session)">{{session.title}}</button></el-tooltip>
     <el-dropdown trigger="click" placement="bottom-start" :disabled="a.busy" @command="command($event,session)" @visible-change="(visible:boolean)=>openMenu=visible?session.id:openMenu===session.id?'':openMenu">
      <button class="session-more" :aria-label="'会话操作：'+session.title" :disabled="a.busy">⋯</button>
      <template #dropdown><el-dropdown-menu><el-dropdown-item command="rename" :disabled="a.busy">重命名</el-dropdown-item><el-dropdown-item command="remove" :disabled="a.busy">删除会话</el-dropdown-item></el-dropdown-menu></template>
     </el-dropdown>
    </li></ul>
   </section>
  </el-scrollbar>
  <p v-else class="chat-no-sessions">{{a.loading?'正在加载会话…':a.query?'没有匹配的会话':'开始一次新的查询'}}</p>
 </nav>
</template>
<style scoped>
.chat-sessions{height:100%;min-height:0;min-width:0;display:flex;flex-direction:column;gap:12px}.chat-session-heading{display:flex;align-items:center;justify-content:space-between;font-size:13px;color:var(--el-text-color-secondary);padding:0 4px}.chat-sessions>.el-input{flex:none}.session-scroll{flex:1;min-height:0}.session-group{margin:0 0 20px}.session-group h3{margin:10px 8px 6px;font-size:11px;font-weight:400;color:var(--el-text-color-placeholder)}.session-group ul{list-style:none;margin:0;padding:0}.session-row{display:flex;align-items:center;min-width:0;border-radius:6px;margin:2px 0;color:var(--el-text-color-regular)}.session-row:hover,.session-row:focus-within{background:#f0f2f5}.session-row.active{background:#e9f0fa;color:#2c5ea8}.session-title{flex:1;min-width:0;height:40px;padding:0 8px;border:0;background:transparent;color:inherit;font:inherit;font-size:13px;line-height:40px;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer;border-radius:6px}.session-row>.el-dropdown{flex:none;margin-right:4px}.session-more{display:flex;align-items:center;justify-content:center;width:26px;height:28px;border:0;border-radius:4px;background:transparent;color:var(--el-text-color-secondary);font-size:19px;cursor:pointer;opacity:0}.session-row:hover .session-more,.session-row.active .session-more,.session-row:focus-within .session-more,.session-row.menu-open .session-more{opacity:1}.session-more:hover{background:#dfe7f1}.session-title:focus-visible,.session-more:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:-2px}.session-title:disabled,.session-more:disabled{cursor:not-allowed;color:var(--el-text-color-disabled)}.chat-no-sessions{font-size:13px;color:var(--el-text-color-secondary);text-align:center;margin:24px 0;padding:0 8px}@media(hover:none),(pointer:coarse){.session-more{opacity:1}}
</style>
