<script setup lang="ts">
withDefaults(defineProps<{title?:string;label?:string}>(),{title:'使用说明',label:'使用说明'});
</script>
<template><el-popover trigger="click" :title="title" :width="300" placement="bottom-start"><template #reference><el-button text class="help-hint" :aria-label="label">?</el-button></template><div class="help-content"><slot/></div></el-popover></template>
<style scoped>.help-hint{width:24px;height:24px;padding:0!important;border-radius:50%;color:var(--el-text-color-secondary);font-size:13px}.help-content{line-height:1.8;color:var(--el-text-color-regular);overflow-wrap:anywhere}.help-content :deep(p){margin:0 0 8px}.help-content :deep(p:last-child){margin-bottom:0}@media(max-width:360px){.help-content{max-width:260px}}</style>
