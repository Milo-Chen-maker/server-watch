import {randomUUID} from 'node:crypto';
import {z} from 'zod';
import {Type} from 'typebox';
import type {AgentTool} from '@earendil-works/pi-agent-core';
import type {OperationApproval} from '../contracts/assistant';
import type {MonitorService} from './monitor-service';
import {templateId} from '../contracts/mail-templates';
import {operationSchema} from '../contracts/operations';
import {runOperation} from './operations-service';

const requestSchema=z.discriminatedUnion('kind',[
 z.object({kind:z.literal('hold_gpu'),gpuId:z.number().int().min(0).max(63),memoryGiB:z.number().min(.0625).max(1024),seconds:z.number().int().min(10).max(86400),note:z.string().max(200)}).strict(),
 z.object({kind:z.literal('release_gpu'),id:z.string().uuid()}).strict(),
 z.object({kind:z.literal('terminate_gpu_process'),pid:z.number().int().min(2),signal:z.enum(['TERM','KILL'])}).strict(),
 z.object({kind:z.literal('send_template_email'),templateId,eventId:z.string().min(1).max(100)}).strict(),
 z.object({kind:z.literal('send_email'),recipients:z.array(z.string().email()).min(1).max(20).optional(),subject:z.string().trim().min(1).max(200).regex(/^[^\r\n]+$/),body:z.string().min(1).max(20000)}).strict()
]);
type Pending={approval:OperationApproval;command:any;executing:boolean;signal?:AbortSignal;finish:(result:unknown,error?:Error)=>void;update:(approval:OperationApproval)=>void};
const result=(value:unknown)=>({content:[{type:'text' as const,text:JSON.stringify(value)}],details:{}});

