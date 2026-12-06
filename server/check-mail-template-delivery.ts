/** Live delivery through the isolated Ethereal preview only; restores authorization. */
import assert from 'node:assert/strict';
import {readFile,writeFile} from 'node:fs/promises';
import {randomUUID} from 'node:crypto';
import {AgentOperations} from './agent-operations';
import {createMockSnapshot} from '../contracts/monitoring';
const root='/data/czy/server-watch-gpu-mail-test';
const env=Object.fromEntries((await readFile(root+'/preview.env','utf8')).trim().split('\n').map(line=>{const at=line.indexOf('=');return [line.slice(0,at),line.slice(at+1)];}));
assert.equal(env.SERVER_WATCH_DATA_DIR,root+'/data');assert.equal(env.PORT,'3031');
Object.assign(process.env,env);
const op=async(q:any)=>{const response=await fetch('http://127.0.0.1:3031/api/operations',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+env.SERVER_WATCH_ADMIN_TOKEN},body:JSON.stringify(q)});const body=await response.json();assert.equal(response.status,200,JSON.stringify(body));return body;};
const state=await op({action:'state'});assert.equal(state.config.host,'smtp.ethereal.email');assert.equal(state.config.enabled,false);
const original=await op({action:'mailTemplates'});assert.equal(original.policy.enabled,false,'do not override existing automatic-send authorization');
let saved:any;const ids:string[]=[];
const broker=new AgentOperations({async collect(){return createMockSnapshot('normal');}},()=>true);
try{
 const source=original.templates.find((t:any)=>t.kind==='alert');const draft={name:'临时邮件模板联调',kind:'alert',subject:'[模板联调] {{server.name}} / {{resource.name}}',body:'这是一封模板功能测试邮件。\n指标：{{metric.name}}\n数值：{{metric.value}}{{metric.unit}}\n阈值：{{metric.threshold}}{{metric.unit}}\n时间：{{event.time}}'};
 saved=await op({action:'mailTemplateSave',template:draft});
 const preview=await op({action:'mailTemplatePreview',template:draft});assert.equal(preview.sample,true);
 const test=await op({action:'mailTemplateTest',template:draft,recipient:'alerts@server-watch.test',requestId:randomUUID()});ids.push(test.id);
 const event=original.events.find((e:any)=>e.kind===source.kind&&e.active&&Date.now()/1000-e.at<90&&!state.mail.some((m:any)=>m.eventId===e.id));assert.ok(event,'need a recent real alert not already notified');
 await op({action:'mailTemplateSettings',bindings:original.bindings,policy:{enabled:true,templateIds:[saved.id],maxPerHour:1}});
 const automatic:any=await broker.request({kind:'send_template_email',templateId:saved.id,eventId:event.id},undefined,()=>{throw Error('expected narrowly authorized auto delivery');});assert.equal(automatic.status,'queued');assert.equal(automatic.source,'agent-auto');ids.push(automatic.id);
 const duplicate:any=await broker.request({kind:'send_template_email',templateId:saved.id,eventId:event.id},undefined,()=>{throw Error('duplicate should return the previous result');});assert.equal(duplicate.status,'duplicate');assert.equal(duplicate.id,automatic.id);
 await writeFile(root+'/template-delivery-results.json',JSON.stringify({ids}));
 console.log('TEMPLATE_DELIVERY_QUEUED: draft preview test, real-event Agent auto send, duplicate suppressed');
}finally{
 broker.close();await op({action:'mailTemplateSettings',bindings:original.bindings,policy:{enabled:original.policy.enabled,templateIds:Object.keys(original.policy.templates),maxPerHour:original.policy.maxPerHour}});
 if(saved)await op({action:'mailTemplateDelete',id:saved.id,version:saved.version});
}
