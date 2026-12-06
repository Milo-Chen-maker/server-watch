import type {Provider} from '../../contracts/assistant';
export type Preset=NonNullable<Provider['preset']>;
export const providerPresets:{value:Preset;label:string;baseUrl:string;needsKey:boolean}[]=[
 {value:'openai',label:'OpenAI',baseUrl:'https://api.openai.com/v1',needsKey:true},
 {value:'deepseek',label:'DeepSeek',baseUrl:'https://api.deepseek.com',needsKey:true},
 {value:'siliconflow',label:'硅基流动',baseUrl:'https://api.siliconflow.cn/v1',needsKey:true},
 {value:'bailian',label:'阿里云百炼',baseUrl:'https://dashscope.aliyuncs.com/compatible-mode/v1',needsKey:true},
 {value:'local',label:'本地 vLLM',baseUrl:'http://127.0.0.1:8000/v1',needsKey:false},
 {value:'custom',label:'自定义接口',baseUrl:'',needsKey:false}
];
export function bailianUrl(region:string,workspace:string){
 if(region==='legacy')return 'https://dashscope.aliyuncs.com/compatible-mode/v1';
 const id=workspace.trim();return /^[a-zA-Z0-9-]+$/.test(id)?`https://${id}.${region}.maas.aliyuncs.com/compatible-mode/v1`:'';
}
