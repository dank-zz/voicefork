const invoke = window.__TAURI__?.core?.invoke;
const $ = (id) => document.getElementById(id);
const defaults = {gain:1,noise_gate_enabled:false,noise_gate_threshold_db:-48,gate_attack_ms:5,gate_release_ms:100,equalizer_enabled:false,eq_low_db:0,eq_mid_db:0,eq_high_db:0,compressor_enabled:false,compressor_threshold_db:-18,compressor_ratio:3,compressor_attack_ms:10,compressor_release_ms:100,compressor_makeup_db:0};
let effects={...defaults};
let running=false;
let applyTimer;
function notify(message){$('apply-status').textContent=message;}
function renderDevices(items){
 const root=$('device-list');root.innerHTML='';
 for(const [direction,id,label] of [['input','input-device','Микрофон'],['output','output-device','Вывод']]){
  const select=$(id),previous=select.value;select.innerHTML='';
  const automatic=document.createElement('option');automatic.value='';automatic.textContent='Системное устройство по умолчанию';select.append(automatic);
  const matching=items.filter(item=>item.direction===direction);
  for(const item of matching){const option=document.createElement('option');option.value=item.name;option.textContent=item.name+(item.is_default?' · по умолчанию':'');select.append(option);}
  if(matching.some(item=>item.name===previous))select.value=previous;
  else if(!matching.some(item=>item.is_default))select.value='';
  const row=document.createElement('div');row.className='device-item';
  const name=document.createElement('b');name.textContent=label+': '+matching.length+' доступно';
  const kind=document.createElement('span');kind.className='device-kind';kind.textContent=direction==='input'?'INPUT':'OUTPUT';row.append(name,kind);root.append(row);
 }
}
async function refreshDevices(){try{renderDevices(await invoke('list_audio_devices'));}catch(e){$('device-list').textContent='Ошибка получения устройств: '+e;}}
function setRunning(value,config){running=value;$('input-device').disabled=running;$('output-device').disabled=running;$('toggle-audio').classList.toggle('running',running);$('toggle-label').textContent=running?'Остановить мониторинг':'Запустить мониторинг';$('sidebar-status').textContent=running?'Работает':'Остановлено';document.querySelector('.status-dot').style.background=running?'var(--green)':'#727787';$('audio-config').textContent=config?config.sample_rate+' → '+config.output_sample_rate+' Hz · '+config.input_channels+' → '+config.channels+' канала':'Аудиодвижок не запущен';}
async function toggleAudio(){const button=$('toggle-audio');button.disabled=true;try{if(running){await invoke('stop_audio');setRunning(false);}else{const config=await invoke('start_audio',{inputDevice:$('input-device').value||null,outputDevice:$('output-device').value||null});setRunning(true,config);}}catch(e){notify('Ошибка аудио: '+e);}finally{button.disabled=false;}}
function readControls(){effects={gain:Number($('gain').value),noise_gate_enabled:$('gate-enabled').checked,noise_gate_threshold_db:Number($('gate-threshold').value),gate_attack_ms:5,gate_release_ms:100,equalizer_enabled:$('eq-enabled').checked,eq_low_db:Number($('eq-low').value),eq_mid_db:Number($('eq-mid').value),eq_high_db:Number($('eq-high').value),compressor_enabled:$('compressor-enabled').checked,compressor_threshold_db:-18,compressor_ratio:Number($('compressor-ratio').value),compressor_attack_ms:10,compressor_release_ms:100,compressor_makeup_db:0};}
function syncControls(){ $('gain').value=effects.gain;$('gain-value').textContent=Number(effects.gain).toFixed(2)+'×';$('gate-enabled').checked=effects.noise_gate_enabled;$('gate-threshold').value=effects.noise_gate_threshold_db;$('gate-threshold-value').textContent=effects.noise_gate_threshold_db+' dB';$('eq-enabled').checked=effects.equalizer_enabled;for(const band of ['low','mid','high']){$('eq-'+band).value=effects['eq_'+band+'_db'];$('eq-'+band+'-value').textContent=effects['eq_'+band+'_db']+' dB';}$('compressor-enabled').checked=effects.compressor_enabled;$('compressor-ratio').value=effects.compressor_ratio;$('compressor-ratio-value').textContent=effects.compressor_ratio+':1';}
async function pushEffects(){readControls();try{await invoke('set_effects',{effects});notify(running?'Настройки применены к работающему аудиопотоку':'Настройки сохранены и применятся при запуске');}catch(e){notify('Не удалось применить настройки: '+e);}}
function scheduleEffects(){syncControls();clearTimeout(applyTimer);applyTimer=setTimeout(pushEffects,80);}
async function loadBuiltIn(name){try{effects=await invoke('apply_preset',{name});syncControls();document.querySelectorAll('.preset-card').forEach(card=>card.classList.toggle('selected',card.dataset.preset===name));notify('Пресет '+name+' применён');}catch(e){notify('Ошибка пресета: '+e);}}
async function refreshSaved(){try{const names=await invoke('list_saved_presets');const root=$('saved-presets');root.innerHTML='';for(const name of names){const button=document.createElement('button');button.className='saved-chip';button.textContent=name;button.addEventListener('click',async()=>{try{effects=await invoke('load_preset',{name});syncControls();notify('Загружен пресет '+name);}catch(e){notify('Ошибка загрузки: '+e);}});root.append(button);}}catch(e){notify('Не удалось прочитать пользовательские пресеты: '+e);}}
async function savePreset(){readControls();const name=$('preset-name').value.trim();if(!name){notify('Введите имя пресета');return;}try{await invoke('save_preset',{name,effects});$('preset-name').value='';await refreshSaved();notify('Пресет '+name+' сохранён');}catch(e){notify('Не удалось сохранить: '+e);}}
function bind(){ $('toggle-audio').addEventListener('click',toggleAudio);$('refresh-devices').addEventListener('click',refreshDevices);$('save-preset').addEventListener('click',savePreset);$('reset-effects').addEventListener('click',()=>{effects={...defaults};syncControls();pushEffects();});document.querySelectorAll('input[type=range],input[type=checkbox]').forEach(control=>control.addEventListener('input',scheduleEffects));document.querySelectorAll('.preset-card').forEach(card=>card.addEventListener('click',()=>loadBuiltIn(card.dataset.preset)));}
async function pollLevel(){if(!running){$('level-fill').style.width='0%';$('level-text').textContent='−∞ dBFS';return;}try{const peak=await invoke('get_audio_peak');const db=peak>0.000001?20*Math.log10(peak):-120;const percent=Math.max(0,Math.min(100,(db+60)/60*100));$('level-fill').style.width=percent+'%';$('level-text').textContent=db<=-60?'−∞ dBFS':db.toFixed(1)+' dBFS';$('level-fill').classList.toggle('clipping',peak>=0.98);}catch{}}
async function init(){if(!invoke){notify('Откройте приложение через Tauri, браузерный режим не поддерживает аудиокоманды');return;}bind();try{effects=await invoke('get_effects');syncControls();}catch{}await refreshDevices();await refreshSaved();setInterval(pollLevel,120);}
init();
