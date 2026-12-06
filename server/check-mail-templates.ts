import assert from 'node:assert/strict';
import {AssistantService,type AssistantRepository} from '../lib/assistant-service';
import {AgentOperations} from './agent-operations';
import {mailCatalog,templatePrompt,validateTemplate} from '../contracts/mail-templates';
import {createMockSnapshot} from '../contracts/monitoring';
import {operationSchema} from '../contracts/operations';
const rows=new Map<string,string>();
const repo:AssistantRepository={async list(){return [...rows].map(([id,data])=>({id,data}));},async put(_k,id,data){rows.set(id,data);},async remove(_k,id){rows.delete(id);},async compareSession(){return false;}};
let response:any={subject:'{{server.name}} 告警',body:'{{metric.name}}：{{metric.value}}{{metric.unit}}'},payload:any,calls=0;
const service=new AssistantService(repo,'',true,(async(_url,init)=>{calls++;payload=JSON.parse(String(init?.body));return Response.json({choices:[{message:{content:JSON.stringify(response)}}]});}) as typeof fetch);
const p:any=await service.action({action:'saveProvider',provider:{name:'fixture',baseUrl:'http://127.0.0.1/v1',models:['fixture'],enabled:true,isDefault:true}});
const draft={name:'test',kind:'alert' as const,subject:mailCatalog.alert.subject,body:mailCatalog.alert.body};
const generated=await service.generateMailTemplate(draft,templatePrompt(draft),p.id,'fixture');assert.equal(generated.body,response.body);assert.ok(payload.messages[0].content.includes('{{metric.threshold}}'));assert.equal(payload.tools,undefined);assert.equal(rows.size,1,'generation never saves a template or a conversation');
response={subject:'test',body:'{{secret.password}}'};await assert.rejects(service.generateMailTemplate(draft,'test',p.id,'fixture'),/不支持的变量/);
const count=calls;await assert.rejects(service.generateMailTemplate(draft,'test',p.id,'not-configured'));assert.equal(calls,count);
assert.throws(()=>validateTemplate({...draft,subject:'x\nBcc: a'}));assert.equal(operationSchema.safeParse({action:'mailTemplateDeliver',automatic:true}).success,false,'internal delivery is not an HTTP action');
const prepared={templateId:'default-alert',version:1,eventId:'event-1',from:'from@example.test',recipients:['to@example.test'],subject:'test',body:'body'};
let automatic=false,writes:any[]=[];
const run=async(q:any)=>{if(q.action==='mailTemplatePrepare')return prepared;if(q.action==='mailTemplateDeliver'){if(q.automatic&&!automatic)return {status:'confirmation_required'};writes.push(q);return {status:'queued',source:q.automatic?'agent-auto':'agent-confirmed'};}if(q.action==='mailTemplates')return {templates:[draft],events:[],policy:{enabled:false}};throw Error('unexpected action');};
const broker=new AgentOperations({async collect(){return createMockSnapshot('normal');}},()=>true,run);
try{
 const pending=broker.request({kind:'send_template_email',templateId:'default-alert',eventId:'event-1'},undefined,a=>{assert.equal(writes.length,0);assert.equal(a.parameters['正文'],'body');queueMicrotask(()=>void broker.decide(a.id,'approve'));});
 assert.equal((await pending as any).source,'agent-confirmed');automatic=true;
 assert.equal((await broker.request({kind:'send_template_email',templateId:'default-alert',eventId:'event-1'},undefined,()=>{throw Error('authorized send should not prompt');}) as any).source,'agent-auto');
 await assert.rejects(broker.request({kind:'send_template_email',templateId:'default-alert',eventId:'event-1',recipients:['other@example.test']},undefined,()=>{}));assert.equal(writes.length,2);
 assert.ok(broker.tools().some(t=>t.name==='list_email_templates'));
}finally{broker.close();}
console.log('MAIL_TEMPLATES_PASS: variable validation, model reuse, draft-only AI, internal endpoint isolation, Agent confirmation and automatic routing');
