const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('frontend/index.html','utf8');
const code=html.slice(html.indexOf('let voiceDispose='),html.indexOf('window.addEventListener("pagehide",clearVoice)'));
const elements={voiceMic:{isConnected:true,setAttribute(){}},voiceStatus:{},message:{value:'Existing',isConnected:true,focus(){},setSelectionRange(){}},sendChat:{}};
let poll,clock=0,sound=1,approvals=0,stops=0,deny=false,calls=[],response={has_speech:true,transcript:'रस्त्यावर खड्डा आहे'};
class Recorder{
 static isTypeSupported(){return true}
 start(){this.state='recording'}
 stop(){this.state='inactive';this.ondataavailable?.({data:new Blob(['audio'])});this.onstop?.()}
}
class Audio{
 state='running';async resume(){} async close(){}
 createMediaStreamSource(){return {connect(){}}}
 createAnalyser(){return {getFloatTimeDomainData(a){a.fill(sound)}}}
}
const c={busy:false,chat:{},consent:true,language:'mr',window:{MediaRecorder:Recorder,AudioContext:Audio,confirm(){approvals++;return true}},
 MediaRecorder:Recorder,navigator:{mediaDevices:{async getUserMedia(){if(deny)throw Error();return {getTracks:()=>[{stop(){stops++}}]}}}},
 document:{addEventListener(){},removeEventListener(){}},$:id=>elements[id],Blob,
 FileReader:class{readAsDataURL(){this.result='data:audio/webm;base64,YXVkaW8=';this.onload()}},
 performance:{now:()=>clock},setInterval:f=>{poll=f;return 1},clearInterval(){},setTimeout(){},clearTimeout(){},persistDraft(){},
 api:async(path,method,data)=>{calls.push({path,method,data});return response}};
vm.createContext(c);vm.runInContext(code,c);
const click=()=>elements.voiceMic.onclick(),flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 assert(!c.voiceMarkup(false));assert(c.voiceMarkup(true).includes('type="button"'));
 c.mountVoice();await click();assert(elements.sendChat.disabled);
 clock=100;poll();clock=200;poll();sound=0;clock=1800;poll();await flush();
 assert.equal(stops,1);assert.equal(calls.length,1);assert.equal(calls[0].path,'/api/intake/transcribe');
 assert.equal(calls[0].data.language,'mr');assert.equal(calls[0].data.mime_type,'audio/webm');
 assert.equal(elements.message.value,'Existing रस्त्यावर खड्डा आहे');assert.equal(c.chat.unsent,elements.message.value);
 assert(!elements.sendChat.disabled);
 response={has_speech:false};await click();await click();await flush();
 assert.equal(calls.length,2);assert.equal(approvals,1);assert.equal(elements.message.value,'Existing रस्त्यावर खड्डा आहे');
 await click();c.clearVoice();await flush();assert.equal(calls.length,2);assert.equal(stops,3);
 c.mountVoice();deny=true;await click();assert(!elements.sendChat.disabled);assert.match(elements.voiceStatus.textContent,/unavailable/);
 deny=false;const pending=click();c.clearVoice();await pending;assert.equal(stops,4);assert.equal(calls.length,2);
 c.chat={};c.mountVoice();c.window.confirm=()=>false;await click();assert.equal(stops,4);assert.equal(calls.length,2);
 console.log('One-tap voice UI passed');
})().catch(e=>{console.error(e);process.exitCode=1});