/** Memory-only, single-use approvals. The model never receives credentials or an execution endpoint. */
export class AgentOperations {
 private pending=new Map<string,Pending>();
 private preparing=0;
 constructor(private monitor:Pick<MonitorService,'collect'>,private enabled:()=>boolean,private run:typeof runOperation=runOperation,private timeoutMs=60000){}
 available(){return this.enabled();}
 async request(raw:unknown,signal:AbortSignal|undefined,update:(approval:OperationApproval)=>void){
  signal?.throwIfAborted();if(!this.available())throw Error('操作工具需要 Linux 真实采集及管理员配置');
  if(this.pending.size+this.preparing>=32)throw Error('待确认操作过多，请先处理已有操作');
  const q=requestSchema.parse(raw);this.preparing++;
  let command:any;const approval:OperationApproval={id:randomUUID(),title:'',expiresAt:Date.now()+this.timeoutMs,parameters:{}};
  try{
   if(q.kind==='hold_gpu'){
    const sample=await this.monitor.collect('normal',0);if(sample.source!=='script')throw Error('模拟采样不能执行操作');
    const gpu=sample.gpus.find(g=>g.id===q.gpuId);if(!gpu?.uuid)throw Error('GPU 不存在或缺少设备 UUID');
    if(q.memoryGiB+.5>gpu.memoryTotal-gpu.memoryUsed)throw Error('剩余显存不足，需保留 512 MiB');
    command={action:'hold',requestId:approval.id,gpuUuid:gpu.uuid,memoryGiB:q.memoryGiB,seconds:q.seconds,note:q.note};
    approval.title='创建显存预留任务';approval.parameters={'GPU':q.gpuId,'设备 UUID':gpu.uuid,'显存 GiB':q.memoryGiB,'时长（秒）':q.seconds,'备注':q.note};
   }else if(q.kind==='release_gpu'){
    const state=await this.run({action:'state'});const hold=state.holds.find((h:any)=>h.id===q.id);
    if(!hold||hold.status!=='running')throw Error('显存预留任务不存在或未运行');
    command={action:'release',id:q.id};approval.title='释放显存预留任务';approval.parameters={'任务 ID':q.id,'GPU':hold.gpuId,'显存 GiB':hold.memoryGiB,'备注':hold.note??''};
   }else if(q.kind==='terminate_gpu_process'){
    const confirmation=await this.run({action:'prepare',pid:q.pid});
    command={action:'terminate',confirmation:confirmation.confirmation,signal:q.signal};
    approval.title=q.signal==='KILL'?'强制终止 GPU 进程':'正常终止 GPU 进程';
    approval.parameters={'PID':q.pid,'用户':confirmation.user,'关联 GPU':confirmation.gpus.join(', '),'信号':q.signal,'脱敏命令':confirmation.command};
    approval.requiresSudo=confirmation.requiresSudo;approval.sudoUser=confirmation.sudoUser;
    approval.expiresAt=Math.min(approval.expiresAt,confirmation.expiresAt*1000);
   }else if(q.kind==='send_template_email'){
    const prepared=await this.run({action:'mailTemplatePrepare',templateId:q.templateId,eventId:q.eventId});
    command={...prepared,action:'mailTemplateDeliver',requestId:approval.id,automatic:false};
    signal?.throwIfAborted();const automatic=await this.run({...command,automatic:true});
    if(automatic.status!=='confirmation_required')return automatic;
    approval.title='发送模板邮件';approval.parameters={'发件人':prepared.from,'收件人':prepared.recipients.join(', '),'主题':prepared.subject,'正文':prepared.body,'模板版本':prepared.version};
   }else{
    const state=await this.run({action:'state'});if(!state.config.host)throw Error('请先在告警与通知中配置 SMTP');
    const recipients=q.recipients??state.config.recipients;
    command={action:'mailSend',requestId:approval.id,recipients,subject:q.subject,body:q.body};
    approval.title='发送邮件';approval.parameters={'发件人':state.config.from,'收件人':recipients.join(', '),'主题':q.subject,'正文':q.body};
   }
   if(q.kind!=='send_template_email')operationSchema.parse(command);if(q.kind==='send_email')command.source='agent-confirmed';signal?.throwIfAborted();
   return await new Promise<unknown>((resolve,reject)=>{
    let timer:ReturnType<typeof setTimeout>;
    const abort=()=>finish(undefined,Error('操作已取消；未确认的请求不会执行，已提交操作需查看管理记录'));
    const finish=(value:unknown,error?:Error)=>{clearTimeout(timer);signal?.removeEventListener('abort',abort);this.pending.delete(approval.id);error?reject(error):resolve(value);};
    timer=setTimeout(()=>{if(!this.pending.get(approval.id)?.executing)finish({status:'expired',message:'确认已过期，未执行操作'});},Math.max(0,approval.expiresAt-Date.now()));timer.unref();
    this.pending.set(approval.id,{approval,command,executing:false,signal,finish,update});
    signal?.addEventListener('abort',abort,{once:true});
    try{update(approval);}catch(e){finish(undefined,e as Error);}
   });
  }finally{this.preparing--;}
 }
 async decide(id:string,decision:'approve'|'reject',sudoPassword?:string){
  if(!this.available())throw Error('操作功能已停用');
  const entry=this.pending.get(id);if(!entry||entry.approval.expiresAt<=Date.now())throw Error('确认已过期或已处理，请重新发起');
  if(entry.executing)throw Error('操作正在执行，请勿重复提交');entry.signal?.throwIfAborted();
  if(decision==='reject'){entry.finish({status:'rejected',message:'用户拒绝，未执行操作'});return {status:'rejected'};}
  if(entry.approval.requiresSudo&&!sudoPassword)throw Object.assign(Error('请输入服务账号的 sudo 密码'),{code:'SUDO_REQUIRED'});
  entry.executing=true;
  try{
   const value=await this.run({...entry.command,...(entry.command.action==='terminate'&&sudoPassword?{sudoPassword}:{})});
   entry.finish(value);return value;
  }catch(e){
   const code=(e as {code?:string})?.code;
   if(['SUDO_REQUIRED','SUDO_AUTH_FAILED'].includes(code??'')&&this.pending.has(id)){
    entry.executing=false;if(code==='SUDO_REQUIRED'){entry.approval.requiresSudo=true;entry.update(entry.approval);}
   }else entry.finish(undefined,e as Error);
   throw e;
  }finally{sudoPassword=undefined;}
 }
 close(){for(const entry of [...this.pending.values()])entry.finish(undefined,Error('服务关闭，操作请求已取消'));}
 tools():AgentTool<any>[] {
  const definitions=[
   {name:'hold_gpu',label:'创建显存预留',description:'申请在指定物理 GPU 上占用显存。需要用户在界面核对容量、时长后确认；返回 starting 仅表示启动中。每卡最多一个显存预留任务，保留 512 MiB。',parameters:Type.Object({gpuId:Type.Integer({minimum:0,maximum:63}),memoryGiB:Type.Number({minimum:.0625,maximum:1024}),seconds:Type.Integer({minimum:10,maximum:86400}),note:Type.String({maxLength:200})},{additionalProperties:false})},
   {name:'release_gpu',label:'释放显存预留',description:'按之前显存预留返回的任务 UUID 释放显存，必须由用户确认。不可编造任务 ID。',parameters:Type.Object({id:Type.String({format:'uuid'})},{additionalProperties:false})},
   {name:'terminate_gpu_process',label:'终止 GPU 进程',description:'申请终止单个 GPU 进程。先查询并明确 PID；默认优先 TERM，仅用户明确要求时使用 KILL。用户核对进程、关联 GPU 后确认；sudo 密码仅在界面输入，不得索要密码。影响该进程全部 GPU。',parameters:Type.Object({pid:Type.Integer({minimum:2}),signal:Type.Union([Type.Literal('TERM'),Type.Literal('KILL')])},{additionalProperties:false})},
   {name:'send_template_email',label:'发送模板邮件',description:'按 list_email_templates 返回的模板 ID 与真实事件 ID 发送邮件。事件变量由服务器填入。只发给默认收件人；已授权模板版本与频率范围内可自动排队，否则等待用户确认。queued 仅表示排队，duplicate 表示已有记录未重复发送。不要编造事件 ID。',parameters:Type.Object({templateId:Type.String({maxLength:100}),eventId:Type.String({maxLength:100})},{additionalProperties:false})},
   {name:'send_email',label:'发送邮件',description:'使用已配置 SMTP 发送纯文本邮件。可省略 recipients 使用已保存通知收件人。用户核对发件人、收件人、主题及正文后确认；queued 仅表示排队，不能宣称已投递。不得将令牌、密钥或密码写入邮件。',parameters:Type.Object({recipients:Type.Optional(Type.Array(Type.String({format:'email'}),{minItems:1,maxItems:20})),subject:Type.String({minLength:1,maxLength:200}),body:Type.String({minLength:1,maxLength:20000})},{additionalProperties:false})}
  ];
  const listTool:AgentTool<any>={name:'list_email_templates',label:'查看邮件模板与事件',description:'查看可用邮件模板、最近真实事件及 Agent 自动发送授权。只读。先查询，再用匹配类型的 templateId 与 eventId 调用 send_template_email。自定义内容使用 send_email 并等待确认。',parameters:Type.Object({},{additionalProperties:false}),execute:async(_id,_args,signal)=>{signal?.throwIfAborted();const state=await this.run({action:'mailTemplates'});return result({templates:state.templates,events:state.events.filter((e:any)=>e.active&&Date.now()/1000-e.at<=120),policy:state.policy});}};
  return [listTool,...definitions.map<AgentTool<any>>(d=>({...d,execute:async(_id,args,signal,onUpdate)=>result(await this.request({...(args as Record<string,unknown>),kind:d.name},signal,approval=>onUpdate?.({content:[{type:'text',text:'等待用户确认操作'}],details:{approval}})))}))];
 }
}
