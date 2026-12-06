import {Queue,Worker} from 'bullmq';
import {closePools} from '../db/client.js';
import {configuredMail} from '../mail/mail.js';
import {prepareHearingReminders,deliverHearingReminder} from './reminders.js';

const connection = {host:process.env.REDIS_HOST ?? '127.0.0.1',port:Number(process.env.REDIS_PORT ?? 6379),
  password:process.env.REDIS_PASSWORD};
const queue = new Queue('hearing-reminders',{connection});
const send = configuredMail();
const origin = process.env.CASELOOP_WEB_ORIGIN ?? 'http://localhost:3000';
await queue.upsertJobScheduler('upcoming-hearings',{every:300000},{name:'scan',opts:{removeOnComplete:20,removeOnFail:50}});
const worker = new Worker('hearing-reminders',async job=>{
  if(job.name==='scan'){
    const ids=await prepareHearingReminders();
    await queue.addBulk(ids.map(id=>({name:'deliver',data:{id},opts:{jobId:id,attempts:5,
      backoff:{type:'exponential',delay:30000},removeOnComplete:true,removeOnFail:true}})));
  } else if(job.name==='deliver'){
    await deliverHearingReminder(job.data.id,origin,send);
  }
},{connection});
worker.on('error',()=>console.error('Hearing reminder worker unavailable.'));
async function shutdown(){await worker.close();await queue.close();await closePools();}
process.once('SIGINT',shutdown);
process.once('SIGTERM',shutdown);
