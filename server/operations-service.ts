import type {AssistantService} from '../lib/assistant-service';
import type {AgentOperations} from './agent-operations';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {createCipheriv,createDecipheriv,randomBytes,timingSafeEqual} from 'node:crypto';
import type {FastifyInstance} from 'fastify';
import {operationSchema} from '../contracts/operations';
import {evaluate} from '../contracts/monitoring';
import type {MonitorService} from './monitor-service';

export function runOperation(input:unknown):Promise<any>{
 return new Promise((resolve,reject)=>{
  const child=spawn(process.env.SERVER_WATCH_PYTHON??'python3',[fileURLToPath(new URL('./operations.py',import.meta.url))],{stdio:['pipe','pipe','pipe']});
  let output='';const timer=setTimeout(()=>{child.kill();reject(Error('操作超时，请刷新状态后核对结果'));},45000);
  child.stdout.on('data',chunk=>{output+=chunk;if(output.length>4_000_000)child.kill();});
  child.stderr.resume();child.on('error',e=>{clearTimeout(timer);reject(e);});
  child.on('close',code=>{clearTimeout(timer);try{const result=JSON.parse(output);if(code!==0||result.error)reject(Object.assign(Error(result.error??'操作失败'),{code:result.code}));else resolve(result);}catch{reject(Error('执行程序不可用'));}});
  child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify(input));
 });
}
function secret(value:string,decrypt=false){
 const key=Buffer.from(process.env.AI_CONFIG_ENCRYPTION_KEY??'','base64');if(key.length!==32)throw Error('请配置 32 字节加密主密钥');
 if(decrypt){const data=Buffer.from(value,'base64');const cipher=createDecipheriv('aes-256-gcm',key,data.subarray(0,12));cipher.setAuthTag(data.subarray(12,28));return Buffer.concat([cipher.update(data.subarray(28)),cipher.final()]).toString();}
 const iv=randomBytes(12),cipher=createCipheriv('aes-256-gcm',key,iv),data=Buffer.concat([cipher.update(value,'utf8'),cipher.final()]);return Buffer.concat([iv,cipher.getAuthTag(),data]).toString('base64');
}
export function registerOperations(app:FastifyInstance,monitor:MonitorService,agentOperations?:AgentOperations,assistant?:AssistantService){
 let busy=false,timer:ReturnType<typeof setInterval>|undefined,pending:Promise<void>|undefined;
 const available=()=>process.platform==='linux'&&monitor.mode==='script'&&(process.env.SERVER_WATCH_ADMIN_TOKEN?.length??0)>=32;
 async function tick(){
  if(busy||!available())return;busy=true;
  try{
   const config=await runOperation({action:'privateConfig'});
   if(config.passwordEncrypted)config.password=secret(config.passwordEncrypted,true);
   let alerts,alertsPaused=false,server="服务器";
   try{const sample=await monitor.collect('normal',0),thresholds=await monitor.thresholds();if(Date.now()-Date.parse(sample.capturedAt)>120000)throw Error('采样过期');alertsPaused=!thresholds.enabled;alerts=evaluate(sample,thresholds);server=sample.server;}
   catch{alerts=[{id:'collector-offline',resource:'采集离线',metric:'采集',severity:'critical'}];}
   await runOperation({action:'tick',config,alerts,alertsPaused,server});
  }catch{app.log.warn('GPU/mail background check failed');}finally{busy=false;}
 }
 app.get('/api/operations/capabilities',async()=>({enabled:available(),reason:available()?'':'需要 Linux 真实采集模式及管理员访问令牌'}));
 app.post('/api/operations',async(request,reply)=>{
  if(!available())return reply.code(503).send({error:'操作功能尚未配置'});
  const expected=Buffer.from(process.env.SERVER_WATCH_ADMIN_TOKEN??''),actual=Buffer.from(String(request.headers.authorization??'').replace(/^Bearer /,''));
  if(actual.length!==expected.length||!timingSafeEqual(actual,expected))return reply.code(401).send({error:'管理员访问令牌无效'});
  try{
   const q=operationSchema.parse(request.body);
   if((q.action==='terminate'||q.action==='agentDecision')&&q.sudoPassword&&request.protocol!=='https'&&!['127.0.0.1','::1','::ffff:127.0.0.1'].includes(request.raw.socket.remoteAddress??'')){
    return reply.code(403).send({error:'sudo 密码仅允许通过 HTTPS 或本机 SSH 隧道提交',code:'SECURE_TRANSPORT_REQUIRED'});
   }
   if(q.action==='agentDecision'){if(!agentOperations)throw Error('Agent 操作工具未启用');return await agentOperations.decide(q.id,q.decision,q.sudoPassword);}
   if(q.action==='mailTemplateGenerate'){
    if(!assistant)throw Error('模型服务未启用');
    const abort=new AbortController(),close=()=>{if(!reply.raw.writableFinished)abort.abort();};reply.raw.once('close',close);
    try{return await assistant.generateMailTemplate(q.template,q.prompt,q.providerId,q.model,abort.signal);}finally{reply.raw.removeListener('close',close);}
   }
   if(q.action==='mailConfig'){
    const old=await runOperation({action:'privateConfig'});const {password,clearPassword,...rest}=q.config;
    const passwordEncrypted=clearPassword?'':password?secret(password):old.passwordEncrypted??'';
    return await runOperation({action:'saveConfig',config:{...rest,passwordEncrypted}});
   }
   if(q.action==='mailTest'){const config=await runOperation({action:'privateConfig'});if(!config.host)throw Error('请先保存 SMTP 配置');}
   return await runOperation(q);
  }catch(e){return reply.code(400).send({error:e instanceof Error?e.message:'操作失败',code:(e as {code?:string})?.code});}
 });
 app.addHook('onReady',async()=>{pending=tick();await pending;timer=setInterval(()=>{if(!busy)pending=tick();},15000);timer.unref();});
 app.addHook('onClose',async()=>{if(timer)clearInterval(timer);await pending;});
}
