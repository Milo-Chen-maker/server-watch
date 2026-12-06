/** Only the isolated 26-server preview. A local deterministic model drives real Pi tools. */
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {readFile,writeFile} from 'node:fs/promises';
import {setTimeout as delay} from 'node:timers/promises';
const root='/data/czy/server-watch-gpu-mail-test',base='http://127.0.0.1:3031';
const token=(await readFile(root+'/preview.env','utf8')).split('\n').find(l=>l.startsWith('SERVER_WATCH_ADMIN_TOKEN='))!.split('=').slice(1).join('=').trim();
const headers={'Content-Type':'application/json',Authorization:'Bearer '+token};
async function post(path:string,body:unknown,auth=true){const r=await fetch(base+path,{method:'POST',headers:auth?headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();assert.equal(r.status,200,JSON.stringify(d));return d;}
const op=(body:unknown)=>post('/api/operations',body);
const action=(body:unknown)=>post('/api/assistant',body);
let toolName='',toolArgs:any;const sessions:string[]=[],holds:string[]=[],results:any[]=[];
const upstream=createServer(async(req,res)=>{
 let raw='';for await(const part of req)raw+=part;const body=JSON.parse(raw);
 assert.ok(body.tools.some((t:any)=>t.function.name===toolName));
 const last=body.messages.at(-1);const isCall=last.role==='user';
 const delta=isCall?{role:'assistant',tool_calls:[{index:0,id:'call-'+crypto.randomUUID(),type:'function',function:{name:toolName,arguments:JSON.stringify(toolArgs)}}]}:{role:'assistant',content:'工具执行结果：'+last.content};
 res.writeHead(200,{'Content-Type':'text/event-stream'});res.end('data: '+JSON.stringify({id:'fixture',object:'chat.completion.chunk',created:1,model:'operation-fixture',choices:[{index:0,delta,finish_reason:isCall?'tool_calls':'stop'}]})+'\n\ndata: [DONE]\n\n');
});
upstream.listen(0,'127.0.0.1');await once(upstream,'listening');let provider:any;
async function chat(name:string,args:any,decision:'approve'|'reject'='approve'){
 toolName=name;toolArgs=args;const session=await action({action:'createSession'});sessions.push(session.id);
 const snapshot=await (await fetch(base+'/api/monitor')).json(),thresholds=await (await fetch(base+'/api/thresholds')).json();
 const response=await fetch(base+'/api/assistant',{method:'POST',headers,body:JSON.stringify({action:'chat',sessionId:session.id,providerId:provider.id,model:'operation-fixture',input:{question:'隔离验证 '+name,snapshot,thresholds,history:[]}})});
 assert.equal(response.status,200);let buffer='',approved=false,final:any;
 for await(const chunk of response.body!){buffer+=new TextDecoder().decode(chunk);let index:number;while((index=buffer.indexOf('\n'))>=0){const line=buffer.slice(0,index);buffer=buffer.slice(index+1);if(!line)continue;const event=JSON.parse(line);
  if(event.type==='error')throw Error(event.error);
  if(event.type==='tool'&&event.record.approval&&!approved){approved=true;const id=event.record.approval.id;
   const unauth=await fetch(base+'/api/operations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'agentDecision',id,decision})});assert.equal(unauth.status,401);
   const value=await op({action:'agentDecision',id,decision});
   if(name==='hold_gpu'&&decision==='approve')holds.push(value.id);
   const repeated=await fetch(base+'/api/operations',{method:'POST',headers,body:JSON.stringify({action:'agentDecision',id,decision})});assert.equal(repeated.status,400);
  }
  if(event.type==='done')final=event.session.messages.at(-1);
 }}
 assert.ok(approved);assert.equal(final.status,'complete');const record=final.tools.find((t:any)=>t.name===name);assert.equal(record.status,'complete');assert.equal(record.approval,undefined);const result=JSON.parse(record.result);results.push({tool:name,decision,result});return result;
}
async function waitHold(id:string,statuses:string[]){for(let n=0;n<40;n++){const h=(await op({action:'state'})).holds.find((h:any)=>h.id===id);if(statuses.includes(h.status))return h;await delay(250);}throw Error('hold state timeout');}
try{
 for(let n=0;n<60;n++){try{const r=await fetch(base+'/api/operations/capabilities');if(r.ok)break;}catch{}await delay(500);}
 const state=await op({action:'state'});assert.equal(state.config.enabled,false,'automatic notifications must be disabled');assert.equal(state.config.host,'smtp.ethereal.email','only the temporary test mailbox is allowed');
 const snapshot=await (await fetch(base+'/api/monitor')).json();const gpu=[...snapshot.gpus].sort((a,b)=>(b.memoryTotal-b.memoryUsed)-(a.memoryTotal-a.memoryUsed))[0];assert.ok(gpu.memoryTotal-gpu.memoryUsed>2);
 provider=await action({action:'saveProvider',provider:{name:'Temporary operation test',baseUrl:`http://127.0.0.1:${(upstream.address() as any).port}/v1`,models:['operation-fixture'],enabled:true,isDefault:false}});
 const args={gpuId:gpu.id,memoryGiB:.0625,seconds:60,note:'agent integration fixture'};
 assert.equal((await chat('hold_gpu',args,'reject')).status,'rejected');
 const hold=await chat('hold_gpu',args);assert.equal(hold.status,'starting');await waitHold(hold.id,['running']);
 await chat('release_gpu',{id:hold.id});await waitHold(hold.id,['released']);
 const killHold=await chat('hold_gpu',args);const running=await waitHold(killHold.id,['running']);
 const killed=await chat('terminate_gpu_process',{pid:running.identity.pid,signal:'KILL'});assert.equal(killed.status,'exited');await waitHold(killHold.id,['failed']);
 const mail=await chat('send_email',{recipients:['alerts@server-watch.test'],subject:'[Server Watch] Agent tool integration test',body:'Isolated 26-server test: an approved Pi tool queued this message.'});assert.equal(mail.status,'queued');
 let submitted:any;for(let n=0;n<35;n++){submitted=(await op({action:'state'})).mail.find((m:any)=>m.id===mail.id);if(submitted.status!=='queued'&&submitted.status!=='sending')break;await delay(1000);}assert.equal(submitted.status,'accepted',submitted.error);results.push({mailId:mail.id,smtpStatus:submitted.status});
 await writeFile(root+'/agent-test-report.json',JSON.stringify({completedAt:new Date().toISOString(),model:'local deterministic fixture (not a live LLM)',results},null,2));
 console.log('AGENT_LIVE_PASS: authenticated approvals, rejected/no-op, duplicate rejection, real GPU hold/release/KILL, SMTP accepted, SDK result replay');
}finally{
 for(const id of holds){try{const state=await op({action:'state'});const h=state.holds.find((h:any)=>h.id===id);if(h?.status==='running')await op({action:'release',id});}catch{}}
 for(const id of sessions)await action({action:'deleteSession',id}).catch(()=>{});
 if(provider)await action({action:'deleteProvider',id:provider.id});
 upstream.closeAllConnections();await new Promise<void>(resolve=>upstream.close(()=>resolve()));
}
