import { useEffect, useRef, useState } from 'react';
import { loadPushConfig, subscribePush, syncPush, unsubscribePush } from './api';
export function decodePublicKey(value:string): ArrayBuffer {
  const bytes = Uint8Array.from(atob(value.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-value.length%4)%4)),char=>char.charCodeAt(0));
  return bytes.buffer as ArrayBuffer;
}
export function usePushAlerts(ids:string[]) {
  const supported = typeof window !== 'undefined' && window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const [registration,setRegistration] = useState<ServiceWorkerRegistration|null>(null);
  const [key,setKey] = useState<string|null>(null);
  const [subscription,setSubscription] = useState<PushSubscription|null>(null);
  const [enabled,setEnabled] = useState(false);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const [loaded,setLoaded] = useState(false);
  const latest = useRef(ids);
  useEffect(()=>{ latest.current=ids; },[ids]);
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
          const result=await syncPush(sub.endpoint,latest.current.slice(0,100));
          if(active)setEnabled(result.ok);
        }
      }catch(e){if(active)setMessage(e instanceof Error?e.message:'Push setup unavailable.');}
      finally{if(active)setLoaded(true);}
    })();
    return ()=>{active=false;};
  },[supported]);
  useEffect(()=>{
    if(!enabled||!subscription||inFlight.current)return;
    let active=true;
    const endpoint=subscription.endpoint;
    syncQueue.current=syncQueue.current.catch(()=>{}).then(()=>active?syncPush(endpoint,latest.current.slice(0,100)):null).then(result=>{
      if(active&&result&&!result.ok){setEnabled(false);setMessage('Re-enable notifications for this account.');}
    }).catch(()=>{if(active)setMessage('Watchlist sync failed. Reopen Juju to retry.');});
    return()=>{active=false;};
  },[ids,enabled,subscription]);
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
      const saved=await subscribePush(sub.toJSON(),latest.current.slice(0,100));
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
      setSubscription(null);setEnabled(false);setMessage('Notifications disabled.');
    }catch(e){setMessage(e instanceof Error?e.message:'Could not disable notifications.');}
    finally{inFlight.current=false;setBusy(false);}
  }
  return {supported,loaded:!supported||loaded,configured:!!key,ready:!!registration,enabled,busy,message,enable,disable};
}
