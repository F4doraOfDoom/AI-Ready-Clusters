'use strict';
const $ = id => document.getElementById(id);
const issuer = 'http://127.0.0.1:19804/realms/chain';
const oidc = issuer + '/protocol/openid-connect/';
const client_id = 'employee', redirect_uri = 'http://127.0.0.1:19809/employee';
const form = document.querySelector('form');
const encode = x => btoa(String.fromCharCode(...new Uint8Array(x))).replaceAll('+','-').replaceAll('/','_').replaceAll('=','');
const random = () => encode(crypto.getRandomValues(new Uint8Array(40)));
let bearer, products;
const message = text => $('status').textContent = text;
function leave(text) {
  bearer = null;
  form.hidden = true;
  $('login').hidden = false;
  $('exit').hidden = true;
  message(text);
}
$('exit').onclick = () => leave('Editor closed. Sign in again to edit.');
window.addEventListener('pagehide', () => leave('Sign in to continue.'));
$('login').onclick = async () => {
  const state=random(), verifier=random(), nonce=random();
  const code_challenge=encode(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
  sessionStorage.setItem('login',JSON.stringify({state,verifier,nonce}));
  location.assign(oidc+'auth?'+new URLSearchParams({client_id,redirect_uri,state,nonce,code_challenge,
    code_challenge_method:'S256',scope:'openid',response_type:'code',prompt:'login'}));
};
function show() {
  const product=products[$('product').selectedIndex];
  $('sku').textContent=product.sku;
  $('art').src='/assets/'+product.sku+'.svg';
  $('name').value=product.name;
  $('price').value=(product.price_cents/100).toFixed(2);
}
$('product').onchange = () => { show(); message('Edit the selected guitar.'); };
function api(data) {
  return fetch('/api/employee',{method:data?'PATCH':'GET',credentials:'omit',
    headers:{Authorization:'Bearer '+bearer,'Content-Type':'application/json'},body:JSON.stringify(data)});
}
async function callback() {
  if (!location.search) return;
  const query=new URLSearchParams(location.search);
  history.replaceState(null,'','/employee');
  const proof=JSON.parse(sessionStorage.getItem('login'));
  sessionStorage.removeItem('login');
  if (!proof || query.get('state')!==proof.state || query.get('iss')!==issuer || !query.get('code')) throw Error();
  $('login').hidden=true;
  message('Checking editor access…');
  const response=await fetch(oidc+'token',{method:'POST',credentials:'omit',redirect:'error',
    body:new URLSearchParams({client_id,redirect_uri,grant_type:'authorization_code',code:query.get('code'),code_verifier:proof.verifier})});
  if (!response.ok) throw Error();
  const tokens=await response.json();
  // Direct token response from the pinned issuer. Catalog verifies the access JWT independently.
  const claims=JSON.parse(atob(tokens.id_token.split('.')[1].replaceAll('-','+').replaceAll('_','/')));
  if (claims.nonce!==proof.nonce || claims.iss!==issuer || claims.aud!==client_id || claims.exp<=Date.now()/1000) throw Error();
  bearer=tokens.access_token;
  const grant=await api();
  if(grant.status===403) return leave('Signed in. Your account does not have catalog editor access.');
  if(!grant.ok) throw Error();
  products=await (await fetch('/api/guitars')).json();
  products.forEach(p=>$('product').add(new Option(p.sku+' · '+p.name)));
  show();
  form.hidden=false;
  $('exit').hidden=false;
  message('Changes appear in the storefront after saving.');
  setTimeout(()=>leave('Session expired. Sign in again.'),tokens.expires_in*1000);
}
callback().catch(()=>leave('Sign-in failed. Please try again.'));
form.onsubmit=async event=>{
  event.preventDefault();
  $('save').disabled=true;
  $('product').disabled=true;
  const product=products[$('product').selectedIndex];
  try {
    const res=await api({sku:product.sku,name:$('name').value.trim(),price_cents:Math.round($('price').valueAsNumber*100)});
    if(res.status===401 || res.status===403) return leave('Access expired or denied. Sign in again.');
    if(res.status===422) return message('Check the name and price. Use letters, numbers and simple punctuation.');
    if(!res.ok) throw Error();
    Object.assign(product,await res.json());
    $('product').selectedOptions[0].textContent=product.sku+' · '+product.name;
    show();
    message('Changes saved.');
  } catch { message('Could not confirm changes. Check the storefront before retrying.'); }
  finally { $('save').disabled=false; $('product').disabled=false; }
};
