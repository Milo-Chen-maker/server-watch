import assert from 'node:assert/strict';
import {createServer as httpServer} from 'node:http';
import {once} from 'node:events';
import {setTimeout as delay} from 'node:timers/promises';
import {AgentOperations} from './agent-operations';
import {PiRuntime} from './pi-runtime';
import {createMockSnapshot,defaults} from '../contracts/monitoring';
import type {OperationApproval,ToolRecord} from '../contracts/assistant';

const snapshot={...createMockSnapshot('normal'),source:'script' as const};
snapshot.gpus[0]={...snapshot.gpus[0],uuid:'GPU-12345678-abcd-1234-abcd-123456789abc',memoryTotal:80,memoryUsed:1};
const monitor={async collect(){return snapshot;},async thresholds(){return defaults;}};
const writes:any[]=[];let failSudo=false;
const run=async(q:any)=>{
 if(q.action==='prepare')return {confirmation:'12345678-1234-4234-8234-123456789abc',identity:{pid:q.pid},gpus:[0,1],user:'fixture',command:'sleep',expiresAt:Date.now()/1000+60,requiresSudo:true,sudoUser:'fixture-admin'};
 if(q.action==='state')return {holds:[{id:'12345678-1234-4234-8234-123456789abc',gpuId:0,memoryGiB:1,status:'running',note:'fixture'}],config:{host:'localhost',from:'from@example.test',recipients:['to@example.test']}};
 if(q.action==='terminate'&&failSudo)throw Object.assign(Error('sudo authentication failed'),{code:'SUDO_AUTH_FAILED'});
 writes.push(q);return {id:q.requestId??q.id,status:q.action==='mailSend'?'queued':q.action==='terminate'?'exited':q.action==='release'?'releasing':'starting'};
};
const broker=new AgentOperations(monitor,()=>true,run);
const hold={kind:'hold_gpu',gpuId:0,memoryGiB:.0625,seconds:10,note:'isolated test'};
async function request(q:unknown,signal?:AbortSignal,b=broker){
 let ready!:(a:OperationApproval)=>void;const approval=new Promise<OperationApproval>(resolve=>ready=resolve);
 const promise=b.request(q,signal,a=>ready(a));promise.catch(()=>{});
 return {approval:await approval,promise};
}

const pending=await request(hold);assert.equal(writes.length,0,'proposal must not allocate memory');
await broker.decide(pending.approval.id,'approve');assert.equal((await pending.promise as any).status,'starting');
assert.equal(writes[0].gpuUuid,snapshot.gpus[0].uuid);assert.equal(writes[0].requestId,pending.approval.id);
await assert.rejects(broker.decide(pending.approval.id,'approve'));assert.equal(writes.length,1,'approval is single use');
const rejected=await request(hold);await broker.decide(rejected.approval.id,'reject');assert.equal((await rejected.promise as any).status,'rejected');assert.equal(writes.length,1);
const controller=new AbortController();const cancelled=await request(hold,controller.signal);controller.abort();await assert.rejects(cancelled.promise);await assert.rejects(broker.decide(cancelled.approval.id,'approve'));assert.equal(writes.length,1);
const expiring=new AgentOperations(monitor,()=>true,run,15);const expired=await request(hold,undefined,expiring);await delay(30);assert.equal((await expired.promise as any).status,'expired');await assert.rejects(expiring.decide(expired.approval.id,'approve'));
await assert.rejects(broker.request({...hold,memoryGiB:1000},undefined,()=>{}));
await assert.rejects(broker.request({...hold,sudoPassword:'must-not-be-accepted'},undefined,()=>{}));
await assert.rejects(new AgentOperations(monitor,()=>false,run).request(hold,undefined,()=>{}));
const terminate=await request({kind:'terminate_gpu_process',pid:12345,signal:'TERM'});
assert.equal(terminate.approval.requiresSudo,true);assert.equal(terminate.approval.parameters['关联 GPU'],'0, 1');
await assert.rejects(broker.decide(terminate.approval.id,'approve'),/sudo/);
failSudo=true;await assert.rejects(broker.decide(terminate.approval.id,'approve','test-only-secret'),/authentication/);
failSudo=false;await broker.decide(terminate.approval.id,'approve','test-only-secret');const terminated=await terminate.promise;
assert.equal((terminated as any).status,'exited');assert.ok(!JSON.stringify(terminated).includes('test-only-secret'));assert.ok(!JSON.stringify(terminate.approval).includes('test-only-secret'));
const mail=await request({kind:'send_email',subject:'test',body:'approved message'});assert.equal(mail.approval.parameters['收件人'],'to@example.test');await broker.decide(mail.approval.id,'approve');assert.equal((await mail.promise as any).status,'queued');
const release=await request({kind:'release_gpu',id:'12345678-1234-4234-8234-123456789abc'});await broker.decide(release.approval.id,'approve');assert.equal((await release.promise as any).status,'releasing');

// A real Pi SDK tool cycle: emits approval, waits, executes once, resumes with actual result.
const records:ToolRecord[]=[];const calls:any[]=[];let sdkResult:any;
const upstream=httpServer(async(req,res)=>{
 let raw='';for await(const part of req)raw+=part;const body=JSON.parse(raw);calls.push(body);
 assert.ok(body.tools.some((t:any)=>t.function.name==='hold_gpu'));
 res.writeHead(200,{'Content-Type':'text/event-stream'});
 const last=body.messages.at(-1);let delta:any,reason:string;
 if(last.role==='user'){delta={role:'assistant',tool_calls:[{index:0,id:'hold-fixture',type:'function',function:{name:'hold_gpu',arguments:JSON.stringify({gpuId:0,memoryGiB:.0625,seconds:10,note:'SDK fixture'})}}]};reason='tool_calls';}
 else{sdkResult=JSON.parse(last.content);delta={role:'assistant',content:'占卡任务已提交，状态为 '+sdkResult.status};reason='stop';}
 res.end('data: '+JSON.stringify({id:'test',object:'chat.completion.chunk',created:1,model:'test-model',choices:[{index:0,delta,finish_reason:reason}]})+'\n\ndata: [DONE]\n\n');
});
upstream.listen(0,'127.0.0.1');await once(upstream,'listening');
try{
 const runtime=new PiRuntime(monitor,broker);let text='';const decisions:Promise<unknown>[]=[];
 await runtime.run({provider:{id:'fixture',name:'fixture',baseUrl:`http://127.0.0.1:${(upstream.address() as any).port}/v1`,models:['test-model'],enabled:true,isDefault:true,hasKey:false},model:'test-model',snapshot,thresholds:defaults,question:'GPU 0 占用 64 MiB 十秒',history:[],signal:new AbortController().signal,delta:t=>text+=t,transcript:()=>{},tool:r=>{records.push(structuredClone(r));if(r.approval){const count=writes.length;decisions.push(delay(5).then(async()=>{assert.equal(writes.length,count);return broker.decide(r.approval!.id,'approve');}));}}});
 await Promise.all(decisions);assert.equal(sdkResult.status,'starting');assert.ok(text.includes('starting'));assert.ok(records.some(r=>r.approval));assert.equal(records.at(-1)?.status,'complete');assert.equal(records.at(-1)?.approval,undefined);assert.equal(calls.length,2);
}finally{broker.close();expiring.close();upstream.closeAllConnections();await new Promise<void>(resolve=>upstream.close(()=>resolve()));}
console.log('AGENT_OPERATIONS_PASS: confirmation, rejection, expiry, abort, single use, pinned GPU, sudo retry/redaction, email queue, release, real SDK resume');
