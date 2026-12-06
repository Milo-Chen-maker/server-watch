import {ref} from 'vue';
export const adminToken=ref('');
export const adminUnlocked=ref(false),unlockOpen=ref(false);
let resolveUnlock:((value:boolean)=>void)|undefined;
let unlocking:Promise<boolean>|undefined;
export function ensureManagement(){
 if(adminUnlocked.value)return Promise.resolve(true);
 if(unlocking)return unlocking;
 unlockOpen.value=true;unlocking=new Promise(resolve=>{resolveUnlock=resolve;});return unlocking;
}
export function finishUnlock(success:boolean){
 adminUnlocked.value=success;unlockOpen.value=false;if(!success)adminToken.value='';
 resolveUnlock?.(success);resolveUnlock=undefined;unlocking=undefined;
}
export function lockManagement(){adminToken.value='';adminUnlocked.value=false;}
export async function operation(body:unknown){
 const r=await fetch('/api/operations',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+adminToken.value},body:JSON.stringify(body),signal:AbortSignal.timeout(50000)});
 const data=await r.json();if(r.status===401)lockManagement();if(!r.ok)throw Object.assign(Error(data.error??'操作失败'),{code:data.code});return data;
}
