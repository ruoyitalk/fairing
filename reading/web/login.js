const form = document.querySelector("form");
const message = document.querySelector("#error");
try{
  if(location.hash==='#week')sessionStorage.setItem('open-week','yes');
  else if(!location.search)sessionStorage.removeItem('open-week')
}catch{}
if (location.search) message.textContent = "登录没有完成，请重试或使用家庭密钥。";
form.onsubmit = async e => {
  e.preventDefault();
  message.textContent = "正在登录…";
  const field = form.querySelector("input");
  try {
    const response = await fetch("/auth/local", {method:"POST", headers:{"Content-Type":"application/json","X-Reading":"1"},
      body:JSON.stringify({password:field.value})});
    if (response.ok) return location.replace("/");
    message.textContent = response.status === 429 ? "请稍后重试。" : "请检查密钥后再试。";
  } catch { message.textContent = "连接失败，请稍后重试。"; }
  finally { field.value = ""; }
};
