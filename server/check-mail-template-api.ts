/** Isolated Linux API/UI fixture. No real SMTP credentials or GPU mutations. */
import assert from 'node:assert/strict';
import {mkdtemp,rm} from 'node:fs/promises';
import {createServer as httpServer} from 'node:http';
import {createServer} from './app';
import {mailCatalog,templatePrompt} from '../contracts/mail-templates';
const root=await mkdtemp('/data/czy/server-watch-gpu-mail-test/template-api-');
process.env.SERVER_WATCH_DATA_DIR=root;process.env.SERVER_WATCH_MONITOR_MODE='script';
process.env.SERVER_WATCH_ADMIN_TOKEN='template-ui-fixture-only-3032-localhost';
process.env.AI_CONFIG_ENCRYPTION_KEY=Buffer.alloc(32,5).toString('base64');
process.env.AI_ALLOW_PRIVATE_NETWORK='true';
const fixture=httpServer(async(req,res)=>{
 let raw='';for await(const chunk of req)raw+=chunk;
 const q=JSON.parse(raw||'{}');res.setHeader('Content-Type','application/json');
 if(req.url?.endsWith('/models')){res.end(JSON.stringify({data:[{id:'template-fixture'}]}));return;}
 const text=String(q.messages?.[0]?.content??'');const body=text.includes('reservation.memory')?'预留容量：{{reservation.memory}}\n状态：{{reservation.status}}':'资源：{{resource.name}}\n请核对服务器状态。';
 res.end(JSON.stringify({choices:[{message:{content:JSON.stringify({subject:'[{{server.name}}] AI 生成通知',body})}}]}));
});
await new Promise<void>(resolve=>fixture.listen(0,'127.0.0.1',resolve));
const app=createServer();const headers={authorization:'Bearer '+process.env.SERVER_WATCH_ADMIN_TOKEN};
const op=async(q:any)=>{const r=await app.inject({method:'POST',url:'/api/operations',headers,payload:q});assert.equal(r.statusCode,200,r.body);return r.json();};
try{
 await app.ready();assert.equal((await app.inject({method:'POST',url:'/api/operations',payload:{action:'mailTemplates'}})).statusCode,401);
 const state=await op({action:'mailTemplates'});assert.equal(state.templates.length,4);assert.equal(state.policy.enabled,false);
 const draft={kind:'alert',name:'API 测试模板',subject:mailCatalog.alert.subject,body:mailCatalog.alert.body};
 const saved=await op({action:'mailTemplateSave',template:draft});assert.equal(saved.version,1);
 const preview=await op({action:'mailTemplatePreview',template:draft});assert.equal(preview.sample,true);assert.ok(preview.body.includes('92%'));
 const invalid=await app.inject({method:'POST',url:'/api/operations',headers,payload:{action:'mailTemplateSave',template:{...draft,body:'{{secret}}'}}});assert.equal(invalid.statusCode,400);
 assert.equal((await app.inject({method:'POST',url:'/api/operations',headers,payload:{action:'mailTemplateDeliver',automatic:true}})).statusCode,400);
 const provider=await app.inject({method:'POST',url:'/api/assistant',payload:{action:'saveProvider',provider:{name:'模板 UI 测试模型',baseUrl:`http://127.0.0.1:${(fixture.address() as any).port}/v1`,models:['template-fixture'],enabled:true,isDefault:true}}});assert.equal(provider.statusCode,200,provider.body);
 const generated=await op({action:'mailTemplateGenerate',template:draft,prompt:templatePrompt(draft as any),providerId:provider.json().id,model:'template-fixture'});assert.ok(generated.subject.includes('AI 生成通知'));
 await op({action:'mailTemplateDelete',id:saved.id,version:saved.version});
 console.log('TEMPLATE_API_PASS: auth, CRUD, rendering, validation, internal action rejection, configured-model AI generation');
 if(process.argv.includes('--serve')){await app.listen({host:'127.0.0.1',port:3032});console.log('TEMPLATE_UI_READY http://127.0.0.1:3032/console/index.html');}
 else{await app.close();fixture.closeAllConnections();await new Promise<void>(resolve=>fixture.close(()=>resolve()));await rm(root,{recursive:true,force:true});}
}catch(e){await app.close();fixture.closeAllConnections();fixture.close();await rm(root,{recursive:true,force:true});throw e;}
if(process.argv.includes('--serve'))for(const signal of ['SIGTERM','SIGINT'] as const)process.once(signal,async()=>{await app.close();fixture.closeAllConnections();fixture.close();await rm(root,{recursive:true,force:true});process.exit(0);});
