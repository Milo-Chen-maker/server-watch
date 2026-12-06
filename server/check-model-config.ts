import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {AssistantService,type AssistantRepository} from '../lib/assistant-service';
import type {Provider,ModelDiscovery} from '../contracts/assistant';
const rows={providers:new Map<string,string>(),sessions:new Map<string,string>()};
const repo:AssistantRepository={async list(k){return [...rows[k]].map(([id,data])=>({id,data}));},async put(k,id,data){rows[k].set(id,data);},async remove(k,id){rows[k].delete(id);},async compareSession(){return false;}};
const requests:{url:string;authorization?:string}[]=[];
const upstream=createServer(async(req,res)=>{
 requests.push({url:req.url??'',authorization:req.headers.authorization});res.setHeader('Content-Type','application/json');
 if(req.url?.startsWith('/unauthorized')){res.writeHead(401);res.end('{}');return;}
 if(req.url?.endsWith('/models')){res.end(JSON.stringify({data:[{id:'fixture-chat',type:'chat'},{id:'fixture-tools',type:'chat'},{id:'fixture-embedding',type:'embedding'},{id:'fixture-unknown'},{id:'fixture-chat'},{id:42},null]}));return;}
 let body='';for await(const chunk of req)body+=chunk;
 const q=JSON.parse(body);let message:any={content:q.model==='fixture-empty'?'':'OK'};
 if(q.tools&&q.model!=='fixture-no-tools'){const token=q.messages[0].content.match(/"([^"\n]+)"/)?.[1];message={content:null,tool_calls:[{id:'test-call',type:'function',function:{name:'server_watch_echo',arguments:JSON.stringify({token:q.model==='fixture-bad-tools'?'wrong':token})}}]};}
 res.end(JSON.stringify({choices:[{message}]}));
});
await new Promise<void>(resolve=>upstream.listen(0,'127.0.0.1',resolve));
const baseUrl=`http://127.0.0.1:${(upstream.address() as any).port}/v1`;
if(process.argv.includes('--serve')){console.log('MODEL_UI_FIXTURE='+baseUrl);}
else {
const target=process.env.MODEL_TEST_URL;
const service=new AssistantService(repo,Buffer.alloc(32,7).toString('base64'),true);
const action=async(b:any):Promise<any>=>{if(!target)return service.action(b);const res=await fetch(target+'/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});const d=await res.json() as any;if(!res.ok)throw Error(d.error);return d;};
let id:string|undefined;
try{
 const connection={baseUrl,apiKey:'disposable-fixture-key'};
 const discovered=await action({action:'discoverModels',connection}) as ModelDiscovery;
 assert.deepEqual(discovered.models.map(m=>m.id),['fixture-chat','fixture-tools','fixture-embedding','fixture-unknown']);assert.equal(discovered.models[0].kind,'chat');assert.equal(discovered.models[2].kind,'other');assert.equal(discovered.models[3].kind,'unknown');assert.equal(requests.at(-1)?.authorization,'Bearer disposable-fixture-key');
 if(!target)assert.equal(rows.providers.size,0);
 await action({action:'testConnection',connection,model:'fixture-chat',kind:'chat'});
 await action({action:'testConnection',connection,model:'fixture-tools',kind:'tools'});
 await assert.rejects(()=>action({action:'testConnection',connection,model:'fixture-no-tools',kind:'tools'}),/工具/);
 await assert.rejects(()=>action({action:'testConnection',connection,model:'fixture-bad-tools',kind:'tools'}),/工具/);
 await assert.rejects(()=>action({action:'testConnection',connection,model:'fixture-empty',kind:'chat'}),/文本/);
 await assert.rejects(()=>action({action:'discoverModels',connection:{...connection,baseUrl:baseUrl.replace('/v1','/unauthorized')}}),/密钥无效/);
 const provider={name:'Temporary model configuration test',...connection,models:['fixture-chat','fixture-tools'],defaultModel:'fixture-tools',enabled:true,isDefault:false};
 const saved=await action({action:'saveProvider',provider}) as Provider;id=saved.id;assert.equal(saved.defaultModel,'fixture-tools');assert.equal(saved.hasKey,true);assert.ok(!JSON.stringify(saved).includes(connection.apiKey));
 await action({action:'discoverModels',connection:{id,baseUrl}});assert.equal(requests.at(-1)?.authorization,'Bearer disposable-fixture-key');
 const count=requests.length;
 await assert.rejects(()=>action({action:'discoverModels',connection:{id,baseUrl:baseUrl+'/different'}}),/地址已变更/);assert.equal(requests.length,count);
 await assert.rejects(()=>action({action:'saveProvider',provider:{...provider,id,apiKey:'',baseUrl:baseUrl+'/different'}}),/地址已变更/);
 await assert.rejects(()=>action({action:'saveProvider',provider:{...provider,id,defaultModel:'missing'}}));
 await action({action:'discoverModels',connection:{id,baseUrl:baseUrl+'/different',clearKey:true}});assert.equal(requests.at(-1)?.authorization,undefined);
 const updated=await action({action:'saveProvider',provider:{...provider,id,apiKey:'',enabled:false}}) as Provider;assert.equal(updated.hasKey,true);
 await action({action:'discoverModels',connection:{id,baseUrl}});assert.equal(requests.at(-1)?.authorization,'Bearer disposable-fixture-key');
 if(!target){const legacy=JSON.parse(rows.providers.get(id)!);delete legacy.defaultModel;rows.providers.set(id,JSON.stringify(legacy));assert.equal((await service.state()).providers[0].defaultModel,'fixture-chat');const hosted=new AssistantService(repo,'',false);await assert.rejects(()=>hosted.action({action:'discoverModels',connection:{baseUrl}}),/HTTPS/);}
 console.log(JSON.stringify({ok:true,mode:target?'preview-http':'local-service',checks:['draft discovery without saving','model deduplication and types','chat and harmless tool probe','invalid tool calls rejected','empty answer rejected','friendly authentication errors','explicit default model','encrypted stored key reuse','changed target blocked before request','explicit key clearing','disabled provider editing','legacy default fallback (local)'],requests:requests.length}));
}finally{if(id)await action({action:'deleteProvider',id});upstream.closeAllConnections();await new Promise<void>(resolve=>upstream.close(()=>resolve()));}
}
