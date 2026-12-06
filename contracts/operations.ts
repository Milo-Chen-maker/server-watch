import {z} from 'zod';
import {templateDraft,templateId} from './mail-templates';
const templateBindings=z.object({alert:templateId,recovery:templateId,'reservation-ended':templateId,'reservation-failed':templateId}).strict();
export const mailConfigSchema=z.object({host:z.string().min(1).max(255),port:z.number().int().min(1).max(65535),tls:z.enum(['tls','starttls']),user:z.string().max(255),password:z.string().max(2000).optional(),clearPassword:z.boolean().optional(),from:z.string().email(),recipients:z.array(z.string().email()).min(1).max(20),enabled:z.boolean(),durationSeconds:z.number().int().min(15).max(86400),cooldownSeconds:z.number().int().min(60).max(604800),recovery:z.boolean(),holdEvents:z.boolean()}).strict();
export const operationSchema=z.discriminatedUnion('action',[
 z.object({action:z.literal('mailTemplates')}).strict(),
 z.object({action:z.literal('mailTemplateSave'),id:templateId.optional(),version:z.number().int().positive().optional(),template:templateDraft}).strict(),
 z.object({action:z.literal('mailTemplateDelete'),id:templateId,version:z.number().int().positive()}).strict(),
 z.object({action:z.literal('mailTemplateSettings'),bindings:templateBindings,policy:z.object({enabled:z.boolean(),templateIds:z.array(templateId).max(50),maxPerHour:z.number().int().min(1).max(30)}).strict()}).strict(),
 z.object({action:z.literal('mailTemplatePreview'),template:templateDraft,eventId:z.string().max(100).optional()}).strict(),
 z.object({action:z.literal('mailTemplateTest'),template:templateDraft,eventId:z.string().max(100).optional(),recipient:z.string().email(),requestId:z.string().uuid()}).strict(),
 z.object({action:z.literal('mailTemplateGenerate'),template:templateDraft,prompt:z.string().trim().min(1).max(30000),providerId:z.string().uuid(),model:z.string().min(1).max(150)}).strict(),
 z.object({action:z.literal('state')}),
 z.object({action:z.literal('prepare'),pid:z.number().int().min(2)}),
 z.object({action:z.literal('terminate'),confirmation:z.string().uuid(),signal:z.enum(['TERM','KILL']),sudoPassword:z.string().min(1).max(1024).regex(/^[^\r\n\0]+$/).optional()}),
 z.object({action:z.literal('hold'),requestId:z.string().uuid(),gpuUuid:z.string().regex(/^GPU-[a-fA-F0-9-]+$/),memoryGiB:z.number().min(0.0625).max(1024),seconds:z.number().int().min(10).max(86400),note:z.string().max(200)}),
 z.object({action:z.literal('release'),id:z.string().uuid()}),
 z.object({action:z.literal('mailConfig'),config:mailConfigSchema}),
 z.object({action:z.literal('mailTest'),recipient:z.string().email()}),
 z.object({action:z.literal('mailSend'),requestId:z.string().uuid(),recipients:z.array(z.string().email()).min(1).max(20),subject:z.string().trim().min(1).max(200).regex(/^[^\r\n]+$/),body:z.string().min(1).max(20000)}),
 z.object({action:z.literal('agentDecision'),id:z.string().uuid(),decision:z.enum(['approve','reject']),sudoPassword:z.string().min(1).max(1024).regex(/^[^\r\n\0]+$/).optional()}).strict(),
 z.object({action:z.literal('mailRetry'),id:z.string().uuid()})
]);
export type MailConfig=z.infer<typeof mailConfigSchema>;
