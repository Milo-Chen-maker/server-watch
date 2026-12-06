import assert from 'node:assert/strict';
import {mkdtemp,rm,readFile} from 'node:fs/promises';
import {join} from 'node:path';
import {randomBytes} from 'node:crypto';
import {createServer} from './app';
const root=await mkdtemp(join(process.env.SERVER_WATCH_TEST_ROOT??'/data/czy/server-watch-gpu-mail-test','api-tests-'));
process.env.SERVER_WATCH_DATA_DIR=root;process.env.SERVER_WATCH_MONITOR_MODE='script';
process.env.SERVER_WATCH_ADMIN_TOKEN=randomBytes(32).toString('hex');process.env.AI_CONFIG_ENCRYPTION_KEY=randomBytes(32).toString('base64');
const app=createServer();
const headers={authorization:'Bearer '+process.env.SERVER_WATCH_ADMIN_TOKEN};
try{
 await app.ready();
 assert.equal((await app.inject({method:'POST',url:'/api/operations',payload:{action:'state'}})).statusCode,401);
 assert.equal((await app.inject({method:'POST',url:'/api/operations',headers,payload:{action:'terminate',pid:1}})).statusCode,400);
 const termination={action:'terminate',confirmation:'12345678-1234-4234-8234-123456789abc',signal:'TERM',sudoPassword:'test-only-password'};
 const insecure=await app.inject({method:'POST',url:'/api/operations',headers,remoteAddress:'192.0.2.1',payload:termination});
 assert.equal(insecure.statusCode,403);assert.equal(insecure.json().code,'SECURE_TRANSPORT_REQUIRED');
 const invalid=await app.inject({method:'POST',url:'/api/operations',headers,payload:{...termination,sudoPassword:'bad\npassword'}});
 assert.equal(invalid.statusCode,400);assert.ok(!invalid.body.includes('bad'));
 const config={host:'localhost',port:465,tls:'tls',user:'test',password:'test-secret-not-a-real-password',from:'from@example.test',recipients:['to@example.test'],enabled:false,durationSeconds:60,cooldownSeconds:1800,recovery:true,holdEvents:true};
 assert.equal((await app.inject({method:'POST',url:'/api/operations',headers,payload:{action:'mailConfig',config}})).statusCode,200);
 const state=await app.inject({method:'POST',url:'/api/operations',headers,payload:{action:'state'}});
 assert.equal(state.statusCode,200);assert.equal(state.json().config.hasPassword,true);assert.ok(!state.body.includes(config.password));assert.ok(!state.body.includes('passwordEncrypted'));
 assert.ok(!(await readFile(join(root,'operations.sqlite'))).includes(Buffer.from(config.password)));
 console.log('Operations API: authentication, schema validation, credential encryption and redaction passed');
}finally{await app.close();await rm(root,{recursive:true,force:true});}
