import {z} from 'zod';
import catalog from './mail-template-catalog.json';
export const mailCatalog=catalog;
export const mailKind=z.enum(['alert','recovery','reservation-ended','reservation-failed','custom']);
export type MailKind=z.infer<typeof mailKind>;
export const templateDraft=z.object({name:z.string().trim().min(1).max(80),kind:mailKind,subject:z.string().trim().min(1).max(200).regex(/^[^\r\n\0]+$/),body:z.string().min(1).max(20000)}).strict();
export type TemplateDraft=z.infer<typeof templateDraft>;
export type MailTemplate=TemplateDraft&{id:string;version:number;builtin:boolean};
export const templateId=z.string().min(1).max(100).regex(/^[a-zA-Z0-9-]+$/);
export function validateTemplate(raw:unknown){
 const t=templateDraft.parse(raw),allowed=new Set(mailCatalog[t.kind].variables.map(v=>v.key));
 for(const value of [t.subject,t.body]){
  const rest=value.replace(/{{\s*([a-zA-Z0-9_.]+)\s*}}/g,(_,key)=>{if(!allowed.has(key))throw Error('不支持的变量：'+key);return '';});
  if(rest.includes('{{')||rest.includes('}}'))throw Error('变量格式应为 {{变量名}}');
 }
 return t;
}
export function templatePrompt(draft:TemplateDraft){return `请生成简洁、清晰的${mailCatalog[draft.kind].name}邮件。不要推断未经确认的原因。\n可用变量：\n${mailCatalog[draft.kind].variables.map(v=>`{{${v.key}}}：${v.label}，示例：${v.example}`).join('\n')}\n动态内容保留上述占位符，不要将示例值写死。只返回 JSON 对象，包含 subject（纯文本主题）与 body（纯文本正文），不要添加未知变量。\n当前主题：${draft.subject}\n当前正文：${draft.body}`;}
