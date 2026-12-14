import {returnPath} from './routes.js';
const form = document.querySelector("form");
const message = document.querySelector("#error");
const next=returnPath(location);
const failed=new URLSearchParams(location.search).get('login')==='failed';
document.querySelector('a[href="/auth/google"]').addEventListener('click',()=>{
  try{
    if(!failed)sessionStorage.setItem('reading:page',next)
  }catch{}
});
if (failed) message.textContent = "登录没有完成，请重试或使用家庭密钥。";
form.onsubmit = async e => {
  e.preventDefault();
  message.textContent = "正在登录…";
  const field = form.querySelector("input");
  try {
    const response = await fetch("/auth/local", {method:"POST", headers:{"Content-Type":"application/json","X-Reading":"1"},
      body:JSON.stringify({password:field.value})});
    if (response.ok) return location.replace(next);
    message.textContent = response.status === 429 ? "请稍后重试。" : "请检查密钥后再试。";
  } catch { message.textContent = "连接失败，请稍后重试。"; }
  finally { field.value = ""; }
};
