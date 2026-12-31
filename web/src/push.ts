import { useEffect, useRef, useState } from 'react';
import { readTopics, TOPIC_KEY, type Topic } from './alerts';
import { loadPushConfig, subscribePush, syncPush, unsubscribePush } from './api';
export function decodePublicKey(value:string): ArrayBuffer {
  const bytes = Uint8Array.from(atob(value.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-value.length%4)%4)),char=>char.charCodeAt(0));
  return bytes.buffer as ArrayBuffer;
}
export function pushSetupError(error:unknown) {
  const status=(error as {status?:number}|null)?.status;
  if(status===401)return 'Sign in to manage notifications.';
  if(status===403)return 'Notifications aren’t available for this account.';
  return 'Couldn’t check notifications. Reload the page to try again.';
}

export function usePushAlerts(ids:string[]) {
  const supported = typeof window !== 'undefined' && window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const [registration,setRegistration] = useState<ServiceWorkerRegistration|null>(null);
  const [key,setKey] = useState<string|null>(null);
  const [subscription,setSubscription] = useState<PushSubscription|null>(null);
  const [enabled,setEnabled] = useState(false);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const [setupError,setSetupError] = useState('');
  const [loaded,setLoaded] = useState(false);
  const [topics,setTopics]=useState<Topic[]>(()=>{
    try { return readTopics(localStorage.getItem(TOPIC_KEY)); } catch { return readTopics(null); }
  });
  const [syncing,setSyncing]=useState(false);
  const [syncFailed,setSyncFailed]=useState(false);
  const [retry,setRetry]=useState(0);
  function toggleTopic(topic:Topic) {
    const next=topics.includes(topic)?topics.filter(t=>t!==topic):[...topics,topic];
    try { localStorage.setItem(TOPIC_KEY,JSON.stringify(next)); }
    catch { setMessage('Could not save preferences on this device.');return; }
    setTopics(next);
    setMessage('');
  }
  const latest = useRef({ids,topics});
  useEffect(()=>{ latest.current={ids,topics}; },[ids,topics]);
  const inFlight=useRef(false);
  const syncQueue=useRef<Promise<unknown>>(Promise.resolve());
  useEffect(()=>{
    if(!supported)return;
    let active=true;
    (async()=>{
      try {
        const config=await loadPushConfig();
        if(!active)return;
        setKey(config.enabled?config.publicKey:null);
        if(!config.enabled)return;
        await navigator.serviceWorker.register('/sw.js',{scope:'/'});
        const reg=await navigator.serviceWorker.ready;
        if(!active)return;
        setRegistration(reg);
        const sub=await reg.pushManager.getSubscription();
        if(!active)return;
        setSubscription(sub);
        if(sub && Notification.permission==='granted'){
          setEnabled(true);
        }
      }catch(e){if(active)setSetupError(pushSetupError(e));}
      finally{if(active)setLoaded(true);}
    })();
    return ()=>{active=false;};
  },[supported]);
  useEffect(()=>{
    if(!enabled||!subscription||inFlight.current)return;
    let active=true;
    setSyncing(true);
    const endpoint=subscription.endpoint;
    syncQueue.current=syncQueue.current.catch(()=>{}).then(()=>active?syncPush(endpoint,latest.current.ids.slice(0,100),latest.current.topics):null).then(result=>{
      if(active && result) setSyncFailed(false);
      if(active&&result&&!result.ok){setEnabled(false);setMessage('Re-enable notifications for this account.');}
    }).catch(()=>{if(active)setSyncFailed(true);}).finally(()=>{if(active)setSyncing(false);});
    return()=>{active=false;};
  },[ids,topics,enabled,subscription,retry]);
  async function enable(){
    if(!registration||!key||inFlight.current)return;
    inFlight.current=true;setBusy(true);setMessage('');
    try {
      // Permission is requested directly from the user gesture.
      const permission=await Notification.requestPermission();
      if(permission!=='granted'){setMessage('Notification permission was not granted.');return;}
      let sub=await registration.pushManager.getSubscription();
      if(sub && sub.options.applicationServerKey && Array.from(new Uint8Array(sub.options.applicationServerKey)).join(',')!==Array.from(new Uint8Array(decodePublicKey(key))).join(',')) {
        await sub.unsubscribe();sub=null;
      }
      if(!sub)sub=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:decodePublicKey(key)});
      const saved=await subscribePush(sub.toJSON(),latest.current.ids.slice(0,100),latest.current.topics);
      if(!saved.ok)throw Error('Server registration did not complete.');
      setSubscription(sub);setEnabled(true);setMessage('Notifications enabled on this device.');
    }catch(e){setMessage(e instanceof Error?e.message:'Could not enable notifications.');}
    finally{inFlight.current=false;setBusy(false);}
  }
  async function disable(){
    if(!subscription||inFlight.current)return;
    inFlight.current=true;setBusy(true);setMessage('');
    try {
      await syncQueue.current.catch(()=>{});
      await unsubscribePush(subscription.endpoint);
      await subscription.unsubscribe();
      setSubscription(null);setSyncFailed(false);setEnabled(false);setMessage('Notifications disabled.');
    }catch(e){setMessage(e instanceof Error?e.message:'Could not disable notifications.');}
    finally{inFlight.current=false;setBusy(false);}
  }
  return {setupError,topics,toggleTopic,syncing,syncFailed,retrySync:()=>setRetry(n=>n+1),supported,loaded:!supported||loaded,configured:!!key,ready:!!registration,enabled,busy,message,enable,disable};
}
