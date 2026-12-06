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
export async function operation(body:unknown,signal?:AbortSignal){
 const r=await fetch('/api/operations',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+adminToken.value},body:JSON.stringify(body),signal:AbortSignal.any([AbortSignal.timeout(50000),...(signal?[signal]:[])])});
 const data=await r.json();if(r.status===401)lockManagement();if(!r.ok)throw Object.assign(Error(data.error??'操作失败'),{code:data.code});return data;
}

export const operationRequestId=()=>crypto.randomUUID?.()??'10000000-1000-4000-8000-100000000000'.replace(/[018]/g,c=>(Number(c)^crypto.getRandomValues(new Uint8Array(1))[0]&15>>Number(c)/4).toString(16));
