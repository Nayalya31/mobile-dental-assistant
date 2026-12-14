"use strict";
if (editable) {
  const sampleRate = 16000, maxSeconds = 60;
  let stream, recorder, timer, current, playURL;
  const recording = $("last-recording"), playback = $("playback");
  $("remove-recording").onclick = () => {
    if (!window.confirm("Удалить последнюю аудиозапись? Распознанный текст сохранится в черновике.")) return;
    playback.pause();
    playback.removeAttribute("src");
    playback.load();
    URL.revokeObjectURL(playURL);
    playURL = null;
    recording.hidden = true;
    notify("Аудиозапись удалена.");
  };
  function release() {
    clearTimeout(timer);
    stream?.getTracks().forEach(track => track.stop());
    stream=null; recorder=null; current=null; window.micBusy=false;
    $("recorder").hidden=true;
  }
  async function pcmWav(blob) {
    const decoder=new OfflineAudioContext(1,1,sampleRate);
    const decoded=await decoder.decodeAudioData(await blob.arrayBuffer());
    // The stop timer and the recorder can deliver a final chunk past the WAV limit.
    const count=Math.min(decoded.length, sampleRate * maxSeconds), channels=decoded.numberOfChannels;
    if (!count) throw new Error("Запись пуста. Повторите диктовку.");
    const buffer=new ArrayBuffer(44+2*count), view=new DataView(buffer);
    function word(pos,value){for(let i=0;i<value.length;i++) view.setUint8(pos+i,value.charCodeAt(i));}
    word(0,"RIFF");view.setUint32(4,36+count*2,true);word(8,"WAVE");word(12,"fmt ");
    view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);
    view.setUint32(24,sampleRate,true);view.setUint32(28,2*sampleRate,true);view.setUint16(32,2,true);view.setUint16(34,16,true);
    word(36,"data");view.setUint32(40,count*2,true);
    const tracks=Array.from({length:channels},(_,i)=>decoded.getChannelData(i));
    for(let i=0;i<count;i++){
      let sum=0; for(const track of tracks) sum+=track[i];
      view.setInt16(44+i*2,Math.round(Math.max(-1,Math.min(1,sum/channels))*32767),true);
    }
    return new Blob([buffer],{type:"audio/wav"});
  }
  async function recognized(session,encoded) {
    try {
      const audio=await pcmWav(encoded), field=session.field;
      if(playURL) URL.revokeObjectURL(playURL);
      playURL=URL.createObjectURL(audio); playback.src=playURL;
      // The formula textarea is inside a label. Keep the player and its button outside it.
      (field.closest("label") || field).after(recording);
      recording.hidden=false;
      const result=await api(base+"/transcribe",audio,{raw:true});
      if (!result.text?.trim()) throw new Error("Речь не распознана. Повторите запись или введите текст.");
      const fragment = field.id === "transcript" ? (result.original ?? result.text) : result.text;
      field.value+=(field.value && !/\s$/.test(field.value) ? " " : "")+fragment.trim();
      field.dispatchEvent(new Event("input", {bubbles:true}));
      if (field.id==="transcript") {
        $("rec-status").textContent="Разбор зубной формулы…";
        await parseFormula(field,session.quadrant);
        notify("Черновик формулы готов к проверке.");
      } else {field.focus(); notify("Диктовка добавлена в выбранное поле.");}
    } catch(err) {
      notify(err.name==="Error" ? err.message : "Не удалось прочитать аудио. Повторите запись или введите текст.");
    } finally {release();}
  }
  function finish(cancel=false) {
    if (!current || current.processing) return;
    clearTimeout(timer);
    if (cancel || !recorder) {
      if (recorder?.state==="recording") {recorder.onstop=null;recorder.stop();}
      release();return;
    }
    current.processing=true;
    $("rec-status").textContent="Распознавание…";
    $("stop-record").hidden=true;$("cancel-record").hidden=true;
    recorder.stop();
  }
  document.querySelectorAll("[data-mic]").forEach(button=>button.onclick=async ()=>{
    if(window.micBusy || working) {notify("Завершите текущее действие.");return;}
    const session={field:$(button.dataset.mic),quadrant:qNumber(),processing:false};
    current=session;window.micBusy=true;
    $("rec-status").textContent="Запрос доступа к микрофону…";
    $("rec-target").textContent=button.dataset.mic==="transcript" ? "Зубная формула" : session.field.labels[0].textContent;
    $("recorder").hidden=false;$("stop-record").hidden=true;$("cancel-record").hidden=false;
    try {
      if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder || !window.OfflineAudioContext)
        throw new Error("Микрофон недоступен. Используйте доверенный HTTPS или введите текст с клавиатуры.");
      const acquired=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1},video:false});
      if(current!==session) {acquired.getTracks().forEach(t=>t.stop());return;}
      stream=acquired;
      const type=["audio/webm;codecs=opus","audio/mp4"].find(t=>MediaRecorder.isTypeSupported(t));
      const active=new MediaRecorder(stream,type ? {mimeType:type} : undefined), chunks=[];
      recorder=active;
      active.ondataavailable=e=>{if(e.data.size) chunks.push(e.data);};
      active.onerror=()=>{if(current===session){release();notify("Запись прервалась. Повторите или введите текст.");}};
      active.onstop=()=>{
        if(current!==session) return;
        stream?.getTracks().forEach(t=>t.stop());
        recognized(session,new Blob(chunks,{type:active.mimeType}));
      };
      active.start();$("stop-record").hidden=false;$("rec-status").textContent="Идёт запись";
      const seconds = session.field.id === "comment" ? 30 : maxSeconds;
      timer=setTimeout(()=>finish(),seconds*1000);
    } catch(err) {
      if(current!==session) return;
      release();notify(err.name==="Error" ? err.message : "Нет доступа к микрофону. Разрешите запись в браузере или продолжите с клавиатуры.");
    }
  });
  $("stop-record").onclick=()=>finish();$("cancel-record").onclick=()=>finish(true);
}
